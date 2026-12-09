# Contract: SmartGlass remote, Phase 1 (2026-12-08)

The build contract for `docs/remote-plan.md` §4–5. Each piece names its owner, its files and its API. Pieces must not edit files outside their own list. Wire facts are in `docs/power-design.md` §13–13c and the plan's §2. The reference code is xbox-smartglass-core-python 1.3, installed at `local/sgvenv/lib/python3.9/site-packages/xbox/sg/` (`packet/simple.py`, `packet/message.py`, `packer.py`, `crypto.py`, `factory.py`, `constants.py`, `enum.py`). The reference capture is `local/sgcore-master/tests/data/sg_capture.pcap`, with the shared secret in `local/sgcore-master/tests/conftest.py`. Decode it with `tools/sg_pcapdec.py`.

Environment for the specs:
```bash
eval "$(luarocks --local --lua-version=5.1 path)"
busted tests/spec
```
This needs lua-openssl 0.8.5 (the controller's version) and luasocket. The controller has the same lua-openssl, verified by the Phase 0a probe. The Lua must run under Lua 5.1 and LuaJIT; the code uses only `string.byte`/`char` and lua-openssl, with no `bit` dependency unless guarded.

## A. `src/xbox_series_x/xbox/sg.lua`: protocol layer (build agent 1)

Files: `src/xbox_series_x/xbox/sg.lua`, `tests/spec/sg_spec.lua`, `tools/sg_vectors.py`, `tests/fixtures/sg_vectors.lua` (generated, committed).

The protocol layer is pure: no C4 calls, no sockets, no timers, no global state. It loads lua-openssl as `require("openssl")`. All binary values are Lua strings, and integers are big-endian, as in the reference.

```lua
local sg = require("xbox.sg")

-- Discovery reply (0xDD01) -> table or nil, err
sg.parse_discovery(bytes) -> {
  flags = n, client_type = n, name = "XBOX", uuid = "FD00112233445566"…,
  last_error = n, cert_der = <bytes>, pubkey = <65-byte uncompressed P-256 point>,
  liveid = "<cert CN>",
}

-- Crypto context
sg.crypto_new(console_pubkey65 [, private_pem]) -> ctx
--   ECDH P-256 (lua-openssl pkey.new("ec","prime256v1"), :derive), then the reference KDF:
--   salts as crypto.py kdf_salts, SHA-512, keys 0-16 AES, 16-32 IV, 32-64 HMAC.
--   ctx.pubkey = our 65-byte uncompressed point; private_pem only for vectors.
sg.crypto_from_secret(secret64) -> ctx   -- the 64-byte expanded secret, as Crypto.from_shared_secret

-- Simple packets
sg.connect_request(ctx, client_uuid16, request_num, iv16) -> { datagram, ... }
--   anonymous (no userhash/xsts), request_num/group start/end as the reference
--   (num, num, num+1); iv16 is the random 16-byte IV (the caller supplies it, so vectors can fix it).
--   Fragmentation as protocol.connect, if the payload needs it.

-- Messages (header 0xD00D). seq, src, tgt and channel are numbers;
-- channel can be 0x1000000000000000, so it is carried as an 8-byte string or two 32-bit halves:
-- the agent picks one form and documents it. Never a Lua double that loses bits.
sg.encode(ctx, m) -> datagram
--   m = { seq=, src=, tgt=, channel=, need_ack=bool, type="LocalJoin"|"StartChannelRequest"|
--         "Ack"|"Gamepad"|"Disconnect", body={...} }
--   Body fields as message.py, with snake_case names as the reference:
--     LocalJoin: device_type, native_width, native_height, dpi_x, dpi_y, device_capabilities
--                (all ones), client_version, os_major_version, os_minor_version, display_name
--     StartChannelRequest: channel_request_id, title_id, service (16-byte uuid), activity_id
--     Ack: low_watermark, processed_list {..}, rejected_list {..}
--     Gamepad: timestamp (0), buttons (bitmask), left_trigger, right_trigger, left/right thumbstick
--              x/y (float32; 0)
--     Disconnect: reason, error_code
--   IV = AES-128-CBC(iv_key, zero IV, first 16 bytes of the packed header); payload padded as the
--   reference packer; HMAC-SHA256 over everything, appended.

sg.decode(ctx_or_nil, datagram) -> msg or nil, err
--   Verifies the HMAC first ("bad hmac" on failure), then decrypts.
--   ConnectResponse -> { kind="connect_response", connect_result=, pairing_state=, participant_id= }
--   Message -> { kind="message", seq=, src=, tgt=, channel=, need_ack=, is_fragment=, version=,
--                type="Ack"|"StartChannelResponse"|"ConsoleStatus"|"Disconnect"|..., body={...} }
--     Ack body: low_watermark, processed_list, rejected_list
--     StartChannelResponse: channel_request_id, target_channel_id, result
--     ConsoleStatus: live_tv_provider, major/minor/build/locale, active_titles
--                    { {title_id, has_focus, title_location, aum}, ... }
--     Disconnect: reason, error_code
--     fragment: sequence_begin, sequence_end, data (raw)
--     any other type: body = { raw = <decrypted payload> }
--   DiscoveryResponse and PowerOn are not this function's job.

sg.reassemble(store, msg) -> full_msg or nil   -- fragment reassembly, as FragmentManager

sg.BUTTONS = { Clear=0, Nexu=2, Menu=4, View=8, PadA=16, PadB=32, PadX=64, PadY=128,
               DPadUp=256, DPadDown=512, DPadLeft=1024, DPadRight=2048, LeftShoulder=4096, RightShoulder=8192 }
sg.SERVICES = { SystemInput=..., SystemMedia=..., SystemText=..., SystemInputTVRemote=... }
--   16-byte uuids as constants.py; SystemBroadcast deliberately absent.
sg.ANDROID_JOIN = { ...the official app's LocalJoin from the capture... }
```

Vectors (`tools/sg_vectors.py`, run with `local/sgvenv/bin/python -I`, writes `tests/fixtures/sg_vectors.lua`):
1. Every packet of `sg_capture.pcap` (raw hex plus the reference decode of its fields), with the capture's shared secret. The spec decodes each one in Lua, checks the fields, and re-encodes the client-sent ones to the identical bytes.
2. From the reference packer with fixed keys, IVs and sequence numbers: ConnectRequest (anonymous), LocalJoin, StartChannelRequest per service, Ack (empty and lists), Gamepad (several buttons), Disconnect, a fragmented ConsoleStatus. Lua must match byte for byte.
3. ECDH and KDF: a fixed private key (PEM) and console public key; the reference `Crypto(foreign_pub, privkey)` expanded secret; Lua `crypto_new` with the same PEM gives the same three keys.
4. A real Series X discovery reply: from `tools/discover.py` or `local/` logs, with the Live ID redacted only if it is outside the certificate. `parse_discovery` extracts the 65-byte key that the reference does.

Negative specs: a flipped byte gives `bad hmac`; a truncated datagram gives nil, err and never raises; an unknown message type decodes to raw.

## B. Fake console: `tools/fake_xbox/` (build agent 2)

Files: `tools/fake_xbox/fake_xbox.py`, `tools/fake_xbox/README.md`, `tools/fake_xbox/test_fake_xbox.py`.

A Python 3.9 UDP server (`local/sgvenv`, built on xbox-smartglass-core's own structures and crypto) that behaves as this Series X was measured to behave (§13–13c). Usage: `fake_xbox.py --port N [--loss P] [--seed S] [--linger S] [--control PORT]`.
- **Discovery:** answers 0xDD00 with 0xDD01 carrying a self-signed P-256 certificate whose CN is the Live ID (default `FD00112233445566`), name "XBOX", flags 0x6 (anonymous allowed).
- **ConnectRequest:** decrypts with its private key and answers ConnectResponse (Success, NotPaired, a new participant id). **Every ConnectRequest opens a new session**, including an identical resend (measured).
- **Session:**
  - Acks every need_ack message on 0x1000000000000000; answers LocalJoin; answers StartChannelRequest with channel ids from 148 up.
  - Sends ConsoleStatus (need_ack, fragmented once in a while: option `--fragment-every N`).
  - Sends its own 3 s heartbeat (an Ack with need_ack) and resends unacked messages.
  - Ends the session 10 s after the client goes silent (`--linger` default 10; the measured worst was about 120 s).
- **Input:**
  - Gamepad on the session's SystemInput channel becomes an "applied" event: `{t, session, buttons}`, recorded when the state changes from Clear to a button.
  - **If the session opened SystemBroadcast, input is held and applied only at session teardown, and the server answers no new ConnectRequest until that session is torn down (measured).**
  - Disconnect tears the session down at once.
- **Power:** `asleep` makes it silent to everything (control command).
- **Control:** a JSON-lines TCP or UDP side port. Commands: `sleep`, `wake`, `events` (applied inputs and session open/close with times), `sessions`, `reset`, `loss P`.
- **Self-test** (`test_fake_xbox.py`, pytest in the venv):
  - the reference Python client (`xbox.sg.console.Console`) connects, opens the four channels, and a gamepad press shows as applied at once;
  - with SystemBroadcast opened, the press is held until teardown;
  - an identical resent ConnectRequest gives two sessions;
  - `tools/sg_probe.py` works against it with `--address`-style override (add the minimal override if the probe lacks one; that is the only edit outside the agent's own files).

## C. `xbox/remote.lua` and the driver wiring (inline, the parent session)

Session policy, as plan §4: connect on first key while awake; queue keys until ready; heartbeat 3 s; dead after 10 s silent; idle close 60 s; close on asleep; one ConnectRequest per connect (10 s wait, then one more connect attempt after 2 s; then "remote unavailable"). The env is like presence.lua's: `now()`, `after()`, `send()`, `ready()`, `random(n)`, `log()`, `pubkey()` (from presence's last discovery reply). `driver.lua` routes ReceivedFromNetwork by the first two bytes: 0xDD01 to presence and remote; 0xCC01 and 0xD00D to remote.

## D. Simulation `xboxremote` (gpu-toolkit, an agent after C is fixed)

Mirrors `remote.lua`'s state machine, as plan §5.3, with Lua parity on at least 5,000 trials and a 1e7 run.
