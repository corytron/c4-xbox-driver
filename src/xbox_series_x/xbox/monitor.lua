-- Watches the console on the LAN all the time and tells the room logic (room.lua) what it sees:
-- the console woke (someone pressed the Xbox button) or went to sleep (power menu, idle timer).
-- Owner, 2026-12-08: a controller wake turns the room on to the Xbox, switching from another
-- source; a sleep turns off any room still on the Xbox (power-design.md section 12).
--
-- It runs presence.lua's checks in a loop: ASLEEP_GAP seconds between checks while the console
-- is asleep or unknown (a wake is seen within about ASLEEP_GAP + 1.5 s), AWAKE_GAP while awake.
-- An answer is never false, so one "awake" is believed. A sleep is believed only after
-- SLEEP_CONFIRM "asleep" checks in a row (each is 3 silent probes over 1.5 s): one lost probe in
-- ~600 on this LAN (2026-12-08 soak), so a false sleep, which would turn a room off mid-game,
-- needs six losses in a row. power.lua's own checks (its gate and watch) count too.
--
-- report(state, origin) is room.lua's on_power: state "awake" | "asleep", origin "push"; and
-- (nil, "lost") when no check is possible (no IP Address, UDP link down, another console
-- answering), so the room shows Unknown and acts on nothing until the next reading, which
-- room.lua takes as a fresh baseline (G1).
--
-- env: after(sec, fn) -> cancel(), log(level, fmt, ...). presence: presence.lua instance.
-- monitor.follow (optional, follow.lua): confirms a sleep and looks for a moved console (#17).
local M = {}
M.__index = M

M.ASLEEP_GAP = 1
M.AWAKE_GAP = 4
M.SLEEP_CONFIRM = 2

function M.new(env, presence, report)
	local self = setmetatable({ env = env, presence = presence, report = report }, M)
	self.state = nil      -- what was last reported: "awake", "asleep", "lost" or nil
	self.asleep_run = 0   -- "asleep" results in a row since the last "awake"
	presence.listener = function(st) self:result(st) end
	return self
end

function M:start()
	if self.running then return end
	self.running = true
	self:tick()
end

function M:stop()
	self.running = false
	if self.cancel then self.cancel() self.cancel = nil end
end

function M:tick()
	self.cancel = nil
	if not self.running then return end
	self.presence:check(function(st)
		if not self.running then return end
		-- (this runs before result() sees st: self.state is still the previous one)
		local gap = st == "awake" and M.AWAKE_GAP or M.ASLEEP_GAP
		-- a sleep not yet confirmed is checked again at once
		if st == "asleep" and self.state == "awake" and self.asleep_run + 1 < M.SLEEP_CONFIRM then gap = 0 end
		if self.cancel then self.cancel() end
		self.cancel = self.env.after(gap, function() self:tick() end)
	end)
end

-- The console moved (follow.lua writes the new address): the reconnection's "unknown" results are
-- not a loss, so the state is kept until a real reading at the new address, at most MOVE_HOLD of
-- them (docs/discovery-design.md section 3.3).
M.MOVE_HOLD = 10
function M:moved()
	self.hold = M.MOVE_HOLD
end

-- Every presence result, this loop's or power.lua's.
function M:result(st)
	if st == "awake" then
		self.asleep_run, self.hold = 0, nil
		return self:tell("awake")
	end
	if st == "asleep" then
		self.hold = nil
		self.asleep_run = self.asleep_run + 1
		if self.follow then self.follow:check() end
		if self.state == "awake" and self.asleep_run < M.SLEEP_CONFIRM then return end
		-- After "lost" too: a console that moved while the link was down reads as asleep at its old
		-- address (simulation, seed 1 trial 340268: a false room off).
		if self.state ~= "asleep" and self.follow then
			-- A silence at the stored address is a sleep only if the console is silent everywhere: a
			-- console that changed address while awake answers the broadcast (section 3.3).
			if self.confirming then return end
			-- Two searches: one can miss a moved console on a lossy network (simulation trials
			-- 1005629, 6262144: a false room off), as for a failed room wake (driver.lua).
			self.confirming = true
			local follow = self.follow
			return follow:confirm(function(first)
				if first then
					self.confirming = false
					self.asleep_run = 0
					return
				end
				follow:confirm(function(elsewhere)
					self.confirming = false
					if elsewhere then
						self.asleep_run = 0
						return
					end
					if self.state ~= "asleep" and (self.state ~= "awake" or self.asleep_run >= M.SLEEP_CONFIRM) then
						self:tell("asleep")
					end
				end)
			end)
		end
		return self:tell("asleep")
	end
	-- unknown or mismatch
	self.asleep_run = 0
	if self.hold and self.hold > 0 and st == "unknown" then
		self.hold = self.hold - 1
		return
	end
	self.hold = nil
	if self.follow then
		if st == "mismatch" then self.follow:find("another console at the address") else self.follow:check("unknown") end
	end
	self:tell("lost")
end

function M:tell(state)
	if state == self.state then return end
	self.state = state
	self.env.log("info", "monitor: console %s", state)
	if state == "lost" then return self.report(nil, "lost") end
	self.report(state, "push")
end

return M
