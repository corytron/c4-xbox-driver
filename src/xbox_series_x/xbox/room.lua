-- VENDORED from ~/projects/c4-appletv-companion src/appletv_companion/atv/room.lua at 4f065da
-- (deployed in the house as Apple TV companion v1.1 build 87). Only the words "Apple TV" were
-- changed to "Xbox"; the logic is untouched, so the Apple TV's specs, hardware tests and roomsim
-- results carry over. Section and row ids (EC4, ECA, Q8 ...) refer to that repository's docs.
-- The Xbox driver feeds it from xbox/monitor.lua (LAN presence) with Wake On Room Select and
-- Sleep At Room Off off (power.lua owns those) and Sleep After AirPlay 0 (docs/power-design.md
-- section 12). To update: copy again, rerun the word change, rerun the specs.
-- Two Xbox-only changes, both marked "XBOX:" (gpu-toolkit xboxroom, 2026-12-08): own_command(),
-- so power.lua's WakeUp/TurnOff count as this driver's own (another room's WakeUp is not a
-- controller wake), and a sleep this driver asked for leaves a room that is back on the Xbox on.
-- The room logic of the Xbox companion (#2): docs/v1-design.md §1 item 4
-- and §3.5, under the owner's decisions of docs/design.md §4 (Q8 to Q16) and
-- the rows of docs/edge-cases-control4.md (EC4) and
-- docs/edge-cases-appletv.md (ECA) that apply to one room per driver (Q3).
-- A pure state machine: no globals, no C4; everything it does goes through
-- what it is given.
--
--   local r = room.new{ actions = {...}, timers = {...}, clock = fn, log = log }
--
-- Inputs:
--   r:on_power(state, origin)  state "asleep" | "awake" | "screensaver" |
--                     "idle" | "unknown" (companion.lua's names; case is
--                     ignored). origin:
--                       "first"      the first reading after a connect at
--                                    driver start (or after pairing): a
--                                    baseline, nothing is done (G1, L2)
--                       "reconnect"  the first reading after a reconnect of
--                                    the same running driver (N10, L4)
--                       "push"       a state the box pushed
--                       "early"      an early sign of a wake (state "awake"):
--                                    an event the box pushes about 4 s
--                                    before its Awake (atv/app.lua routes
--                                    SupportedActions and TopShelfItems
--                                    here while the box is asleep). It
--                                    changes no power state, variable or
--                                    event; it may turn the room on (the
--                                    Wake rule below)
--                       "lost"       the connection dropped (state ignored):
--                                    power shows Unknown (F3)
--                     A "push" while no connection is known counts as the
--                     first reading of a new one, and a reading of
--                     "unknown" leaves the connection waiting for its first
--                     known state, which is then that reading (G1).
--                     → true, or nil and a reason for an unknown origin.
--   r:on_room_variable(var, value)  a value of the room's variable `var`
--                     (its id 1000, 1010, 1026, 1027, 1030 or its name);
--                     → true when the variable is one this module reads.
--                     The first value of 1000 is a baseline (EC4 §1.3).
--   r:on_box_event(name)  any other event the box pushes (atv/app.lua passes
--                     NowPlayingInfo, SupportedActions, _iMC,
--                     MediaControlStatus, PushSiriRemoteInfo): the moments
--                     the AirPlay rule looks (#68)
--   r:on_airplay(state)  the answer to check_airplay: "session" (the box's
--                     AirPlay record shows a session), "none", or anything
--                     else for no answer (ignored)
--   r:on_settings(t)  merges the settings `t` holds (keys below, or the
--                     Composer property names); a value that does not parse
--                     keeps the previous one.
--   r:snapshot()      a copy of the state, for Status rows and the specs
--                     (power, connected, selected, on_atv, the settings,
--                     pending = { hold, room_off, box_sleep, verify, confirm },
--                     wake_cause "control4" | "other" of the last pushed
--                     wake, wake_wanted, paused_ms, unknown_pushes, ...)
--   r:stop()          every pending action dropped (said in Last Action when
--                     there was one, L3); later input is ignored
--
-- Settings (defaults are v1-design §4's):
--   automation           Room Automation, default false (Off): with it Off
--                        nothing is sent, events and variables still fire
--                        (EC4 D1, §5 rule 11)
--   switch_from_other    Switch From Another Source, default false (Q8)
--   room_off_delay_s     Room Off Delay (s), 0 to 300, default 2 (Q9; owner,
--                        2026-12-04: 2 s, was 5)
--   sleep_at_room_off    Sleep At Room Off, default true (Q10)
--   wake_on_room_select  Wake On Room Select, default true (Q13)
--   sleep_after_airplay_s  Sleep After AirPlay (s), 0 to 300, default 20
--                        (#68, owner 2026-12-08); 0 turns the rule off
--   proxy_id             the stock Xbox's media_player proxy id, the value
--                        variable 1000 holds while the room is on it; 0 or
--                        false for none (then nothing acts: L5, L6)
--   room_id              the room's id; 0 or false for none. A change starts
--                        the room's state again from a baseline (L9)
--
-- Outputs, through `actions` (each optional, each called under pcall):
--   select_room()     SELECT_VIDEO_DEVICE {deviceid = proxy} to the room
--   room_off()        ROOM_OFF to the room
--   sleep_box()       Companion HID Sleep
--   wake_box()        Companion HID Wake
--   check_airplay()   ask the network once for the box's AirPlay record;
--                     the answer comes back through r:on_airplay (#68)
--   fire_event(name)  one of room.EVENTS
--   set_variable(name, value)  POWER_STATE ("ASLEEP", "AWAKE",
--                     "SCREENSAVER", "IDLE", "UNKNOWN") and AWAKE ("1" or
--                     "0"), only when the value changes
--   last_action(text) one undated line, what was or was not done and why
--                     (the driver adds the date)
-- `timers.after(ms, fn) → handle` arms a one-shot timer; `timers.cancel(handle)`
-- cancels it (or, without it, handle:cancel() or handle:Cancel()). Every
-- callback also checks it is still the one armed, so a late one returns.
-- `clock()` → milliseconds, monotonic. `log` (optional): debug, info, warn.
--
-- The rules (row ids of EC4 and ECA):
--   Wake (a pushed Off → On, G2): the event "Xbox Woke" fires. The room
--     is turned on only if the wake is not Control4's (C3: within
--     C4_WAKE_WINDOW_MS after the room selected the Xbox; G5: after this
--     driver's own wake or sleep), not within ROOM_OFF_QUIET_MS after a
--     Room Off (whatever the room was on, but not this driver's own) or the
--     room leaving the Xbox (C4: a person's Room Off wins), not within
--     CONNECT_QUIET_MS after a connect (G4), and the room is off (R1), or on
--     another source with Switch From Another Source = Yes and no media
--     scene (R2, R7); never when it is already on the Xbox (R3). Linked
--     rooms are acted on anyway (Q15, R6). The select goes at once
--     (WAKE_HOLD_MS is 0, below); with a hold, a sleep or any change of the
--     room meanwhile cancels it (S5, F1, C7).
--   Early wake (#19, owner 2026-12-04: the room came on too late): the box
--     pushes SupportedActions about 4 s before its Awake at a remote wake
--     (the house, tvOS 27.2.1: 16:07:10.676 → 16:07:14.589, 15:59:37.337 →
--     15:59:41.346). An "early" sign while the box is asleep, at least
--     EARLY_WAKE_MIN_ASLEEP_MS after it fell asleep (a sleep's own burst
--     comes ~1 s before and ~15 ms after its Asleep), turns the room on at
--     once under the same guards as a pushed wake (never on a first reading,
--     never a wake of Control4's, the quiet windows, Room Automation, R1 to
--     R7). Xbox Woke, POWER_STATE and AWAKE still wait for the real
--     push: they report what the box reports, and programming keyed on them
--     keeps one event per wake. One automatic room-on per wake: an Awake
--     within C4_WAKE_WINDOW_MS of an early sign that acted is that sign's
--     wake and selects nothing again (EC4 §2.3); a later one is a new wake.
--     One early sign acts per sleep: after one that no Awake followed, the
--     box's events are not taken for a wake again until it next falls
--     asleep (no flapping room). If no Awake comes within EARLY_WAKE_CONFIRM_MS,
--     the box is still known asleep, the room is still on the Xbox and
--     no one changed the room since, the room is turned off again (Last
--     Action says why); any change of the room by someone else, a lost
--     connection or Room Automation Off ends that check and leaves the room
--     as it is. An early sign while a room off after a sleep is pending
--     (a Room Off Delay longer than EARLY_WAKE_MIN_ASLEEP_MS) holds the
--     room on the same way (S3), and the check turns it off if no Awake
--     comes.
--   Sleep (a pushed On → Off): the event "Xbox Slept" fires. If the room
--     is on the Xbox, it is turned off after Room Off Delay, only if the
--     box is still asleep and the room still on the Xbox then (S1, S4,
--     Q9); a wake inside the delay cancels it (S3); a room on another source
--     is left alone (S2).
--   Room Off (variable 1000 from the Xbox to 0, not this driver's): with
--     Sleep At Room Off, an awake box is put to sleep after SLEEP_GUARD_MS if
--     the room does not use it again by then (C1, Q10); a switch to another
--     source does not sleep it (Q10b).
--   The room selects the Xbox (1000 to the proxy, not this driver's):
--     with Wake On Room Select, an asleep box is woken, and that wake is
--     marked as this driver's (C2, G5). A selection that cannot be sent at
--     once (no connection, no known state yet, or this driver's sleep still
--     landing) is kept for C4_WAKE_WINDOW_MS and sent at the next reading
--     that shows the box asleep, while the room still uses it (N4); it also
--     takes the place of the room off such a reading would start. A pending
--     box sleep is dropped (the person's selection wins).
--   Across a reconnect (N10): asleep after awake is believed (the event
--     fires and the room off runs with its full delay); awake after asleep
--     turns nothing on and fires nothing; the first reading at start acts on
--     nothing at all (G1, L2).
--   Never repeat a command (EC4 §2.3, C5): a select or Room Off is sent only
--     when the room is not already in that state, and is verified within
--     VERIFY_MS (the events "Turned Room On" and "Turned Room Off" fire on
--     that confirmation; a miss is said in Last Action, L10); a box command
--     is not sent again while the previous one has not shown in the box's
--     state within C4_WAKE_WINDOW_MS.
--   At most CAP_ACTIONS automatic room commands in CAP_WINDOW_MS, then room
--     commands pause for CAP_PAUSE_MS (EC4 F2).
--   Sleep After AirPlay (#68, docs/cast-end-design.md §3): a pushed wake
--     that is not Control4's and had no PushSiriRemoteInfo within
--     C4_WAKE_WINDOW_MS before it starts "woke"; box events then ask a
--     check of the box's AirPlay record (one at a time, CAST_CHECK_DELAY_MS
--     after the event). "session" within CAST_START_WINDOW_MS of the wake
--     makes it "casting"; in "casting", "none" makes it "ended" and arms the
--     wait (Sleep After AirPlay); in "ended", an event later than
--     CAST_END_BURST_MS after the end asks again: "session" is a new cast
--     (the wait dropped), "none" is something opened on the Xbox (the
--     wait dropped, the rule done). At the end of the wait an awake box is
--     put to sleep, and the sleep rule turns the room off. A remote
--     (PushSiriRemoteInfo), a sleep, a lost connection, a first or
--     reconnect reading, Room Automation Off or the setting at 0 end it.
--   Screensaver and idle count as on (Q11, P6, P7); an unknown pushed value
--     is ignored and the last state kept (G3, P8); a lost connection shows
--     Unknown, drops a pending select and keeps a room off already decided
--     on a pushed sleep (F3).

local num = require("common.num")

local room = {}

local R = {}
R.__index = R

-- EC4 §3's hold before a select on a pushed wake (#19: 0, act at once; it was
-- 1 s). It let a quick sleep cancel the select (S5, F1), but the box pushes
-- one clean edge per wake and per sleep (hardware T6), its Awake comes ~5 s
-- after the button so a sleep within 1 s of it is a person's new choice, and
-- that sleep still turns the room off after Room Off Delay. Kept as a
-- constant: a value above 0 arms the hold again.
room.WAKE_HOLD_MS = 0
room.EARLY_WAKE_MIN_ASLEEP_MS = 2000  -- #19: a sleep's own SupportedActions come within ~15 ms of its Asleep
room.EARLY_WAKE_CONFIRM_MS = 10000    -- #19: the Awake came 3.9 to 4.0 s after the sign (remote), ~3.8 s (our Wake)
room.C4_WAKE_WINDOW_MS = 20000   -- EC4 C3, ECA G5; our Wake is pushed ~5.2 s later, the stock Menu tap's ~6 s
room.ROOM_OFF_QUIET_MS = 20000   -- EC4 C4: no wake turns the room on this soon after a Room Off
room.CONNECT_QUIET_MS = 20000    -- ECA G4
room.VERIFY_MS = 5000            -- EC4 §2.3; the room followed within ~40 ms on the house (K2, K3)
room.SLEEP_GUARD_MS = 5000       -- EC4 C1: after a Room Off, before the box is put to sleep (owner, 2026-12-04: 5 s)
room.CAP_ACTIONS = 6             -- EC4 F2; owner 2026-12-08 (#52): 6 in 2 min, then 10 min (was 4 in 10, then 30)
room.CAP_WINDOW_MS = 120000
room.CAP_PAUSE_MS = 600000
room.WANT_WAKE_AFTER_SLEEP_MS = 2000  -- #52: our Sleep's Asleep lands ~0.2 s after it
room.ROOM_OFF_DELAY_DEFAULT_S = 2   -- owner Q9 (2026-12-04, #19: 2 s, was 5)
room.ROOM_OFF_DELAY_MAX_S = 300
room.SLEEP_AFTER_AIRPLAY_DEFAULT_S = 20  -- #68, owner 2026-12-08
room.SLEEP_AFTER_AIRPLAY_MAX_S = 300
room.CAST_START_WINDOW_MS = 60000   -- #68: a video cast's playback (and its AirPlay bit) came ~17 s after its wake
room.CAST_END_BURST_MS = 2000       -- #68: the end's own SupportedActions came within 0.6 s of it
room.CAST_CHECK_DELAY_MS = 2000     -- #68: the AirPlay record changed 1 to 3 s after the box's events
room.CAST_END_MEDIA_MS = 10000      -- #68 roomsim: an end comes with media events within this long
room.CAST_CHECK_TRIES = 3           -- #68: checks per burst while the answer may lag (2, 4, 6 s after it)
room.ID_MAX = 2147483647

room.EVENTS = {
	WOKE = "Xbox Woke",
	SLEPT = "Xbox Slept",
	ROOM_ON = "Turned Room On",
	ROOM_OFF = "Turned Room Off",
	PUT_TO_SLEEP = "Put Xbox To Sleep",
	WOKE_BOX = "Woke Xbox",
}

local CLASS = { asleep = "off", awake = "on", screensaver = "on", idle = "on" }

-- The room's variables this module reads [verified: API
-- 36_variable/_12-ListofRoomVariables.md for 1000; the house room, K1 in
-- docs/research/controller-probes-2026-12-04.md, for every id].
local VARS = {
	[1000] = "selected", CURRENT_SELECTED_DEVICE = "selected",
	[1010] = "room_power", POWER_STATE = "room_power",
	[1026] = "roomoff_linked", ROOMOFF_IS_LINKED = "roomoff_linked",
	[1027] = "selections_linked", SELECTIONS_LINKED = "selections_linked",
	[1030] = "media_scene", MEDIA_SCENE_ACTIVE = "media_scene",
}

-- Composer property names → setting keys.
local PROPERTY = {
	["Room Automation"] = "automation",
	["Switch From Another Source"] = "switch_from_other",
	["Room Off Delay (s)"] = "room_off_delay_s",
	["Sleep At Room Off"] = "sleep_at_room_off",
	["Wake On Room Select"] = "wake_on_room_select",
	["Sleep After AirPlay (s)"] = "sleep_after_airplay_s",
	["Room"] = "room_id",
}

local FLAG = { on = true, yes = true, ["1"] = true, ["true"] = true,
	off = false, no = false, ["0"] = false, ["false"] = false, [""] = false }

local function nop() end
local NOLOG = { debug = nop, info = nop, warn = nop }

-- A value from another driver or a property: a whole number 0..ID_MAX, else nil.
local function parse_id(value)
	if type(value) == "number" then
		if value ~= math.floor(value) then return nil end
		return num.within(value, 0, room.ID_MAX)
	end
	if type(value) ~= "string" or #value > 16 then return nil end
	local digits = value:match("^%s*(%d+)%s*$")
	return digits and num.within(tonumber(digits), 0, room.ID_MAX) or nil
end

-- true / false from a boolean, a number or a word; nil when unreadable.
local function parse_flag(value)
	if type(value) == "boolean" then return value end
	if type(value) == "number" then
		if num.finite(value) == nil then return nil end
		return value ~= 0
	end
	if type(value) ~= "string" or #value > 16 then return nil end
	return FLAG[value:match("^%s*(.-)%s*$"):lower()]
end

-- A device id setting: the id, false for none (false, 0 or an empty text),
-- nil when unreadable (the previous one is kept).
local function setting_id(value)
	if value == false then return false end
	if type(value) == "string" and value:match("^%s*$") then return false end
	local id = parse_id(value)
	if id == nil then return nil end
	return id > 0 and id or false
end

local function seconds(ms)
	return string.format("%d s", math.floor((ms or 0) / 1000 + 0.5))
end

-- Construction ---------------------------------------------------------------

function room.new(opts)
	opts = opts or {}
	assert(type(opts.clock) == "function", "room.new: clock is required")
	assert(type(opts.timers) == "table" and type(opts.timers.after) == "function", "room.new: timers.after is required")
	local self = setmetatable({}, R)
	self.a = opts.actions or {}
	self.t = opts.timers
	self.clock = opts.clock
	self.log = opts.log or NOLOG
	self.cfg = {
		automation = false,
		switch_from_other = false,
		room_off_delay_ms = room.ROOM_OFF_DELAY_DEFAULT_S * 1000,
		sleep_at_room_off = true,
		wake_on_room_select = true,
		sleep_after_airplay_ms = room.SLEEP_AFTER_AIRPLAY_DEFAULT_S * 1000,
		proxy_id = nil,
		room_id = nil,
	}
	self.power = "unknown"     -- what POWER_STATE shows
	self.known = nil           -- the last known class, "on" or "off", kept across a lost connection (N10)
	self.connected = false
	self.pending_origin = nil  -- "first" or "reconnect" until a connection's first known reading
	self.slots = {}            -- armed timers: hold, room_off, box_sleep, verify, confirm
	self.asleep_at = nil       -- when the box was last seen to fall asleep (the early sign's 2 s)
	self.early = nil           -- an early wake waiting for its Awake: { kept = true } when it held a room off
	self.early_spent = false   -- an early sign acted during this sleep: no other one acts in it
	self.early_at = nil        -- when one last acted: an Awake soon after is its wake (one room-on per wake)
	self.published = {}        -- the variables as last set
	self.actions_at = {}       -- times of automatic room commands (F2)
	self.unknown_pushes = 0
	self.cast = nil            -- #68: { phase = "woke" | "casting" | "ended", at, ended_at }
	self.remote_at = nil       -- #68: the last PushSiriRemoteInfo
	self:reset_room()
	return self
end

function R:reset_room()
	self.selected = nil
	self.room_power, self.roomoff_linked, self.selections_linked, self.media_scene = nil, nil, nil, nil
	self.atv_selected_at, self.quiet_at, self.quiet_why = nil, nil, nil
	self.want_wake_until = nil
end

-- Plumbing ---------------------------------------------------------------------

function R:now()
	return self.clock()
end

local function within(t, now, window)
	return t ~= nil and now - t >= 0 and now - t < window
end

-- Calls an action under pcall: true when it ran without raising (or does not exist: false).
function R:act(name, ...)
	local fn = self.a[name]
	if type(fn) ~= "function" then return false end
	local ok, err = pcall(fn, ...)
	if not ok then
		self.log.warn("room: action %s raised: %s", name, tostring(err))
	end
	return ok
end

function R:say(text)
	self.log.info("room: %s", text)
	self:act("last_action", text)
end

function R:fire(name)
	self:act("fire_event", name)
end

function R:publish(name, value)
	if self.published[name] == value then return end
	self.published[name] = value
	self:act("set_variable", name, value)
end

function R:set_power(state)
	self.power = state
	self:publish("POWER_STATE", state:upper())
	self:publish("AWAKE", CLASS[state] == "on" and "1" or "0")
end

-- The box's class now: "on", "off", or nil when not connected or not known.
function R:box()
	if not self.connected then return nil end
	return CLASS[self.power]
end

function R:arm(slot, ms, fn)
	self:disarm(slot)
	local entry = {}
	self.slots[slot] = entry
	entry.handle = self.t.after(ms, function()
		if self.stopped or self.slots[slot] ~= entry then return end
		self.slots[slot] = nil
		fn(self)
	end)
end

-- true when a timer was armed in `slot`.
function R:disarm(slot)
	local entry = self.slots[slot]
	if not entry then return false end
	self.slots[slot] = nil
	local h = entry.handle
	if type(self.t.cancel) == "function" then
		pcall(self.t.cancel, h)
	elseif type(h) == "table" then
		local cancel = h.cancel or h.Cancel
		if type(cancel) == "function" then pcall(cancel, h) end
	end
	return true
end

function R:on_atv()
	return self.cfg.proxy_id ~= nil and self.selected == self.cfg.proxy_id
end

function R:wake_wanted(now)
	return self.want_wake_until ~= nil and now < self.want_wake_until
end

-- Settings ---------------------------------------------------------------------

function R:on_settings(t)
	if self.stopped or type(t) ~= "table" then return end
	local given = {}
	for k, v in pairs(t) do
		given[PROPERTY[k] or k] = v
	end
	local cfg = self.cfg
	for _, key in ipairs({ "automation", "switch_from_other", "sleep_at_room_off", "wake_on_room_select" }) do
		local f = parse_flag(given[key])
		if f ~= nil then cfg[key] = f end
	end
	local delay = given.room_off_delay_s
	if delay ~= nil then
		local s = num.within(delay, 0, room.ROOM_OFF_DELAY_MAX_S)
		if s ~= nil then
			cfg.room_off_delay_ms = math.floor(s * 1000 + 0.5)
		else
			self.log.warn("room: Room Off Delay %s refused (0 to %d s)", tostring(delay), room.ROOM_OFF_DELAY_MAX_S)
		end
	end
	local after = given.sleep_after_airplay_s
	if after ~= nil then
		local s = num.within(after, 0, room.SLEEP_AFTER_AIRPLAY_MAX_S)
		if s ~= nil then
			cfg.sleep_after_airplay_ms = math.floor(s * 1000 + 0.5)
		else
			self.log.warn("room: Sleep After AirPlay %s refused (0 to %d s)", tostring(after),
				room.SLEEP_AFTER_AIRPLAY_MAX_S)
		end
	end
	local proxy = setting_id(given.proxy_id)
	if proxy ~= nil and (proxy or nil) ~= cfg.proxy_id then
		cfg.proxy_id = proxy or nil
		self:drop_pending("the Xbox device changed")
	end
	local room_id = setting_id(given.room_id)
	if room_id ~= nil and (room_id or nil) ~= cfg.room_id then
		cfg.room_id = room_id or nil
		self:drop_pending("the room changed")
		self:reset_room()
	end
	if not cfg.automation then
		self:drop_pending("Room Automation is Off")
		self.want_wake_until = nil
	elseif cfg.sleep_after_airplay_ms <= 0 and self.cast then
		if self:cast_clear() then
			self:say("Dropped the Xbox's sleep after AirPlay: Sleep After AirPlay is 0")
		end
	end
end

-- Drops every pending action; says so when there was one.
function R:drop_pending(why)
	local dropped = {}
	if self:disarm("hold") then dropped[#dropped + 1] = "the room on" end
	if self:disarm("room_off") then dropped[#dropped + 1] = "the room off" end
	if self:disarm("box_sleep") then dropped[#dropped + 1] = "the Xbox's sleep" end
	if self:end_early() then dropped[#dropped + 1] = "the check that the Xbox woke" end
	if self:cast_clear() then dropped[#dropped + 1] = "the Xbox's sleep after AirPlay" end
	if #dropped > 0 then
		self:say("Dropped " .. table.concat(dropped, " and ") .. ": " .. why)
	end
end

-- The box ------------------------------------------------------------------------

local ORIGINS = { first = true, reconnect = true, push = true, early = true, lost = true }

function R:on_power(state, origin)
	if not ORIGINS[origin] then
		return nil, "unknown origin " .. tostring(origin)
	end
	if self.stopped then return true end
	if origin == "lost" then
		self:lost()
		return true
	end
	state = type(state) == "string" and state:lower() or "unknown"
	if not CLASS[state] then state = "unknown" end
	local now = self:now()
	if origin == "early" then
		if CLASS[state] == "on" then self:early_sign(now) end
		return true
	end
	if origin ~= "push" or not self.connected then
		if origin == "push" then
			origin = self.known and "reconnect" or "first"
		end
		self.connected, self.connected_at = true, now
		self.pending_origin = (origin == "reconnect" and self.known) and "reconnect" or "first"
	end
	if state == "unknown" then
		if self.pending_origin == nil then
			-- G3, P8: an unknown pushed value; the last state is kept.
			self.unknown_pushes = self.unknown_pushes + 1
			self.log.warn("room: unknown power value pushed; kept %s", self.power)
		end
		return true
	end
	local kind = self.pending_origin or "push"
	self.pending_origin = nil
	if kind == "first" then
		self:reading(state, now)
	elseif kind == "reconnect" then
		self:reconnect_reading(state, now)
	else
		self:pushed(state, now)
	end
	return true
end

function R:lost()
	local was = self.connected
	self.connected, self.pending_origin = false, nil
	self:set_power("unknown")
	if self:cast_clear() then
		self:say("Xbox left as it is: the connection dropped before its sleep after AirPlay")
	end
	if was and self:disarm("hold") then
		self:say("Room left off: the connection to the Xbox dropped before the room was turned on")
	end
	if self:end_early() then
		self:say("Room left as it is: the connection to the Xbox dropped before its wake was confirmed")
	end
end

-- A first reading (G1, L2): shown, nothing acts, except a wake the room
-- asked for and that could not be sent yet (C2, N4).
function R:reading(state, now)
	self:set_power(state)
	self.known = CLASS[state]
	self:cast_clear()
	self:disarm("hold")
	self:end_early()
	if self.known == "on" then
		self.wake_pending = false
		self:disarm("room_off")
	else
		self.asleep_at, self.early_spent = now, false
		self.sleep_pending = false
		self:wake_if_wanted(now)
	end
end

-- The first reading after a reconnect (N10, L4).
function R:reconnect_reading(state, now)
	self:cast_clear()
	local before = self.known
	local class = CLASS[state]
	if before == "on" and class == "off" then
		-- The box went to sleep during the gap: believed.
		self:set_power(state)
		self.known = "off"
		self:asleep(now, "at reconnect")
	elseif before == "off" and class == "on" then
		-- A restart, an update or a power return comes back awake: not believed.
		self:set_power(state)
		self.known = "on"
		self.wake_pending = false
		if self:disarm("room_off") then
			self:say("Room left on: the Xbox was awake when it answered again")
		else
			self:say("Room left as it is: the Xbox was awake when it answered again (not taken for a wake)")
		end
	else
		self:reading(state, now)
	end
end

function R:pushed(state, now)
	local before = CLASS[self.power] or self.known
	self:set_power(state)
	local class = CLASS[state]
	self.known = class
	if before == class then return end -- G2, P9: no change of class
	if class == "on" then
		self:awake(now)
	else
		self:asleep(now, "pushed")
	end
end

local AUTOMATION_OFF = "Room Automation is Off"
local ALREADY_ON = "the room is already on the Xbox"

-- Why a wake right now must not turn the room on, or nil; and the wake's
-- cause. The first three attribute the wake to Control4 ("control4", EC4
-- §4.4's WAKE_CAUSE, snapshot().wake_cause); the quiet windows do not
-- ("other").
function R:wake_guard(now)
	local W = room.C4_WAKE_WINDOW_MS
	if within(self.wake_sent_at, now, W) then
		return "the Xbox woke for Control4 (this driver woke it)", "control4"
	end
	if within(self.sleep_sent_at, now, W) and self.sleep_sent_at ~= self.cast_sleep_at then
		-- (#68: not after this driver's sleep at the end of AirPlay: a wake then is a person's new cast
		-- or remote, and no Control4 command follows that sleep but this driver's own Room Off.)
		return "the Xbox woke for Control4 (just after this driver put it to sleep)", "control4"
	end
	if within(self.atv_selected_at, now, W) then
		return "the Xbox woke for Control4 (the room had just selected it)", "control4"
	end
	if within(self.quiet_at, now, room.ROOM_OFF_QUIET_MS) then
		return "the Xbox woke within " .. seconds(room.ROOM_OFF_QUIET_MS) .. " of " .. self.quiet_why, "other"
	end
	if within(self.connected_at, now, room.CONNECT_QUIET_MS) then
		return "the Xbox woke within " .. seconds(room.CONNECT_QUIET_MS) .. " of connecting to it", "other"
	end
	return nil, "other"
end

-- Whether a select may go now; nil and the reason when not. `early`: on an
-- early sign, while the box still shows asleep.
function R:select_check(early)
	local cfg = self.cfg
	if not cfg.automation then return nil, AUTOMATION_OFF end
	if not cfg.proxy_id then return nil, "no Xbox device is set" end
	if self.selected == nil then return nil, "the room's state is not known" end
	if self:on_atv() then return nil, ALREADY_ON end
	if self.selected ~= 0 then
		if not cfg.switch_from_other then return nil, "the room is on another source" end
		if self.media_scene then return nil, "a media scene is active in the room" end
	end
	if not early and self:box() ~= "on" then return nil, "the Xbox is not awake" end
	return true
end

-- The reason a wake must not turn the room on, or nil: Automation Off and R3
-- first, then a guard, then the rest. `early` as select_check's.
function R:wake_refusal(now, early)
	local guard, cause = self:wake_guard(now)
	local ok, why = self:select_check(early)
	if guard and (ok or (why ~= AUTOMATION_OFF and why ~= ALREADY_ON)) then
		ok, why = nil, guard
	end
	return (not ok) and why or nil, cause
end

function R:awake(now)
	self:fire(room.EVENTS.WOKE)
	-- Our TurnOff's sleep is behind us: the next sleep is a person's or the console's own
	-- (xboxroom trial 14347: an idle sleep 11 s after our WakeUp was taken for our TurnOff, and
	-- the room stayed on a sleeping Xbox).
	self.own_sleep_at = nil
	self:cast_wake(now)
	self.wake_pending = false
	self.want_wake_until = nil
	local early = self.early
	self:end_early()
	local same = within(self.early_at, now, room.C4_WAKE_WINDOW_MS)
	self.early_at = nil
	if self:disarm("room_off") or (early and early.kept) then
		self:say("Room left on: the Xbox woke again before the room was turned off")
		return
	end
	local why, cause = self:wake_refusal(now)
	self.wake_cause = cause
	if same then
		-- One automatic room-on per wake (EC4 §2.3): its early sign had one.
		if early then
			self.log.info("room: the Xbox's wake confirms its early sign")
		else
			self:say("Room left as it is: this wake's early sign was acted on already")
		end
		return
	end
	if why then
		self:say("Room left as it is: " .. why)
		return
	end
	if room.WAKE_HOLD_MS > 0 then
		self:arm("hold", room.WAKE_HOLD_MS, R.hold_due)
	else
		self:hold_due()
	end
end

-- An early sign of a wake (#19): the box still shows asleep. Silent when it
-- does nothing: the real Awake follows within seconds and says why.
function R:early_sign(now)
	if self.pending_origin ~= nil or self:box() ~= "off" or self.early_spent then return end
	if self.asleep_at == nil or now - self.asleep_at < room.EARLY_WAKE_MIN_ASLEEP_MS then return end
	if not self.cfg.automation then return end
	if self.slots.room_off and self:on_atv() then
		-- S3 ahead of time: the room off after the sleep waits for the Awake.
		self:disarm("room_off")
		self:start_early({ kept = true })
		self:say("Room left on: the Xbox is waking (an early sign); it turns off in "
			.. seconds(room.EARLY_WAKE_CONFIRM_MS) .. " if no wake follows")
		return
	end
	local why = self:wake_refusal(now, true)
	if why then
		self.log.debug("room: an early sign of a wake, not acted on: %s", why)
		return
	end
	self:start_early({})
	self:room_command("select", "select_room", "the Xbox is waking (an early sign, before it reports the wake)")
end

function R:start_early(entry)
	self.early, self.early_spent, self.early_at = entry, true, self:now()
	self:arm("confirm", room.EARLY_WAKE_CONFIRM_MS, R.confirm_due)
end

-- Ends a pending early wake's check; true when there was one.
function R:end_early()
	self.early = nil
	return self:disarm("confirm")
end

-- No Awake within EARLY_WAKE_CONFIRM_MS of the early sign.
function R:confirm_due()
	local early = self.early
	self.early = nil
	if not (early and self.cfg.automation) or self:box() ~= "off" then return end
	if not self:on_atv() then
		self.log.info("room: no wake followed the early sign; the room is not on the Xbox")
		return
	end
	-- The room is off again, so a wake that follows is a wake into an off room (R1), not this sign's
	-- own: forget the sign's time (#47). early_spent stays: later signs in this sleep still act once.
	self.early_at = nil
	self:room_command("off", "room_off", early.kept and "the Xbox went to sleep"
		or ("the Xbox did not wake within " .. seconds(room.EARLY_WAKE_CONFIRM_MS) .. " of its early sign"))
end

function R:hold_due()
	local ok, why = self:select_check()
	if not ok then
		self:say("Room left as it is: " .. why)
		return
	end
	self:room_command("select", "select_room", "the Xbox woke")
end

function R:asleep(now, how)
	self:fire(room.EVENTS.SLEPT)
	self:cast_clear()
	self.asleep_at, self.early_spent = now, false
	self:end_early()
	self.sleep_pending = false
	self:disarm("box_sleep") -- a Room Off's sleep has nothing left to do; a later wake is the person's (#47)
	if self:disarm("hold") then
		self:say("Room left off: the Xbox went back to sleep")
	end
	if self:wake_if_wanted(now) then return end
	local cfg = self.cfg
	if not cfg.automation then
		self:say("Room left as it is: " .. AUTOMATION_OFF)
		return
	end
	if not cfg.proxy_id then
		self:say("Room left as it is: no Xbox device is set")
		return
	end
	if not self:on_atv() then
		if self.selected == nil then
			self:say("Room left as it is: the room's state is not known")
		elseif within(self.own_sleep_at, now, room.C4_WAKE_WINDOW_MS) then
			-- our TurnOff after the room went off (Room Off): say that, not "not on the Xbox" (#25)
			self:say("Control4 put the Xbox to sleep: the room was turned off")
		elseif not within(self.sleep_sent_at, now, room.C4_WAKE_WINDOW_MS) then
			self:say(self.selected == 0 and "Room left as it is: the room is already off"
				or "Room left as it is: the room is not on the Xbox")
		end
		return
	end
	-- XBOX: our own TurnOff landing after a person selected the Xbox again: power.lua's WakeUp
	-- waits for this sleep, so the room stays on.
	if within(self.own_sleep_at, now, room.C4_WAKE_WINDOW_MS) then
		self:say("Room left on: this sleep was Control4's, and the room uses the Xbox again")
		return
	end
	self.room_off_why = nil -- a sleep's own reason, never a failed wake's left over
	if cfg.room_off_delay_ms <= 0 then
		self:room_off_due()
		return
	end
	self:arm("room_off", cfg.room_off_delay_ms, R.room_off_due)
	self:say("The Xbox went to sleep (" .. how .. "): the room turns off in "
		.. seconds(cfg.room_off_delay_ms) .. " unless it wakes")
end

function R:room_off_due()
	local cfg = self.cfg
	if not cfg.automation then return end
	if self.known ~= "off" then return end
	if not self:on_atv() then
		self:say("Room left as it is: it is no longer on the Xbox")
		return
	end
	local why = self.room_off_why or "the Xbox went to sleep"
	self.room_off_why = nil
	self:room_command("off", "room_off", why)
end

-- #52: a state check after this driver's Wake found the box still asleep (the person slept it
-- within the wake's ~5 s, or the Wake did not take). The room is on a sleeping Xbox, the state
-- a sleep's Room Off is for (S1): the same delay, the same checks.
function R:wake_not_done()
	-- Our Wake is over, taken or not: a select from now on may send another (#57).
	self.wake_pending = false
	local cfg = self.cfg
	if not cfg.automation or self.known ~= "off" or not self:on_atv() then return end
	self.room_off_why = "the Xbox did not wake"
	if cfg.room_off_delay_ms <= 0 then
		self:room_off_due()
		return
	end
	self:arm("room_off", cfg.room_off_delay_ms, R.room_off_due)
	self:say("The Xbox did not wake: the room turns off in " .. seconds(cfg.room_off_delay_ms)
		.. " unless it wakes")
end

-- Sends the wake the room asked for, if it is still wanted. true when sent.
function R:wake_if_wanted(now)
	if not self:wake_wanted(now) then
		self.want_wake_until = nil
		return false
	end
	if not (self.cfg.automation and self.cfg.wake_on_room_select and self:on_atv() and self:box() == "off") then
		return false
	end
	return self:send_box("wake", "the room selected it")
end

-- Box commands (C1, C2): never repeated while the last one has not shown.
function R:send_box(kind, why)
	local now = self:now()
	local W = room.C4_WAKE_WINDOW_MS
	if kind == "wake" then
		if self.wake_pending and within(self.wake_sent_at, now, W) then return false end
		self.want_wake_until = nil
		self.wake_sent_at, self.wake_pending = now, true
		if not self:act("wake_box") then
			self:say("Could not wake the Xbox")
			return false
		end
		self:fire(room.EVENTS.WOKE_BOX)
		self:say("Woke the Xbox: " .. why)
	else
		if self.sleep_pending and within(self.sleep_sent_at, now, W) then return false end
		self.sleep_sent_at, self.sleep_pending = now, true
		if not self:act("sleep_box") then
			self:say("Could not put the Xbox to sleep")
			return false
		end
		self:fire(room.EVENTS.PUT_TO_SLEEP)
		self:say("Put the Xbox to sleep: " .. why)
	end
	return true
end

-- XBOX: power.lua sent a WakeUp ("wake") or TurnOff ("sleep") for some room or action; mark
-- it as this driver's own, as send_box does, without sending anything (the wake guard then
-- reads a wake within C4_WAKE_WINDOW_MS as Control4's).
function R:own_command(kind)
	local now = self:now()
	if kind == "wake" then
		self.wake_sent_at, self.wake_pending = now, true
	elseif kind == "sleep" then
		-- its own field: the wake guard's sleep_sent_at would ignore a person's controller wake
		-- in the 20 s after our TurnOff (xboxroom trial 5, t=6119)
		self.own_sleep_at = now
	end
end

-- XBOX: power.lua's WakeUp or TurnOff was not accepted (refused, an error, no answer): nothing
-- of ours is on its way, so the console's next change is not Control4's.
function R:own_command_undone(kind)
	if kind == "wake" then
		self.wake_sent_at, self.wake_pending = nil, false
	elseif kind == "sleep" then
		self.own_sleep_at = nil
	end
end

-- Room commands: verified, capped, never repeated ------------------------------

function R:cap_allows(now)
	if self.paused_until and now < self.paused_until then
		self:say("Room automation paused for " .. seconds(self.paused_until - now)
			.. " more: too many automatic room changes")
		return false
	end
	self.paused_until = nil
	local kept = {}
	for _, t in ipairs(self.actions_at) do
		if now - t < room.CAP_WINDOW_MS then kept[#kept + 1] = t end
	end
	self.actions_at = kept
	if #kept >= room.CAP_ACTIONS then
		self.paused_until = now + room.CAP_PAUSE_MS
		self.actions_at = {}
		self:say(string.format("Room automation paused for %d min: %d automatic room changes in %d min",
			room.CAP_PAUSE_MS / 60000, #kept, room.CAP_WINDOW_MS / 60000))
		return false
	end
	return true
end

function R:room_command(kind, action, why)
	local now = self:now()
	if not self:cap_allows(now) then return end
	self.actions_at[#self.actions_at + 1] = now
	-- Set before sending: the room's variables may follow inside the call.
	local v = { kind = kind, why = why }
	self.verify = v
	if not self:act(action) then
		self.verify = nil
		self:say(kind == "select" and "Could not select the Xbox in the room" or "Could not turn the room off")
		return
	end
	if self.verify == v then
		self:arm("verify", room.VERIFY_MS, R.verify_due)
	end
end

function R:verify_due()
	local v = self.verify
	if not v then return end
	self.verify = nil
	if v.kind == "select" then
		self:say("Selected the Xbox, but the room did not follow within " .. seconds(room.VERIFY_MS))
	else
		self:say("Sent Room Off, but the room did not turn off within " .. seconds(room.VERIFY_MS))
	end
end

-- The room -------------------------------------------------------------------------

function R:on_room_variable(var, value)
	local key = VARS[tonumber(var) or (type(var) == "string" and var:upper()) or var]
	if not key then return false end
	if self.stopped then return true end
	if key ~= "selected" then
		if key == "room_power" then
			self.room_power = parse_id(value)
		else
			self[key] = parse_flag(value)
		end
		return true
	end
	local id = parse_id(value)
	if id == nil then
		self.log.warn("room: variable 1000 value refused (not a device id)")
		return true
	end
	local old = self.selected
	self.selected = id
	if old == nil or old == id then return true end -- a baseline, or no change
	self:room_changed(old, id, self:now())
	return true
end

function R:room_changed(old, new, now)
	local proxy = self.cfg.proxy_id
	local was_atv, is_atv = proxy ~= nil and old == proxy, proxy ~= nil and new == proxy
	if self:disarm("hold") then
		self:say("Room left as it is: the room changed before it was turned on")
	end
	local v = self.verify
	local ours = false
	if v and ((v.kind == "select" and is_atv) or (v.kind == "off" and new == 0)) then
		ours = true
		self.verify = nil
		self:disarm("verify")
		if v.kind == "select" then
			self:fire(room.EVENTS.ROOM_ON)
			self:say("Turned the room on: " .. v.why)
		else
			self:fire(room.EVENTS.ROOM_OFF)
			self:say("Turned the room off: " .. v.why)
		end
	end
	if not ours and self:end_early() then
		self.log.info("room: the room changed after an early wake; it is left as it is")
	end
	if (new == 0 or was_atv) and not ours then
		-- C4: a person's Room Off wins (a Room Off, or leaving the Xbox, made
		-- by someone else). Not this driver's own Room Off after a sleep: a wake
		-- right after it is a person asking for the room back (hardware
		-- 2026-12-04: a wake 5 s after our Room Off was wrongly held back).
		self.quiet_at, self.quiet_why = now, new == 0 and "a Room Off" or "the room leaving it"
	end
	if not ours and self.cast and self.cast.phase == "woke" then
		-- #68 roomsim: a person changed the room before any AirPlay showed: they are using it
		self:cast_clear()
		self.log.info("room: the room changed before any AirPlay; Sleep After AirPlay does not apply")
	end
	if is_atv and not was_atv then
		if not ours then self:selected_atv(now) end
	elseif was_atv and not is_atv then
		self:left_atv(new, ours)
	end
end

-- The room selected the Xbox (C2, Q13).
function R:selected_atv(now)
	self.atv_selected_at = now
	-- (A pending room off cannot be here: it exists only while the room is on
	-- the Xbox, and leaving the Xbox drops it.)
	if self:disarm("box_sleep") then
		self:say("Xbox left awake: the room selected it again")
	end
	if self.cast and self.cast.phase == "ended" and self:cast_clear() then
		self:say("Xbox left awake: the room selected it after AirPlay ended")
	end
	local cfg = self.cfg
	if not (cfg.automation and cfg.wake_on_room_select) then return end
	local box = self:box()
	if box == "off" then
		self:send_box("wake", "the room selected it")
	elseif box == "on" then
		if self.sleep_pending and within(self.sleep_sent_at, now, room.C4_WAKE_WINDOW_MS) then
			self.want_wake_until = now + room.WANT_WAKE_AFTER_SLEEP_MS
		end
	else
		self.want_wake_until = now + room.C4_WAKE_WINDOW_MS
		self:say("Will wake the Xbox when it answers: the room selected it")
	end
end

-- The room left the Xbox: a Room Off (new = 0) or another source.
function R:left_atv(new, ours)
	self.want_wake_until = nil
	if self:disarm("room_off") then
		self:say("Nothing to turn off: the room left the Xbox")
	end
	local cfg = self.cfg
	if new ~= 0 or ours or not (cfg.automation and cfg.sleep_at_room_off) then return end -- Q10b
	if self:box() == "off" then return end
	self:arm("box_sleep", room.SLEEP_GUARD_MS, R.box_sleep_due)
end

function R:box_sleep_due()
	local cfg = self.cfg
	if not (cfg.automation and cfg.sleep_at_room_off) then return end
	if self:on_atv() then
		self:say("Xbox left awake: the room uses it again")
		return
	end
	local box = self:box()
	if box == "off" then return end
	if box == nil then
		self:say("Could not put the Xbox to sleep: "
			.. (self.connected and "its state is not known yet" or "not connected"))
		return
	end
	self:send_box("sleep", "the room was turned off")
end

-- Sleep After AirPlay (#68) ------------------------------------------------------

function R:cast_enabled()
	return self.cfg.automation and self.cfg.proxy_id ~= nil and self.cfg.sleep_after_airplay_ms > 0
end

-- Ends the rule's state; true when a sleep after AirPlay was waiting.
function R:cast_clear()
	local waiting = self:disarm("cast_sleep")
	self:disarm("cast_check")
	self.cast = nil
	return waiting
end

-- A pushed wake: a session that woke the box may follow.
function R:cast_wake(now)
	self:cast_clear()
	if not self:cast_enabled() then return end
	local _, cause = self:wake_guard(now)
	if cause == "control4" then return end
	if within(self.remote_at, now, room.C4_WAKE_WINDOW_MS) then
		self.log.info("room: the Siri Remote woke the Xbox: no sleep after AirPlay")
		return
	end
	self.cast = { phase = "woke", at = now }
	self:cast_ask()
end

-- A burst of box events: up to CAST_CHECK_TRIES checks, CAST_CHECK_DELAY_MS apart, until one
-- answer changes the phase (the record lags the events by 1 to 3 s).
function R:cast_ask()
	local c = self.cast
	if not c then return end
	c.tries = room.CAST_CHECK_TRIES
	if not self.slots.cast_check then
		c.armed_at = self:now()
		self:arm("cast_check", room.CAST_CHECK_DELAY_MS, R.cast_check_due)
	end
end

-- #68 roomsim: events came since `since` but none of them media lately: an app opened, not AirPlay.
local function opened_only(c, since, now)
	return c.event_at ~= nil and since ~= nil and c.event_at > since
		and not within(c.media_at, now, room.CAST_END_MEDIA_MS)
end

-- An answer that changed nothing: the next try, if any is left.
function R:cast_retry()
	local c = self.cast
	if not c or (c.tries or 0) <= 0 or self.slots.cast_check then return end
	self:arm("cast_check", room.CAST_CHECK_DELAY_MS, R.cast_check_due)
end

function R:cast_check_due()
	local c = self.cast
	if c and self:box() == "on" then
		c.tries = (c.tries or 1) - 1
		self:act("check_airplay")
	end
end

local CAST_EVENTS = { NowPlayingInfo = true, SupportedActions = true, _iMC = true, MediaControlStatus = true }
-- Every captured end (a video cast, an extended desktop) came with these; an app opened sends only
-- SupportedActions (docs/cast-end-design.md §2).
local MEDIA_EVENTS = { NowPlayingInfo = true, _iMC = true, MediaControlStatus = true }

function R:on_box_event(name)
	if self.stopped then return end
	local now = self:now()
	if name == "PushSiriRemoteInfo" then
		self.remote_at = now
		local c = self.cast
		if c and self:cast_clear() then
			self:say("Xbox left on: someone picked up its remote after AirPlay ended")
		elseif c then
			self.log.info("room: the Siri Remote is in use: no sleep after AirPlay")
		end
		return
	end
	local c = self.cast
	if not c or not CAST_EVENTS[name] then return end
	c.event_at = now
	if MEDIA_EVENTS[name] then c.media_at = now end
	if c.phase == "woke" and not within(c.at, now, room.CAST_START_WINDOW_MS) then
		self:cast_clear()
		return
	end
	if c.phase == "ended" then
		if within(c.ended_at, now, room.CAST_END_BURST_MS) then return end
		-- #68 (found by roomsim): something happened during the wait; the sleep waits for its check
		-- ("session" a new cast, "none" something opened, no answer at all keeps the box on).
		self:disarm("cast_sleep")
	end
	self:cast_ask()
end

function R:on_airplay(state)
	if self.stopped then return end
	local c = self.cast
	if not c then return end
	if state ~= "session" and state ~= "none" then
		if c.phase == "ended" and not self.slots.cast_sleep and (c.tries or 0) <= 0 then
			self:cast_clear()
			self:say("Xbox kept on: something happened on it after AirPlay ended and the network did not say what")
			return
		end
		self:cast_retry()
		return
	end
	local now = self:now()
	local wait = self.cfg.sleep_after_airplay_ms
	if state == "session" then
		if c.phase == "woke" then
			if not within(c.at, now, room.CAST_START_WINDOW_MS) then
				self:cast_clear()
				return
			end
			c.phase, c.casting_at = "casting", now
			self:say("AirPlay on the Xbox it woke: it sleeps " .. seconds(wait) .. " after AirPlay ends")
			self:cast_absorbed()
		elseif c.phase == "ended" then
			self:disarm("cast_sleep")
			c.phase, c.casting_at = "casting", now
			self:say("Xbox kept on: a new AirPlay session started")
			self:cast_absorbed()
		else
			self:cast_retry() -- still on: the record may not show an end yet
		end
	elseif c.phase == "woke" and opened_only(c, c.at, now) then
		-- #68 roomsim: no session and only an app's events since the wake (every captured AirPlay
		-- start came with NowPlayingInfo): the person is using the box, so the rule is done
		self:cast_clear()
		self:say("Xbox kept on: something was opened on it before any AirPlay")
	elseif c.phase == "woke" then
		self:cast_retry()
	elseif c.phase == "casting" and opened_only(c, c.casting_at, now) then
		-- #68 roomsim: not an end the box reported (an end missed when the network did not answer,
		-- or answered late, then an app opened): keep it on.
		self:cast_clear()
		self:say("Xbox kept on: AirPlay ended unseen and something was opened on it")
	elseif c.phase == "casting" then
		-- The end's own burst is counted from its events, which came before this answer (#68 roomsim:
		-- from the answer, a new cast's start right after it was taken for the end's burst).
		c.phase, c.ended_at = "ended", c.event_at -- nil: no end burst was seen, none to ignore
		self:arm("cast_sleep", wait, R.cast_sleep_due)
		self:say("AirPlay ended: the Xbox sleeps in " .. seconds(wait) .. " unless something starts on it")
	elseif c.phase == "ended" and (c.tries or 0) > 0 then
		self:cast_retry() -- a new session's record may lag its events: decide on the round's last try
	elseif c.phase == "ended" then
		self:cast_clear()
		self:say("Xbox kept on: something was opened on it after AirPlay ended")
	end
end

-- #68 (found by roomsim): the answer that just made the state "casting" may be the record lagging
-- behind an end (a session that ended within the first check's 2 s, or before the wake was even
-- reported). Events that came while the check was armed get a fresh round of checks; otherwise the
-- round's remaining tries go on.
function R:cast_absorbed()
	local c = self.cast
	if not c then return end
	if c.event_at and c.armed_at and c.event_at > c.armed_at then
		c.armed_at = nil
		self:cast_ask()
	else
		self:cast_retry()
	end
end

function R:cast_sleep_due()
	local c = self.cast
	self:cast_clear()
	if not c or c.phase ~= "ended" or not self:cast_enabled() then return end
	if self:box() ~= "on" then return end
	if self:send_box("sleep", "the AirPlay session that woke it ended") then
		self.cast_sleep_at = self.sleep_sent_at
	end
end

-- Lifecycle --------------------------------------------------------------------------

function R:stop()
	if self.stopped then return end
	self:drop_pending("the driver stopped")
	self:disarm("verify")
	self.verify = nil
	self.stopped = true
end

function R:snapshot()
	local now = self:now()
	local pending = {}
	for slot in pairs(self.slots) do pending[slot] = true end
	return {
		power = self.power,
		known = self.known,
		connected = self.connected,
		selected = self.selected,
		on_atv = self:on_atv(),
		room_power = self.room_power,
		roomoff_linked = self.roomoff_linked,
		selections_linked = self.selections_linked,
		media_scene = self.media_scene,
		automation = self.cfg.automation,
		switch_from_other = self.cfg.switch_from_other,
		room_off_delay_s = self.cfg.room_off_delay_ms / 1000,
		sleep_at_room_off = self.cfg.sleep_at_room_off,
		wake_on_room_select = self.cfg.wake_on_room_select,
		sleep_after_airplay_s = self.cfg.sleep_after_airplay_ms / 1000,
		cast = self.cast and self.cast.phase or nil, -- #68: "woke", "casting", "ended"
		proxy_id = self.cfg.proxy_id,
		room_id = self.cfg.room_id,
		pending = pending,
		wake_wanted = self:wake_wanted(now),
		wake_cause = self.wake_cause, -- the last pushed wake's: "control4", "other", or nil before one
		early = self.early ~= nil,     -- an early wake waits for its Awake (#19)
		early_spent = self.early_spent,
		paused_ms = (self.paused_until and self.paused_until > now) and (self.paused_until - now) or 0,
		unknown_pushes = self.unknown_pushes,
		stopped = self.stopped == true,
	}
end

return room
