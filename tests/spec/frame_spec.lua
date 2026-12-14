-- The frame the first device on a controller froze (release checklist section 0; AV guidelines G1,
-- G30, G60): the proxy, the connections, the capabilities, the events, the action commands and the
-- order of the variables. An update may add to it; a change or a removal fails here.
local function read(path)
	local f = assert(io.open(path, "rb"))
	local s = f:read("*a")
	f:close()
	return s
end

local xml = read("src/xbox_series_x/driver.xml")
local lua = read("src/xbox_series_x/driver.lua")

local function block(tag)
	return assert(xml:match("<" .. tag .. ">(.-)</" .. tag .. ">"), "no <" .. tag .. ">")
end

describe("the frozen frame", function()
	it("keeps the proxy", function()
		assert.truthy(xml:find('<proxy proxybindingid="5001" primary="True"[^>]*>media_player</proxy>'))
	end)

	it("keeps every connection, id, type and class", function()
		local want = {
			["5001"] = { name = "Xbox Series X", type = "2", class = "MEDIA_PLAYER" },
			["2000"] = { name = "HDMI Out", type = "5", class = "HDMI" },
			["4000"] = { name = "HDMI Audio Out", type = "6", class = "HDMI" },
		}
		local seen = {}
		for c in block("connections"):gmatch("<connection[^>]*>(.-)</connection>") do
			local id = c:match("<id>(%d+)</id>")
			seen[id] = { name = c:match("<connectionname>(.-)</connectionname>"), type = c:match("<type>(%d+)</type>"),
				class = c:match("<classname>(.-)</classname>") }
		end
		for id, w in pairs(want) do assert.same(w, seen[id], "connection " .. id) end
	end)

	it("keeps the capabilities and never declares <transports>", function()
		local caps = block("capabilities")
		for _, name in ipairs({ "has_menu", "has_pause", "has_search", "has_repeat", "has_shuffle", "has_scan_fwd",
			"has_scan_rev", "has_skip_fwd", "has_skip_rev" }) do
			assert.equal("False", caps:match("<" .. name .. ">(%a+)</" .. name .. ">"), name)
		end
		assert.is_nil(caps:gsub("<!%-%-.-%-%->", ""):find("<transports"))
	end)

	it("keeps the event ids and names", function()
		local events = {}
		for id, name in block("events"):gmatch("<event><id>(%d+)</id><name>(.-)</name>") do events[id] = name end
		assert.same({ ["1"] = "Xbox Woke", ["2"] = "Xbox Slept", ["3"] = "Turned Room On", ["4"] = "Turned Room Off",
			["5"] = "Xbox Did Not Wake", ["6"] = "Xbox Did Not Sleep" },
			events)
	end)

	it("keeps the action commands", function()
		local have = {}
		for cmd in block("actions"):gmatch("<command>(.-)</command>") do have[cmd] = true end
		for _, cmd in ipairs({ "StartSignIn", "SignOut", "PowerOn", "PowerOff", "ReadState" }) do
			assert.is_true(have[cmd] == true, cmd)
		end
	end)

	it("adds the variables in their first order", function()
		local init = assert(lua:match("function OnDriverInit%(%)(.-)\nend"))
		local order = {}
		for name in init:gmatch('AddVariable, C4, "([%w_]+)"') do order[#order + 1] = name end
		assert.same({ "POWER_STATE", "AWAKE" }, order)
		-- LIVE_ID (#17) is added after them, at late init, so it takes the next id
		assert.truthy(lua:find('AddVariable, C4, "LIVE_ID"', 1, true))
	end)
end)
