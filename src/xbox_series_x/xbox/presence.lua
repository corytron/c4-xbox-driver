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
