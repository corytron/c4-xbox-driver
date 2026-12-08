-- A virtual clock, timers, store and a scripted HTTP for xbox/auth.lua and xbox/power.lua.
-- Used by the specs; ~/projects/gpu-toolkit's xboxsim_lua.lua has its own scenario-driven twin.
--
--   local env = fake.new()
--   env.answer = function(req) return { ok = true, code = 200, json = {...} } end  -- or nil: hold it
--   env.run(seconds)       advance time, firing timers and delivering held/latent answers
--   env.reqs               every request in order: { method, url, headers, body, t }
local F = {}

function F.new()
	local env = { t = 1765220000, timers = {}, reqs = {}, logs = {}, data = {}, seq = 0, changes = 0 }
	env.now = function() return env.t end
	env.after = function(sec, fn)
		env.seq = env.seq + 1
		local tm = { at = env.t + sec, fn = fn, seq = env.seq }
		env.timers[#env.timers + 1] = tm
		return function() tm.dead = true end
	end
	env.store = {
		get = function(k) return env.data[k] end,
		set = function(k, v) env.data[k] = v ~= nil and tostring(v) or nil end,
		del = function(k) env.data[k] = nil end,
	}
	env.changed = function() env.changes = env.changes + 1 end
	env.log = function(level, fmt, ...) env.logs[#env.logs + 1] = level .. " " .. string.format(fmt, ...) end
	env.latency = 0.2
	env.http = function(req, cb)
		req.t = env.t
		env.reqs[#env.reqs + 1] = req
		local res = env.answer and env.answer(req) or { ok = false, err = "no answer scripted" }
		env.after(env.latency, function() cb(res) end)
	end
	env.run = function(sec)
		local stop = env.t + sec
		while true do
			local best
			for _, tm in ipairs(env.timers) do
				if not tm.dead and tm.at <= stop and (not best or tm.at < best.at or (tm.at == best.at and tm.seq < best.seq)) then best = tm end
			end
			if not best then break end
			best.dead = true
			env.t = math.max(env.t, best.at)
			best.fn()
		end
		env.t = stop
	end
	env.count = function(pat)
		local n = 0
		for _, r in ipairs(env.reqs) do if r.url:find(pat, 1, true) then n = n + 1 end end
		return n
	end
	return env
end

-- Standard answers: a healthy cloud with the console in `state` (a table so specs can change it).
function F.cloud(env, console)
	console = console or { state = "On", id = "FD00112233445566", remote = "True" }
	env.console = console
	return function(req)
		local u = req.url
		local iso = function(dt)
			local util = require("xbox.util")
			local s = util.date_of(env.t + dt)
			local r = (env.t + dt) % 86400
			return string.format("%sT%02d:%02d:%02d.123Z", s, math.floor(r / 3600), math.floor(r % 3600 / 60), r % 60)
		end
		if u:find("oauth2/v2.0/token", 1, true) then
			env.rt_n = (env.rt_n or 0) + 1
			return { ok = true, code = 200, json = { access_token = "AT" .. env.rt_n, refresh_token = "RT" .. env.rt_n, expires_in = 3599 } }
		elseif u:find("user.auth", 1, true) then
			return { ok = true, code = 200, json = { Token = "UT", NotAfter = iso(4 * 86400), DisplayClaims = { xui = { { uhs = "UHS" } } } } }
		elseif u:find("xsts", 1, true) then
			return { ok = true, code = 200, json = { Token = "XT", NotAfter = iso(16 * 3600), DisplayClaims = { xui = { { gtg = "Player", uhs = "UHS" } } } } }
		elseif u:find("/lists/devices", 1, true) then
			return { ok = true, code = 200, json = { result = { { id = console.id, name = " Example Series X", powerState = console.state,
				remoteManagementEnabled = console.remote } }, status = { errorCode = "OK" } } }
		elseif u:find("/commands", 1, true) then
			if req.body:find("TurnOff", 1, true) then console.next = "ConnectedStandby" else console.next = "On" end
			if console.apply ~= false then env.after(console.lag or 3, function() console.state = console.next end) end
			return { ok = true, code = 200, json = { status = { errorCode = "OK" } } }
		end
	end
end

-- Local presence: the fake console answers a discovery probe 3 ms later while it runs (On or
-- SystemUpdate), as the real one does (power-design.md section 10). env.udp = false: not online.
function F.presence(env)
	local Presence = require("xbox.presence")
	env.ready = function() return env.udp ~= false end
	env.probes = 0
	local pr
	env.send = function(data)
		env.probes = env.probes + 1
		local c = env.console
		if c and (c.state == "On" or c.state == "SystemUpdate") and not env.mute then
			env.after(0.003, function() pr:received(string.char(0xDD, 0x01, 0, 4, 0, 2) .. "cert CN=" .. c.id) end)
		end
	end
	pr = Presence.new(env)
	env.presence = pr
	return pr
end

return F
