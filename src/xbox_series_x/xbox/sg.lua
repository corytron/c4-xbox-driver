-- SmartGlass protocol layer (docs/remote-contract.md section A; wire facts: docs/power-design.md
-- section 13 and docs/remote-plan.md). Pure: no C4 calls, no sockets, no timers, no global state.
-- The reference is OpenXbox xbox-smartglass-core-python 1.3 (packet/simple.py, packet/message.py,
-- packer.py, crypto.py, protocol.py); tests/fixtures/sg_vectors.lua is generated from it.
--
-- 64-BIT VALUES ARE 8-BYTE BIG-ENDIAN STRINGS, never Lua numbers: a double keeps only 53 bits, and
-- the Ack channel is 0x1000000000000000 and device capabilities are all ones. This covers channel,
-- target_channel_id, Gamepad timestamp and device_capabilities, on input and on output. A string
-- compares with ==, so a decoded target_channel_id goes straight into encode's `channel`. Encode
-- also accepts a plain number (up to 2^53) for these fields. Helpers: sg.u64(n), sg.u64_num(s),
-- sg.same_channel(a, b), sg.CHANNEL_CORE, sg.CHANNEL_ACK. Everything else (sequence numbers,
-- participant ids, title ids, request ids) is at most 32 bits and stays a number.
--
-- Binary values (uuids, keys, raw payloads) are strings. Integers on the wire are big-endian and
-- packed with arithmetic only, so this runs on Lua 5.1 and LuaJIT without a bit library.
local openssl = require("openssl")

local sg = {}

local char, byte, sub, concat = string.char, string.byte, string.sub, table.concat
local floor = math.floor

------------------------------------------------------------------------------------------------
-- Constants
------------------------------------------------------------------------------------------------

local function unhex(h) return (h:gsub("%x%x", function(x) return char(tonumber(x, 16)) end)) end

sg.CHANNEL_CORE = string.rep("\0", 8)
sg.CHANNEL_ACK = "\16\0\0\0\0\0\0\0" -- 0x1000000000000000, the channel the console acks on

sg.BUTTONS = { Clear = 0, Nexu = 2, Menu = 4, View = 8, PadA = 16, PadB = 32, PadX = 64, PadY = 128,
	DPadUp = 256, DPadDown = 512, DPadLeft = 1024, DPadRight = 2048, LeftShoulder = 4096,
	RightShoulder = 8192 }

-- 16-byte service uuids as constants.py writes them (big-endian text order). SystemBroadcast is
-- deliberately absent: starting it is what shows the console's broadcast UI.
sg.SERVICES = {
	SystemInput = unhex("fa20b8ca66fb46e0adb60b978a59d35f"),
	SystemInputTVRemote = unhex("d451e3b360bb4c71b3dbf994b1aca3a7"),
	SystemMedia = unhex("48a9ca24eb6d4e128c43d57469edd3cd"),
	SystemText = unhex("7af3e6a2488b40cba93179c04b7da3a0"),
}

sg.MSG_TYPES = {
	Null = 0x0, Ack = 0x1, Group = 0x2, LocalJoin = 0x3, StopActivity = 0x5, AuxilaryStream = 0x19,
	ActiveSurfaceChange = 0x1a, Navigate = 0x1b, Json = 0x1c, Tunnel = 0x1d, ConsoleStatus = 0x1e,
	TitleTextConfiguration = 0x1f, TitleTextInput = 0x20, TitleTextSelection = 0x21,
	MirroringRequest = 0x22, TitleLaunch = 0x23, StartChannelRequest = 0x26,
	StartChannelResponse = 0x27, StopChannel = 0x28, System = 0x29, Disconnect = 0x2a,
	TitleTouch = 0x2e, Accelerometer = 0x2f, Gyrometer = 0x30, Inclinometer = 0x31, Compass = 0x32,
	Orientation = 0x33, PairedIdentityStateChanged = 0x36, Unsnap = 0x37, GameDvrRecord = 0x38,
	PowerOff = 0x39, MediaControllerRemoved = 0xf00, MediaCommand = 0xf01, MediaCommandResult = 0xf02,
	MediaState = 0xf03, Gamepad = 0xf0a, SystemTextConfiguration = 0xf2b, SystemTextInput = 0xf2c,
	SystemTouch = 0xf2e, SystemTextAck = 0xf34, SystemTextDone = 0xf35,
}
local TYPE_NAMES = {}
for name, n in pairs(sg.MSG_TYPES) do TYPE_NAMES[n] = name end

