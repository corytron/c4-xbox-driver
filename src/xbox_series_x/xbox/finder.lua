-- Finding consoles on the controller's network (docs/discovery-design.md section 3.1, #17). Local
-- only. Two searches, one at a time (a second request waits for the first to end):
--
--   finder:where(done)   one SmartGlass Discovery Request to 255.255.255.255:5050, then
--                        BROADCAST_WAIT s of answers: done({ { live_id, name } }), every awake
--                        console that answered, once per Live ID. The answers carry no address
--                        (OS 3.x does not say who sent a datagram).
--   finder:locate(done)  one SSDP M-SEARCH for DIAL servers to 239.255.255.250:1900, SSDP_WAIT s of
--                        answers, the address of each from its LOCATION header; then a unicast
--                        Discovery Request to each (binding 6003 pointed at it): done({ { ip,
--                        live_id, name } }), the addresses whose own answer named a console.
--                        An address that answered SSDP but not SmartGlass is skipped for
--                        NOT_CONSOLE_TTL s.
--
-- The finder decides nothing (follow.lua does) and every done runs from a timer.
--
-- env: now(), after(sec, fn) -> cancel(), log(level, fmt, ...),
--      net = { create(binding, address), connect(binding, port), send(binding, port, data),
--              disconnect(binding, port) } (C4:CreateNetworkConnection, NetConnect "UDP",
--              SendToNetwork, NetDisconnect: the pattern driver.lua uses for 6001).
-- The driver hands finder:status(binding, status) and finder:received(binding, data) everything
-- for the finder's bindings (each returns true for them).
local Presence = require("xbox.presence")

local F = {}
F.__index = F

