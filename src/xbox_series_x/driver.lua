-- Copyright 2026 Cory Fair. Xbox Series X media source with cloud power through Xbox Live
-- (docs/power-design.md). Control4 routes the receiver/display to its HDMI output when the Xbox
-- is a room's source; ON and OFF from the room wake the console and put it to sleep through
-- xccs.xboxlive.com, under the owner's own Azure app and Microsoft sign-in.
--
-- The logic lives in xbox/auth.lua (sign-in, tokens) and xbox/power.lua (commands, rooms,
-- read-back); this file wires them to Director. ~/projects/gpu-toolkit's xboxsim models the two
-- modules and runs them unchanged on its Lua side: change them together.

local PROXY = 5001
local UDP = 6001             -- the console's SmartGlass port, for presence.lua's local checks
local SG_PORT = 5050
local ROOM_SOURCE_VAR = 1000 -- a room's CURRENT_SELECTED_DEVICE (a proxy id, 0 when off)

local util = require("xbox.util")
local http = require("xbox.http")
local Auth = require("xbox.auth")
local Power = require("xbox.power")
local Presence = require("xbox.presence")

local debug_on = false
local auth, power, presence
local proxy_id
local udp_online, udp_address = false, nil
local first_online = true

local function log(level, fmt, ...)
	if level == "debug" and not debug_on then return end
	local ok, text = pcall(string.format, fmt, ...)
	print(string.format("[xbox %s] %s", level, ok and text or fmt))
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
	set = function(k, v) if v == nil then C4:PersistDeleteValue("xbox_" .. k) else C4:PersistSetValue("xbox_" .. k, tostring(v), true) end end,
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
	C4:NetConnect(UDP, SG_PORT, "UDP")
end

function OnConnectionStatusChanged(idBinding, nPort, strStatus)
	if idBinding ~= UDP then return end
	udp_online = strStatus == "ONLINE"
	log("debug", "udp %s", tostring(strStatus))
	if udp_online and first_online and power then
		first_online = false
		power:read()
	end
end

function ReceivedFromNetwork(idBinding, nPort, strData)
	if idBinding == UDP and presence then presence:received(strData) end
end

local keepalive_cancel
local function keepalive()
	if keepalive_cancel then keepalive_cancel() end
	local next_in = auth:keepalive()
	keepalive_cancel = after(next_in, keepalive)
end

local function watch_rooms()
	local ok, rooms = pcall(C4.GetDevicesByC4iName, C4, "roomdevice.c4i")
	if not ok or type(rooms) ~= "table" then return log("warn", "rooms: Director gave no room list") end
	for id in pairs(rooms) do
		local rid = tonumber(id)
		if rid then
			local rok, err = pcall(C4.RegisterVariableListener, C4, rid, ROOM_SOURCE_VAR)
			if not rok then log("warn", "rooms: no listener on room %d: %s", rid, tostring(err)) end
		end
	end
end

function OnWatchedVariableChanged(idDevice, idVariable, strValue)
	if tonumber(idVariable) ~= ROOM_SOURCE_VAR or not power then return end
	local selected = proxy_id ~= nil and tonumber(strValue) == proxy_id
	power:room(tonumber(idDevice), selected)
	log("debug", "room %s source %s (%s)", tostring(idDevice), tostring(strValue), selected and "the Xbox" or "other")
end

function OnDriverLateInit()
	C4:UpdateProperty("Driver Version", C4:GetDriverConfigInfo("version"))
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
	power = Power.new(env)
	auth.on_signed_in = function() power:read() end
	auth:load()
	show()
	watch_rooms()
	keepalive()
	connect_udp()
	power:read()
end

function OnPropertyChanged(name)
	if name == "Debug Mode" then debug_on = prop(name) == "On"
	elseif name == "Client ID" and auth then auth:set_client((prop(name):gsub("%s", "")))
	elseif name == "Live ID" and power then power.name = nil power:read()
	elseif name == "IP Address" and power then connect_udp() end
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
	end
end