-- The LocalJoin the official Android app sent in the reference capture.
sg.ANDROID_JOIN = {
	device_type = 8, native_width = 600, native_height = 1024, dpi_x = 160, dpi_y = 160,
	device_capabilities = string.rep("\255", 8), client_version = 160916000,
	os_major_version = 22, os_minor_version = 0,
	display_name = "com.microsoft.xboxone.smartglass.beta",
}

local PKT_CONNECT_REQUEST, PKT_CONNECT_RESPONSE = 0xCC00, 0xCC01
local PKT_DISCOVERY_RESPONSE, PKT_MESSAGE = 0xDD01, 0xD00D
local MSG_HEADER_LEN = 26
local MAC_LEN = 32

-- Fixed salts of the reference KDF (crypto.py kdf_salts): the first is prepended, the second
-- appended, then SHA-512.
local SALT_PRE = unhex("D637F1AAE2F0418C")
local SALT_POST = unhex("A8F81A574E228AB7")
-- DER prefix that wraps a raw P-256 point into a SubjectPublicKeyInfo (same as the Phase 0a probe).
local SPKI_PREFIX = unhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")

------------------------------------------------------------------------------------------------
-- Packing. Errors are thrown as plain strings (level 0) and caught by the public functions.
------------------------------------------------------------------------------------------------

local function uint(n, max, what)
	if type(n) ~= "number" or n ~= n or n < 0 or n > max or n ~= floor(n) then
		error("bad " .. what .. ": " .. tostring(n), 0)
	end
	return n
end

local function u8(n) return char(uint(n, 255, "u8")) end
local function u16(n)
	uint(n, 65535, "u16")
	return char(floor(n / 256), n % 256)
end
local function u32(n)
	uint(n, 4294967295, "u32")
	return char(floor(n / 16777216) % 256, floor(n / 65536) % 256, floor(n / 256) % 256, n % 256)
end

-- 64-bit: a number up to 2^53 becomes 8 bytes; an 8-byte string passes through.
function sg.u64(n)
	if type(n) == "string" then
		if #n ~= 8 then error("bad u64 string", 0) end
		return n
	end
	uint(n, 9007199254740992, "u64")
	return u32(floor(n / 4294967296)) .. u32(n % 4294967296)
end
local u64 = sg.u64

-- 8-byte string -> number, or nil when it does not fit a double exactly.
function sg.u64_num(s)
	if type(s) ~= "string" or #s ~= 8 then return nil end
	local hi = byte(s, 1) * 16777216 + byte(s, 2) * 65536 + byte(s, 3) * 256 + byte(s, 4)
	local lo = byte(s, 5) * 16777216 + byte(s, 6) * 65536 + byte(s, 7) * 256 + byte(s, 8)
	if hi >= 2097152 then return nil end
	return hi * 4294967296 + lo
end

-- Channels compare equal whether given as an 8-byte string or a number.
function sg.same_channel(a, b)
	local ok, x = pcall(u64, a)
	local ok2, y = pcall(u64, b)
	return ok and ok2 and x == y
end

