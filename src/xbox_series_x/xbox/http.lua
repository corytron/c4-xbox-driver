-- C4:url for the Microsoft and Xbox Live hosts (power-design.md 2.4 "HTTP client"), after the
-- Hue driver's src/common/https.lua: fail_on_error off so 4xx bodies are read, peer verification
-- on (the system CA bundle; never turned off), a 3xx aborted so an Authorization header never
-- follows a Location, OnDone guarded, the JSON decoded under pcall.
-- Every request carries the driver's own User-Agent: xccs's gateway answered 403 to a default
-- client agent (test 5, power-design.md section 8).
local H = {}

H.USER_AGENT = "c4-xbox-driver/1.0"
H.MAX_BODY = 256 * 1024

local function header_value(headers, name)
	if type(headers) ~= "table" then return nil end
	name = name:lower()
	for k, v in pairs(headers) do
		if type(k) == "string" and k:lower() == name then return v end
	end
	-- An explicit nil: a caller passes the result straight to tonumber(), which raises "value
	-- expected" on no value at all (Lua 5.1); every response without Retry-After did, sign-in included.
	return nil
end

-- req = { method, url, headers, body }; cb(res), res = { ok, code, json, body, err, retry_after }
function H.request(req, cb)
	local headers = { ["User-Agent"] = H.USER_AGENT }
	for k, v in pairs(req.headers or {}) do headers[k] = v end
	local refused
	local t = C4:url()
	t:SetOptions({ fail_on_error = false, timeout = 20, connect_timeout = 10, ssl_verify_peer = true })
	t:OnHeaders(function(_, response)
		local code = type(response) == "table" and tonumber(response.code) or nil
		if code and code >= 300 and code <= 399 then
			refused = code
			return true
		end
		return false
	end)
	t:OnDone(function(_, responses, err_code, err_msg)
		local ok, res = pcall(function()
			if refused then return { ok = false, code = refused, err = "redirect refused (HTTP " .. refused .. ")" } end
			if err_code ~= 0 then
				return { ok = false, err = "transfer failed (" .. tostring(err_code) .. "): " .. tostring(err_msg) }
			end
			local r = type(responses) == "table" and responses[#responses] or nil
			if type(r) ~= "table" or type(r.code) ~= "number" then return { ok = false, err = "no response" } end
			local body = type(r.body) == "string" and r.body or ""
			if #body > H.MAX_BODY then return { ok = false, code = r.code, err = "response too large" } end
			local json
			if body ~= "" then
				local dok, v = pcall(C4.JsonDecode, C4, body)
				if dok then json = v end
			end
			return { ok = r.code >= 200 and r.code < 300, code = r.code, body = body, json = json,
				retry_after = tonumber(header_value(r.headers, "Retry-After")) }
		end)
		if not ok then res = { ok = false, err = "done handler: " .. tostring(res) } end
		cb(res)
	end)
	local started, err = pcall(function()
		if req.method == "POST" then t:Post(req.url, req.body or "", headers)
		else t:Get(req.url, headers) end
	end)
	if not started then cb({ ok = false, err = "could not start: " .. tostring(err) }) end
end

return H
