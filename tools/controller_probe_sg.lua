-- Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
-- Read-only SmartGlass crypto probe for the controller (docs/remote-plan.md, Phase 0a).
-- Paste into the Xbox driver's Lua window in Composer and run; copy back every printed line.
-- It touches no state: no properties, no network, no files. Each line ends PASS, FAIL or INFO.
-- Expected values come from Python `cryptography` and the published RFC/NIST vectors, so a PASS
-- means the controller's lua-openssl computes the same bytes as the dev VM.

local function hex(s) return (s:gsub(".", function(c) return string.format("%02x", c:byte()) end)) end
local function unhex(h) return (h:gsub("%x%x", function(x) return string.char(tonumber(x, 16)) end)) end
local function say(name, ok, detail) print(string.format("SGPROBE %-22s %s %s", name, ok and "PASS" or "FAIL", detail or "")) end
local function info(name, detail) print(string.format("SGPROBE %-22s INFO %s", name, detail)) end

local okreq, openssl = pcall(require, "openssl")
if not okreq then say("require openssl", false, tostring(openssl)) return end
info("version", tostring(openssl.version and openssl.version() or "?") .. " / " .. tostring(_VERSION) .. " / jit " .. tostring(jit and jit.version))
local pkey, cipher, digest, hmac, bn = openssl.pkey, openssl.cipher, openssl.digest, openssl.hmac, openssl.bn

local function try(name, f, expect)
	local ok, got = pcall(f)
	if not ok then say(name, false, "error: " .. tostring(got)) return nil end
	if expect then say(name, got == expect, got == expect and "" or ("got " .. tostring(got))) else info(name, tostring(got)) end
	return got
end

-- 1. SHA-512 ("abc", FIPS 180-2)
try("sha512 abc", function() return hex(digest.digest("sha512", "abc", true)) end,
	"ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f")

-- 2. HMAC-SHA256 (RFC 4231 test case 2)
try("hmac-sha256 rfc4231", function() return hex(hmac.hmac("sha256", "what do ya want for nothing?", "Jefe", true)) end,
	"5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")

-- 3. AES-128-CBC without padding (NIST SP 800-38A F.2.1, first block)
local K, IV = unhex("2b7e151628aed2a6abf7158809cf4f3c"), unhex("000102030405060708090a0b0c0d0e0f")
local P = unhex("6bc1bee22e409f96e93d7e117393172a")
try("aes-128-cbc enc nopad", function() return hex(cipher.encrypt("aes-128-cbc", P, K, IV, false)) end,
	"7649abac8119b246cee98e9b12e9197d")
try("aes-128-cbc dec nopad", function() return hex(cipher.decrypt("aes-128-cbc", unhex("7649abac8119b246cee98e9b12e9197d"), K, IV, false)) end,
	hex(P))
-- 4. AES-128 with a zero IV over one block (the SmartGlass message IV) = ECB (SP 800-38A F.1.1)
try("aes-128 zero-iv block", function() return hex(cipher.encrypt("aes-128-cbc", P, K, string.rep("\0", 16), false)) end,
	"3ad77bb40d7a3660a89ecaf32466ef97")

-- 5. P-256 ECDH with fixed keys (expected shared secret from Python cryptography)
local APEM = [[-----BEGIN PRIVATE KEY-----
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgHy49TFtqeYgfLj1M
W2p5iB8uPUxbanmIHy49TFtqeYihRANCAAS9fHO4iy6bTO2mICKy2ovhMZOltW7c
JuffeELiTNC16wYFrae9qDrGorgNfjFAQPpH/xa4O6yFztsBRFG7fOca
-----END PRIVATE KEY-----
]]
local BPUBRAW = "04160b0615159ebbdf7fd4b1194d42b2986c6b2cccad799521b8b326292b6419b393a20e124ad2a56ecea74f8dae84d8d91d0f5ac4a33f221226d1681cd12552ca"
local SHARED = "be678b7151dc2f7e3f1e95bc9b96eaad4de863ab10572bd14ef7fbdf00dc7e49"
-- The console's key arrives as a raw point; wrap it in the fixed P-256 SubjectPublicKeyInfo prefix.
local SPKI = unhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
local a = try("p256 read private pem", function() return pkey.read(APEM, true) end)
local b = try("p256 read raw public", function() return pkey.read(SPKI .. unhex(BPUBRAW), false, "der") end)
if a and b then
	try("p256 ecdh derive", function() return hex(a:derive(b)) end, SHARED)
	try("p256 own public raw", function() local d = a:get_public():export("der"); return hex(d:sub(-65)) end,
		"04bd7c73b88b2e9b4ceda62022b2da8be13193a5b56edc26e7df7842e24cd0b5eb0605ada7bda83ac6a2b80d7e314040fa47ff16b83bac85cedb014451bb7ce71a")
end
-- 6. Fresh key pair and a derive both ways (what each connect does), with its cost
local t0 = os.clock()
local okg, k1 = pcall(pkey.new, "ec", "prime256v1")
local _, k2 = pcall(pkey.new, "ec", "prime256v1")
if okg then
	local okd, s1 = pcall(function() return k1:derive(k2) end)
	local _, s2 = pcall(function() return k2:derive(k1) end)
	say("p256 keygen+derive", okd and s1 == s2 and #s1 == 32, okd and string.format("%.1f ms cpu", (os.clock() - t0) * 1000) or tostring(s1))
else
	say("p256 keygen", false, tostring(k1))
end

-- 7. Random bytes and the bn functions a pure-Lua P-256 fallback would use
try("random 32", function() return #openssl.random(32) end, 32)
local names = {}
for _, n in ipairs({ "add", "sub", "mul", "mod", "mulmod", "sqrmod", "powmod", "invmod", "number", "text", "tohex", "totext" }) do
	if bn and bn[n] then names[#names + 1] = n end
end
info("bn functions", table.concat(names, " "))
print("SGPROBE done")
