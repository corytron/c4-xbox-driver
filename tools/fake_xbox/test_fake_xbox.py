# Research tool (docs/remote-contract.md): never packaged; its tests run as `tools/check.sh --only fake`.
"""Self-test of the fake console (docs/remote-contract.md, B).

  local/sgvenv/bin/python -m pytest tools/fake_xbox -q

Every test starts its own FakeXbox on an OS-chosen loopback port in a thread and stops it. The reference
client (xbox.sg.console.Console) is pointed at it with a port override; broadcast and multicast discovery
are redirected to 127.0.0.1 so nothing can reach a real console.
"""

import asyncio
import contextlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from fake_xbox import FakeXbox  # noqa: E402

# isort: off
from xbox.sg.console import Console  # noqa: E402  (first: avoids the library's console/protocol import cycle)
from xbox.sg import factory, packer  # noqa: E402
from xbox.sg import protocol as proto  # noqa: E402
from xbox.sg.crypto import Crypto  # noqa: E402
from xbox.sg.enum import (  # noqa: E402
    ConnectionResult,
    ConnectionState,
    DisconnectReason,
    GamePadButton,
    PacketType,
)
from xbox.sg.manager import InputManager  # noqa: E402

# isort: on

# ---- client plumbing: the library hardcodes port 5050 in two places ---------------------------------
TARGET = {"port": 5050}
_orig_cde = asyncio.BaseEventLoop.create_datagram_endpoint


async def _cde(self, factory_, *a, remote_addr=None, **k):
    if remote_addr and remote_addr[1] == 5050:
        remote_addr = (remote_addr[0], TARGET["port"])
    return await _orig_cde(self, factory_, *a, remote_addr=remote_addr, **k)


asyncio.BaseEventLoop.create_datagram_endpoint = _cde
proto.BROADCAST = proto.MULTICAST = "127.0.0.1"
ALL_CHANNELS = dict(proto.CHANNEL_MAP)


@contextlib.contextmanager
def fake(**kw):
    kw.setdefault("log", lambda line: None)
    srv = FakeXbox(port=0, bind="127.0.0.1", control=0, **kw).start()
    TARGET["port"] = proto.PORT = srv.port
    try:
        yield srv
    finally:
        srv.stop()
        proto.CHANNEL_MAP.clear()
        proto.CHANNEL_MAP.update(ALL_CHANNELS)


def set_channels(*names):
    proto.CHANNEL_MAP.clear()
    proto.CHANNEL_MAP.update({c: u for c, u in ALL_CHANNELS.items() if c.name in names})


def run(coro, timeout=40):
    Console.__protocol__ = None
    return asyncio.run(asyncio.wait_for(coro, timeout))


async def lib_connect():
    found = await Console.discover(addr="127.0.0.1", tries=1, timeout=0.7)
    assert found, "no discovery reply"
    c = found[0]
    c.add_manager(InputManager)
    state = await c.connect()
    assert state == ConnectionState.Connected
    await asyncio.sleep(0.2)  # the StartChannelResponses arrive just after the acks
    return c


async def press(c, name, hold=0.1):
    im = next(m for m in c.managers.values() if isinstance(m, InputManager))
    await im._send_message(factory.gamepad(0, GamePadButton[name], 0, 0, 0, 0, 0, 0))
    await asyncio.sleep(hold)
    await im._send_message(factory.gamepad(0, GamePadButton.Clear, 0, 0, 0, 0, 0, 0))


async def hangup(c, send_disconnect=True):
    if send_disconnect:
        await c.protocol.disconnect(DisconnectReason.AppClose)
        await asyncio.sleep(0.2)
    c.protocol.started = False
    c.protocol._transport.close()
    Console.__protocol__._transport.close()


def ctl(srv, cmd, **kw):
    with socket.create_connection(("127.0.0.1", srv.control_port), timeout=3) as s:
        s.sendall((json.dumps(dict(cmd=cmd, **kw)) + "\n").encode())
        return json.loads(s.makefile().readline())


