# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Local SmartGlass control probe (owner, 2026-12-08: media controls local or not at all).

Uses the archived OpenXbox reference library (xbox-smartglass-core 1.3, Python 3.9 venv in the
gitignored local/sgvenv) only to answer: does this Series X accept an anonymous local SmartGlass
connection, and does it obey gamepad and media commands over it? It is a research probe, never
part of the driver (the driver would speak the protocol itself in Lua).

  local/sgvenv/bin/python tools/sg_probe.py status          connect, print state, disconnect
  local/sgvenv/bin/python tools/sg_probe.py press DPadRight [--times 5 --gap 0.4]
  local/sgvenv/bin/python tools/sg_probe.py media Pause

The console must be awake. Nothing here touches the cloud.
"""

import argparse
import asyncio
import logging
import os
import time

if os.environ.get("SG_DEBUG"):
    logging.basicConfig(level=logging.DEBUG, format="%(relativeCreated)6d %(name)s %(message)s")

# Library bug (xbox-smartglass-core 1.3, protocol.connect): `while tries < retries` never increments
# tries, so a slow console gets the same ConnectRequest every 5 s forever, and it opens a session for
# each one; all but one are orphans that stall its SmartGlass queue until they time out (the "lockout").
# Here: one ConnectRequest per process, and the connect wait is long instead.
# isort: off
from xbox.sg.console import Console  # console first: avoids the library's console/protocol import cycle
from xbox.sg import protocol as _proto
# isort: on

_orig_send_message = _proto.SmartglassProtocol.send_message
_orig_await_ack = _proto.SmartglassProtocol._await_ack
CONNECT_WAIT = 180


async def _send_once(self, msg, *a, **k):
    if getattr(msg.header.pkt_type, "name", "") == "ConnectRequest":
        if getattr(self, "_sent_connect", False):
            return None
        self._sent_connect = True
    return await _orig_send_message(self, msg, *a, **k)


async def _await_long(self, ident, timeout=None, *a, **k):
    if ident == "connect":
        return await _orig_await_ack(self, ident, CONNECT_WAIT)
    return await (
        _orig_await_ack(self, ident, timeout, *a, **k) if timeout is not None else _orig_await_ack(self, ident, *a, **k)
    )


_proto.SmartglassProtocol.send_message = _send_once
_proto.SmartglassProtocol._await_ack = _await_long

if os.environ.get("SG_CSHARP"):
    # LocalJoin as xbox-smartglass-csharp LocalJoinMessage.cs: version 44, 1280x720, "SmartGlass"
    from xbox.sg import constants as _c

    _c.WindowsClientInfo.ClientVersion = 44
    _c.WindowsClientInfo.NativeWidth, _c.WindowsClientInfo.NativeHeight = 1280, 720
    _c.WindowsClientInfo.DisplayName = "SmartGlass"

if os.environ.get("SG_CHANNELS"):
    # Open only the named service channels (e.g. SG_CHANNELS=SystemInput); the library opens all five,
    # including SystemBroadcast (game streaming).

    _keep = os.environ["SG_CHANNELS"].split(",")
    for _ch in list(_proto.CHANNEL_MAP):
        if _ch.name not in _keep:
            del _proto.CHANNEL_MAP[_ch]

if os.environ.get("SG_TRACE"):
    # Packet trace: every message both ways with ms since start, seq, type, need_ack, and Ack contents.
    from xbox.sg import packer as _pk
    from xbox.sg import protocol as _p

    _T0 = time.monotonic()

    def _desc(m):
        h = m.header
        t = getattr(h, "pkt_type", None)
        if t is not None and getattr(t, "name", "") == "Message":
            d = f"seq={h.sequence_number} {h.flags.msg_type.name} ch={h.channel_id} ack={int(h.flags.need_ack)}"
            if h.flags.msg_type.name == "Ack":
                pp = m.protected_payload
                d += f" lw={pp.low_watermark} proc={list(pp.processed_list)} rej={list(pp.rejected_list)}"
            return d
        return getattr(t, "name", str(t))

    def _tr(dirn, m):
        try:
            print(f"TRACE {(time.monotonic() - _T0) * 1000:9.1f} {dirn} {_desc(m)}", flush=True)
        except Exception as e:  # noqa: BLE001
            print("TRACE ?", e)

    _orig_pack = _p.packer.pack

    def _pack(msg, *a, **k):
        _tr("->", msg)  # at the moment of sending, after the sequence number is set
        return _orig_pack(msg, *a, **k)

    _p.packer.pack = _pack

    _orig_unpack = _pk.unpack
    _orig_recv = _p.SmartglassProtocol.datagram_received

    def _recv(self, data, addr):
        try:
            _tr("<-", _orig_unpack(data, self.crypto))
        except Exception as e:  # noqa: BLE001
            print(
                f"TRACE {(time.monotonic() - _T0) * 1000:9.1f} <- (undecoded {len(data)} B: {type(e).__name__})",
                flush=True,
            )
        return _orig_recv(self, data, addr)

    _p.SmartglassProtocol.datagram_received = _recv
from xbox.sg.enum import ConnectionState, GamePadButton, MediaControlCommand  # noqa: E402

ADDRESS = os.environ.get("XBOX_ADDRESS", "10.0.2.160")  # placeholder; set XBOX_ADDRESS


def set_address(spec):
    """--address HOST[:PORT]: talk to this one address only (no broadcast or multicast), e.g. the fake
    console in tools/fake_xbox on 127.0.0.1:PORT. The library hardcodes port 5050 in two places."""
    global ADDRESS
    host, _, port = spec.partition(":")
    ADDRESS = _proto.BROADCAST = _proto.MULTICAST = host
    if port:
        _proto.PORT = int(port)
        orig = asyncio.BaseEventLoop.create_datagram_endpoint

        async def cde(self, factory, *a, remote_addr=None, **k):
            if remote_addr and remote_addr[1] == 5050:
                remote_addr = (remote_addr[0], int(port))
            return await orig(self, factory, *a, remote_addr=remote_addr, **k)

        asyncio.BaseEventLoop.create_datagram_endpoint = cde


PAIRED = False


def tokens():
    """userhash and XSTS token (RP http://xboxlive.com) from tools/signin.py's local file; never printed."""
    import json

    d = json.load(open(os.path.join(os.path.dirname(__file__), "..", "local", "xbox-tokens.json")))
    return d["xsts"]["DisplayClaims"]["xui"][0]["uhs"], d["xsts"]["Token"]


async def connect():
    t0 = time.monotonic()
    found = await Console.discover(addr=ADDRESS, tries=3, timeout=2)
    if not found:
        raise SystemExit("no discovery answer: is the console awake?")
    c = found[0]
    print(
        f"discovered {c.name} {c.liveid} anonymous_allowed={c.anonymous_connection_allowed} "
        f"authenticated_allowed={c.authenticated_users_allowed} in {time.monotonic() - t0:.2f} s"
    )
    from xbox.sg.manager import InputManager, MediaManager

    c.add_manager(InputManager)  # before connect, as the library's rest/consolewrap.py
    c.add_manager(MediaManager)
    t1 = time.monotonic()
    if PAIRED:
        uhs, xsts = tokens()
        state = await c.connect(uhs, xsts)  # the token goes in the ConnectRequest only; all else is LAN
    else:
        state = await c.connect()  # anonymous: no userhash, no XSTS
    print(
        f"connect ({'paired' if PAIRED else 'anonymous'}) -> {state} in {time.monotonic() - t1:.2f} s; "
        f"pairing state {c.pairing_state}"
    )
    if state != ConnectionState.Connected:
        raise SystemExit("not connected")
    await asyncio.sleep(1)  # the console sends its status after connecting
    try:
        st = c.console_status
        print("console status:", st)
    except Exception as e:  # noqa: BLE001
        print("console status unavailable:", e)
    return c


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["status", "press", "media", "latency", "ackpress", "hold", "press2"])
    ap.add_argument("what", nargs="?")
    ap.add_argument("--times", type=int, default=1)
    ap.add_argument("--gap", type=float, default=0.4)
    ap.add_argument("--wait", type=float, default=180)
    ap.add_argument("--paired", action="store_true", help="present the Xbox Live user token at connect")
    ap.add_argument("--address", help="console address HOST[:PORT] instead of %s (for the fake console)" % ADDRESS)
    a = ap.parse_args()
    if a.address:
        set_address(a.address)
    global PAIRED
    PAIRED = a.paired
    c = await connect()
    try:
        if a.mode == "press":
            from xbox.sg.manager import InputManager

            button = GamePadButton[a.what]
            from xbox.sg import factory

            im = c.managers.get("input") or next(m for m in c.managers.values() if isinstance(m, InputManager))
            print("pairing state:", c.pairing_state)

            async def pad(b):
                # wall-clock milliseconds, as core-node (systeminput.js); the library sends seconds
                await im._send_message(factory.gamepad(int(time.time() * 1000), b, 0, 0, 0, 0, 0, 0))

            for i in range(a.times):
                t = time.monotonic()
                await pad(button)
                await asyncio.sleep(0.1)  # core-node holds 100 ms
                await pad(GamePadButton.Clear)
                print(f"press {i + 1} {a.what} sent in {(time.monotonic() - t) * 1000:.0f} ms")
                await asyncio.sleep(a.gap)
        elif a.mode == "ackpress":
            # Gamepad with need_ack: the console's Ack names each sequence number processed or rejected,
            # so it says whether it decrypted and accepted the press, without anyone watching.
            from xbox.sg import factory
            from xbox.sg.manager import InputManager

            im = next(m for m in c.managers.values() if isinstance(m, InputManager))
            print("pairing state:", c.pairing_state)
            for name in (a.what or "PadRight").split(","):
                for b in (GamePadButton[name], GamePadButton.Clear):
                    t = time.monotonic()
                    try:
                        r = await im._send_message(
                            factory.gamepad(int(time.time() * 1000), b, 0, 0, 0, 0, 0, 0, need_ack=True)
                        )
                    except Exception as e:  # noqa: BLE001
                        r = f"error {e!r}"
                    print(f"{time.strftime('%T')} {b.name} need_ack -> {r} in {(time.monotonic() - t) * 1000:.0f} ms")
                    await asyncio.sleep(0.1)
                await asyncio.sleep(1)
        elif a.mode == "latency":
            # Press a button that changes the focused title (Nexus opens the Guide, B closes it) and
            # time the ConsoleStatus the console sends back, with the session held open.
            from xbox.sg import factory
            from xbox.sg.manager import InputManager

            im = next(m for m in c.managers.values() if isinstance(m, InputManager))

            def focus():
                try:
                    return tuple((t.aum[:20], t.disposition.has_focus) for t in c.console_status.active_titles)
                except Exception:  # noqa: BLE001
                    return None

            async def pad(b):
                await im._send_message(factory.gamepad(int(time.time() * 1000), b, 0, 0, 0, 0, 0, 0))

            for name in (a.what or "Nexu,PadB").split(","):
                before = focus()
                t = time.monotonic()
                print(f"{time.strftime('%T')} press {name}; focus {before}")
                await pad(GamePadButton[name])
                await asyncio.sleep(0.1)
                await pad(GamePadButton.Clear)
                while time.monotonic() - t < a.wait and focus() == before:
                    await asyncio.sleep(0.05)
                dt = time.monotonic() - t
                print(
                    f"{time.strftime('%T')} {name}: "
                    + (
                        f"focus changed after {dt:.2f} s: {focus()}"
                        if focus() != before
                        else f"no change in {dt:.0f} s"
                    )
                )
                await asyncio.sleep(2)
        elif a.mode == "press2":
            # As xbox-smartglass-csharp: timestamp 0, no need_ack, explicit cleared state; session held
            # open afterwards (heartbeats running) so a late or live application can be told apart.
            from xbox.sg import factory
            from xbox.sg.manager import InputManager

            im = next(m for m in c.managers.values() if isinstance(m, InputManager))
            for name in (a.what or "DPadRight").split(","):
                for b in (GamePadButton[name], GamePadButton.Clear):
                    await im._send_message(factory.gamepad(0, b, 0, 0, 0, 0, 0, 0))
                    await asyncio.sleep(0.1)
                print(f"{time.strftime('%T')} {name} sent (ts 0, no ack)", flush=True)
                await asyncio.sleep(1.5)
            await asyncio.sleep(a.wait)
        elif a.mode == "hold":
            await asyncio.sleep(a.wait)  # session held open, no input: for traces of heartbeats and status
        elif a.mode == "media":
            for _ in range(40):  # the console sends MediaState ~2 s after the channels open
                if c.media_state:
                    break
                await asyncio.sleep(0.1)
            ms = c.media_state
            print("media state:", ms)
            focused = [t.title_id for t in c.console_status.active_titles if t.disposition.has_focus]
            title = (ms.title_id if ms else 0) or (focused[0] if focused else 0)
            await c.media_command(title, MediaControlCommand[a.what])
            print(f"media {a.what} sent to title {title:#x}")
        await asyncio.sleep(1)
    finally:
        # The library's Console.disconnect() only resets its own state and never tells the console,
        # which then holds the session until heartbeats time out (~3-4 min seen 2026-12-08). Send
        # the protocol's Disconnect message first.
        try:
            from xbox.sg.enum import DisconnectReason

            await c.protocol.disconnect(DisconnectReason.AppClose)  # as core-node (reason 4)
            print("sent Disconnect (AppClose)")
            await asyncio.sleep(2)  # let it go out and be seen before the socket closes
        except Exception as e:  # noqa: BLE001
            print("disconnect message failed:", e)
        await c.disconnect()
        print("disconnected")


if __name__ == "__main__":
    asyncio.run(main())
