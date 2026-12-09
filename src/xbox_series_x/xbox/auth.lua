-- Xbox Live sign-in and tokens (docs/power-design.md sections 2.2-2.4, tests 4-5 of section 8).
--
-- Device-code sign-in against the consumers tenant, then the token chain:
--   refresh token -> MSA access token (~1 h) -> Xbox user token (NotAfter, 4 days seen)
--   -> XSTS for http://xboxlive.com (NotAfter, 16 h seen) -> "XBL3.0 x=<uhs>;<xsts>".
-- Each link is rebuilt only when it is near its end (lazy, as python-xbox does), plus one
-- refresh-grant keep-alive a week so the 90-day refresh window never runs out.
--
-- Rules kept here:
--   * the rotated refresh token is stored before the new access token is used;
--   * invalid_grant: one retry after INVALID_GRANT_RETRY seconds, the stored token kept, then
--     "Sign-in needed" (status "needed"), and nothing calls the token endpoint again until a
--     person starts a sign-in (never a loop);
--   * a 401 from user.auth or xsts is never retried: it is "Sign-in needed" with its XErr text;
--   * one chain in flight; callers wait for it;
--   * no token ever reaches a log line or a property.
--
-- env (injected, so the specs and the GPU sim's Lua side run this file unchanged):
--   env.now()                       seconds (epoch, may be fractional)
--   env.after(sec, fn) -> cancel()  a one-shot timer
--   env.http(req, cb)               req = { method, url, headers, body }; cb(res), res = { ok, code,
--                                   json, body, err, retry_after }; err set and code nil on a transport failure
--   env.store                       { get(k), set(k, v), del(k) }: encrypted persistence
--   env.changed()                   status, gamertag or sign-in code changed: refresh the properties
--   env.log(level, fmt, ...)
local util = require("xbox.util")

local A = {}
A.__index = A

A.LOGIN = "https://login.microsoftonline.com/consumers/oauth2/v2.0/"
A.USER_AUTH = "https://user.auth.xboxlive.com/user/authenticate"
A.XSTS = "https://xsts.auth.xboxlive.com/xsts/authorize"
A.SCOPE = "XboxLive.signin offline_access"
A.MARGIN = 300               -- rebuild the user token or XSTS this many seconds before NotAfter
A.ACCESS_MARGIN = 60         -- the access token likewise
A.INVALID_GRANT_RETRY = 60   -- seconds before the one retry of a refused refresh token
A.KEEPALIVE = 7 * 86400      -- refresh-grant keep-alive period
A.RT_LIFETIME = 90 * 86400   -- Microsoft's refresh-token window (non-SPA app)

-- XSTS 401 XErr codes (power-design.md 2.4, Minecraft wiki).
A.XERR = {
	["2148916238"] = "child account: the console owner must be an adult or in a Family",
	["2148916233"] = "this Microsoft account has no Xbox profile",
	["2148916227"] = "account banned from Xbox Live",
	["2148916235"] = "Xbox Live is not available in this country",
	["2148916236"] = "adult verification needed",
	["2148916237"] = "adult verification needed",
}

function A.new(env, client_id)
	local self = setmetatable({ env = env, client_id = client_id }, A)
	self.status = "none"  -- none | code | ok | retry | needed
	self.reason = nil
	self.waiters = {}
	self.busy = false
	self.grant_failures = 0
	self.calls = 0        -- token-endpoint calls (refresh grants), for the sim's loop check
	return self
end

-- Read the persisted sign-in (late init).
function A:load()
	local s = self.env.store
	self.rt = s.get("rt")
	self.gamertag = s.get("gamertag")
	self.rt_at = tonumber(s.get("rt_at"))
	self.keepalive_due = tonumber(s.get("keepalive_due"))
	self.status = self.rt and "ok" or "none"
	self.env.changed()
end

function A:set_client(id)
	self.client_id = (id ~= "" and id) or nil
end

local function persist(self)
	local s = self.env.store
	s.set("rt", self.rt)
	s.set("rt_at", tostring(self.rt_at))
	s.set("keepalive_due", tostring(self.keepalive_due))
end

-- Property text (section 2.3).
function A:view()
	local v = {}
	if self.status == "none" then v.status = "Not signed in"
	elseif self.status == "code" then
		-- The consent page is the step people miss: without Accept, Microsoft answers "pending" until
		-- the code expires and nothing else shows (seen on the house, 2026-12-09).
		v.status = "Waiting for code: enter it at the Sign-in URL, then tap Accept on \"Allow this app to access your info?\""
	elseif self.status == "ok" then v.status = "Signed in as " .. (self.gamertag or "?")
	elseif self.status == "retry" then v.status = "Sign-in refused once, retrying"
	else v.status = "Sign-in needed (" .. tostring(self.reason) .. ")" end
	if self.status == "code" and self.device then
		v.code, v.url = self.device.user_code, self.device.uri
	end
	if self.rt and self.rt_at then
		v.expires = util.date_of(self.rt_at + A.RT_LIFETIME)
	end
	return v
end

function A:signed_in()
	return self.status == "ok" or self.status == "retry"
end

local function finish(self, ok, kind, text)
	local w = self.waiters
	self.waiters = {}
	for _, cb in ipairs(w) do cb(ok, kind, text) end
end

local function header_of(self)
	return "XBL3.0 x=" .. self.user.uhs .. ";" .. self.xsts.token
end

local function set_status(self, status, reason)
	self.status, self.reason = status, reason
	self.env.changed()
end

local function needed(self, reason)
	self.busy = false
	self.access, self.user, self.xsts = nil, nil, nil
	set_status(self, "needed", reason)
	self.env.log("warn", "sign-in needed: %s", reason)
	finish(self, false, "signin", "sign-in needed (" .. reason .. ")")
end

local advance

local function refresh_grant(self)
	self.calls = self.calls + 1
	local body = util.form({ { "client_id", self.client_id or "" }, { "grant_type", "refresh_token" },
		{ "refresh_token", self.rt }, { "scope", A.SCOPE } })
	self.env.http({ method = "POST", url = A.LOGIN .. "token", body = body,
		headers = { ["Content-Type"] = "application/x-www-form-urlencoded" } }, function(r)
		local j = type(r.json) == "table" and r.json or {}
		if r.ok and j.access_token then
			local now = self.env.now()
			if j.refresh_token and j.refresh_token ~= self.rt then self.rt = j.refresh_token end
			self.rt_at = now
			self.keepalive_due = now + A.KEEPALIVE
			persist(self) -- the rotated token is stored before the access token is used
			self.access = { token = j.access_token, exp = now + (tonumber(j.expires_in) or 3600) }
			self.grant_failures = 0
			if self.status == "retry" then set_status(self, "ok") end
			self.busy = false
			advance(self)
		elseif r.code and r.code >= 400 and r.code < 500 and r.code ~= 429 then
			local err = tostring(j.error or ("HTTP " .. r.code))
			if err == "invalid_grant" then
				self.grant_failures = self.grant_failures + 1
				if self.grant_failures >= 2 then
					return needed(self, "refresh token refused twice: invalid_grant")
				end
				self.busy = false
				set_status(self, "retry")
				self.env.log("warn", "refresh token refused (invalid_grant): one retry in %d s", A.INVALID_GRANT_RETRY)
				finish(self, false, "retry", "sign-in refused once, retrying")
				self.env.after(A.INVALID_GRANT_RETRY, function()
					if self.status == "retry" and not self.busy then
						self.busy = true
						refresh_grant(self)
					end
				end)
			else
				-- invalid_client (AADSTS700016: the Azure app is gone, case 19) and the like
				needed(self, err .. ": " .. util.snippet(j.error_description, 80))
			end
		else
			self.busy = false
			finish(self, false, "net", "token endpoint unreachable: " .. tostring(r.err or ("HTTP " .. tostring(r.code))))
		end
	end)
end

local function xsts_call(self)
	local body = '{"RelyingParty":"http://xboxlive.com","TokenType":"JWT","Properties":{"UserTokens":['
		.. util.json_str(self.user.token) .. '],"SandboxId":"RETAIL"}}'
	self.env.http({ method = "POST", url = A.XSTS, body = body, headers = { ["x-xbl-contract-version"] = "1",
		["Content-Type"] = "application/json", Accept = "application/json" } }, function(r)
		local j = type(r.json) == "table" and r.json or {}
		local na = util.iso_to_epoch(j.NotAfter)
		if r.ok and j.Token and na then
			self.xsts = { token = j.Token, na = na }
			local xui = type(j.DisplayClaims) == "table" and type(j.DisplayClaims.xui) == "table" and j.DisplayClaims.xui[1]
			local gtg = type(xui) == "table" and xui.gtg or nil
			if gtg and gtg ~= self.gamertag then
				self.gamertag = gtg
				self.env.store.set("gamertag", gtg)
				self.env.changed()
			end
			self.busy = false
			advance(self)
		elseif r.code == 401 or r.code == 403 then
			local x = tostring(j.XErr or "")
			needed(self, A.XERR[x] or ("Xbox Live refused the account" .. (x ~= "" and (", XErr " .. x) or "")))
		else
			self.busy = false
			finish(self, false, "net", "xsts unreachable: " .. tostring(r.err or ("HTTP " .. tostring(r.code))))
		end
	end)
end

local function user_call(self)
	local body = '{"RelyingParty":"http://auth.xboxlive.com","TokenType":"JWT","Properties":{"AuthMethod":"RPS",'
		.. '"SiteName":"user.auth.xboxlive.com","RpsTicket":' .. util.json_str("d=" .. self.access.token) .. '}}'
	self.env.http({ method = "POST", url = A.USER_AUTH, body = body, headers = { ["x-xbl-contract-version"] = "1",
		["Content-Type"] = "application/json", Accept = "application/json" } }, function(r)
		local j = type(r.json) == "table" and r.json or {}
		local na = util.iso_to_epoch(j.NotAfter)
		local xui = type(j.DisplayClaims) == "table" and type(j.DisplayClaims.xui) == "table" and j.DisplayClaims.xui[1]
		local uhs = type(xui) == "table" and xui.uhs or nil
		if r.ok and j.Token and na and uhs then
			self.user = { token = j.Token, uhs = uhs, na = na }
			self.busy = false
			advance(self)
		elseif r.code == 401 or r.code == 403 then
			needed(self, "Xbox Live refused the Microsoft sign-in (HTTP " .. r.code .. ")")
		else
			self.busy = false
			finish(self, false, "net", "user.auth unreachable: " .. tostring(r.err or ("HTTP " .. tostring(r.code))))
		end
	end)
end

advance = function(self)
	if self.busy or #self.waiters == 0 then return end
	if self.status == "retry" then return finish(self, false, "retry", "sign-in refused once, retrying") end
	if self.status ~= "ok" or not self.rt then
		return finish(self, false, "signin",
			self.status == "needed" and ("sign-in needed (" .. tostring(self.reason) .. ")") or "not signed in")
	end
	local now = self.env.now()
	if self.xsts and self.user and now < self.xsts.na - A.MARGIN then
		return finish(self, true, header_of(self))
	end
	self.busy = true
	if self.user and now < self.user.na - A.MARGIN then
		xsts_call(self)
	elseif self.access and now < self.access.exp - A.ACCESS_MARGIN then
		user_call(self)
	else
		refresh_grant(self)
	end
end

-- cb(true, header) or cb(false, kind, text); kind is "signin", "retry" or "net".
function A:header(cb)
	self.waiters[#self.waiters + 1] = cb
	advance(self)
end

-- xccs answered 401: rebuild the user token and XSTS on the next header() (once: power.lua counts).
function A:invalidate()
	self.user, self.xsts = nil, nil
end

-- Weekly keep-alive (case 5). Returns the seconds until it should be checked again.
function A:keepalive()
	local now = self.env.now()
	if self.status == "ok" and self.rt and not self.busy then
		if not self.keepalive_due or now >= self.keepalive_due then
			self.busy = true
			refresh_grant(self)
			return 86400
		end
		return math.max(60, math.min(86400, self.keepalive_due - now))
	end
	return 86400
end

-- Device-code sign-in (section 2.2 A-B). The stored token, if any, stays until the new one arrives.
function A:start_signin()
	if not self.client_id then
		return set_status(self, "needed", "Client ID is empty: register an Azure app, then type its ID")
	end
	if self.poll_cancel then self.poll_cancel() self.poll_cancel = nil end
	local body = util.form({ { "client_id", self.client_id }, { "scope", A.SCOPE } })
	self.env.http({ method = "POST", url = A.LOGIN .. "devicecode", body = body,
		headers = { ["Content-Type"] = "application/x-www-form-urlencoded" } }, function(r)
		local j = type(r.json) == "table" and r.json or {}
		if r.ok and j.device_code then
			local now = self.env.now()
			self.device = { code = j.device_code, user_code = j.user_code, uri = j.verification_uri,
				interval = tonumber(j.interval) or 5, expires = now + (tonumber(j.expires_in) or 900) }
			self.before_code = self.status
			set_status(self, "code")
			self:schedule_poll()
		else
			set_status(self, "needed",
				tostring(j.error or r.err or ("HTTP " .. tostring(r.code))) .. ": " .. util.snippet(j.error_description, 80))
		end
	end)
end

function A:schedule_poll()
	self.env.log("debug", "sign-in: next poll in %d s", self.device.interval)
	self.poll_cancel = self.env.after(self.device.interval, function()
		self.poll_cancel = nil
		self:poll()
	end)
end

local function end_code(self, reason)
	self.device = nil
	if self.rt and self.before_code ~= "needed" then set_status(self, "ok")
	else set_status(self, self.rt and "needed" or "none", reason) end
	self.env.log("warn", "sign-in ended: %s", reason)
end

function A:poll()
	local d = self.device
	if not d or self.status ~= "code" then return end
	if self.env.now() >= d.expires then return end_code(self, "the code expired before anyone signed in") end
	local body = util.form({ { "client_id", self.client_id or "" },
		{ "grant_type", "urn:ietf:params:oauth:grant-type:device_code" }, { "device_code", d.code } })
	self.env.http({ method = "POST", url = A.LOGIN .. "token", body = body,
		headers = { ["Content-Type"] = "application/x-www-form-urlencoded" } }, function(r)
		if self.device ~= d then return end
		local j = type(r.json) == "table" and r.json or {}
		-- One line per poll (Debug Mode): a sign-in that hangs must say why; no token in it.
		self.env.log("debug", "sign-in poll: HTTP %s%s%s", tostring(r.code),
			j.error and (" " .. tostring(j.error)) or "", r.err and (" (" .. tostring(r.err) .. ")") or "")
		if r.ok and j.access_token and j.refresh_token then
			local now = self.env.now()
			self.rt, self.rt_at, self.keepalive_due = j.refresh_token, now, now + A.KEEPALIVE
			persist(self)
			self.access = { token = j.access_token, exp = now + (tonumber(j.expires_in) or 3600) }
			self.user, self.xsts, self.device = nil, nil, nil
			self.grant_failures = 0
			set_status(self, "ok")
			self.env.log("info", "signed in")
			if self.on_signed_in then self.on_signed_in() end
		elseif j.error == "authorization_pending" then
			self:schedule_poll()
		elseif j.error == "slow_down" then
			d.interval = d.interval + 5
			self:schedule_poll()
		elseif r.err or (r.code and r.code >= 500) then
			self:schedule_poll() -- bounded by the code's expiry
		else
			end_code(self, tostring(j.error or ("HTTP " .. tostring(r.code))))
		end
	end)
end

-- Sign Out (a click, never automatic).
function A:sign_out()
	if self.poll_cancel then self.poll_cancel() self.poll_cancel = nil end
	local s = self.env.store
	for _, k in ipairs({ "rt", "rt_at", "keepalive_due", "gamertag" }) do s.del(k) end
	self.rt, self.rt_at, self.keepalive_due, self.gamertag = nil, nil, nil, nil
	self.access, self.user, self.xsts, self.device = nil, nil, nil, nil
	self.grant_failures = 0
	set_status(self, "none")
	finish(self, false, "signin", "signed out")
end

return A
