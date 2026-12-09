-- Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
-- Drive the driver's own Lua (xbox/presence.lua's discovery request, xbox/sg.lua, xbox/remote.lua)
-- over real UDP from the VM, as the driver would on the controller: one socket for discovery and
-- the session, keys pressed through remote:press. For the fake console (tools/fake_xbox) and for a
-- watched run against the real console.
--
--   eval "$(luarocks --local --lua-version=5.1 path)"
--   lua5.1 tools/sg_lua_remote.lua HOST [PORT] KEY[,KEY...] [--hold SECONDS] [--gap SECONDS]
--   e.g. lua5.1 tools/sg_lua_remote.lua 10.0.2.160 5050 DPadRight,DPadLeft --hold 5
-- Prints one line per event with seconds since start. Exit 0 when every key went out and the
-- session closed cleanly, 1 otherwise.
package.path = "src/xbox_series_x/?.lua;" .. package.path
local socket = require("socket")
local openssl = require("openssl")
local Presence = require("xbox.presence")
local Remote = require("xbox.remote")

local host, port, keys = arg[1], tonumber(arg[2]) or 5050, arg[3] or arg[2]
if not tonumber(arg[2]) then keys = arg[2] end
local hold, gap = 3, 1.5
for i = 1, #arg do
	if arg[i] == "--hold" then hold = tonumber(arg[i + 1]) end
	if arg[i] == "--gap" then gap = tonumber(arg[i + 1]) end
	if arg[i] == "--settle" then Remote.SETTLE = tonumber(arg[i + 1]) end
	if arg[i] == "--input-only-ready" then Remote.ALL_CHANNELS = false end
end
assert(host and keys, "usage: sg_lua_remote.lua HOST [PORT] KEY[,KEY...] [--hold S] [--gap S]")

local t0 = socket.gettime()
local function now() return socket.gettime() end
local function say(fmt, ...) print(string.format("%7.3f " .. fmt, now() - t0, ...)) io.stdout:flush() end

local udp = assert(socket.udp())
assert(udp:setpeername(host, port))
udp:settimeout(0)

local timers, tseq = {}, 0
local function after(sec, fn)
	tseq = tseq + 1
	local tm = { at = now() + sec, fn = fn, seq = tseq }
	timers[#timers + 1] = tm
	return function() tm.dead = true end
end

local discovery, awake, sent_pads, sent_media = nil, false, 0, 0
local remote
remote = Remote.new({
	now = now, after = after, ready = function() return true end,
	send = function(d) udp:send(d) end,
	awake = function() return awake end,
	pubkey = function()
		if not discovery then return nil end
		local d = require("xbox.sg").parse_discovery(discovery)
		return d and d.pubkey
	end,
	random = function(n) return openssl.random(n) end,
	log = function(level, fmt, ...) say("[%s] " .. fmt, level, ...) end,
	status = function(text) say("status: %s", text) end,
})

-- Count the gamepad messages as they go out (wrap encode).
local sg = remote.sg
local encode = sg.encode
sg.encode = function(ctx, m)
	if m.type == "Gamepad" then
		sent_pads = sent_pads + 1
		say("gamepad %s", m.body.buttons == 0 and "Clear" or tostring(m.body.buttons))
	elseif m.type == "MediaCommand" then
		sent_media = sent_media + 1
		say("media %d to title %08x", m.body.command, m.body.title_id)
	end
	return encode(ctx, m)
end

local function pump_network()
	while true do
		local d = udp:receive()
		if not d then return end
		local b1, b2 = d:byte(1, 2)
		if b1 == 0xDD and b2 == 0x01 then
			if not discovery then say("discovery reply (%d bytes)", #d) end
			discovery, awake = d, true
		else
			remote:received(d)
		end
	end
end

local function step(deadline)
	local nxt = deadline
	for _, tm in ipairs(timers) do if not tm.dead and tm.at < nxt then nxt = tm.at end end
	socket.select({ udp }, nil, math.max(0, math.min(0.05, nxt - now())))
	pump_network()
	local t = now()
	for _, tm in ipairs(timers) do
		if not tm.dead and tm.at <= t then
			tm.dead = true
			tm.fn()
		end
	end
	local live = {}
	for _, tm in ipairs(timers) do if not tm.dead then live[#live + 1] = tm end end
	timers = live
end

local function run_until(cond, limit)
	local deadline = now() + limit
	while now() < deadline do
		if cond() then return true end
		step(deadline)
	end
	return cond()
end

-- Discovery: presence.lua's own request, up to 3 tries.
for _ = 1, 3 do
	udp:send(Presence.request())
	if run_until(function() return discovery ~= nil end, 1) then break end
end
if not discovery then say("no discovery reply: console asleep or unreachable") os.exit(1) end

-- A name in sg.MEDIA (Play, Pause, NextTrack...) is a media command, anything else a button.
local list, n_media = {}, 0
for k in keys:gmatch("[^,]+") do list[#list + 1] = k end
for i, k in ipairs(list) do
	say("press %s", k)
	if sg.MEDIA[k] then n_media = n_media + 1 remote:media(k) else remote:press(k) end
	if i < #list then run_until(function() return false end, gap) end
end
run_until(function() return remote.state == "ready" and #remote.queue == 0 and not remote.pressing end, 15)
run_until(function() return false end, hold)
remote:close("done", true)
run_until(function() return false end, 0.3)
local want = 2 * (#list - n_media)
local ok = sent_pads == want and sent_media == n_media
say("done: %d of %d gamepad messages sent, %d of %d media commands", sent_pads, want, sent_media, n_media)
os.exit(ok and 0 or 1)
