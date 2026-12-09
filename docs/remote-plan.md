# Plan: local Xbox remote in the Lua driver (SmartGlass)

Status: plan, 2026-12-08. Nothing built yet. Evidence base: `docs/power-design.md` §13–13c (hardware, owner-verified), `docs/research/smartglass-session.md`, `docs/research/smartglass-input-wire.md`, the official Android app capture in xbox-smartglass-core-python `tests/data/sg_capture.pcap` (decoder `tools/sg_pcapdec.py`).

## 1. Goal and scope

Navigator and Control4 remote keys drive the Xbox over the LAN: D-pad, Select (A), Back (B), Xbox button (Guide), Menu, View. No cloud and no sign-in: an anonymous SmartGlass session is enough (verified). The owner rejected cloud media controls.

- **In scope, first build:**
  - gamepad buttons over the SystemInput channel;
  - one session opened on demand and closed when idle;
  - Navigator remote layout for the existing `media_player` proxy.
- **Stage 2, only after stage 1 is on hardware:**
  - Play/Pause/Next/Previous through SystemMedia (needs the focused title id from ConsoleStatus; untested on this console);
  - triggers and thumbsticks.
- **Out:** text input (SystemText), streaming (SystemBroadcast, never opened), app launch (removed from the protocol in 2019), power over SmartGlass (power stays as built).

## 2. Protocol rules (verified on this Series X, §13c)

