-- The room follows the console (owner, 2026-12-08): monitor.lua watching presence.lua on the
-- fake LAN, feeding the vendored room.lua, whose room commands the fake room obeys.
package.path = "src/xbox_series_x/?.lua;tests/helpers/?.lua;" .. package.path
local fake = require("fake_env")
local Monitor = require("xbox.monitor")
local Room = require("xbox.room")

local PROXY, ROOM, OTHER = 5001, 30, 999

local function setup(o)
	o = o or {}
	local env = fake.new()
	env.console = { state = o.state or "ConnectedStandby", id = "FD00112233445566" }
	env.live_id = function() return "FD00112233445566" end
	local pr = fake.presence(env)
	local sent = {}
	local room
	room = Room.new({
		clock = function() return math.floor(env.t * 1000) end,
		timers = { after = function(ms, fn) return env.after(ms / 1000, fn) end, cancel = function(h) if h then h() end end },
		actions = {
			-- the room follows a command ~40 ms later (the Apple TV's K2, K3)
			select_room = function()
				sent[#sent + 1] = "select"
				env.after(0.04, function() room:on_room_variable(1000, tostring(PROXY)) end)
			end,
			room_off = function()
				sent[#sent + 1] = "off"
				env.after(0.04, function() room:on_room_variable(1000, "0") end)
			end,
			fire_event = function(name) sent[#sent + 1] = "event " .. name end,
		},
	})
	room:on_settings({ automation = "On", switch_from_other = o.switch or "Yes", room_off_delay_s = 2,
		sleep_at_room_off = false, wake_on_room_select = false, sleep_after_airplay_s = 0,
		proxy_id = PROXY, room_id = ROOM })
	room:on_room_variable(1000, tostring(o.source or 0))
	local mon = Monitor.new(env, pr, function(state, origin) room:on_power(state, origin) end)
	mon:start()
	env.run(30) -- past room.lua's 20 s quiet after the first reading
	local function count(what) local n = 0 for _, s in ipairs(sent) do if s == what then n = n + 1 end end return n end
	return env, room, mon, sent, count
end

describe("room follows console", function()
	it("a controller wake turns the off room on to the Xbox within ~3 s", function()
		local env, room, _, _, count = setup()
		env.console.state = "On"
		env.run(4)
		assert.are.equal(1, count("select"))
		assert.are.equal(1, count("event Xbox Woke"))
		assert.is_true(room:snapshot().selected == PROXY)
	end)

	it("a wake switches a room on another source (Switch From Another Source = Yes)", function()
		local env, _, _, _, count = setup({ source = OTHER })
		env.console.state = "On"
		env.run(4)
		assert.are.equal(1, count("select"))
	end)

	it("leaves a room on another source alone with Switch From Another Source = No", function()
		local env, _, _, _, count = setup({ source = OTHER, switch = "No" })
		env.console.state = "On"
		env.run(10)
		assert.are.equal(0, count("select"))
	end)

	it("a sleep turns off the room still on the Xbox", function()
		local env, _, _, _, count = setup({ state = "On", source = PROXY })
		env.console.state = "ConnectedStandby"
		env.run(15)
		assert.are.equal(1, count("off"))
		assert.are.equal(1, count("event Xbox Slept"))
	end)

	it("a sleep leaves a room on another source on", function()
		local env, _, _, _, count = setup({ state = "On", source = OTHER })
		env.console.state = "ConnectedStandby"
		env.run(15)
		assert.are.equal(0, count("off"))
	end)

	it("one silent check while awake is not a sleep (two in a row are needed)", function()
		local env, _, mon, _, count = setup({ state = "On", source = PROXY })
		env.mute = true
		env.run(1.6) -- one check: three probes unanswered
		env.mute = false
		env.run(20)
		assert.are.equal(0, count("off"))
		assert.are.equal("awake", mon.state)
	end)

	it("no UDP link: Unknown, the room is never touched", function()
		local env, room, mon, _, count = setup({ state = "On", source = PROXY })
		env.udp = false
		env.run(10)
		assert.are.equal("lost", mon.state)
		env.console.state = "ConnectedStandby"
		env.run(30)
		assert.are.equal(0, count("off"))
		assert.are.equal("unknown", room:snapshot().power)
	end)

	it("the first reading is a baseline: an awake console at start selects nothing", function()
		local _, _, _, _, count = setup({ state = "On" })
		assert.are.equal(0, count("select"))
	end)
end)

describe("room texts (#25)", function()
	local function bare()
		local env = fake.new()
		local said = {}
		local room = Room.new({
			clock = function() return math.floor(env.t * 1000) end,
			timers = { after = function(ms, fn) return env.after(ms / 1000, fn) end, cancel = function(h) if h then h() end end },
			actions = { last_action = function(t) said[#said + 1] = t end },
		})
		room:on_settings({ automation = "On", switch_from_other = "Yes", room_off_delay_s = 2,
			sleep_at_room_off = false, wake_on_room_select = false, sleep_after_airplay_s = 0,
			proxy_id = PROXY, room_id = ROOM })
		room:on_room_variable(1000, tostring(PROXY))
		room:on_power("awake", "push")
		env.run(30)
		return env, room, said
	end
	it("a sleep that is Control4's own after Room Off says so", function()
		local env, room, said = bare()
		room:on_room_variable(1000, "0")
		room:own_command("sleep")
		env.run(3)
		room:on_power("asleep", "push")
		assert.equal("Control4 put the Xbox to sleep: the room was turned off", said[#said])
	end)
	it("a sleep with the room already off says the room is off", function()
		local env, room, said = bare()
		room:on_room_variable(1000, "0")
		env.run(30)
		room:on_power("asleep", "push")
		assert.equal("Room left as it is: the room is already off", said[#said])
	end)
end)