def kinds(srv, type_):
    return [e for e in ctl(srv, "events")["events"] if e["type"] == type_]


def wait_for(pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


# ---- a raw client for the cases the library cannot do (resends, silence, discovery) -----------------
class Raw:
    def __init__(self, srv):
        self.addr = ("127.0.0.1", srv.port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))

    def close(self):
        self.sock.close()

    def recv(self, timeout):
        self.sock.settimeout(timeout)
        try:
            return self.sock.recvfrom(4096)[0]
        except socket.timeout:
            return None

    def discover(self, timeout=1.0):
        self.sock.sendto(packer.pack(factory.discovery()), self.addr)
        data = self.recv(timeout)
        return packer.unpack(data) if data else None

    def request(self, cert_pub):
        crypto = Crypto(cert_pub)
        msg = factory.connect(
            uuid.uuid4(), crypto.pubkey_type, crypto.pubkey_bytes, crypto.generate_iv(), "", "", 0, 0, 1
        )
        return crypto, packer.pack(msg, crypto)

    def response(self, crypto, timeout):
        data = self.recv(timeout)
        return packer.unpack(data, crypto) if data else None


def raw_session(srv, raw):
    """Discover, send one ConnectRequest, return (crypto, bytes sent, ConnectResponse or None)."""
    crypto, data = raw.request(raw.discover().unprotected_payload.cert.pubkey)
    raw.sock.sendto(data, raw.addr)
    return crypto, data, raw.response(crypto, 2)


# ---- tests ------------------------------------------------------------------------------------------
def test_discovery_reply():
    with fake() as srv:
        raw = Raw(srv)
        r = raw.discover().unprotected_payload
        assert r.name == "XBOX"
        assert r.cert.liveid == "FD00112233445566"
        assert int(r.flags.value) == 0x6
        assert r.type.name == "XboxOne"
        assert r.cert.pubkey.curve.name == "secp256r1"
        raw.close()


def test_library_client_press_applied_at_once():
    with fake() as srv:
        set_channels("SystemInput", "SystemMedia", "SystemText", "SystemInputTVRemote")

        async def go():
            c = await lib_connect()
            assert c.pairing_state.name == "NotPaired"
            t = time.monotonic()
            await press(c, "DPadRight")
            assert wait_for(lambda: kinds(srv, "applied"), 1.0)
            assert time.monotonic() - t < 1.0
            await hangup(c)

        run(go())
        applied = kinds(srv, "applied")
        assert [(e["buttons"], e["held"], e["session"]) for e in applied] == [("DPadRight", False, 1)]
        closes = kinds(srv, "close")
        assert [c["reason"] for c in closes] == ["disconnect"]
        chans = ctl(srv, "sessions")["sessions"][0]["channels"]
        assert chans == {"SystemInput": 148, "SystemInputTVRemote": 149, "SystemMedia": 150, "SystemText": 151}


def test_systembroadcast_holds_input_until_teardown():
    with fake() as srv:

        async def go():
            c = await lib_connect()  # the library opens all five channels, SystemBroadcast included
            await press(c, "DPadRight")
            await press(c, "PadB")
            await asyncio.sleep(0.5)
            assert kinds(srv, "applied") == []  # held while the session is open
            assert ctl(srv, "sessions")["sessions"][0]["held"] == 2
            await hangup(c)  # Disconnect: teardown at once

        run(go())
        assert wait_for(lambda: len(kinds(srv, "applied")) == 2)
        applied, close = kinds(srv, "applied"), kinds(srv, "close")[0]
        assert [e["buttons"] for e in applied] == ["DPadRight", "PadB"]
        assert all(e["held"] for e in applied) and applied[0]["t"] >= close["t"] - 0.01
        assert close["held"] == 2