local function sgstr(s)
	s = s or ""
	return u16(#s) .. s .. "\0"
end

-- Round to nearest, ties to even (what the reference's float32 pack does).
local function rne(v)
	local f = floor(v)
	local d = v - f
	if d > 0.5 or (d == 0.5 and f % 2 == 1) then f = f + 1 end
	return f
end

-- Big-endian IEEE-754 binary32 of a Lua number. Handles zero (and -0), subnormals, overflow to
-- infinity and NaN.
local function f32(x)
	if type(x) ~= "number" then error("bad float: " .. tostring(x), 0) end
	if x ~= x then return u32(0x7FC00000) end
	local sign = 0
	if x < 0 or (x == 0 and 1 / x < 0) then sign = 2147483648; x = -x end
	if x == math.huge then return u32(sign + 0x7F800000) end
	if x == 0 then return u32(sign) end
	local m, e = math.frexp(x) -- x = m * 2^e, 0.5 <= m < 1
	local be = e + 126 -- e - 1 + 127
	if be <= 0 then
		-- Subnormal: whole multiples of 2^-149 (a carry into 2^23 is the smallest normal, correct).
		return u32(sign + rne(x * 2 ^ 149))
	end
	local frac = rne((m * 2 - 1) * 8388608)
	if frac >= 8388608 then frac = 0; be = be + 1 end
	if be >= 255 then return u32(sign + 0x7F800000) end
	return u32(sign + be * 8388608 + frac)
end

local function unf32(bits)
	local sign = bits >= 2147483648
	local e = floor(bits / 8388608) % 256
	local frac = bits % 8388608
	local v
	if e == 255 then
		v = frac == 0 and math.huge or 0 / 0
	elseif e == 0 then
		v = frac * 2 ^ -149
	else
		v = math.ldexp(1 + frac / 8388608, e - 127)
	end
	if sign then v = -v end
	return v
end

-- Reader: bounds-checked, throws "truncated".
local function need(s, p, n)
	if p + n - 1 > #s then error("truncated", 0) end
end
local function r8(s, p) need(s, p, 1); return byte(s, p), p + 1 end
local function r16(s, p)
	need(s, p, 2)
	return byte(s, p) * 256 + byte(s, p + 1), p + 2
end
local function r32(s, p)
	need(s, p, 4)
	local a, b, c, d = byte(s, p, p + 3)
	return a * 16777216 + b * 65536 + c * 256 + d, p + 4
end
local function rbytes(s, p, n)
	need(s, p, n)
	return sub(s, p, p + n - 1), p + n
end
local function rsgstr(s, p)
	local n
	n, p = r16(s, p)
	local v
	v, p = rbytes(s, p, n)
	need(s, p, 1) -- the NUL terminator
	return v, p + 1
end
local function rf32(s, p)
	local bits
	bits, p = r32(s, p)
	return unf32(bits), p
end
local function rlist(s, p)
	local n
	n, p = r32(s, p)
	if n > #s then error("truncated", 0) end -- a count larger than the datagram cannot be real
	local list = {}
	for i = 1, n do list[i], p = r32(s, p) end
	return list, p
end
local function wlist(list)
	list = list or {}
	local parts = { u32(#list) }
	for i = 1, #list do parts[#parts + 1] = u32(list[i]) end
	return concat(parts)
end

------------------------------------------------------------------------------------------------
-- Message bodies (packet/message.py). ENC builds the payload, DEC parses it.
------------------------------------------------------------------------------------------------

local function uuid16(v, what)
	if type(v) ~= "string" or #v ~= 16 then error("bad " .. what .. " (need 16 bytes)", 0) end
	return v
end

local ENC, DEC = {}, {}

ENC.Ack = function(b)
	return u32(b.low_watermark or 0) .. wlist(b.processed_list) .. wlist(b.rejected_list)
end
DEC.Ack = function(s, p)
	local b = {}
	b.low_watermark, p = r32(s, p)
	b.processed_list, p = rlist(s, p)
	b.rejected_list, p = rlist(s, p)
	return b
end

ENC.LocalJoin = function(b)
	return u16(b.device_type) .. u16(b.native_width) .. u16(b.native_height) .. u16(b.dpi_x) .. u16(b.dpi_y)
		.. u64(b.device_capabilities or string.rep("\255", 8)) .. u32(b.client_version)
		.. u32(b.os_major_version) .. u32(b.os_minor_version) .. sgstr(b.display_name)
end
DEC.LocalJoin = function(s, p)
	local b = {}
	b.device_type, p = r16(s, p)
	b.native_width, p = r16(s, p)
	b.native_height, p = r16(s, p)
	b.dpi_x, p = r16(s, p)
	b.dpi_y, p = r16(s, p)
	b.device_capabilities, p = rbytes(s, p, 8)
	b.client_version, p = r32(s, p)
	b.os_major_version, p = r32(s, p)
	b.os_minor_version, p = r32(s, p)
	b.display_name, p = rsgstr(s, p)
	return b
end

ENC.StartChannelRequest = function(b)
	return u32(b.channel_request_id) .. u32(b.title_id or 0) .. uuid16(b.service, "service")
		.. u32(b.activity_id or 0)
end
DEC.StartChannelRequest = function(s, p)
	local b = {}
	b.channel_request_id, p = r32(s, p)
	b.title_id, p = r32(s, p)
	b.service, p = rbytes(s, p, 16)
	b.activity_id, p = r32(s, p)
	return b
end

ENC.StartChannelResponse = function(b)
	return u32(b.channel_request_id) .. u64(b.target_channel_id) .. u32(b.result or 0)
end
DEC.StartChannelResponse = function(s, p)
	local b = {}
	b.channel_request_id, p = r32(s, p)
	b.target_channel_id, p = rbytes(s, p, 8)
	b.result, p = r32(s, p)
	return b
end

ENC.Disconnect = function(b)
	return u32(b.reason or 0) .. u32(b.error_code or 0)
end
DEC.Disconnect = function(s, p)
	local b = {}
	b.reason, p = r32(s, p)
	b.error_code, p = r32(s, p)
	return b
end

local ZERO16 = string.rep("\0", 16)
ENC.ConsoleStatus = function(b)
	local titles = b.active_titles or {}
	local parts = { u32(b.live_tv_provider or 0), u32(b.major_version or 0), u32(b.minor_version or 0),
		u32(b.build_number or 0), sgstr(b.locale), u16(#titles) }
	for _, t in ipairs(titles) do
		parts[#parts + 1] = u32(t.title_id) .. u16((t.has_focus and 32768 or 0) + (t.title_location or 0))
			.. uuid16(t.product_id or ZERO16, "product_id") .. uuid16(t.sandbox_id or ZERO16, "sandbox_id")
			.. sgstr(t.aum)
	end
	return concat(parts)
end
DEC.ConsoleStatus = function(s, p)
	local b = {}
	b.live_tv_provider, p = r32(s, p)
	b.major_version, p = r32(s, p)
	b.minor_version, p = r32(s, p)
	b.build_number, p = r32(s, p)
	b.locale, p = rsgstr(s, p)
	local n
	n, p = r16(s, p)
	b.active_titles = {}
	for i = 1, n do
		local t = {}
		t.title_id, p = r32(s, p)
		local disp
		disp, p = r16(s, p)
		t.has_focus = disp >= 32768 -- the top bit is the focus flag, the low 15 the location
		t.title_location = disp % 32768
		t.product_id, p = rbytes(s, p, 16)
		t.sandbox_id, p = rbytes(s, p, 16)
		t.aum, p = rsgstr(s, p)
		b.active_titles[i] = t
	end
	return b
end

local PAD_AXES = { "left_trigger", "right_trigger", "left_thumbstick_x", "left_thumbstick_y",
	"right_thumbstick_x", "right_thumbstick_y" }
ENC.Gamepad = function(b)
	local parts = { u64(b.timestamp or 0), u16(b.buttons or 0) }
	for i, k in ipairs(PAD_AXES) do parts[2 + i] = f32(b[k] or 0) end
	return concat(parts)
end
DEC.Gamepad = function(s, p)
	local b = {}
	b.timestamp, p = rbytes(s, p, 8)
	b.buttons, p = r16(s, p)
	for _, k in ipairs(PAD_AXES) do b[k], p = rf32(s, p) end
	return b
end

-- Media commands (packet/message.py media_command, enum.py MediaControlCommand). A command goes to
-- one title: the app that plays the media (MediaState's title_id) or the focused title.
sg.MEDIA = { Play = 0x2, Pause = 0x4, PlayPauseToggle = 0x8, Stop = 0x10, Record = 0x20,
	NextTrack = 0x40, PreviousTrack = 0x80, FastForward = 0x100, Rewind = 0x200, ChannelUp = 0x400,
	ChannelDown = 0x800, Back = 0x1000, View = 0x2000, Menu = 0x4000 }
ENC.MediaCommand = function(b)
	return u64(b.request_id or 0) .. u32(b.title_id) .. u32(b.command)
end
DEC.MediaCommand = function(s, p)
	local b = {}
	b.request_id, p = rbytes(s, p, 8)
	b.title_id, p = r32(s, p)
	b.command, p = r32(s, p)
	return b
end
-- Only the title is read; the rest of MediaState (strings, times, metadata) is not used.
ENC.MediaState = function(b) return u32(b.title_id) end
DEC.MediaState = function(s, p)
	local b = {}
	b.title_id, p = r32(s, p)
	return b
end

-- A fragment carries a slice of the original message's payload (message.py `fragment`).
local function enc_fragment(b)
	if type(b.data) ~= "string" then error("bad fragment data", 0) end
	return u32(b.sequence_begin) .. u32(b.sequence_end) .. u16(#b.data) .. b.data
end
local function dec_fragment(s, p)
	local b = {}
	b.sequence_begin, p = r32(s, p)
	b.sequence_end, p = r32(s, p)
	local n
	n, p = r16(s, p)
	b.data, p = rbytes(s, p, n)
	return b
end

-- Body by type name; anything else is kept raw.
local function decode_body(tname, payload)
	local f = DEC[tname]
	if f then return (f(payload, 1)) end
	return { raw = payload }
end

------------------------------------------------------------------------------------------------
-- Crypto (crypto.py)
------------------------------------------------------------------------------------------------

local function ctx_from_expanded(secret64)
	return { enc_key = sub(secret64, 1, 16), iv_key = sub(secret64, 17, 32), hash_key = sub(secret64, 33, 64),
		expanded = secret64 }
end

-- The 64-byte expanded secret, as Crypto.from_shared_secret. Has no public key of its own.
function sg.crypto_from_secret(secret64)
	if type(secret64) ~= "string" or #secret64 ~= 64 then return nil, "secret must be 64 bytes" end
	return ctx_from_expanded(secret64)
end

-- ECDH P-256 against the console's 65-byte uncompressed point, then the reference KDF.
-- private_pem is for vectors; normally a fresh key is made for each connect.
function sg.crypto_new(console_pubkey65, private_pem)
	if type(console_pubkey65) ~= "string" or #console_pubkey65 ~= 65 or byte(console_pubkey65, 1) ~= 4 then
		return nil, "console key must be a 65-byte uncompressed point"
	end
	local ok, ctx = pcall(function()
		local peer = openssl.pkey.read(SPKI_PREFIX .. console_pubkey65, false, "der")
		local mine
		if private_pem then mine = openssl.pkey.read(private_pem, true) else mine = openssl.pkey.new("ec", "prime256v1") end
		local secret = mine:derive(peer)
		local c = ctx_from_expanded(openssl.digest.digest("sha512", SALT_PRE .. secret .. SALT_POST, true))
		c.pubkey = sub(mine:get_public():export("der"), -65)
		return c
	end)
	if not ok then return nil, "key agreement failed: " .. tostring(ctx) end
	return ctx
end

local function aes_enc(key, iv, data) return openssl.cipher.encrypt("aes-128-cbc", data, key, iv, false) end
local function aes_dec(key, iv, data) return openssl.cipher.decrypt("aes-128-cbc", data, key, iv, false) end
local function mac(ctx, data) return openssl.hmac.hmac("sha256", data, ctx.hash_key, true) end

-- The reference pads (PKCS#7) only when the payload is not already block aligned.
local function pad16(s)
	local n = (16 - #s % 16) % 16
	if n == 0 then return s end
	return s .. string.rep(char(n), n)
end

------------------------------------------------------------------------------------------------
-- Discovery response
------------------------------------------------------------------------------------------------

-- The subject CN is the last commonName in the DER (discover.py does the same scan).
local function cert_cn(der)
	local cn, i = nil, 1
	while true do
		local a = der:find("\6\3\85\4\3", i, true)
		if not a then return cn end
		local j = a + 5
		local tag, n = byte(der, j), byte(der, j + 1)
		if tag and n and (tag == 0x0C or tag == 0x13 or tag == 0x16) and n < 0x80 then
			cn = sub(der, j + 2, j + 1 + n)
		end
		i = j
	end
end

function sg.parse_discovery(data)
	local ok, res = pcall(function()
		if type(data) ~= "string" then error("not a string", 0) end
		local ptype, p = r16(data, 1)
		if ptype ~= PKT_DISCOVERY_RESPONSE then error("not a discovery response", 0) end
		local _
		_, p = r16(data, p) -- unprotected payload length
		_, p = r16(data, p) -- version
		local d = {}
		d.flags, p = r32(data, p)
		d.client_type, p = r16(data, p)
		d.name, p = rsgstr(data, p)
		d.uuid, p = rsgstr(data, p)
		d.last_error, p = r32(data, p)
		local n
		n, p = r16(data, p)
		d.cert_der, p = rbytes(data, p, n)
		local a = d.cert_der:find(SPKI_PREFIX, 1, true)
		if not a then error("no P-256 key in the certificate", 0) end
		local k = a + #SPKI_PREFIX
		d.pubkey = sub(d.cert_der, k, k + 64)
		if #d.pubkey ~= 65 or byte(d.pubkey, 1) ~= 4 then error("bad public key in the certificate", 0) end
		d.liveid = cert_cn(d.cert_der)
		return d
	end)
	if not ok then return nil, tostring(res) end
	return res
end

------------------------------------------------------------------------------------------------
-- ConnectRequest / ConnectResponse (packet/simple.py)
------------------------------------------------------------------------------------------------

local function build_connect(ctx, client_uuid, iv, userhash, jwt, num, group_start, group_end)
	local unprot = uuid16(client_uuid, "client uuid") .. u16(0) .. sub(ctx.pubkey, 2) .. iv -- type 0 = P-256, key minus the 0x04
	local prot = sgstr(userhash) .. sgstr(jwt) .. u32(num) .. u32(group_start) .. u32(group_end)
	local header = u16(PKT_CONNECT_REQUEST) .. u16(#unprot) .. u16(#prot) .. u16(2)
	local buf = header .. unprot .. aes_enc(ctx.enc_key, iv, pad16(prot))
	return buf .. mac(ctx, buf), #unprot + #prot
end

-- Returns { datagram, ... }. Anonymous by default (no userhash / xsts token): one datagram. With
-- an auth token long enough to pass 1024 bytes it is split as protocol.py does; `iv16` may then be
-- a list of IVs, one per datagram (otherwise the first gets iv16 and the rest random ones).
function sg.connect_request(ctx, client_uuid16, request_num, iv16, userhash, xsts)
	local ok, res, err = pcall(function()
		userhash, xsts = userhash or "", xsts or ""
		local ivs = type(iv16) == "table" and iv16 or { iv16 }
		local function iv_for(i)
			local iv = ivs[i + 1] or openssl.random(16)
			if type(iv) ~= "string" or #iv ~= 16 then error("bad iv", 0) end
			return iv
		end
		local first, plen = build_connect(ctx, client_uuid16, iv_for(0), userhash, xsts, request_num, request_num,
			request_num + 1)
		if plen < 1024 then return { first } end
		-- Fragment: the fixed part is the payload with empty auth strings (116 bytes).
		local fixed = 98 + 18
		local max_size = 1024 - fixed
		local total = #userhash + #xsts
		local count = floor(total / max_size)
		if total % max_size > 0 then count = count + 1 end
		if count <= 1 then return nil, "authentication data too small to fragment" end
		local out, pos = {}, 0
		for n = 0, count - 1 do
			local available, hash = max_size, ""
			if n == 0 then hash = userhash; available = available - #hash end
			local part = sub(xsts, pos + 1, pos + available)
			pos = pos + #part
			out[#out + 1] = (build_connect(ctx, client_uuid16, iv_for(n), hash, part, request_num + n, request_num,
				request_num + count))
		end
		return out
	end)
	if not ok then return nil, tostring(res) end
	return res, err
end

------------------------------------------------------------------------------------------------
-- Messages (header 0xD00D)
------------------------------------------------------------------------------------------------

local function type_id(t)
	if type(t) == "number" then return t end
	local n = sg.MSG_TYPES[t]
	if not n then error("unknown message type: " .. tostring(t), 0) end
	return n
end

-- IV = AES(iv_key, zero IV) over the first 16 bytes of the packed header.
local function message_iv(ctx, header16)
	return aes_enc(ctx.iv_key, ZERO16, header16)
end

-- m = { seq, src, tgt, channel, need_ack, type, body, [is_fragment], [version] }
function sg.encode(ctx, m)
	local ok, res, err = pcall(function()
		local tid = type_id(m.type)
		local tname = TYPE_NAMES[tid]
		local body = m.body or {}
		local payload
		if m.is_fragment then
			payload = enc_fragment(body)
		elseif type(body.raw) == "string" then
			payload = body.raw -- a raw payload (Json, unknown types, a malformed body for tests) goes as is
		elseif tname and ENC[tname] then
			payload = ENC[tname](body)
		else
			error("cannot encode message type " .. tostring(m.type), 0)
		end
		local flags = (m.version or 2) * 16384 + (m.need_ack and 8192 or 0) + (m.is_fragment and 4096 or 0) + tid
		local header = u16(PKT_MESSAGE) .. u16(#payload) .. u32(m.seq) .. u32(m.tgt or 0) .. u32(m.src or 0)
			.. u16(flags) .. u64(m.channel or sg.CHANNEL_CORE)
		if #payload == 0 then return header end -- no protected payload, no hash (as the reference)
		local buf = header .. aes_enc(ctx.enc_key, message_iv(ctx, sub(header, 1, 16)), pad16(payload))
		return buf .. mac(ctx, buf)
	end)
	if not ok then return nil, tostring(res) end
	return res, err
end

-- Verifies the hash, decrypts and returns the cleartext (cut to the declared length).
local function open_payload(ctx, data, body_start, plen, iv_of)
	if #data - body_start + 1 < 16 + MAC_LEN then error("truncated", 0) end
	local signed = sub(data, 1, -(MAC_LEN + 1))
	if mac(ctx, signed) ~= sub(data, -MAC_LEN) then return nil, "bad hmac" end
	local cipher = sub(signed, body_start)
	if #cipher % 16 ~= 0 or plen > #cipher then return nil, "bad length" end
	return sub(aes_dec(ctx.enc_key, iv_of(), cipher), 1, plen)
end

local function decode_inner(ctx, data)
	if type(data) ~= "string" then return nil, "not a string" end
	local ptype, p = r16(data, 1)
	if ptype == PKT_MESSAGE then
		local plen, seq, tgt, src, flags
		plen, p = r16(data, p)
		seq, p = r32(data, p)
		tgt, p = r32(data, p)
		src, p = r32(data, p)
		flags, p = r16(data, p)
		local channel
		channel, p = rbytes(data, p, 8)
		local tid = flags % 4096
		local m = { kind = "message", seq = seq, src = src, tgt = tgt, channel = channel,
			need_ack = floor(flags / 8192) % 2 == 1, is_fragment = floor(flags / 4096) % 2 == 1,
			version = floor(flags / 16384), type = TYPE_NAMES[tid] or tid, type_id = tid }
		local payload = ""
		if #data > MSG_HEADER_LEN then
			if not ctx then return nil, "no crypto" end
			local err
			payload, err = open_payload(ctx, data, MSG_HEADER_LEN + 1, plen, function()
				return message_iv(ctx, sub(data, 1, 16))
			end)
			if not payload then return nil, err end
		end
		if m.is_fragment then
			m.body = dec_fragment(payload, 1)
		elseif #payload == 0 and not DEC[m.type] then
			m.body = { raw = "" }
		else
			m.body = decode_body(m.type, payload)
		end
		return m
	elseif ptype == PKT_CONNECT_RESPONSE then
		if not ctx then return nil, "no crypto" end
		local ulen, plen
		ulen, p = r16(data, p)
		plen, p = r16(data, p)
		if ulen ~= 16 then return nil, "bad length" end
		p = p + 2 -- version
		local iv
		iv, p = rbytes(data, p, 16)
		local payload, err = open_payload(ctx, data, p, plen, function() return iv end)
		if not payload then return nil, err end
		local m = { kind = "connect_response" }
		m.connect_result, p = r16(payload, 1)
		m.pairing_state, p = r16(payload, p)
		m.participant_id, p = r32(payload, p)
		return m
	end
	return nil, "unsupported packet type"
end

-- Never raises: a malformed datagram is nil, "truncated" (or another reason).
function sg.decode(ctx, data)
	local ok, m, err = pcall(decode_inner, ctx, data)
	if not ok then return nil, tostring(m) end
	return m, err
end

-- Fragment reassembly (protocol.py FragmentManager). `store` is the caller's table, kept between
-- calls. A whole message is returned unchanged; a fragment returns nil until all its parts are in.
function sg.reassemble(store, msg)
	if not msg or msg.kind ~= "message" then return nil end
	if not msg.is_fragment then return msg end
	local b = msg.body
	store[msg.seq] = b.data
	local parts = {}
	for s = b.sequence_begin, b.sequence_end - 1 do
		local d = store[s]
		if not d or d == "" then return nil end
		parts[#parts + 1] = d
	end
	for s = b.sequence_begin, b.sequence_end - 1 do store[s] = nil end
	local ok, body = pcall(decode_body, msg.type, concat(parts))
	if not ok then return nil, tostring(body) end
	local full = {}
	for k, v in pairs(msg) do full[k] = v end
	full.is_fragment, full.body = false, body
	return full
end

return sg
