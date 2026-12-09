-- driver.lua's dev-loop hook: a release build never loads common.devloop, a dev build (or a
-- spec, which has no build kind) starts it last in late init when Dev Server is set, and the
-- Dev Server property starts and stops it afterwards.
package.path = "src/xbox_series_x/?.lua;" .. package.path

describe("driver dev-loop hook", function()
	local calls, updated, real_print, redactor

	local function load_driver(kind, dev_server)
		calls, updated, redactor = {}, {}, nil
		package.loaded["common.build_kind"] = nil
		package.preload["common.build_kind"] = kind and function() return kind end or nil
		package.loaded["common.devloop"] = nil
		package.preload["common.devloop"] = function()
			return {
				start = function(host) calls[#calls + 1] = "start " .. host end,
				stop = function() calls[#calls + 1] = "stop" end,
				set_redactor = function(fn) redactor = fn end,
			}
		end
		_G.Properties = { ["Client ID"] = "abc", ["Live ID"] = "", ["Debug Mode"] = "Off", ["Dev Server"] = dev_server }
		_G.C4 = {
			UpdateProperty = function(_, k, v) updated[k] = v; Properties[k] = v end,
			GetDriverConfigInfo = function() return "9" end,
			GetProxyDevices = function() return 501 end,
			SetTimer = function() return { Cancel = function() end } end,
			PersistGetValue = function() return nil end,
			PersistSetValue = function() end,
			PersistDeleteValue = function() end,
			SetPropertyAttribs = function() end,
			GetDevicesByC4iName = function() return {} end,
			RegisterVariableListener = function() end,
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
		dofile("src/xbox_series_x/driver.lua")
	end

	before_each(function()
		real_print = print
		_G.print = function() end
	end)

	after_each(function()
		_G.print = real_print
		package.preload["common.build_kind"] = nil
		package.preload["common.devloop"] = nil
		package.loaded["common.build_kind"] = nil
		package.loaded["common.devloop"] = nil
	end)

	it("never loads the loop in a release build", function()
		load_driver("release", "vm:8086")
		OnDriverLateInit()
		OnPropertyChanged("Dev Server")
		assert.same({}, calls)
		assert.equal("9", updated["Driver Version"])
	end)

	it("starts the loop last in late init of a dev build and shows <build>-dev", function()
		load_driver("dev", " vm:8086 ")
		OnDriverLateInit()
		assert.same("start vm:8086", calls[1])
		assert.equal("9-dev", updated["Driver Version"])
	end)

	it("starts and stops the loop from the Dev Server property once late init is done", function()
		load_driver("dev", "")
		OnPropertyChanged("Dev Server")
		OnDriverLateInit()
		calls = {}
		Properties["Dev Server"] = "vm:8086"
		OnPropertyChanged("Dev Server")
		Properties["Dev Server"] = ""
		OnPropertyChanged("Dev Server")
		assert.same({ "start vm:8086", "stop" }, calls)
	end)

	it("keeps Xbox Live tokens out of shipped log lines", function()
		load_driver("dev", "")
		local redact = redactor
		assert.equal("[xbox info] sent XBL3.0 x=<redacted>", redact("[xbox info] sent XBL3.0 x=UHS;eyJabc.def.ghi"))
		assert.equal("[xbox info] <redacted>", redact("[xbox info] " .. string.rep("A", 50)))
		assert.equal("[xbox info] power On", redact("[xbox info] power On"))
	end)
end)
