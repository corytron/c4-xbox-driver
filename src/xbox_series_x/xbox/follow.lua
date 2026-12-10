-- Following the console on the network (docs/discovery-design.md sections 3.2 and 3.3, #17): fills
-- an empty Live ID and IP Address from what the finder finds, moves IP Address when the console
-- turns up at another address, and tells the monitor whether a silence at the stored address is a
-- sleep or a move. It never adopts a Live ID other than the stored one, and never changes a Live ID
-- the dealer typed.
--
--   local fw = Follow.new(env, finder)
--   fw:start()            OnDriverLateInit: searches at once when Live ID or IP Address is empty,
--                         then every IDLE_SEARCH s while either stays empty
--   fw:confirm(cb)        before the monitor reports a sleep: cb(true) when the stored Live ID
--                         answered the broadcast (awake elsewhere: not a sleep; the address is
--                         then looked up), cb(false) otherwise (a sleep)
--   fw:check(why)         the monitor's hook while the console is asleep, lost or mismatched: at
--                         most once per MOVED_CHECK s, the broadcast; the stored Live ID awake
--                         means it moved, so its address is looked up
--   fw:find(why)          one address lookup (SSDP, then each candidate's own answer), at most
--                         once per FIND_GAP s; applies the result
--   fw:stop()
--
-- env: now(), after(sec, fn) -> cancel(), log(level, fmt, ...),
--      live_id() -> stored Live ID or nil, ip() -> stored IP Address or nil,
--      claimed() -> set of Live IDs other devices of this driver hold (optional),
--      set_live_id(id), set_ip(ip) (write the property; the driver's OnPropertyChanged reacts as to
--      a typed value), status(text) (the Console Search row), moved() (the monitor keeps its state
--      across the reconnection)
local Fw = {}
Fw.__index = Fw

Fw.IDLE_SEARCH = 60
Fw.MOVED_CHECK = 15
Fw.FIND_GAP = 30
Fw.RETRY_GAP = 5 -- after a lookup that did not find the stored Live ID (simulation, #17)

function Fw.new(env, finder)
	return setmetatable({ env = env, finder = finder, last_check = nil, last_find = nil }, Fw)
end

local function stamp(self)
	local t = self.env.now()
	return os.date("%H:%M", math.floor(t))
end

local function say(self, text)
	self.env.status(stamp(self) .. " " .. text)
end

local function describe(list)
	local parts = {}
	for _, c in ipairs(list) do
		parts[#parts + 1] = (c.name ~= "" and c.name or "Xbox") .. " " .. c.live_id
	end
	return table.concat(parts, ", ")
end

-- Apply one lookup's result (design section 3.2).
function Fw:apply(list)
	local want, ip = self.env.live_id(), self.env.ip()
	if not want then
		local claimed = self.env.claimed and self.env.claimed() or {}
		local free, taken = {}, {}
		for _, c in ipairs(list) do
			if claimed[c.live_id] then taken[#taken + 1] = c else free[#free + 1] = c end
		end
		list = free
		if #list == 0 and #taken > 0 then
			return say(self, "found only consoles other devices of this driver use (" .. describe(taken)
				.. "); turn this room's console on, or type its Live ID")
		end
		if #list == 1 then
			local c = list[1]
			self.env.log("info", "follow: one console found, %s at %s: Live ID and IP Address filled", c.name, c.ip)
			self.env.set_live_id(c.live_id)
			if c.ip ~= ip then self.env.set_ip(c.ip) end
			return say(self, "found " .. c.name .. " at " .. c.ip)
		elseif #list > 1 then
			return say(self, #list .. " consoles: " .. describe(list) .. ". Type the Live ID of this room's console")
		end
		return say(self, "no console answered; it may be asleep (the search repeats every minute)")
	end
	for _, c in ipairs(list) do
		if c.live_id == want then
			if c.ip == ip then return say(self, "found " .. c.name .. " at " .. c.ip) end
			self.env.log("info", "follow: the console moved from %s to %s", tostring(ip), c.ip)
			self.env.moved()
			self.env.set_ip(c.ip)
			return say(self, "found " .. c.name .. " at " .. c.ip .. (ip and (" (was " .. ip .. ")") or ""))
		end
	end
	if #list > 0 then
		return say(self, "found only other consoles (" .. describe(list) .. "); this room's is not awake")
	end
	say(self, "the console did not answer a search; it may be asleep")
end

function Fw:find(why)
	local now = self.env.now()
	local gap = self.last_found and Fw.FIND_GAP or Fw.RETRY_GAP
	if self.finding or (self.last_find and now - self.last_find < gap) then return end
	self.finding, self.last_find = true, now
	self.env.log("debug", "follow: looking for the console's address (%s)", why)
	self.finder:locate(function(list)
		self.finding = false
		if self.stopped then return end
		local want = self.env.live_id()
		self.last_found = false
		for _, c in ipairs(list) do if not want or c.live_id == want then self.last_found = true end end
		self:apply(list)
	end)
end

function Fw:confirm(cb)
	local want = self.env.live_id()
	if not want then return cb(false) end
	self.finder:where(function(list)
		if self.stopped then return cb(false) end
		for _, c in ipairs(list) do
			if c.live_id == want then
				self.env.log("info", "follow: silent at its address but awake on the network: not a sleep")
				self:find("awake elsewhere")
				return cb(true)
			end
		end
		cb(false)
	end)
end

function Fw:check(why)
	local now = self.env.now()
	if self.stopped or (self.last_check and now - self.last_check < Fw.MOVED_CHECK) then return end
	-- "unknown" with both set means the link to the address is not up yet (start, reconnect): no
	-- sign of a move (#25: a search ran at every start).
	if why == "unknown" and self.env.live_id() and self.env.ip() then return end
	self.last_check = now
	local want = self.env.live_id()
	if not want or not self.env.ip() then return self:find("Live ID or IP Address empty") end
	self.finder:where(function(list)
		if self.stopped then return end
		for _, c in ipairs(list) do
			if c.live_id == want then return self:find("awake, not at its address") end
		end
	end)
end

function Fw:start()
	if self.env.live_id() and self.env.ip() then return end
	self:find("start")
	local function again()
		self.idle = nil
		if self.stopped or (self.env.live_id() and self.env.ip()) then return end
		self:find("still empty")
		self.idle = self.env.after(Fw.IDLE_SEARCH, again)
	end
	self.idle = self.env.after(Fw.IDLE_SEARCH, again)
end

function Fw:stop()
	self.stopped = true
	if self.idle then self.idle() self.idle = nil end
end

return Fw