F.SSDP = 6002
F.PROBE = 6003
F.BROADCAST = "255.255.255.255"
F.GROUP = "239.255.255.250"
F.SG_PORT = 5050
F.SSDP_PORT = 1900
F.BROADCAST_WAIT = 1
F.SSDP_WAIT = 2
F.CONNECT_WAIT = 1.5
F.PROBE_GAP = 0.5
F.PROBE_TRIES = 3
F.BROADCAST_TRIES = 3 -- one lost datagram must not read as "asleep everywhere" (simulation, #17)
F.NOT_CONSOLE_STRIKES = 2 -- searches in a row without a SmartGlass answer before an address is skipped
F.MAX_CANDIDATES = 16
F.NOT_CONSOLE_TTL = 600
F.ST = "urn:dial-multiscreen-org:service:dial:1"

function F.msearch()
	return "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 1\r\nST: "
		.. F.ST .. "\r\n\r\n"
end

-- An address a console on the controller's LAN can have: RFC 1918 or link-local IPv4.
function F.usable(ip)
	if type(ip) ~= "string" then return false end
	local a, b, c, d = ip:match("^(%d+)%.(%d+)%.(%d+)%.(%d+)$")
	a, b, c, d = tonumber(a), tonumber(b), tonumber(c), tonumber(d)
	if not (a and b and c and d) or a > 255 or b > 255 or c > 255 or d > 255 or d == 0 or d == 255 then
		return false
	end
	return a == 10 or (a == 172 and b >= 16 and b <= 31) or (a == 192 and b == 168) or (a == 169 and b == 254)
end

-- The address in an SSDP answer's LOCATION header (http://<ipv4>[:port]/...), or nil.
function F.location_ip(data)
	if type(data) ~= "string" or #data > 4096 or not data:match("^HTTP/1%.[01] 200") then return nil end
	for line in data:gmatch("[^\r\n]+") do
		local value = line:match("^[Ll][Oo][Cc][Aa][Tt][Ii][Oo][Nn]%s*:%s*(%S+)")
		if value then
			local ip = value:match("^[Hh][Tt][Tt][Pp][Ss]?://(%d+%.%d+%.%d+%.%d+)[:/]")
			return F.usable(ip) and ip or nil
		end
	end
	return nil
end

function F.new(env)
	return setmetatable({ env = env, conn = {}, queue = {}, job = nil, not_console = {} }, F)
end

-- Point a binding at an address and call cb() once it is ONLINE, or after CONNECT_WAIT s without
-- it: a UDP binding to a multicast or broadcast address may never report ONLINE, and the Hue
-- driver's multicast query, sent regardless, got its answers on a controller. Already there and
-- online: at once.
function F:open(binding, address, port, cb)
	local c = self.conn[binding]
	if c and c.address == address and c.online then return cb(true) end
	if c and c.address then pcall(self.env.net.disconnect, binding, c.port) end
	c = { address = address, port = port, online = false }
	self.conn[binding] = c
	c.waiting = cb
	c.cancel = self.env.after(F.CONNECT_WAIT, function()
		c.cancel = nil
		local w = c.waiting
		c.waiting = nil
		if w then
			self.env.log("debug", "finder: binding %d to %s not ONLINE after %.1f s, sending anyway",
				binding, address, F.CONNECT_WAIT)
			w(true)
		end
	end)
	self.env.net.create(binding, address)
	self.env.net.connect(binding, port)
end

function F:status(binding, status)
	local c = self.conn[binding]
	if binding ~= F.SSDP and binding ~= F.PROBE then return false end
	if not c then return true end
	c.online = status == "ONLINE"
	if c.online and c.waiting then
		local w = c.waiting
		c.waiting = nil
		if c.cancel then c.cancel() c.cancel = nil end
		w(true)
	end
	return true
end

function F:send(binding, data)
	local c = self.conn[binding]
	self.env.net.send(binding, c.port, data)
end

function F:received(binding, data)
	if binding ~= F.SSDP and binding ~= F.PROBE then return false end
	local job = self.job
	if not job then return true end
	if binding == F.SSDP and job.kind == "locate" and job.collecting then
		local ip = F.location_ip(data)
		if ip and not job.seen[ip] and #job.candidates < F.MAX_CANDIDATES then
			job.seen[ip] = true
			job.candidates[#job.candidates + 1] = ip
		end
	elseif binding == F.PROBE then
		local id, name = Presence.identity(data)
		if id and job.kind == "where" and job.collecting and not job.ids[id] then
			job.ids[id] = true
			job.found[#job.found + 1] = { live_id = id, name = name }
		elseif id and job.kind == "locate" and job.probing and not job.probing.answer then
			job.probing.answer = { ip = job.probing.ip, live_id = id, name = name }
		end
	end
	return true
end

function F:busy() return self.job ~= nil end

-- The driver is going away: drop the bindings it opened and every queued search.
function F:close()
	for binding, c in pairs(self.conn) do
		if c.cancel then c.cancel() end
		pcall(self.env.net.disconnect, binding, c.port)
	end
	self.conn, self.queue, self.job = {}, {}, nil
end

local function run_next(self)
	if self.job or #self.queue == 0 then return end
	local job = table.remove(self.queue, 1)
	self.job = job
	job.start(self, job)
end

local function finish(self, job, result)
	if self.job ~= job then return end
	self.job = nil
	-- done from a timer, never inside the caller or a Director callback
	self.env.after(0, function()
		for _, cb in ipairs(job.cbs) do cb(result) end
		run_next(self)
	end)
end

local function enqueue(self, kind, done, start)
	for _, j in ipairs(self.queue) do
		if j.kind == kind then
			j.cbs[#j.cbs + 1] = done
			return
		end
	end
	if self.job and self.job.kind == kind then
		self.job.cbs[#self.job.cbs + 1] = done
		return
	end
	self.queue[#self.queue + 1] = { kind = kind, cbs = { done }, start = start }
	run_next(self)
end

local function start_where(self, job)
	job.found, job.ids = {}, {}
	self:open(F.PROBE, F.BROADCAST, F.SG_PORT, function(ok)
		if not ok then
			self.env.log("debug", "finder: the broadcast connection did not come online")
			return finish(self, job, {})
		end
		job.collecting = true
		for k = 0, F.BROADCAST_TRIES - 1 do
			self.env.after(k * F.BROADCAST_WAIT / F.BROADCAST_TRIES, function()
				if job.collecting then self:send(F.PROBE, Presence.request()) end
			end)
		end
		self.env.after(F.BROADCAST_WAIT, function()
			job.collecting = false
			finish(self, job, job.found)
		end)
	end)
end

function F:where(done) enqueue(self, "where", done, start_where) end

local function probe_candidates(self, job, i)
	local now = self.env.now()
	local function skipped(ip) local nc = self.not_console[ip] return nc and (nc.till or 0) > now end
	while job.candidates[i] and skipped(job.candidates[i]) do i = i + 1 end
	local ip = job.candidates[i]
	if not ip then
		job.probing = nil
		return finish(self, job, job.answers)
	end
	local p = { ip = ip, tries = 0 }
	job.probing = p
	self:open(F.PROBE, ip, F.SG_PORT, function(ok)
		if not ok then return probe_candidates(self, job, i + 1) end
		local function try()
			if p.answer then
				self.not_console[ip] = nil
				job.answers[#job.answers + 1] = p.answer
				return probe_candidates(self, job, i + 1)
			end
			if p.tries >= F.PROBE_TRIES then
				-- Skipped only after NOT_CONSOLE_STRIKES searches in a row: lost probes to a console that
				-- just moved must not hide it for NOT_CONSOLE_TTL s (simulation, #17).
				local nc = self.not_console[ip] or { strikes = 0 }
				nc.strikes = nc.strikes + 1
				if nc.strikes >= F.NOT_CONSOLE_STRIKES then nc.till = self.env.now() + F.NOT_CONSOLE_TTL end
				self.not_console[ip] = nc
				return probe_candidates(self, job, i + 1)
			end
			p.tries = p.tries + 1
			self:send(F.PROBE, Presence.request())
			self.env.after(F.PROBE_GAP, try)
		end
		try()
	end)
end

local function start_locate(self, job)
	job.candidates, job.seen, job.answers = {}, {}, {}
	self:open(F.SSDP, F.GROUP, F.SSDP_PORT, function(ok)
		if not ok then
			self.env.log("debug", "finder: the SSDP connection did not come online")
			return finish(self, job, {})
		end
		job.collecting = true
		self:send(F.SSDP, F.msearch())
		self.env.after(F.SSDP_WAIT, function()
			job.collecting = false
			self.env.log("debug", "finder: %d DIAL server(s) answered", #job.candidates)
			probe_candidates(self, job, 1)
		end)
	end)
end

function F:locate(done) enqueue(self, "locate", done, start_locate) end

return F
