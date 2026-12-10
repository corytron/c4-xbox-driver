package.path = "src/xbox_series_x/?.lua;" .. package.path

-- Load driver.lua against a minimal Director stub and drive late init, a room, an action.
describe("driver glue", function()
	it("starts, reads rooms, runs actions without raising", function()
		local timers, persisted, updated, listeners = {}, {}, {}, {}
		_G.Properties = { ["Client ID"] = "abc", ["Live ID"] = "fd00112233445566", ["IP Address"] = "10.0.2.160", ["Debug Mode"] = "Off" }
		_G.C4 = {
			UpdateProperty = function(_, k, v) updated[k] = v; Properties[k] = v end,
			GetDriverConfigInfo = function() return "9" end,
			GetProxyDevices = function() return 501 end,
			SetTimer = function(_, ms, fn) local t = { ms = ms, fn = fn, Cancel = function(self) self.dead = true end }; timers[#timers + 1] = t; return t end,
			PersistGetValue = function(_, k) return persisted[k] end,
			PersistSetValue = function(_, k, v) persisted[k] = v end,
			PersistDeleteValue = function(_, k) persisted[k] = nil end,
			SetPropertyAttribs = function() end,
			GetDevicesByC4iName = function() return { ["11"] = "Room One", ["12"] = "Room Two" } end,
			RegisterVariableListener = function(_, d, v) listeners[#listeners + 1] = d end,
			url = function()
				local t = {}
				function t:SetOptions() return self end
				function t:OnHeaders() return self end
				function t:OnDone(fn) self.done = fn return self end
				function t:Get() self.done(self, nil, 7, "offline") end
				function t:Post() self.done(self, nil, 7, "offline") end
				return t
			end,
			JsonDecode = function() return {} end,
			CreateNetworkConnection = function() end,
			-- as Director on OS 3.4.3: a 4th argument is nGrowBytes and must be a number
			NetConnect = function(_, ...)
				local grow = select(4, ...)
				if grow ~= nil and type(grow) ~= "number" then error("nGrowBytes should be a number", 2) end
			end,
			NetDisconnect = function() end,
			SendToNetwork = function() end,
		}
		local real_print = print
		_G.print = function() end
		dofile("src/xbox_series_x/driver.lua")
		OnDriverLateInit()
		assert.are.equal("Not signed in", updated["Sign-in Status"])
		assert.are.equal("Idle", updated["Remote Status"]) -- never a "Connected" kept from before an update
		assert.are.equal(2, #listeners)
		OnWatchedVariableChanged(11, 1000, "501")
		ReceivedFromProxy(5001, "OFF", {})
		ExecuteCommand("LUA_ACTION", { ACTION = "StartSignIn" })
		assert.truthy(updated["Sign-in Status"]:find("Sign%-in needed"))
		ExecuteCommand("LUA_ACTION", { ACTION = "PowerOff" })
		local now = {}
		for i, t in ipairs(timers) do now[i] = t end -- the keep-alive re-arms itself: fire one round only
		for _, t in ipairs(now) do if not t.dead and t.ms < 60000 then t.dead = true; t.fn() end end
		_G.print = real_print
		assert.truthy(updated["Last Command"]:find("off"))
	end)

	it("keeps Power State with the monitor", function()
		local sent, updated, report = {}, {}, nil
		_G.Properties = { ["Client ID"] = "", ["Live ID"] = "FD00112233445566", ["Debug Mode"] = "Off" }
		_G.C4 = setmetatable({
			UpdateProperty = function(_, k, v) updated[k] = v; Properties[k] = v end,
			GetDriverConfigInfo = function() return "9" end,
			GetProxyDevices = function() return 501 end,
			SetTimer = function(_, ms, fn) return { Cancel = function() end } end,
			PersistGetValue = function() end,
			GetDevicesByC4iName = function() return {} end,
			SendToProxy = function(_, b, cmd, t) sent[cmd] = { b, t.replace } end,
		}, { __index = function() return function() end end })
		local real_monitor = package.loaded["xbox.monitor"]
		package.loaded["xbox.monitor"] = { new = function(_, _, cb) report = cb
			return { start = function() end, stop = function() end, result = function() end } end }
		local real_print = print
		_G.print = function() end
		local ok, err = pcall(function()
			dofile("src/xbox_series_x/driver.lua")
			OnDriverLateInit()
			assert.is_nil(sent.UPDATE_TRANSPORTS_BUTTONS) -- no <transports>: see driver.xml
			report("awake", "push")
			assert.are.equal("On", updated["Power State"])
			report("asleep", "push")
			assert.are.equal("Asleep", updated["Power State"])
			report("lost", "push")
			assert.are.equal("Unknown", updated["Power State"])
		end)
		_G.print = real_print
		package.loaded["xbox.monitor"] = real_monitor
		assert(ok, err)
	end)
	it("knows the room's source at start, so a sleep turns a room already on the Xbox off", function()
		local cmds, timers, report = {}, {}, nil
		_G.Properties = { ["Client ID"] = "", ["Live ID"] = "FD00112233445566", ["Debug Mode"] = "Off",
			["Room Follows Console"] = "On", ["Switch From Another Source"] = "Yes", ["Room Off Delay (s)"] = "2" }
		_G.C4 = setmetatable({
			UpdateProperty = function(_, k, v) Properties[k] = v end,
			GetDriverConfigInfo = function() return "9" end,
			GetProxyDevices = function() return 501 end,
			RoomGetId = function() return 7 end,
			SetTimer = function(_, ms, fn) local t = { ms = ms, fn = fn, Cancel = function(self) self.dead = true end }
				timers[#timers + 1] = t return t end,
			PersistGetValue = function() end,
			GetDevicesByC4iName = function() return {} end,
			GetDeviceVariable = function(_, d, v) if d == 7 and v == 1000 then return "501" end if d == 7 and v == 1010 then return "1" end end,
			SendToDevice = function(_, d, cmd) cmds[#cmds + 1] = d .. " " .. cmd end,
		}, { __index = function() return function() end end })
		local real_monitor = package.loaded["xbox.monitor"]
		package.loaded["xbox.monitor"] = { new = function(_, _, cb) report = cb
			return { start = function() end, stop = function() end, result = function() end } end }
		local real_print = print
		_G.print = function() end
		local ok, err = pcall(function()
			dofile("src/xbox_series_x/driver.lua")
			OnDriverLateInit()
			report("awake", "push")
			report("asleep", "push")
			for _ = 1, 3 do
				local now = {}
				for k, t in ipairs(timers) do now[k] = t end
				for _, t in ipairs(now) do if not t.dead and t.ms <= 5000 then t.dead = true t.fn() end end
			end
			assert.same({ "7 ROOM_OFF" }, cmds)
		end)
		_G.print = real_print
		package.loaded["xbox.monitor"] = real_monitor
		assert(ok, err)
	end)
end)

describe("driver going away (AV guideline G55)", function()
	it("closes an open remote session with a Disconnect and drops the bindings", function()
		local disconnected = {}
		_G.Properties = { ["Client ID"] = "", ["Live ID"] = "FD00112233445566", ["IP Address"] = "10.0.2.160",
			["Debug Mode"] = "Off" }
		_G.C4 = setmetatable({
			UpdateProperty = function(_, k, v) Properties[k] = v end,
			GetDriverConfigInfo = function() return "9" end,
			GetProxyDevices = function() return 501 end,
			SetTimer = function() return { Cancel = function() end } end,
			PersistGetValue = function() end,
			GetDevicesByC4iName = function() return {} end,
			NetDisconnect = function(_, b, port) disconnected[#disconnected + 1] = b .. ":" .. port end,
		}, { __index = function() return function() end end })
		local real_print = print
		_G.print = function() end
		local closed
		local ok, err = pcall(function()
			dofile("src/xbox_series_x/driver.lua")
			OnDriverLateInit()
			local Remote = require("xbox.remote")
			local real_close = Remote.close
			Remote.close = function(self, why, send) closed = { why = why, send = send } return real_close(self, why, send) end
			OnDriverDestroyed()
			Remote.close = real_close
		end)
		_G.print = real_print
		assert(ok, err)
		assert.same({ send = true }, closed)
		assert.truthy(table.concat(disconnected, " "):find("6001:5050", 1, true))
	end)
end)
