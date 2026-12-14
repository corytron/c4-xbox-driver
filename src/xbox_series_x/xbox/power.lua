-- Cloud power for the console (docs/power-design.md sections 3-5): WakeUp and TurnOff through
-- xccs.xboxlive.com, the console list as the only source of truth for its state, and the room
-- rules of section 4. Local wake (0xDD02) does not wake this Series X (test 2b), so power-on is
-- the cloud WakeUp too.
--
-- One command at a time, one more queued (the latest request replaces the queued one; both are
-- set-to-value, never toggles). A command:
--   off: read the list first (the gate): already asleep -> nothing sent; SystemUpdate, Unknown,
--        missing, Remote features off -> refused with the reason; On -> TurnOff.
--   on:  WakeUp (always allowed, case 11). An on while another on works is the same request (a
--        room's select sends ON once per connection, video and audio, #25). A WakeUp to a console
--        already awake is kept on purpose: skipping it changed the timing room.lua's guards rely on
--        (simulation, #25: missed sleeps about 2-3x in quick wake and sleep sequences).
-- Failures: a transport error, 5xx or a failed read is retried up to TRIES in all, RETRY_GAPS
-- apart; a 429 waits Retry-After (capped); a 401 invalidates the XSTS and retries once; anything
-- else fails with its reason; ErrorCallingWNS (Xbox Live could not reach the console) gets the
-- normal retries first. A failure fires env.failed for the "did not wake/sleep" events. A
-- command not finished within EXPIRY seconds of its request is dropped: a stale off is never
-- sent late (case 6). MIN_GAP seconds between two sends.
-- After an accepted command: local checks (presence.lua) at READS seconds; "landed" only when a
-- check says so (section 3.4).
--
-- Awake/asleep comes from the console itself (presence.lua: SmartGlass discovery on the LAN),
-- never from the cloud list: the list lagged a TurnOff by about 2 minutes (test 7b). The list is
-- read only for what the LAN cannot tell: the console is in this account, Remote features are on,
-- and it is not in the middle of a system update (the off gate), and its name.
--
-- Rooms (case 12): the driver tells room(id, selected) from each room's CURRENT_SELECTED_DEVICE.
-- A proxy OFF waits ROOM_SETTLE seconds (the room's variable moves after the OFF), then turns
-- the console off only if no room has it selected. A proxy ON cancels a pending room off.
-- The Power Off Console action skips the room count, never the gate.
--
-- env: now(), after(sec, fn) -> cancel(), http(req, cb) (as auth.lua), auth (auth.lua instance),
--      presence (presence.lua instance),
--      live_id() (the stored Live ID or nil), session_id() (made once, stored), changed(),
--      log(level, fmt, ...), user_agent (string)
local util = require("xbox.util")

local P = {}
P.__index = P

P.XCCS = "https://xccs.xboxlive.com"
P.LIST = P.XCCS .. "/lists/devices?queryCurrentDevice=false&includeStorageDevices=false"
P.COMMANDS = P.XCCS .. "/commands"
P.ROOM_SETTLE = 3
P.EXPIRY = 60
P.TRIES = 3
P.RETRY_GAPS = { 5, 15 }
P.RETRY_AFTER_MAX = 30
P.MIN_GAP = 2
P.READS = { 2, 5, 10, 20, 30 }

P.ERRORS = {
	RemoteManagementDisabled = "Remote features are off on the console",
	XboxNotPaired = "console not in this account",
	CurrentConsoleNotFound = "console not in this account",
	XboxDataNotFound = "console not in this account",
	-- Xbox Live accepted the call but could not pass it to the console (2026-12-14, #49: it lasted
	-- until the console was woken by hand, while the console still answered on the LAN)
	ErrorCallingWNS = "Xbox Live could not reach the console",
}
-- Errors in an accepted answer that are worth the normal retries before giving up.
P.RETRY_ERRORS = { ErrorCallingWNS = true }
-- Appended to a failed command's text: what a person can do instead.
P.HINT = { on = "wake it with the controller", off = "put it to sleep from the console" }

function P.new(env)
	local self = setmetatable({ env = env }, P)
	self.rooms = {}
	self.state = "Unknown"   -- On or Asleep as the console itself last answered (presence.lua), or Unknown
	self.cloud_state = nil   -- the list's powerState (lags: used only for SystemUpdate)
	self.note = ""           -- Last Command text
	self.cmd = nil           -- the command being worked
	self.queued = nil        -- the next one
	self.last_send = -1e9
	self.seq = 0
	return self
end

local function note(self, text)
	self.note = text
	self.env.log("info", "power: %s", text)
	self.env.changed()
end

function P:room_count()
	local n = 0
	for _ in pairs(self.rooms) do n = n + 1 end
	return n
end

local pump

-- A command that ended without doing its job: Last Command says so, with the hint for a
-- console Xbox Live could not reach, and env.failed (driver.lua) fires "Xbox Did Not Wake" or
-- "Xbox Did Not Sleep" for programming (a notification, an announcement).
-- origin: "room" (a room's ON/OFF) or "action"; driver.lua turns the room back off after a room's
-- wake that did not happen (room.lua wake_not_done, #53).
local function failure(self, kind, text, origin)
	if text:find(P.ERRORS.ErrorCallingWNS, 1, true) then text = text .. ": " .. P.HINT[kind] end
	note(self, text)
	if self.env.failed then self.env.failed(kind, text, origin) end
end

local function done(self, cmd, text)
	if self.cmd ~= cmd then return end
	self.cmd = nil
	if text and (text:find("^%a+ failed") or text:find("^%a+ dropped") or text:find("^%a+ refused")) then
		failure(self, cmd.kind, text, cmd.origin)
	elseif text then
		note(self, text)
	end
	pump(self)
end

-- Read the list and update the console fields. cb(ok, res) with res the http result.
local function read_list(self, header, cb)
	self.env.http({ method = "GET", url = P.LIST, headers = { Authorization = header,
		["x-xbl-contract-version"] = "2", skillplatform = "RemoteManagement", Accept = "application/json" } }, function(r)
		local j = type(r.json) == "table" and r.json or nil
		if not (r.ok and j and type(j.result) == "table") then return cb(false, r) end
		local id = self.env.live_id()
		local found
		for _, d in ipairs(j.result) do
			if type(d) == "table" and id and tostring(d.id) == id then found = d end
		end
		self.ids = {}
		for _, d in ipairs(j.result) do
			if type(d) == "table" then self.ids[#self.ids + 1] = tostring(d.id) .. " (" .. tostring(d.name) .. ")" end
		end
		if found then
			self.found = true
			self.name = type(found.name) == "string" and found.name:gsub("^%s+", "") or nil
			-- booleans arrive as the strings "True"/"False" (test 5)
			self.remote = tostring(found.remoteManagementEnabled):lower() == "true"
			self.cloud_state = type(found.powerState) == "string" and found.powerState or "Unknown"
		else
			self.found, self.cloud_state = false, nil
		end
		self.read_at = self.env.now()
		self.env.changed()
		cb(true, r)
	end)
end

-- Ask the console itself (presence.lua); cb(st) with "awake", "asleep" or "unknown", after the
-- state is updated.
local function check_local(self, cb)
	self.env.presence:check(function(st)
		local s = st == "awake" and "On" or st == "asleep" and "Asleep" or "Unknown"
		if s ~= self.state then
			self.state = s
			self.env.changed()
		end
		cb(st)
	end)
end

local start

local function retry(self, cmd, why, wait)
	cmd.tries = cmd.tries + 1
	if cmd.tries >= P.TRIES then
		return done(self, cmd, cmd.kind .. " failed: " .. why .. " (" .. P.TRIES .. " tries)")
	end
	local gap = wait or P.RETRY_GAPS[cmd.tries]
	if self.env.now() + gap > cmd.at + P.EXPIRY then
		return done(self, cmd, cmd.kind .. " dropped: " .. why .. ", no answer within " .. P.EXPIRY .. " s")
	end
	self.env.log("info", "power: %s: %s, retry in %d s", cmd.kind, why, gap)
	cmd.wait = self.env.after(gap, function()
		cmd.wait = nil
		if self.cmd == cmd then start(self, cmd) end
	end)
end

-- A failed xccs answer: retry, re-auth once, or fail. Returns nothing.
local function failed(self, cmd, r, what)
	if r.err or (r.code and r.code >= 500) then
		return retry(self, cmd, what .. ": " .. (r.err and "cloud unreachable" or ("HTTP " .. r.code)))
	end
	if r.code == 429 then
		local ra = tonumber(r.retry_after) or P.RETRY_GAPS[1]
		return retry(self, cmd, what .. ": rate limited", math.max(1, math.min(ra, P.RETRY_AFTER_MAX)))
	end
	if r.code == 401 and not cmd.reauth then
		cmd.reauth = true
		self.env.auth:invalidate()
		return start(self, cmd)
	end
	if r.code == 401 then
		return done(self, cmd, cmd.kind .. " failed: sign-in needed (Xbox Live refused the token twice)")
	end
	done(self, cmd, cmd.kind .. " failed: " .. what .. " HTTP " .. tostring(r.code) .. " " .. util.snippet(r.body, 80))
end

-- The off's reads ended: start a WakeUp that waited for them.
local function watch_ended(self)
	local cmd = self.cmd
	if cmd and cmd.deferred then
		cmd.deferred = nil
		start(self, cmd)
	end
end

local function watch(self, kind, origin)
	if self.watch and self.watch.cancel then self.watch.cancel() end
	local w = { kind = kind, origin = origin, t0 = self.env.now(), n = 0 }
	self.watch = w
	local function step()
		w.n = w.n + 1
		local delay = P.READS[w.n] - (w.n > 1 and P.READS[w.n - 1] or 0)
		w.cancel = self.env.after(delay, function()
			w.cancel = nil
			if self.watch ~= w then return end
			check_local(self, function(st)
				if self.watch ~= w then return end
				if (kind == "off" and st == "asleep") or (kind == "on" and st == "awake") then
					self.watch = nil
					note(self, kind == "off" and "console is asleep (confirmed on the LAN)" or "console is on (confirmed on the LAN)")
					return watch_ended(self)
				end
				if w.n < #P.READS then return step() end
				self.watch = nil
				local last = P.READS[#P.READS]
				failure(self, kind, kind == "off" and "console did not go to sleep (still answering after " .. last .. " s)"
					or "console did not wake (no answer on the LAN after " .. last .. " s)", w.origin)
				watch_ended(self)
			end)
		end)
	end
	step()
end

local function send(self, cmd, header)
	-- The expiry again at the POST: the sign-in chain and the gate read can take longer than the
	-- minute (xboxsim found a WakeUp sent 71 s after its request: a 429, a 401, a slow token refresh).
	if self.env.now() > cmd.at + P.EXPIRY then
		return done(self, cmd, cmd.kind .. " dropped: older than " .. P.EXPIRY .. " s")
	end
	-- A room off counts the rooms again at the POST: it may have waited behind another command
	-- while a room selected the console (xboxsim: a TurnOff 9 s into a room's use).
	if cmd.kind == "off" and cmd.origin == "room" and self:room_count() > 0 then
		return done(self, cmd, "room off: console left on, " .. self:room_count() .. " other room(s) still use it")
	end
	-- A TurnOff ends a WakeUp's reads: they would report "did not wake" for an off asked since.
	if cmd.kind == "off" and self.watch and self.watch.kind == "on" then
		if self.watch.cancel then self.watch.cancel() end
		self.watch = nil
	end
	local id = self.env.live_id()
	local name = cmd.kind == "off" and "TurnOff" or "WakeUp"
	local body = '{"destination":"Xbox","type":"Power","command":"' .. name .. '","sessionId":'
		.. util.json_str(self.env.session_id()) .. ',"sourceId":"com.microsoft.smartglass","parameters":[{}],"linkedXboxId":'
		.. util.json_str(id) .. '}'
	self.last_send = self.env.now()
	cmd.sent = (cmd.sent or 0) + 1
	-- room.lua (driver.lua): this WakeUp/TurnOff is Control4's own, not a person at the console
	if self.env.sent then self.env.sent(cmd.kind, cmd.origin) end
	self.env.http({ method = "POST", url = P.COMMANDS, body = body, headers = { Authorization = header,
		["x-xbl-contract-version"] = "4", skillplatform = "RemoteManagement",
		["Content-Type"] = "application/json", Accept = "application/json" } }, function(r)
		if self.cmd ~= cmd then return end
		local j = type(r.json) == "table" and r.json or {}
		local ec = type(j.status) == "table" and j.status.errorCode or nil
		if r.ok and (ec == nil or ec == "OK") then
			self.cmd = nil
			note(self, name .. " accepted, checking the console")
			watch(self, cmd.kind, cmd.origin)
			return pump(self)
		end
		-- Not accepted: no WakeUp/TurnOff of ours is on its way, so room.lua must not read the
		-- console's next change as ours (xboxroom trial 548903: a TurnOff refused with
		-- ErrorCallingWNS, then a person's own sleep taken for Control4's; the room stayed on).
		if self.env.unsent then self.env.unsent(cmd.kind, cmd.origin) end
		if r.ok and P.RETRY_ERRORS[ec] then return retry(self, cmd, name .. ": " .. P.ERRORS[ec]) end
		if r.ok then
			return done(self, cmd, cmd.kind .. " refused: " .. (P.ERRORS[ec] or tostring(ec)))
		end
		failed(self, cmd, r, name)
	end)
end

start = function(self, cmd)
	if self.env.now() > cmd.at + P.EXPIRY then
		return done(self, cmd, cmd.kind .. " dropped: older than " .. P.EXPIRY .. " s")
	end
	local wait = self.last_send + P.MIN_GAP - self.env.now()
	if wait > 0 then
		cmd.wait = self.env.after(wait, function()
			cmd.wait = nil
			if self.cmd == cmd then start(self, cmd) end
		end)
		return
	end
	if not self.env.live_id() then return done(self, cmd, cmd.kind .. " failed: Live ID is empty") end
	-- A WakeUp right behind a TurnOff can reach a console that has not gone to sleep yet, which
	-- ignores it and then sleeps (xboxsim): wait until the off is seen to land or its reads end.
	if cmd.kind == "on" and self.watch and self.watch.kind == "off" then
		cmd.deferred = true
		return
	end
	-- The off gate, first part: ask the console. Asleep (or unreachable): nothing to send.
	if cmd.kind == "off" and not cmd.awake then
		return check_local(self, function(st)
			if self.cmd ~= cmd then return end
			if st == "asleep" then return done(self, cmd, "off: console already asleep (no answer on the LAN), nothing sent") end
			-- awake, or unknown (no local check possible): the cloud gate and the TurnOff go ahead
			cmd.awake = true
			start(self, cmd)
		end)
	end
	self.env.auth:header(function(ok, header, text)
		if self.cmd ~= cmd then return end
		if not ok then
			if header == "net" then return retry(self, cmd, text) end
			return done(self, cmd, cmd.kind .. " failed: " .. tostring(text))
		end
		if cmd.kind == "off" and not cmd.gated then
			return read_list(self, header, function(rok, r)
				if self.cmd ~= cmd then return end
				if not rok then return failed(self, cmd, r, "list") end
				if not self.found then
					return done(self, cmd, "off refused: console not in this account (Live ID not in the list)")
				end
				if not self.remote then return done(self, cmd, "off refused: Remote features are off on the console") end
				-- The list's On/ConnectedStandby lags and is ignored: the LAN said awake.
				if self.cloud_state == "SystemUpdate" then return done(self, cmd, "off refused: the console is updating") end
				cmd.gated = true
				start(self, cmd)
			end)
		end
		send(self, cmd, header)
	end)
end

pump = function(self)
	if self.cmd or not self.queued then return end
	local cmd = self.queued
	self.queued = nil
	self.cmd = cmd
	start(self, cmd)
end

-- Ask for a command ("on" or "off"). origin: "room" (proxy) or "action".
function P:request(kind, origin)
	-- An on while another on works is the same request (#25), unless an off came between them:
	-- queued, or being worked (xboxroom trial 13451, #55: select, Room Off, select again 3.4 s
	-- later; the second ON was dropped and the TurnOff left the room on a sleeping Xbox).
	if kind == "on" and ((self.cmd and self.cmd.kind == "on") or (self.watch and self.watch.kind == "on"))
		and not (self.queued and self.queued.kind == "off") and not (self.cmd and self.cmd.kind == "off") then
		self.env.log("debug", "power: on already in progress")
		return
	end
	self.seq = self.seq + 1
	local cmd = { kind = kind, origin = origin, at = self.env.now(), tries = 0, id = self.seq }
	if self.queued then self.env.log("info", "power: %s replaces the queued %s", kind, self.queued.kind) end
	self.queued = cmd
	-- An on cancels the off being worked, at any stage: a retry of a TurnOff must not go out after
	-- a room asked for the console (xboxsim found a retry sent 13 s into a room's use). If that off
	-- had been POSTed, it may still land: its reads run, and the WakeUp waits for them.
	if kind == "on" and self.cmd and self.cmd.kind == "off" then
		local old = self.cmd
		if old.wait then old.wait() old.wait = nil end
		self.cmd = nil
		note(self, "off cancelled: on requested")
		if old.sent and old.sent > 0 then watch(self, "off") end
	end
	pump(self)
end

-- The proxy's ON / OFF.
function P:proxy_on()
	if self.settle then self.settle() self.settle = nil end
	self:request("on", "room")
end

function P:proxy_off()
	if self.settle then self.settle() end
	self.settle = self.env.after(P.ROOM_SETTLE, function()
		self.settle = nil
		local n = self:room_count()
		if n > 0 then
			return note(self, "room off: console left on, " .. n .. " other room(s) still use it")
		end
		self:request("off", "room")
	end)
end

-- A room's CURRENT_SELECTED_DEVICE says it does (true) or does not (false) have the console.
function P:room(id, selected)
	self.rooms[id] = selected and true or nil
end

-- Start-up, sign-in and the Read Console State action: ask the console; read the list too while
-- its name is unknown (the name, the account's console ids, Remote features). Skipped while a
-- command works (its own checks are running).
function P:read()
	if self.cmd or self.queued then return end
	if not self.env.live_id() then return end
	check_local(self, function() end)
	if self.name then return end
	self.env.auth:header(function(ok, header)
		if not ok then return end
		read_list(self, header, function() end)
	end)
end

return P
