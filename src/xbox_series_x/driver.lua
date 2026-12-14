-- Copyright 2026 Cory Fair. Xbox Series X media source with cloud power through Xbox Live
-- (docs/power-design.md). Control4 routes the receiver/display to its HDMI output when the Xbox
-- is a room's source; ON and OFF from the room wake the console and put it to sleep through
-- xccs.xboxlive.com, under the owner's own Azure app and Microsoft sign-in.
--
-- The logic lives in xbox/auth.lua (sign-in, tokens), xbox/power.lua (commands, rooms,
-- read-back), xbox/presence.lua (awake/asleep on the LAN), xbox/monitor.lua (watching it all the
-- time) and xbox/room.lua (the Apple TV companion's room logic: the driver's own room follows a
-- console woken or put to sleep by hand); this file wires them to Director.
-- ~/projects/gpu-toolkit's xboxsim models the two
-- modules and runs them unchanged on its Lua side: change them together.

local PROXY = 5001
local UDP = 6001             -- the console's SmartGlass port, for presence.lua's local checks
local SG_PORT = 5050
local ROOM_SOURCE_VAR = 1000 -- a room's CURRENT_SELECTED_DEVICE (a proxy id, 0 when off)
-- the own room's variables room.lua reads: selected device, power, the two links, media scene
local ROOM_VARS = { 1000, 1010, 1026, 1027, 1030 }

local util = require("xbox.util")
local http = require("xbox.http")
local Auth = require("xbox.auth")
local Power = require("xbox.power")
local Presence = require("xbox.presence")
local Finder = require("xbox.finder")
local Follow = require("xbox.follow")
local Monitor = require("xbox.monitor")
local Room = require("xbox.room")
local Remote = require("xbox.remote")

local debug_on = false
local auth, power, presence, monitor, room, remote, finder, follow
local last_discovery -- the console's last discovery reply: its certificate holds the session key
local proxy_id, own_room
local udp_online, udp_address = false, nil
local first_online = true

local function log(level, fmt, ...)
	if level == "debug" and not debug_on then return end
	local ok, text = pcall(string.format, fmt, ...)
	print(string.format("[xbox %s] %s", level, ok and text or fmt))
end

-- Dev loop (docs/dev-loop.md), dev builds only. tools/build.sh writes common/build_kind.lua
-- ("dev" or "release") into every package and ships common/devloop.lua in --dev builds alone;
-- a release build never even looks for the module. Read afresh from the package: an answer
-- cached in package.loaded could be an earlier install's. The specs have no build_kind (nil),
-- and then the module is looked for like in a dev build. Hook ported from
-- corytron/c4-appletv-companion@4f065da src/appletv_companion/driver.lua.
local build_kind = (function()
	package.loaded["common.build_kind"] = nil
	local ok, kind = pcall(require, "common.build_kind")
	return ok and (kind == "dev" or kind == "release") and kind or nil
end)()
local devloop = nil
if build_kind ~= "release" then
	local ok, module = pcall(require, "common.devloop")
	if ok then
		devloop = module
	else
		-- Absent is expected (a build without the loop); anything else is a real error. A missing
		-- module reads "not found" under busted and "An unknown error occurred" on the controller.
		local reason = tostring(module):lower()
		if not (reason:find("not found", 1, true) or reason:find("unknown error", 1, true)) then
			print("[xbox error] common.devloop failed to load: " .. tostring(module))
		end
	end
end
local late_init_done = false
local function dev_server()
	return ((Properties["Dev Server"] or ""):gsub("^%s+", ""):gsub("%s+$", ""))