def test_systembroadcast_blocks_new_connects_until_teardown():
    with fake() as srv:
        raw = Raw(srv)

        async def go():
            c = await lib_connect()  # session 1, SystemBroadcast open
            crypto, data = raw.request(raw.discover().unprotected_payload.cert.pubkey)
            raw.sock.sendto(data, raw.addr)
            assert await asyncio.to_thread(raw.response, crypto, 1.5) is None, "answered while SystemBroadcast was open"
            assert ctl(srv, "sessions")["queued"] == 1
            assert len(kinds(srv, "open")) == 1
            await hangup(c)
            return await asyncio.to_thread(raw.response, crypto, 3)  # the held ConnectRequest, answered after teardown

        resp = run(go())
        assert resp is not None and resp.protected_payload.connect_result == ConnectionResult.Success
        assert resp.protected_payload.participant_id == 2
        assert [e["type"] for e in ctl(srv, "events")["events"]] == ["open", "close", "open"]
        raw.close()


def test_identical_resent_connect_request_opens_two_sessions():
    with fake() as srv:
        raw = Raw(srv)
        crypto, data, r1 = raw_session(srv, raw)
        raw.sock.sendto(data, raw.addr)  # byte-identical resend
        deadline, ids = time.monotonic() + 2, [r1.protected_payload.participant_id]
        while len(ids) < 2 and time.monotonic() < deadline:
            r = raw.response(crypto, 0.3)
            if r is not None and r.header.pkt_type == PacketType.ConnectResponse:
                ids.append(r.protected_payload.participant_id)
        assert ids == [1, 2]
        assert len(kinds(srv, "open")) == 2
        raw.close()


def test_linger_after_silence():
    with fake(linger=1.0) as srv:
        raw = Raw(srv)
        _, _, r = raw_session(srv, raw)
        assert r is not None
        assert wait_for(lambda: kinds(srv, "close"), 3.0)
        c = kinds(srv, "close")[0]
        assert c["reason"] == "linger" and 0.9 <= c["t"] - kinds(srv, "open")[0]["t"] <= 1.6
        raw.close()


def test_heartbeats_keep_a_live_session_open_and_console_sends_its_own():
    with fake(linger=4.0) as srv:
        set_channels("SystemInput")

        async def go():
            c = await lib_connect()
            await asyncio.sleep(6)  # longer than the linger: only the client's 3 s heartbeats keep it
            assert ctl(srv, "sessions")["sessions"][0]["state"] == "open"
            await press(c, "DPadLeft")
            assert wait_for(lambda: kinds(srv, "applied"), 1.0)
            await hangup(c)

        run(go())


def test_sleep_makes_everything_silent_and_wake_restores():
    with fake() as srv:
        raw = Raw(srv)
        pub = raw.discover().unprotected_payload.cert.pubkey
        _, _, r = raw_session(srv, raw)
        assert r is not None
        assert ctl(srv, "sleep")["asleep"] is True
        assert raw.discover(1.0) is None  # silent to discovery
        crypto, data = raw.request(pub)
        raw.sock.sendto(data, raw.addr)
        assert raw.response(crypto, 1.0) is None  # and to ConnectRequests
        sess = ctl(srv, "sessions")
        assert sess["asleep"] and sess["sessions"][0]["state"] == "closed" and sess["sessions"][0]["reason"] == "sleep"
        assert ctl(srv, "wake")["asleep"] is False
        assert raw.discover(2.0) is not None
        raw.close()


def test_reset_clears_events_and_sessions():
    with fake() as srv:
        raw = Raw(srv)
        raw_session(srv, raw)
        assert len(kinds(srv, "open")) == 1
        ctl(srv, "reset")
        assert ctl(srv, "events")["events"] == [] and ctl(srv, "sessions")["sessions"] == []
        _, _, r = raw_session(srv, raw)
        assert r.protected_payload.participant_id == 1  # numbering restarts
        raw.close()


