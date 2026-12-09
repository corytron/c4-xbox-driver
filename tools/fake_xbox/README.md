# fake_xbox: a fake Series X for the SmartGlass remote tests

A UDP server that answers SmartGlass the way the real console was measured to (`docs/power-design.md` 13 to 13c). It is built on xbox-smartglass-core 1.3's own structs, packer and crypto (venv `local/sgvenv`, Python 3.9), because the library has no server side. It exists so the Lua protocol layer and `remote.lua` can be tested without touching the real console.

```
local/sgvenv/bin/python tools/fake_xbox/fake_xbox.py --port 5050 --control 5051 --bind 127.0.0.1 \
    [--loss P] [--seed S] [--linger S] [--fragment-every N] [--status-every S] \
    [--broadcast-disconnect-delay S] [--liveid ID] [--name NAME]
local/sgvenv/bin/python -m pytest tools/fake_xbox -q      # about 45 s
```

One log line per event goes to stdout. `--seed` fixes the console's key, uuid and every loss and IV draw. `--bind` defaults to 0.0.0.0; use 127.0.0.1 unless a controller must reach it.

## What it models

- **Discovery:** 0xDD00 gets 0xDD01: flags 0x6 (anonymous and authenticated allowed), XboxOne, name `XBOX`, a self-signed P-256 certificate whose CN is the Live ID (default `FD00112233445566`).
- **ConnectRequest:** decrypted with the console key and the client's public key; answered with ConnectResponse (Success, NotPaired, new participant id 1, 2, ...). **Every ConnectRequest opens a new session**, an identical resend included. Authenticated fragment sets are not modelled (a fragment other than the first is ignored; tokens are never checked).
- **Session:** acks every need_ack message on channel 0x1000000000000000 (re-acks resends without reprocessing); LocalJoin acked; StartChannelRequest answered with channel ids 148, 149, ... per session in request order; ConsoleStatus (need_ack, Dashboard focused) 20 ms after the ConnectResponse and then every 30 s; every `--fragment-every`-th ConsoleStatus goes as two need_ack fragments; its own 3 s heartbeat (an Ack with need_ack, channel 0); unacked messages resent every 1 s, 5 tries. The console's sequence counter is shared by acks and messages. Ends a session `--linger` s (default 10) after the client's last valid message.
- **Input:** a Gamepad message on the session's own SystemInput channel id becomes an `applied` event when the state goes from Clear (0) to a button (a message on any other channel id is ignored; need_ack is acked but proves nothing). **If the session opened SystemBroadcast, presses are held and applied only when the session is torn down, and ConnectRequests are held unanswered until then**; they are queued and answered in order after teardown, each opening a session (as the 27 library resends were, 13). Disconnect tears the session down at once.
- **Power:** `sleep` ends all sessions (held input discarded) and makes the console silent to discovery, connect and messages until `wake`.
- **Loss:** each datagram, in and out, is dropped with probability P from a seeded generator (log lines `drop in` / `drop out`).

## Control port

A JSON object per line, on TCP (one reply line per request) or UDP (one request per datagram, one reply datagram), same port number. Every reply has `"ok"`.

| Request | Reply |
|---|---|
| `{"cmd":"sleep"}` / `{"cmd":"wake"}` | `{"ok":true,"asleep":true/false}` |
| `{"cmd":"events","since":N}` (N default 0) | `{"ok":true,"events":[...],"next":M}` |
| `{"cmd":"sessions"}` | `{"ok":true,"asleep":b,"queued":n,"sessions":[{session,pid,state,reason,addr,age,idle,channels,broadcast,held,pending}]}` |
| `{"cmd":"reset"}` | `{"ok":true}`: drops all sessions silently, clears events and the queue, wakes, restarts the numbering; loss, seed and linger stay |
| `{"cmd":"loss","p":0.3}` | `{"ok":true,"loss":0.3}` |

Events are `{"n","t","type",...}` with `t` in seconds since start: `open` (`session`, `pid`, `addr`), `close` (`session`, `reason` of `disconnect`, `linger` or `sleep`, `held`, `discarded`), `applied` (`session`, `buttons` as the library's name such as `DPadRight`, `code`, `held`, and `sent_t` when it was held).

## Choices where the contract was silent or the measurements disagree

- `--broadcast-disconnect-delay S` (default 0): 13b measured connects blocked for 127 to 180 s after a clean Disconnect when SystemBroadcast was open, but 13c says Disconnect is honoured at once only without it. The contract says Disconnect tears down at once; that is the default. Set S to make a Disconnect on a SystemBroadcast session take S seconds.
- Held presses are applied individually at teardown. The real console showed R, L, R as one step; the fake keeps all three so a test can see exactly what was held.
- ConsoleStatus is sent unprompted right after the ConnectResponse (the lockout trace showed one from every new session), not after LocalJoin.
