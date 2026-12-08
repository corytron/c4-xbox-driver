-- Small helpers shared by the Xbox modules: no Director calls, so plain Lua 5.1 runs them
-- (the specs, and the GPU sim's Lua side in ~/projects/gpu-toolkit).
local M = {}

-- Days from 1970-01-01 to y-m-d (proleptic Gregorian), Howard Hinnant's days_from_civil.
local function days_from_civil(y, m, d)
	if m <= 2 then y = y - 1 end
	local era = math.floor(y / 400)
	local yoe = y - era * 400
	local mp = (m + 9) % 12
	local doy = math.floor((153 * mp + 2) / 5) + d - 1
	local doe = yoe * 365 + math.floor(yoe / 4) - math.floor(yoe / 100) + doy
	return era * 146097 + doe - 719468
end

-- "2026-12-12T19:03:18.1796683Z" -> seconds since the epoch (UTC), or nil. Xbox Live's
-- IssueInstant/NotAfter shape (test 4, docs/power-design.md section 8); fractions dropped.
function M.iso_to_epoch(s)
	if type(s) ~= "string" then return nil end
	local y, mo, d, h, mi, se = s:match("^(%d%d%d%d)%-(%d%d)%-(%d%d)T(%d%d):(%d%d):(%d%d)")
	if not y then return nil end
	return days_from_civil(tonumber(y), tonumber(mo), tonumber(d)) * 86400
		+ tonumber(h) * 3600 + tonumber(mi) * 60 + tonumber(se)
end

-- Epoch seconds -> "YYYY-MM-DD" (UTC), for Sign-in Expires.
function M.date_of(t)
	local z = math.floor(t / 86400) + 719468
	local era = math.floor(z / 146097)
	local doe = z - era * 146097
	local yoe = math.floor((doe - math.floor(doe / 1460) + math.floor(doe / 36524) - math.floor(doe / 146096)) / 365)
	local y = yoe + era * 400
	local doy = doe - (365 * yoe + math.floor(yoe / 4) - math.floor(yoe / 100))
	local mp = math.floor((5 * doy + 2) / 153)
	local d = doy - math.floor((153 * mp + 2) / 5) + 1
	local m = mp < 10 and mp + 3 or mp - 9
	if m <= 2 then y = y + 1 end
	return string.format("%04d-%02d-%02d", y, m, d)
end

-- A JSON string literal. Request bodies are built by hand: Director's C4:JsonEncode writes
-- arrays as objects (power-design.md 2.2 D).
function M.json_str(s)
	s = tostring(s)
	s = s:gsub('[%c"\\]', function(c)
		if c == '"' then return '\\"' end
		if c == "\\" then return "\\\\" end
		return string.format("\\u%04x", c:byte())
	end)
	return '"' .. s .. '"'
end

local function urlencode(s)
	return (tostring(s):gsub("[^%w%-%._~]", function(c) return string.format("%%%02X", c:byte()) end))
end

-- An application/x-www-form-urlencoded body from a list of { key, value } pairs (order kept).
function M.form(pairs_list)
	local out = {}
	for _, kv in ipairs(pairs_list) do
		out[#out + 1] = urlencode(kv[1]) .. "=" .. urlencode(kv[2])
	end
	return table.concat(out, "&")
end

-- A version 4 UUID from a random source returning integers in [0, n).
function M.uuid(rand)
	local hex = "0123456789abcdef"
	local s = ("xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx"):gsub("[xy]", function(c)
		local v = c == "x" and rand(16) or 8 + rand(4)
		return hex:sub(v + 1, v + 1)
	end)
	return s
end

-- A short, secret-free view of a response body for status text (corner case 15).
function M.snippet(body, max)
	if type(body) ~= "string" then return "" end
	body = body:gsub("%s+", " ")
	max = max or 120
	if #body > max then body = body:sub(1, max) .. "..." end
	return body
end

return M