def test_events_since_and_loss_command_and_udp_control():
    with fake() as srv:
        raw = Raw(srv)
        raw_session(srv, raw)
        e = ctl(srv, "events")
        assert e["next"] == 1 and ctl(srv, "events", since=1)["events"] == []
        assert ctl(srv, "loss", p=0.25) == {"ok": True, "loss": 0.25} and srv.loss == 0.25
        assert ctl(srv, "loss", p=7)["ok"] is False and ctl(srv, "nonsense")["ok"] is False
        ctl(srv, "loss", p=0)
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.settimeout(2)
        u.sendto(b'{"cmd":"sessions"}', ("127.0.0.1", srv.control_port))
        assert json.loads(u.recvfrom(4096)[0])["sessions"][0]["state"] == "open"
        u.close(), raw.close()


def test_fragmented_console_status_is_reassembled_by_the_client():
    with fake(fragment_every=1) as srv:
        set_channels("SystemInput")

        async def go():
            c = await lib_connect()
            await asyncio.sleep(0.5)
            st = c.console_status
            assert st.active_titles[0].aum.startswith("Xbox.Dashboard")
            await hangup(c)

        run(go())
        # fragments are need_ack: the client acked both, so nothing is left pending
        assert ctl(srv, "sessions")["sessions"][0]["pending"] == 0


def test_same_seed_same_console_identity():
    a, b, c = (FakeXbox(seed=s, log=lambda x: None) for s in (7, 7, 8))
    assert a.key.private_numbers() == b.key.private_numbers() != c.key.private_numbers()
    assert a.uuid == b.uuid != c.uuid


@pytest.mark.parametrize("seed", [2, 3])
def test_loss_is_seeded_and_connects_with_a_single_send_or_times_out_cleanly(seed):
    import sg_probe  # the probe's single-send patch on the library: one ConnectRequest, never resent

    sg_probe.CONNECT_WAIT = 6
    with fake(loss=0.3, seed=seed) as srv:
        set_channels("SystemInput")

        async def go():
            found = await Console.discover(addr="127.0.0.1", tries=6, timeout=3.5)  # discovery itself is lossy
            if not found:
                return "no discovery"
            c = found[0]
            c.add_manager(InputManager)
            try:
                await asyncio.wait_for(c.connect(), 25)
            except (asyncio.TimeoutError, proto.ProtocolError):
                return "timeout"
            await asyncio.sleep(0.3)
            await press(c, "PadA")
            await asyncio.sleep(0.5)
            await hangup(c)
            return "connected"

        outcome = run(go(), 60)
        assert outcome in ("connected", "timeout", "no discovery")
        assert len(kinds(srv, "open")) <= 1  # a single send can never open a second session
        if outcome == "connected":
            assert len(kinds(srv, "open")) == 1


def test_loss_seed_gives_the_same_drops():
    def drops(seed):
        out = []
        with fake(loss=0.5, seed=seed, log=out.append) as srv:
            raw = Raw(srv)
            for _ in range(12):
                raw.sock.sendto(packer.pack(factory.discovery()), raw.addr)
                time.sleep(0.03)
            time.sleep(0.2)
            raw.close()
        return ["drop" if "drop" in l else "reply" for l in out if "drop" in l or "discovery" in l]  # noqa: E741

    a = drops(5)
    assert a == drops(5) and 0 < a.count("drop") < len(a) and a != drops(6)


def test_sg_probe_status_against_the_fake():
    with fake() as srv:
        out = subprocess.run(
            [
                sys.executable,
                os.path.join(ROOT, "tools", "sg_probe.py"),
                "--address",
                "127.0.0.1:%d" % srv.port,
                "status",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert out.returncode == 0, out.stdout + out.stderr
        assert "Connected" in out.stdout and "sent Disconnect (AppClose)" in out.stdout
        assert [e["type"] for e in ctl(srv, "events")["events"]] == ["open", "close"]
