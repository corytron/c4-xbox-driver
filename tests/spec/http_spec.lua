-- xbox/http.lua against the fake C4:url (tests/helpers/fake_c4.lua).
local fake = require("helpers.fake_c4")

describe("xbox.http", function()
	local c4, H
	before_each(function()
		c4 = fake.install_c4({})
		package.loaded["xbox.http"] = nil
		H = require("xbox.http")
	end)

	it("answers a response without Retry-After (the house's first sign-in, build 69)", function()
		local got
		H.request({ method = "POST", url = "https://login.example.test/devicecode", body = "x=1" }, function(res) got = res end)
		c4.last_transfer():respond(200, '{"user_code":"TESTCODE"}', { ["Content-Type"] = "application/json" })
		assert.is_table(got)
		assert.is_nil(got.err)
		assert.is_true(got.ok)
		assert.equal(200, got.code)
		assert.is_nil(got.retry_after)
	end)

	it("answers a response with no headers at all", function()
		local got
		H.request({ method = "GET", url = "https://xccs.example.test/lists/devices" }, function(res) got = res end)
		c4.last_transfer():respond(204, "", {})
		assert.is_nil(got.err)
		assert.equal(204, got.code)
	end)

	it("reads Retry-After in any letter case", function()
		local got
		H.request({ method = "GET", url = "https://xccs.example.test/lists/devices" }, function(res) got = res end)
		c4.last_transfer():respond(429, "", { ["retry-after"] = "7" })
		assert.is_false(got.ok)
		assert.equal(7, got.retry_after)
	end)
end)
