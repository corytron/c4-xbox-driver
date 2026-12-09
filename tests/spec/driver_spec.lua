package.path = "src/xbox_series_x/?.lua;" .. package.path

-- Load driver.lua against a minimal Director stub and drive late init, a room, an action.
describe("driver glue", function()
	it("starts, reads rooms, runs actions without raising", function()
		local timers, persisted, updated, listeners = {}, {}, {}, {}
		_G.Properties = { ["Client ID"] = "abc", ["Live ID"] = "fd00112233445566", ["Debug Mode"] = "Off" }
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
			NetConnect = function() end,
			NetDisconnect = function() end,
			SendToNetwork = function() end,
		}
		local real_print = print
		_G.print = function() end
		dofile("src/xbox_series_x/driver.lua")
		OnDriverLateInit()
		assert.are.equal("Not signed in", updated["Sign-in Status"])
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
end)