end
if devloop and type(devloop.set_redactor) == "function" then
	-- The loop ships log lines off the controller: no Xbox Live token (an XBL3.0 header, a JWT,
	-- a refresh token) may leave in one.
	devloop.set_redactor(function(line)
		line = line:gsub("XBL3%.0 x=%S+", "XBL3.0 x=<redacted>")
		return (line:gsub("[%w%-_%.%+/=]+", function(word) if #word >= 40 then return "<redacted>" end end))
	end)
end

local function after(sec, fn)
	local t = C4:SetTimer(math.max(1, math.floor(sec * 1000 + 0.5)), function()
		local ok, err = pcall(fn)
		if not ok then log("error", "timer: %s", tostring(err)) end
	end, false)
	return function() if t then t:Cancel() t = nil end end
end

local store = {
	get = function(k) local v = C4:PersistGetValue("xbox_" .. k, true) if v == "" then return nil end return v end,
	set = function(k, v)
		if v == nil then C4:PersistDeleteValue("xbox_" .. k) else C4:PersistSetValue("xbox_" .. k, tostring(v), true) end
	end,
	del = function(k) C4:PersistDeleteValue("xbox_" .. k) end,
}

local function prop(name) return Properties[name] or "" end

local function set_prop(name, value)
	value = tostring(value or "")
	if Properties[name] ~= value then C4:UpdateProperty(name, value) end
end

local function show()
	if not auth or not power then return end
	local v = auth:view()
	set_prop("Sign-in Status", v.status)
	set_prop("Sign-in Code", v.code or "")
	set_prop("Sign-in URL", v.url or "")
	set_prop("Sign-in Expires", v.expires or "")
	pcall(C4.SetPropertyAttribs, C4, "Sign-in Code", v.code and 0 or 1)
	pcall(C4.SetPropertyAttribs, C4, "Sign-in URL", v.code and 0 or 1)
	set_prop("Power State", power.found == false and "Unknown (Live ID not in this account)" or power.state)
	set_prop("Console Name", power.name or "")
	set_prop("Last Command", power.note)
	if power.ids then set_prop("Consoles In Account", table.concat(power.ids, ", ")) end
end

local function session_id()
	local s = store.get("session_id")
	if not s then
		s = util.uuid(function(n) return math.random(0, n - 1) end)
		store.set("session_id", s)
	end
	return s
end

local function live_id()
	local id = prop("Live ID"):gsub("%s", ""):upper()
	return id:match("^%x+$") and #id == 16 and id or nil
end

-- Every other device of this driver publishes its Live ID as the LIVE_ID variable, so a device
-- with Live ID empty never claims a console another device already has (two consoles, one asleep
-- while the second device is set up; docs/discovery-design.md A15). GetDeviceVariables keyed by
-- variable id with a `name` per entry, as the Hue driver reads it (not in OnDriverInit).
local function publish_live_id()
	local id = live_id() or ""
	if type(Variables) == "table" and Variables.LIVE_ID ~= nil then
		pcall(C4.SetVariable, C4, "LIVE_ID", id)
	else
		pcall(C4.AddVariable, C4, "LIVE_ID", id, "STRING", true, false)
	end
end

local function claimed_live_ids()
	local out = {}
	local ok, devices = pcall(C4.GetDevicesByC4iName, C4, "xbox_series_x.c4z")
	if not ok or type(devices) ~= "table" then return out end
	local okid, me = pcall(C4.GetDeviceID, C4)
	for id in pairs(devices) do
		if tonumber(id) ~= tonumber(okid and me) then
			local okv, vars = pcall(C4.GetDeviceVariables, C4, tonumber(id))
			for _, v in pairs(okv and type(vars) == "table" and vars or {}) do
				local value = type(v) == "table" and v.name == "LIVE_ID" and tostring(v.value or ""):upper()
				if value and #value == 16 then out[value] = true end
			end
		end
	end
	return out
end

local function ip_address()
	local ip = prop("IP Address"):gsub("%s", "")
	return ip:match("^%d+%.%d+%.%d+%.%d+$") and ip or nil
end

-- The UDP connection to the console's port 5050 (the Hue driver's tested pattern: create, then
-- NetConnect as UDP, send once ONLINE; replies come to ReceivedFromNetwork).
local function connect_udp()
	local ip = ip_address()
	if udp_address and udp_address ~= ip then
		pcall(C4.NetDisconnect, C4, UDP, SG_PORT)
		udp_online = false
	end
	udp_address = ip
	if not ip then return log("warn", "IP Address is empty: no local awake/asleep checks") end
	C4:CreateNetworkConnection(UDP, ip)
	-- Three arguments only. Director's default suppresses OnDeviceOnline/Offline for a Lua
	-- NetConnect (AV guideline G28). The API reference documents a 4th "suppress" bool, but OS 3.4.3
	-- reads the 4th argument as nGrowBytes and throws on a boolean (build 88 on the house).
	C4:NetConnect(UDP, SG_PORT, "UDP")
end

function OnConnectionStatusChanged(idBinding, nPort, strStatus)
	if finder and finder:status(idBinding, strStatus) then return end
	if idBinding ~= UDP then return end
	udp_online = strStatus == "ONLINE"
	-- Composer's network view shows the binding's state (AV guideline G29)
	pcall(C4.SetBindingStatus, C4, UDP, udp_online and "online" or "offline")
	log("debug", "udp %s", tostring(strStatus))
	if udp_online and first_online and power then
		first_online = false
		power:read()
	end
end

-- One UDP link carries both discovery (presence) and the remote's session, as the reference client
-- uses one socket: route by the first two bytes (0xDD01 discovery reply; 0xCC01 ConnectResponse
-- and 0xD00D messages belong to the session).
function ReceivedFromNetwork(idBinding, nPort, strData)
	if finder and finder:received(idBinding, strData) then return end
	if idBinding ~= UDP or type(strData) ~= "string" or #strData < 2 then return end
	local b1, b2 = strData:byte(1, 2)
	if b1 == 0xDD and b2 == 0x01 then
		-- Only a reply naming our console supplies the session key (an unauthenticated datagram:
		-- a LAN spoofer must not swap the key in), as presence.lua only counts such replies.
		if Presence.is_answer(strData, live_id()) then last_discovery = strData end
		if presence then presence:received(strData) end
	elseif remote and ((b1 == 0xCC and b2 == 0x01) or (b1 == 0xD0 and b2 == 0x0D)) then
		local ok, err = pcall(remote.received, remote, strData)
		if not ok then log("error", "remote: %s", tostring(err)) end
	end
end

-- The console's session key, from the certificate in its last discovery reply (cached per reply).
local sg_mod, parsed_from, parsed_key
local function console_pubkey()
	if not last_discovery then return nil end
	if parsed_from ~= last_discovery then
		sg_mod = sg_mod or require("xbox.sg")
		local d = sg_mod.parse_discovery(last_discovery)
		parsed_from, parsed_key = last_discovery, d and d.pubkey
	end
	return parsed_key
end

-- Navigator / remote keys (the room's navigation set, API "Exit Navigation") to gamepad buttons.
-- START_x is a held key's press and STOP_x its release: the Xbox gets one press for the pair.
local KEYS = {
	UP = "DPadUp", DOWN = "DPadDown", LEFT = "DPadLeft", RIGHT = "DPadRight",
	-- The iPhone media-player remote's top row (owner, 2026-12-09): Menu is the Xbox button,
	-- Cancel is B, Info the three-line menu, Eject the two-square View. On this console the
	-- library's "Menu" code (4) acts as the two squares and its "View" code (8) as the three
	-- lines (build 56, owner watching), so the names below look crossed.
	ENTER = "PadA", CANCEL = "PadB", BACK = "PadB", GUIDE = "Nexu", MENU = "Nexu", INFO = "View",
	EJECT = "Menu",
	PAGE_UP = "LeftShoulder", PAGE_DOWN = "RightShoulder",
	-- The colour row is the controller's face buttons by colour: red B, green A, yellow Y, blue X.
	PROGRAM_A = "PadB", PROGRAM_B = "PadA", PROGRAM_C = "PadY", PROGRAM_D = "PadX",
}

-- The remote's transport buttons, as SmartGlass media commands to the playing app (remote.lua).
local MEDIA = {
	PLAY = "Play", PAUSE = "Pause", PLAYPAUSE = "PlayPauseToggle", STOP = "Stop", RECORD = "Record",
	SKIP_FWD = "NextTrack", SKIP_REV = "PreviousTrack", SCAN_FWD = "FastForward", SCAN_REV = "Rewind",
}

local keepalive_cancel
local function keepalive()
	if keepalive_cancel then keepalive_cancel() end
	local next_in = auth:keepalive()
	keepalive_cancel = after(next_in, keepalive)
end

local function listen(rid, var)
	local rok, err = pcall(C4.RegisterVariableListener, C4, rid, var)
	if not rok then return log("warn", "rooms: no listener on room %d variable %d: %s", rid, var, tostring(err)) end
	-- The listener brings changes only, no first value (house, OS 3.4, 2026-12-09: after an update in
	-- place the room stayed "not known" and a sleep left it on). Read the value now as the baseline;
	-- room.lua takes a first value as a baseline and acts only on later changes.
	local gok, value = pcall(C4.GetDeviceVariable, C4, rid, var)
	if gok and value ~= nil then OnWatchedVariableChanged(rid, var, tostring(value)) end
end

local function watch_rooms()
	local ok, rooms = pcall(C4.GetDevicesByC4iName, C4, "roomdevice.c4i")
	if not ok or type(rooms) ~= "table" then return log("warn", "rooms: Director gave no room list") end
	for id in pairs(rooms) do
		local rid = tonumber(id)
		if rid and rid ~= own_room then listen(rid, ROOM_SOURCE_VAR) end
	end
	if own_room then for _, var in ipairs(ROOM_VARS) do listen(own_room, var) end end
end

function OnWatchedVariableChanged(idDevice, idVariable, strValue)
	if not power then return end
	local rid, var = tonumber(idDevice), tonumber(idVariable)
	if rid == own_room and room then room:on_room_variable(var, strValue) end
	if var ~= ROOM_SOURCE_VAR then return end
	local selected = proxy_id ~= nil and tonumber(strValue) == proxy_id
	power:room(rid, selected)
	log("debug", "room %s source %s (%s)", tostring(idDevice), tostring(strValue), selected and "the Xbox" or "other")
end

-- room.lua: the room follows the console. Wake On Room Select and Sleep At Room Off stay off
-- (power.lua does those for every room through the proxy's ON and OFF); no AirPlay rule.
local ROOM_SETTINGS = {
	["Room Follows Console"] = "automation",
	["Switch From Another Source"] = "switch_from_other",
	["Room Off Delay (s)"] = "room_off_delay_s",
}

local function room_settings()
	local t = { sleep_at_room_off = false, wake_on_room_select = false, sleep_after_airplay_s = 0,
		proxy_id = proxy_id or 0, room_id = own_room or 0 }
	for name, key in pairs(ROOM_SETTINGS) do t[key] = prop(name) end
	room:on_settings(t)
end

-- Raises when it cannot send, so room.lua says "Could not ...". Snap One sample and library
-- practice, verified on OS 3.4.3 by the Apple TV companion (its v1-design.md section 3).
local function room_command(command)
	if not own_room then error("the driver is in no room") end
	local params = {}
	if command == "SELECT_VIDEO_DEVICE" then
		if not proxy_id then error("no proxy id") end
		params.deviceid = proxy_id
	end
	C4:SendToDevice(own_room, command, params)
end

local function room_actions()
	return {
		select_room = function() room_command("SELECT_VIDEO_DEVICE") end,
		room_off = function() room_command("ROOM_OFF") end,
		fire_event = function(name) C4:FireEvent(name) end,
		set_variable = function(name, value) C4:SetVariable(name, value) end,
		last_action = function(text)
			local ok, stamp = pcall(os.date, "%Y-%m-%d %H:%M:%S")
			set_prop("Last Room Action", (ok and stamp .. " " or "") .. text) -- room.lua logs the line itself
		end,
	}
end

-- milliseconds (C4:GetTime, OS 3.2.3+, as the Apple TV companion uses it)
local function room_clock()
	local ok, t = pcall(C4.GetTime, C4)
	return math.floor(ok and tonumber(t) or os.time() * 1000)
end
local room_timers = {
	after = function(ms, fn) return after(ms / 1000, fn) end,
	cancel = function(h) if h then h() end end,
}

local remote_on = true
local function remote_settings()
	remote_on = prop("Remote") ~= "Off"
	local idle = tonumber(prop("Remote Idle Close (s)"))
	if idle and idle >= 10 then Remote.IDLE = idle end
	if not remote_on and remote then remote:close("turned off", true) end
	if not remote_on then C4:UpdateProperty("Remote Status", "Off") end
end

function OnDriverInit()
	pcall(C4.AddVariable, C4, "POWER_STATE", "UNKNOWN", "STRING", true, false)
	pcall(C4.AddVariable, C4, "AWAKE", "0", "BOOL", true, false)
end

-- A room's wake did not happen (#53). The room is turned back off only on fresh proof that the
-- console is asleep: it is silent at its address now, and two searches in a row do not find it
-- awake elsewhere (follow:confirm, as monitor.lua before it believes a sleep). A console the
-- driver cannot see (no network link, a moved address) is left alone: the room might be in use
-- (xboxroom trials 147 and 1321: the room turned off and the Xbox slept under a person who woke
-- it by hand). One search can miss a moved console on a lossy network (trial 1342409), hence two.
-- A new wake asked while the checks ran is the room's answer: the old failure is dropped (trial
-- 1681850: a late check turned the room off 2 s into a new select).
local function failed_room_wake()
	local function waking()
		return (power.cmd and power.cmd.kind == "on") or (power.watch and power.watch.kind == "on")
			or (power.queued and power.queued.kind == "on")
	end
	local function act()
		if waking() then
			log("info", "room: the wake did not happen, but a new wake is under way: the room is left on")
			return
		end
		room:wake_not_done()
	end
	presence:check(function(st)
		if st ~= "asleep" then
			log("info", "room: the wake did not happen, but the console is %s on the network: the room is left on", st)
			return
		end
		if not follow then return act() end
		follow:confirm(function(elsewhere)
			if elsewhere then return end
			follow:confirm(function(again)
				if not again then act() end
			end)
		end)
	end)
end

function OnDriverLateInit()
	C4:UpdateProperty("Driver Version", C4:GetDriverConfigInfo("version"))
	if build_kind == "dev" then C4:UpdateProperty("Driver Version", C4:GetDriverConfigInfo("version") .. "-dev") end
	debug_on = prop("Debug Mode") == "On"
	math.randomseed(os.time())
	local ok, p = pcall(C4.GetProxyDevices, C4)
	proxy_id = ok and tonumber(p) or nil
	local env = { now = os.time, after = after, http = http.request, store = store, log = log, changed = show }
	auth = Auth.new(env, prop("Client ID"):gsub("%s", ""))
	auth:set_client(auth.client_id)
	env.auth = auth
	env.live_id = live_id
	env.session_id = session_id
	env.ready = function() return udp_online and udp_address ~= nil end
	env.send = function(data) C4:SendToNetwork(UDP, SG_PORT, data) end
	presence = Presence.new(env)
	env.presence = presence
	local rok, rid = pcall(C4.RoomGetId, C4)
	own_room = rok and tonumber(rid) or nil
	room = Room.new({ actions = room_actions(), timers = room_timers, clock = room_clock,
		log = { debug = function(...) log("debug", ...) end, info = function(...) log("info", ...) end,
			warn = function(...) log("warn", ...) end } })
	room_settings()
	remote = Remote.new({ now = os.time, after = after, send = env.send, ready = env.ready, log = log,
		awake = function() return presence.state == "awake" end, pubkey = console_pubkey,
		random = function(n) return require("openssl").random(n) end,
		status = function(text) C4:UpdateProperty("Remote Status", text) end })
	-- Director keeps a property's value through an update in place: a "Connected" from before the
	-- update would show with no session open (1.1 on the house). No session exists at start.
	C4:UpdateProperty("Remote Status", "Idle")
	remote_settings()
	monitor = Monitor.new(env, presence, function(state, origin)
		-- Power State follows the monitor too, not only power.lua's own checks (build 53: the
		-- console slept at 21:16:55 and the property stayed On).
		local shown = ({ awake = "On", asleep = "Asleep", lost = "Unknown" })[state]
		if power and shown and shown ~= power.state then power.state = shown show() end
		local mok, merr = pcall(room.on_power, room, state, origin)
		if not mok then log("error", "room: %s", tostring(merr)) end
		mok, merr = pcall(remote.on_power, remote, state)
		if not mok then log("error", "remote: %s", tostring(merr)) end
	end)
	-- Finding the console and following its address (docs/discovery-design.md, #17).
	finder = Finder.new({ now = os.time, after = after, log = log, net = {
		create = function(b, address) C4:CreateNetworkConnection(b, address) end,
		connect = function(b, port) C4:NetConnect(b, port, "UDP") end,
		send = function(b, port, data) C4:SendToNetwork(b, port, data) end,
		disconnect = function(b, port) C4:NetDisconnect(b, port) end } })
	follow = Follow.new({ now = os.time, after = after, log = log, live_id = live_id, ip = ip_address,
		claimed = claimed_live_ids,
		set_live_id = function(id)
			C4:UpdateProperty("Live ID", id) -- UpdateProperty does not call OnPropertyChanged: do its part
			publish_live_id()
			if power then power.name = nil power:read() end
		end,
		set_ip = function(ip)
			C4:UpdateProperty("IP Address", ip)
			connect_udp()
		end,
		status = function(text) C4:UpdateProperty("Console Search", text) end,
		moved = function() if monitor then monitor:moved() end end }, finder)
	monitor.follow = follow
	publish_live_id()
	-- Only a room's own commands: the Power On/Off actions act like a person at the console (an
	-- action wake turns the room on to the Xbox; an action sleep turns a room on the Xbox off).
	env.sent = function(kind, origin)
		if origin == "room" then room:own_command(kind == "on" and "wake" or "sleep") end
	end
	env.unsent = function(kind, origin)
		if origin == "room" then room:own_command_undone(kind == "on" and "wake" or "sleep") end
	end
	-- a wake or sleep that did not happen: events for programming (driver.xml 5, 6)
	-- and a room's wake that did not happen turns that room back off after Room Off Delay, so it is
	-- never left on with no picture (#53; room.lua wake_not_done: not if the console wakes meanwhile,
	-- the room changed, or Room Follows Console is Off)
	env.failed = function(kind, _, origin)
		C4:FireEvent(kind == "on" and "Xbox Did Not Wake" or "Xbox Did Not Sleep")
		if kind == "on" and origin == "room" and room then failed_room_wake() end
	end
	power = Power.new(env)
	auth.on_signed_in = function() power:read() end
	auth:load()
	show()
	watch_rooms()
	keepalive()
	connect_udp()
	power:read()
	monitor:start()
	follow:start()
	-- Dev builds: the dev loop starts last, so a reload pushed through it sees a fully initialised driver.
	late_init_done = true
	if devloop and dev_server() ~= "" then devloop.start(dev_server()) end
end

-- Removed, updated or Director shutting down (AV guideline G55): close an open remote session with
-- its Disconnect (the console would otherwise time it out), stop the loops and the network
-- bindings. Director kills the timers itself.
function OnDriverDestroyed(strDIT)
	log("info", "driver stopping (%s)%s", tostring(strDIT or "removed"),
		remote and remote.state ~= "closed" and ": closing the remote session with a Disconnect" or "")
	if remote then pcall(remote.close, remote, nil, true) end
	if follow then pcall(follow.stop, follow) end
	if monitor then pcall(monitor.stop, monitor) end
	if finder then pcall(finder.close, finder) end
	if udp_address then pcall(C4.NetDisconnect, C4, UDP, SG_PORT) end
end

function OnPropertyChanged(name)
	if name == "Debug Mode" then debug_on = prop(name) == "On"
	elseif name == "Client ID" and auth then auth:set_client((prop(name):gsub("%s", "")))
	elseif name == "Live ID" and power then publish_live_id() power.name = nil power:read()
	elseif name == "IP Address" and power then connect_udp()
	elseif ROOM_SETTINGS[name] and room then room_settings()
	elseif (name == "Remote" or name == "Remote Idle Close (s)") and remote then remote_settings() end
	-- Dev Server: host:port of tools/devserver.py; empty stops the loop. A value set before late init
	-- waits for it (the loop starts last there).
	if name == "Dev Server" and devloop then
		if dev_server() == "" then devloop.stop() elseif late_init_done then devloop.start(dev_server()) end
	end
end

local ACTIONS = {
	StartSignIn = function() auth:start_signin() end,
	SignOut = function() auth:sign_out() end,
	PowerOff = function() power:request("off", "action") end,
	PowerOn = function() power:request("on", "action") end,
	ReadState = function() power:read() end,
}

function ExecuteCommand(strCommand, tParams)
	if strCommand == "LUA_ACTION" and type(tParams) == "table" then
		local fn = ACTIONS[tParams.ACTION]
		if fn and auth then
			local ok, err = pcall(fn)
			if not ok then log("error", "action %s: %s", tostring(tParams.ACTION), tostring(err)) end
		end
	end
end

function ReceivedFromProxy(idBinding, strCommand, tParams)
	if idBinding ~= PROXY or not power then return end
	if strCommand == "ON" then
		power:proxy_on()
	elseif strCommand == "OFF" then
		power:proxy_off()
	else
		local base = strCommand:match("^START_(.+)$") or strCommand
		local key, media = KEYS[strCommand] or KEYS[base], MEDIA[strCommand] or MEDIA[base]
		if (key or media) and remote_on and remote then
			log("debug", "proxy command %s -> %s", strCommand, key or media)
			local ok, err = pcall(key and remote.press or remote.media, remote, key or media)
			if not ok then log("error", "remote: %s", tostring(err)) end
		elseif not strCommand:match("^STOP_") then
			log("debug", "proxy command %s not used", strCommand)
		end
	end
end