1. Open only SystemInput, SystemMedia, SystemText and SystemInputTVRemote. **Never SystemBroadcast**: with it open, the console holds input until it tears the session down and stalls reconnects for 2–3 min.
2. Send one ConnectRequest and wait up to about 10 s. Never resend it blindly: every resend opens another console session (the Python library's endless retry loop caused the first lockouts).
3. Each key is the button state, then Clear 100 ms later, with timestamp 0 and need_ack 0. This matches the official capture and the verified runs.
4. Ack every inbound message that asks for one. Send a 3 s heartbeat (an empty Ack with need_ack). Treat 10 s of silence from the console as a dead session.
5. Close with Disconnect (reason 4, AppClose).
6. LocalJoin fields do not matter [verified Phase 0b, 19:56:17]: the library's own Windows join (v39, 1080x1920) with the four channels moved Right, Left, Right live. Copy the official app's join (Android, version 160916000) anyway, as the closest match to the real client.

## 3. Crypto on the controller

- **What SmartGlass needs:**
  - P-256 ECDH with the console's public key, taken from the certificate in the discovery reply (curve confirmed secp256r1);
  - the shared secret salted with the protocol's two salts, then SHA-512, split into AES key (0–16), IV key (16–32) and HMAC key (32–64);
  - AES-128-CBC without padding for payloads;
  - AES-128-ECB of the IV key over the first 16 bytes of the header for each message IV;
  - HMAC-SHA256 appended to each packet.
- **Dev VM:** lua-openssl 0.8.5 (the controller's version) does all of these [verified 2026-12-08: EC keygen, derive both ways match, DER export, aes-128-cbc and -ecb without padding, sha512, hmac sha256].
- **Controller:** unknown. On OS 3.4.3, `pkey.derive` failed for X25519 (c4-appletv-companion probes, P11), so P-256 derive may fail too. Phase 0 probes it.
- **Fallback if derive fails:** P-256 point multiplication in Lua over lua-openssl `bn`. That is about 256 doublings and adds, once per connect, so it should cost well under a second; to be measured. The Apple TV driver already does X25519 this way (`atv/x25519.lua`), so the pattern exists.

## 4. Driver design

- **New `xbox/sg.lua`:** the protocol layer. It packs and unpacks frames and handles encryption, sequence numbers, Ack and the low watermark, fragment reassembly (ConsoleStatus can fragment), and channel setup. Pure functions plus a small session object; no C4 calls, so it is testable on the VM.
- **New `xbox/remote.lua`:** the session policy.
  - **Opening:** open the session on the first key, only when presence says awake, and queue keys until channels are up.
  - **Closing:** close after an idle time (default 60 s, a property) and at once when presence says asleep. An open session may keep the console from sleeping on its own (core-node issue 27), and room follow depends on that sleep.
  - **Failure:** on failure, one retry after 2 s; then report "remote unavailable" without blocking power or room follow.
- **`driver.lua`:**
  - `ReceivedFromProxy` maps the proxy commands to buttons: UP/DOWN/LEFT/RIGHT, ENTER→A, CANCEL/BACK→B, GUIDE→Xbox button, MENU→Menu, INFO→View. The exact command names and capabilities come from the proxy docs and one logged capture on hardware.
  - Add a "Remote" property (On/Off) and a "Remote Idle Close (s)" property.
  - Add "Last Remote Error" (readonly).
- **UDP:** the same client binding style presence.lua uses (unicast to 5050). One socket per session; discovery stays separate.

## 5. Testing before hardware

1. **Byte-exact vectors:**
   - from the official capture: decrypt every packet with the test shared secret in Lua, check the fields against the Python decode, and re-encrypt to identical bytes;
   - from the Python library: pack ConnectRequest, LocalJoin, StartChannel, Gamepad, Ack and Disconnect with fixed keys and IVs; the Lua output must match byte for byte;
   - ECDH and the KDF checked against the Python `Crypto` with a fixed private key.
2. **Fake console (Python, VM only):** a server built on xbox-smartglass-core's own structures (discovery reply with certificate, ConnectResponse, Acks, StartChannelResponse, ConsoleStatus, heartbeats, Disconnect). It models the behaviours measured on hardware:
   - opening SystemBroadcast holds input;
   - every ConnectRequest opens a session;
   - a session without Disconnect lingers until the console times it out.
   The busted specs run the Lua session against it over real UDP on localhost.
3. **Simulation, per the standing rule:** `xboxremote` in gpu-toolkit mirrors remote.lua's session state machine. It covers loss and reordering, console stalls, wake and sleep while open, key bursts, idle close, and the retry policy. It has Lua parity on at least 5,000 trials plus a 1e7 run. Violations it flags:
   - a key delivered more than 1 s late or twice;
   - a ConnectRequest resent;
   - a session left open while the console is asleep;
   - a session holding the console awake past the idle time.

## 6. Hardware steps (owner watching, one at a time)

- **Phase 0, about 5 min, before writing driver code:**
  - (a) a lua-openssl probe on the controller: P-256 keygen, derive, AES-CBC/ECB without padding, SHA-512, HMAC-SHA256;
  - (b) from the VM probe, a session using the library's Windows LocalJoin and only the four channels, to settle rule 6;
  - (c) the Xbox button and B on a working session, since the earlier Guide tests all ran with SystemBroadcast open.
- **Phase 2, after the build:** install, then each Navigator key once, then a burst of 5 Rights, then the idle close. Check that the console still auto-sleeps and that room follow still turns the room off.

## 7. Phases and cost

| Phase | Work | Who |
|---|---|---|
| 0 | Controller crypto probe, LocalJoin and Guide checks | inline, owner watching |
| 1 | `sg.lua` with byte-exact vectors | one Sonnet build agent against this contract |
| 1 | Fake console and the busted session specs | same agent or a second one (disjoint files) |
| 1 | `remote.lua` and the driver.lua wiring | inline (small, touches power and presence) |
| 1 | `xboxremote` sim with parity and a 1e7 run | one Sonnet agent, after remote.lua is fixed |
| 2 | Install, Navigator keys, sleep and room-follow checks | owner on hardware |

Estimate: 2–3 agents of about 40 tool calls each (about 0.5M tokens), plus inline work. One review of the crypto and session code before install, since it touches keys.

## 8. Risks

- `pkey.derive` for EC may fail on the controller: the fallback is pure-Lua P-256 over `bn` (§3).
- Holding a session may stop the console's idle sleep, which would break room follow's sleep trigger. Mitigation: idle close, plus closing when asleep. To verify in Phase 2.
- A console firmware update could change SmartGlass behaviour: the driver reports "remote unavailable" and power keeps working.
- Navigator's media_player remote may not offer every key the Xbox needs (View, Menu): checked against the proxy docs in Phase 1.

## 9. Phase 0 results (2026-12-08)

- **0b** [verified 19:56:17]: Windows LocalJoin with the four channels; Right, Left, Right moved live (owner). So the channel set alone was the fix.
- **0c** [verified 19:56:44-49]: Xbox button, Down, Down, B: the Guide opened, the highlight moved down twice, and B closed it, live (owner). Connect 0.07 s.
- **0a** [verified 19:57:13, house controller, the driver's device Lua tab, via the Composer peer]: `tools/controller_probe_sg.lua` all PASS. That covers SHA-512, HMAC-SHA256, AES-128-CBC without padding both ways, the zero-IV block, P-256 PEM and raw-point import, **P-256 ECDH derive matching Python**, own public key export, and random. A fresh P-256 keygen plus derive both ways took **8.6 ms** CPU. lua-openssl 0.8.5; `jit` reads nil in the driver's Lua tab (the Apple TV probe saw LuaJIT 2.1 through its dev loop). **The pure-Lua P-256 fallback (§3) is not needed.**

