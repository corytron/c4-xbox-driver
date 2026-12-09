-- Local Xbox remote: Navigator and remote keys to the console over a SmartGlass session on the LAN
-- (docs/remote-plan.md, docs/remote-contract.md section C). No cloud, no sign-in: an anonymous
-- session is enough [verified on this Series X, power-design.md 13c].
--
-- Rules this module keeps (each one measured on the console):
--   * only the four official channels; SystemBroadcast is never opened (with it the console holds
--     input until it tears the session down, and stalls new connects for minutes);
--   * one ConnectRequest per connect attempt, never a blind resend (each resend is a new console
--     session); a failed attempt gets one more attempt with fresh keys after RETRY_GAP;
--   * keys as button state, then Clear HOLD later, timestamp 0, no ack (the official app);
--   * Disconnect (AppClose) whenever we close a session we opened.
-- Session policy: connect on the first key while the console is awake, queue keys until the input
-- channel is up, 3 s heartbeat, dead after DEAD s without a word from the console, close after IDLE
-- s without a key (an open session may keep the console from sleeping on its own, and room follow
-- needs that sleep) and at once when the console sleeps.
--
-- env: now(), after(sec, fn) -> cancel(), send(bytes), ready() (UDP link up),
--      awake() (presence's last state is awake), pubkey() (the console's 65-byte P-256 key from the
--      last discovery reply, or nil), random(n), log(level, fmt, ...), status(text) (optional:
--      what the driver shows as "Remote Status").
-- The driver calls received(bytes) with every SmartGlass datagram that is not a discovery reply,
-- on_power(state) with each presence result, press(name) for each key, and media(name) for each
-- transport command (sg.MEDIA: Play, Pause, NextTrack...). A media command goes on the SystemMedia
-- channel to the title that plays the media (the console's MediaState) or else the focused title
-- (ConsoleStatus): Pause to Plex's focused title paused it (owner watching, 2026-12-09 13:00).
local R = {}
R.__index = R

R.CONNECT_WAIT = 3    -- s for the ConnectResponse (the console answers in 0.01-0.07 s when it is free)
R.JOIN_WAIT = 5       -- s from the ConnectResponse to the input channel (xboxremote: a lost
                      -- StartChannelResponse otherwise left the session joining for good)
R.RETRY_GAP = 2       -- s before the one further connect attempt
R.ATTEMPTS = 2
R.HEARTBEAT = 3       -- s, an empty Ack asking for an Ack (the reference clients)
R.DEAD = 10           -- s without any datagram from the console
R.RESEND = 1          -- s before an unacked message of ours is sent again, same sequence number
R.RESENDS = 3
R.IDLE = 60           -- s without a key before we close
R.HOLD = 0.1          -- s between the button and Clear (core-node, the C# CLI)
R.KEY_GAP = 0.05      -- s after Clear before the next queued key
R.QUEUE_MAX = 10
R.ALL_CHANNELS = true -- ready only when all four channels are open (a key sent the moment the
                      -- input channel opened was dropped by the console, 2026-12-08 20:51:57)
R.SETTLE = 1          -- s from the last channel opening to the first key. The console sends
                      -- nothing in between, but drops a key sent sooner: 0 and 0.3 s lost the
                      -- first key every time, 1 s delivered it (owner watching, 20:51-20:54).
R.DISCONNECT_APPCLOSE = 4

-- The official app's channel order (the reference capture): input first, so keys can start as soon
-- as its response arrives.
R.SERVICES = { "SystemInput", "SystemMedia", "SystemText", "SystemInputTVRemote" }

function R.new(env, sg)
	return setmetatable({ env = env, sg = sg or require("xbox.sg"), state = "closed", queue = {},
		attempt = 0, gen = 0 }, R)
end

local function log(self, level, fmt, ...) self.env.log(level, "remote: " .. fmt, ...) end
local function status(self, text)
	if self.status_text ~= text then
		self.status_text = text
		if self.env.status then self.env.status(text) end
	end
end

-- Timers carry the session generation, so a timer from a closed session never touches a new one.
local function timer(self, name, sec, fn)
	if self.timers[name] then self.timers[name]() end
	local gen = self.gen
	self.timers[name] = self.env.after(sec, function()
		if self.gen ~= gen then return end
		self.timers[name] = nil
		fn()
	end)
end

local function cancel_all(self)
	for _, cancel in pairs(self.timers or {}) do cancel() end
	self.timers = {}
end

local function send_msg(self, type_, body, opts)
	opts = opts or {}
	self.tx_seq = self.tx_seq + 1
	local m = { seq = self.tx_seq, src = self.participant, tgt = 0,
		channel = opts.channel or self.sg.CHANNEL_CORE, need_ack = opts.need_ack or false,
		type = type_, body = body }
	local data = self.sg.encode(self.ctx, m)
	self.env.send(data)
	if m.need_ack then
		self.pending[m.seq] = { data = data, tries = 1, type = type_ }
		local seq = m.seq
		local function resend()
			local p = self.pending[seq]
			if not p then return end
			if p.tries > R.RESENDS then
				log(self, "warn", "%s (seq %d) never acknowledged", p.type, seq)
				self:close("no acknowledgement from the console", true)
				return
			end
			p.tries = p.tries + 1
			self.env.send(p.data)
			timer(self, "resend" .. seq, R.RESEND, resend)
		end
		timer(self, "resend" .. seq, R.RESEND, resend)
	end
	return m.seq
end

-- Ack for one inbound message: low watermark is the highest in-order sequence received before it,
-- as the official app does in the capture (ack seq 5 with low watermark 4).
local function ack(self, seq)
	send_msg(self, "Ack", { low_watermark = self.rx_contig, processed_list = { seq }, rejected_list = {} })
end

local function note_rx(self, seq)
	if seq == self.rx_contig + 1 then
		self.rx_contig = seq
		while self.rx_seen[self.rx_contig + 1] do
			self.rx_seen[self.rx_contig + 1] = nil
			self.rx_contig = self.rx_contig + 1
		end
	elseif seq > self.rx_contig then
		self.rx_seen[seq] = true
	end
end

local function fail(self, why)
	log(self, "warn", "unavailable: %s", why)
	self.queue = {}
	status(self, "Unavailable: " .. why)
end

local attempt
-- One more attempt (a new connect with new keys) if one is left, else Unavailable.
local function retry_or_fail(self, why)
	if self.attempt < R.ATTEMPTS and self.env.awake() then
		log(self, "info", "%s (attempt %d); one more in %d s", why, self.attempt, R.RETRY_GAP)
		self.state = "retrying" -- keys pressed now wait for this attempt; they do not start another
		timer(self, "retry", R.RETRY_GAP, function() attempt(self) end)
	else
		fail(self, why)
	end
end

attempt = function(self)
	local pub = self.env.pubkey()
	if not pub then
		self:close(nil, false)
		return fail(self, "no discovery reply from the console yet")
	end
	-- crypto_new and connect_request return nil, err on failure (and may raise): both count
	local ok, ctx, cerr = pcall(self.sg.crypto_new, pub)
	if not ok or not ctx then
		self:close(nil, false)
		return fail(self, "key exchange failed (" .. tostring(ok and cerr or ctx) .. ")")
	end
	local rok, dgrams, rerr = pcall(self.sg.connect_request, ctx, self.env.random(16), 0, self.env.random(16))
	if not rok or type(dgrams) ~= "table" then
		self:close(nil, false)
		return fail(self, "could not build the connect request (" .. tostring(rok and rerr or dgrams) .. ")")
	end
	self.gen = self.gen + 1
	cancel_all(self)
	self.ctx, self.state, self.attempt = ctx, "connecting", self.attempt + 1
	self.participant, self.tx_seq, self.rx_contig, self.rx_seen, self.pending = nil, 0, 0, {}, {}
	self.channels, self.requests, self.frags = {}, {}, {}
	self.focus_title, self.media_title, self.media_req = nil, nil, 0
	self.last_rx = self.env.now()
	-- The timer first, so a failing send can never leave a connect without its timeout.
	timer(self, "connect", R.CONNECT_WAIT, function()
		-- No answer. Never resend the same request: a second attempt is a new connect with new keys.
		self.state, self.ctx = "closed", nil
		retry_or_fail(self, "the console did not answer")
	end)
	log(self, "debug", "connect attempt %d", self.attempt)
	status(self, "Connecting")
	for _, d in ipairs(dgrams) do self.env.send(d) end
end

function R:open()
	if self.state ~= "closed" then return end
	if not self.env.ready() then return fail(self, "no network link to the console") end
	self.attempt = 0
	self.timers = self.timers or {}
	attempt(self)
end

-- Gamepad state on the input channel; no ack asked, as the official app.
local function pad(self, buttons)
	send_msg(self, "Gamepad", { timestamp = 0, buttons = buttons, left_trigger = 0, right_trigger = 0,
		left_thumbstick_x = 0, left_thumbstick_y = 0, right_thumbstick_x = 0, right_thumbstick_y = 0 },
		{ channel = self.channels.SystemInput })
end

local function idle_timer(self)
	timer(self, "idle", R.IDLE, function()
		log(self, "debug", "idle %d s, closing", R.IDLE)
		self:close("idle", true)
	end)
end

local pump

-- One transport command, acked like the reference client; no title known yet: logged and dropped.
local function media_cmd(self, name)
	local title = self.media_title or self.focus_title
	if not title then
		log(self, "info", "%s dropped: no app in focus on the console", name)
	else
		self.media_req = self.media_req + 1
		send_msg(self, "MediaCommand", { request_id = self.media_req, title_id = title,
			command = self.sg.MEDIA[name] }, { channel = self.channels.SystemMedia, need_ack = true })
		log(self, "debug", "media %s to title %08x", name, title)
	end
	timer(self, "gap", R.KEY_GAP, function()
		self.pressing = false
		pump(self)
	end)
end

pump = function(self)
	if self.state ~= "ready" or self.pressing or #self.queue == 0 then return end
	local name = table.remove(self.queue, 1)
	self.pressing = true
	idle_timer(self)
	if type(name) == "table" then return media_cmd(self, name.media) end
	pad(self, self.sg.BUTTONS[name])
	timer(self, "hold", R.HOLD, function()
		pad(self, self.sg.BUTTONS.Clear)
		timer(self, "gap", R.KEY_GAP, function()
			self.pressing = false
			pump(self)
		end)
	end)
end

local function enqueue(self, item, name)
	if not self.env.awake() then
		log(self, "info", "%s ignored: the console is asleep", name)
		return false
	end
	if #self.queue >= R.QUEUE_MAX then
		log(self, "info", "%s dropped: %d keys already waiting", name, R.QUEUE_MAX)
		return false
	end
	self.queue[#self.queue + 1] = item
	if self.state == "closed" then self:open() else pump(self) end
	return true
end

function R:press(name)
	if not self.sg.BUTTONS[name] or name == "Clear" then
		log(self, "warn", "unknown key %s", tostring(name))
		return false
	end
	return enqueue(self, name, name)
end

function R:media(name)
	if not self.sg.MEDIA[name] then
		log(self, "warn", "unknown media command %s", tostring(name))
		return false
	end
	return enqueue(self, { media = name }, name)
end

local function heartbeat(self)
	timer(self, "heartbeat", R.HEARTBEAT, function()
		if self.env.now() - self.last_rx > R.DEAD then
			log(self, "warn", "no word from the console for %d s", R.DEAD)
			self:close("the console stopped answering", true)
			return
		end
		send_msg(self, "Ack", { low_watermark = self.rx_contig, processed_list = {}, rejected_list = {} },
			{ need_ack = true })
		heartbeat(self)
	end)
end

local function on_message(self, m)
	if m.need_ack then ack(self, m.seq) end -- before note_rx: the watermark excludes this message
	note_rx(self, m.seq)
	local t = m.type
	if t == "Ack" then
		for _, seq in ipairs(m.body.processed_list or {}) do
			if self.pending[seq] then
				self.pending[seq] = nil
				if self.timers["resend" .. seq] then self.timers["resend" .. seq]() self.timers["resend" .. seq] = nil end
				if seq == self.join_seq and self.state == "joining" then
					for i, name in ipairs(R.SERVICES) do
						self.requests[i] = name
						send_msg(self, "StartChannelRequest", { channel_request_id = i, title_id = 0,
							service = self.sg.SERVICES[name], activity_id = 0 }, { need_ack = true })
					end
				end
			end
		end
		for _, seq in ipairs(m.body.rejected_list or {}) do
			if self.pending[seq] then log(self, "warn", "the console rejected %s (seq %d)", self.pending[seq].type, seq) end
		end
	elseif t == "StartChannelResponse" then
		local name = self.requests[m.body.channel_request_id]
		if name and m.body.result == 0 then
			self.channels[name] = m.body.target_channel_id
			local all = true
			for _, n in ipairs(R.SERVICES) do if not self.channels[n] then all = false end end
			if self.state == "joining" and self.channels.SystemInput and (all or not R.ALL_CHANNELS) then
				if self.timers.join then self.timers.join() self.timers.join = nil end
				self.state = "settling"
				timer(self, "settle", R.SETTLE, function()
					self.state = "ready"
					log(self, "info", "ready in %.2f s", self.env.now() - self.opened_at)
					status(self, "Connected")
					idle_timer(self)
					pump(self)
				end)
			end
		elseif name then
			log(self, "warn", "channel %s refused (result %s)", name, tostring(m.body.result))
			if name == "SystemInput" then self:close("the console refused the input channel", true) end
		end
	elseif t == "ConsoleStatus" then
		self.focus_title = nil
		for _, ti in ipairs(m.body.active_titles or {}) do
			if ti.has_focus then self.focus_title = ti.title_id end
		end
	elseif t == "MediaState" then
		self.media_title = m.body.title_id ~= 0 and m.body.title_id or nil
	elseif t == "MediaControllerRemoved" then
		self.media_title = nil
	elseif t == "Disconnect" then
		log(self, "info", "the console closed the session (reason %s)", tostring(m.body.reason))
		self:close("closed by the console", false)
	end
end

function R:received(data)
	if self.state == "closed" or not self.ctx then return end
	local m, err = self.sg.decode(self.ctx, data)
	if not m then
		log(self, "debug", "datagram ignored: %s", tostring(err))
		return
	end
	self.last_rx = self.env.now()
	if m.kind == "connect_response" then
		if self.state ~= "connecting" then return end
		if self.timers.connect then self.timers.connect() self.timers.connect = nil end
		if m.connect_result ~= 0 then
			self.state, self.ctx = "closed", nil
			return fail(self, "connect refused (result " .. tostring(m.connect_result) .. ")")
		end
		self.participant, self.state = m.participant_id, "joining"
		self.opened_at = self.opened_at or self.env.now()
		self.join_seq = send_msg(self, "LocalJoin", self.sg.ANDROID_JOIN, { need_ack = true })
		heartbeat(self)
		timer(self, "join", R.JOIN_WAIT, function()
			self:close(nil, true) -- Disconnect: the console accepted this session; the keys stay queued
			retry_or_fail(self, "the console did not open the input channel")
		end)
	elseif m.kind == "message" then
		if m.is_fragment then
			if m.need_ack then ack(self, m.seq) end
			note_rx(self, m.seq)
			-- ConsoleStatus comes in fragments when many titles are active: the focused title is in it
			local whole = self.sg.reassemble(self.frags, m)
			if whole then whole.need_ack = false on_message(self, whole) end
			return
		end
		on_message(self, m)
	end
end

-- Close the session; Disconnect only for a session the console accepted.
function R:close(why, send_disconnect)
	if self.state == "closed" and not self.ctx then
		cancel_all(self)
		return
	end
	if send_disconnect and self.participant and self.ctx then
		pcall(send_msg, self, "Disconnect", { reason = R.DISCONNECT_APPCLOSE, error_code = 0 })
	end
	self.gen = self.gen + 1
	cancel_all(self)
	self.state, self.ctx, self.participant, self.pressing, self.opened_at = "closed", nil, nil, false, nil
	self.pending = {}
	if why then
		log(self, "info", "session closed: %s", why)
		if why == "idle" then status(self, "Idle") else self.queue = {} status(self, "Closed: " .. why) end
	end
end

-- Presence results: a sleeping console ends the session (and must be free to sleep).
function R:on_power(state)
	if state == "asleep" and self.state ~= "closed" then
		self:close("the console went to sleep", true)
	end
end

return R
