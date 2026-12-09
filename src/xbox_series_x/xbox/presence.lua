-- Local awake/asleep detection (owner direction 2026-12-08: local signals over the cloud's state).
--
-- The signal: a unicast SmartGlass Discovery Request (0xDD00) to the console's port 5050. An awake
-- Series X answers at once with a Discovery Response (0xDD01) whose certificate names its Live ID;
-- an asleep one is silent [verified on this console: tests 1, 2, 7b and the 2026-12-08 probes:
-- 287 of 287 probes answered while awake, p50 3 ms, max 35 ms; silent ~2 s after a TurnOff and
-- for the whole of the sleep; answering ~1.2 s after a WakeUp]. Ping, ARP and TCP are NOT used:
-- in connected standby they come and go (power-design.md section 10).
--
-- A check sends up to TRIES probes GAP seconds apart and stops at the first answer:
--   awake  - an answer naming the Live ID
--   asleep - TRIES silences in a row (asleep, Energy-saving, unplugged or off the network: the
--            driver cannot tell these apart locally and does not try)
--   unknown - no check possible (no address, the UDP connection not online): never read as asleep
--   mismatch - a console answered at this address but names another Live ID (wrong IP Address or
--            Live ID property): read as unknown, never as awake or asleep
--
-- env: now(), after(sec, fn) -> cancel(), send(bytes) (the UDP datagram to the console),
--      ready() (the UDP connection is online and has an address),
--      live_id() (the stored Live ID or nil), log(level, fmt, ...)
-- The driver calls received(bytes) with each datagram from the console.
local Pr = {}
Pr.__index = Pr

Pr.TRIES = 3
Pr.GAP = 0.5

-- The Discovery Request: header (type 0xDD00, payload length, version 0), then flags (uint32 0),
-- client type (uint16 8, Windows desktop), minimum and maximum version (uint16 0 and 2): the
-- OpenXbox layout, as tools/discover.py sends it.
function Pr.request()
	local payload = string.char(0, 0, 0, 0, 0, 8, 0, 0, 0, 2)
	return string.char(0xDD, 0x00, 0, #payload, 0, 0) .. payload
end

-- A Discovery Response naming this console (its certificate CN is the Live ID in ASCII).
function Pr.is_answer(data, live_id)
	return type(data) == "string" and #data > 6 and data:byte(1) == 0xDD and data:byte(2) == 0x01
		and live_id ~= nil and data:find(live_id, 1, true) ~= nil
end

-- The console's identity in a Discovery Response (docs/discovery-design.md section 3.1): its Live
-- ID (the certificate's last commonName, 16 hex digits, upper case) and its name (the console's own,
-- shown to the dealer only). nil for anything else. Never raises: the datagram is unauthenticated.
-- Layout as tools/discover.py parses it: header (6), flags (4), client type (2), name and uuid as
-- SmartGlass strings (uint16 length, bytes, NUL), last error (4), uint16 certificate length, DER.
function Pr.identity(data)
	if type(data) ~= "string" or #data < 16 or #data > 2048 or data:byte(1) ~= 0xDD or data:byte(2) ~= 0x01 then
		return nil
	end
	local function u16(at) local a, b = data:byte(at, at + 1) return a and b and a * 256 + b or nil end
	local off = 13
	local nlen = u16(off)
	if not nlen or off + 2 + nlen > #data then return nil end
	local name = data:sub(off + 2, off + 1 + nlen)
	off = off + 2 + nlen + 1
	local ulen = u16(off)
	if not ulen then return nil end
	off = off + 2 + ulen + 1 + 4
	local clen = u16(off)
	if not clen or off + 1 + clen > #data then return nil end
	local der = data:sub(off + 2, off + 1 + clen)
	local cn, i = nil, 1
	while true do
		local j = der:find("\6\3\85\4\3", i, true) -- OID 2.5.4.3, commonName
		if not j then break end
		local tag, n = der:byte(j + 5, j + 6)
		if (tag == 0x0C or tag == 0x13 or tag == 0x16) and n and n < 0x80 then cn = der:sub(j + 7, j + 6 + n) end
		i = j + 5
	end
	if not cn then return nil end
	cn = cn:upper()
	if #cn ~= 16 or not cn:match("^%x+$") then return nil end
	name = name:gsub("[%z\1-\31\127]", "")
	return cn, name:sub(1, 64)
end

function Pr.new(env)
	return setmetatable({ env = env, state = nil, checking = nil, gen = 0 }, Pr)
end

local function finish(self, c, state)
	if self.checking ~= c then return end
	self.checking = nil
	if c.cancel then c.cancel() c.cancel = nil end
	self.state = state
	self.at = self.env.now()
	for _, cb in ipairs(c.cbs) do cb(state) end
	-- monitor.lua sees every result, after the callers
	if self.listener then self.listener(state) end
end

-- Start a check; cb(state) with "awake" or "asleep". A check already running takes the new
-- callback too (one probe series at a time).
function Pr:check(cb)
	if self.checking then
		self.checking.cbs[#self.checking.cbs + 1] = cb
		return
	end
	self.gen = self.gen + 1
	local c = { gen = self.gen, tries = 0, cbs = { cb } }
	self.checking = c
	if not self.env.live_id() or not self.env.ready() then return finish(self, c, "unknown") end
	self:probe(c)
end

function Pr:probe(c)
	c.tries = c.tries + 1
	self.env.send(Pr.request())
	c.cancel = self.env.after(Pr.GAP, function()
		c.cancel = nil
		if self.checking ~= c then return end
		if c.tries >= Pr.TRIES then return finish(self, c, "asleep") end
		self:probe(c)
	end)
end

-- A datagram from the console.
function Pr:received(data)
	local c = self.checking
	if Pr.is_answer(data, self.env.live_id()) then
		if c then
			finish(self, c, "awake")
		else
			self.state, self.at = "awake", self.env.now() -- a late answer still says awake
		end
	elseif type(data) == "string" and #data > 6 and data:byte(1) == 0xDD and data:byte(2) == 0x01 then
		self.env.log("warn",
			"a console answered at this address with another Live ID: check the IP Address and Live ID properties")
		if c then finish(self, c, "mismatch") end
	end
end

return Pr
