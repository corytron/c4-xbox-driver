#!/usr/bin/env python3
# Research tool (docs/remote-contract.md): never packaged; its tests run as `tools/check.sh --only fake`.
"""Fake Xbox Series X for the SmartGlass remote tests (docs/remote-contract.md, piece B).

A UDP server on the SmartGlass port that behaves as the console was measured to behave
(docs/power-design.md 13 to 13c), built on xbox-smartglass-core 1.3's own structs, packer and
crypto (the server side is not in the library, so the console role is written here).

  local/sgvenv/bin/python tools/fake_xbox/fake_xbox.py --port 5050 --control 5051 [--bind 127.0.0.1]
        [--loss P] [--seed S] [--linger S] [--fragment-every N]

Never talks to anything but the addresses that send to it. See README.md for the model and the
control-port protocol. One log line per event goes to stdout.
"""

import argparse
import asyncio
import datetime
import hashlib
import json
import random
import sys
import threading
import time
import uuid

from cryptography import x509
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID
from xbox.sg import factory, packer
from xbox.sg.constants import MessageTarget
from xbox.sg.crypto import Crypto
from xbox.sg.enum import (
    ActiveTitleLocation,
    ClientType,
    ConnectionResult,
    GamePadButton,
    MessageType,
    PacketType,
    PairedIdentityState,
    PrimaryDeviceFlag,
    PublicKeyType,
    SGResultCode,
)
from xbox.sg.packet import message, simple
from xbox.sg.utils.adapters import CertificateInfo

ACK_CHANNEL = 0x1000000000000000
FIRST_CHANNEL = 148
HEARTBEAT = 3.0
RESEND_EVERY = 1.0
RESEND_MAX = 5
STATUS_EVERY = 30.0

SERVICES = {
    MessageTarget.SystemInputUUID: "SystemInput",
    MessageTarget.SystemInputTVRemoteUUID: "SystemInputTVRemote",
    MessageTarget.SystemMediaUUID: "SystemMedia",
    MessageTarget.SystemTextUUID: "SystemText",
    MessageTarget.SystemBroadcastUUID: "SystemBroadcast",
}


def button_name(code):
    try:
        return GamePadButton(code).name
    except ValueError:
        return "0x%X" % code


class Session:
    def __init__(self, n, pid, crypto, addr, now):
        self.n = n  # 1-based, in the order the console opened them
        self.pid = pid  # participant id the client must put in source_participant_id
        self.crypto = crypto
        self.addr = addr
        self.opened = now
        self.last_heard = now
        self.seq = 0  # the console's own sequence counter (acks included)
        self.seen = set()  # client sequence numbers already processed (resends are re-acked only)
        self.channels = {}  # service name -> channel id
        self.next_channel = FIRST_CHANNEL
        self.pending = {}  # seq -> [packed bytes, last sent, tries]
        self.next_heartbeat = now + HEARTBEAT
        self.next_status = now + STATUS_EVERY
        self.buttons = 0  # last gamepad state (for Clear -> button detection)
        self.held = []  # presses held back while SystemBroadcast is open: (sent time, code)
        self.broadcast = False
        self.closing_at = None  # delayed teardown (--broadcast-disconnect-delay)
        self.closed = False
        self.close_reason = None

    def summary(self, now):
        return {
            "session": self.n,
            "pid": self.pid,
            "state": "closed" if self.closed else "open",
            "reason": self.close_reason,
            "addr": "%s:%d" % self.addr,
            "age": round(now - self.opened, 3),
            "idle": round(now - self.last_heard, 3),
            "channels": dict(self.channels),
            "broadcast": self.broadcast,
            "held": len(self.held),
            "pending": len(self.pending),
        }


class FakeXbox:
    def __init__(
        self,
        port=5050,
        bind="127.0.0.1",
        loss=0.0,
        seed=0,
        linger=10.0,
        control=None,
        fragment_every=0,
        liveid="FD00112233445566",
        name="XBOX",
        log=None,
        broadcast_disconnect_delay=0.0,
        status_every=STATUS_EVERY,
        input_warmup=0.0,
    ):
        self.bind, self.req_port, self.req_control = bind, port, control
        self.loss, self.seed, self.linger = loss, seed, linger
        self.fragment_every, self.liveid, self.name = fragment_every, liveid, name
        self.broadcast_disconnect_delay = broadcast_disconnect_delay
        # The real console drops a press that arrives less than about 1 s after the session's last
        # channel opened (0 and 0.3 s lost it, 1 s delivered it: docs/power-design.md 13d).
        self.input_warmup = input_warmup
        self.status_every = status_every
        self.log_fn = log
        self.port = self.control_port = None
        self.rng = random.Random(seed)
        secret = int.from_bytes(hashlib.sha256(b"fake-xbox-%d" % seed).digest(), "big")
        self.key = ec.derive_private_key(secret % (2**255) + 1, ec.SECP256R1(), default_backend())
        self.cert = self._make_cert()
        self.uuid = uuid.UUID(bytes=hashlib.sha256(b"fake-xbox-uuid-%d" % seed).digest()[:16])
        self._thread = self._loop = self._stop = None
        self._ready = threading.Event()
        self._init_state()

    # ---- state -------------------------------------------------------------------------------
    def _init_state(self):
        self.asleep = False
        self.sessions = []  # every session ever opened since the last reset
        self.events = []
        self.queued = []  # ConnectRequests held while a SystemBroadcast session blocks
        self.status_count = 0
        self.next_pid = 1
        self.t0 = time.monotonic()

    def now(self):
        return time.monotonic() - self.t0

    def log(self, text):
        line = "%9.3f %s" % (self.now(), text)
        if self.log_fn:
            self.log_fn(line)
        else:
            print(line, flush=True)

    def event(self, type_, **kw):
        ev = {"n": len(self.events), "t": round(self.now(), 3), "type": type_}
        ev.update(kw)
        self.events.append(ev)
        return ev

    def _make_cert(self):
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, self.liveid)])
        start = datetime.datetime(2020, 1, 1)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(self.key.public_key())
            .serial_number(1 + self.seed)
            .not_valid_before(start)
            .not_valid_after(start + datetime.timedelta(days=365 * 40))
            .sign(self.key, hashes.SHA256(), default_backend())
        )
        return CertificateInfo(cert.public_bytes(Encoding.DER))

    # ---- wire --------------------------------------------------------------------------------
    def _send(self, data, addr, what):
        if self.rng.random() < self.loss:
            self.log("drop out %s" % what)
            return
        self.transport.sendto(data, addr)

    def _blocked(self):
        return any(s.broadcast and not s.closed for s in self.sessions)

    def datagram(self, data, addr):
        if self.asleep:
            return
        if self.rng.random() < self.loss:
            self.log("drop in %d B from %s:%d" % (len(data), *addr))
            return
        try:
            ptype = PacketType(int.from_bytes(data[:2], "big"))
        except ValueError:
            self.log("ignored unknown packet type from %s:%d" % addr)
            return
        try:
            if ptype == PacketType.DiscoveryRequest:
                self._on_discovery(addr)
            elif ptype == PacketType.ConnectRequest:
                self._on_connect(data, addr)
            elif ptype == PacketType.Message:
                self._on_message(data, addr)
            else:
                self.log("ignored %s" % ptype.name)
        except Exception as e:  # noqa: BLE001
            self.log("bad %s from %s:%d: %s: %s" % (ptype.name, addr[0], addr[1], type(e).__name__, e))

    def _on_discovery(self, addr):
        msg = simple.struct(
            header=simple.header(pkt_type=PacketType.DiscoveryResponse, version=2),
            unprotected_payload=simple.discovery_response(
                flags=int(
                    PrimaryDeviceFlag.AllowAnonymousUsers.value | PrimaryDeviceFlag.AllowAuthenticatedUsers.value
                ),
                type=ClientType.XboxOne,
                name=self.name,
                uuid=self.uuid,
                last_error=0,
                cert=self.cert,
            ),
        )
        self.log("discovery from %s:%d -> reply" % addr)
        self._send(packer.pack(msg), addr, "DiscoveryResponse")

    def _on_connect(self, data, addr):
        hdr = simple.header.parse(data)
        unprot = simple.connect_request_unprotected.parse(data[8 : 8 + hdr.unprotected_payload_length])
        if unprot.public_key_type != PublicKeyType.EC_DH_P256:
            self.log("connect from %s:%d ignored: key type %s" % (addr[0], addr[1], unprot.public_key_type))
            return
        client_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b"\x04" + bytes(unprot.public_key))
        crypto = Crypto(client_pub, privkey=self.key)
        req = packer.unpack(data, crypto)  # raises on a bad hash
        p = req.protected_payload
        if (
            p.connect_request_group_end - p.connect_request_group_start > 1
            and p.connect_request_num != p.connect_request_group_start
        ):
            self.log(
                "connect fragment %d from %s:%d ignored (authenticated connects are not modelled)"
                % (p.connect_request_num, addr[0], addr[1])
            )
            return
        if self._blocked():
            self.queued.append((crypto, addr))
            self.log(
                "connect from %s:%d held: SystemBroadcast session still open (%d queued)"
                % (addr[0], addr[1], len(self.queued))
            )
            return
        self._open_session(crypto, addr)

    def _open_session(self, crypto, addr):
        now = self.now()
        s = Session(len(self.sessions) + 1, self.next_pid, crypto, addr, now)
        self.next_pid += 1
        self.sessions.append(s)
        iv = (
            self.rng.randbytes(16)
            if hasattr(self.rng, "randbytes")
            else bytes(self.rng.getrandbits(8) for _ in range(16))
        )
        resp = simple.struct(
            header=simple.header(pkt_type=PacketType.ConnectResponse),
            unprotected_payload=simple.connect_response_unprotected(iv=iv),
            protected_payload=simple.connect_response_protected(
                connect_result=ConnectionResult.Success,
                pairing_state=PairedIdentityState.NotPaired,
                participant_id=s.pid,
            ),
        )
        self.event("open", session=s.n, pid=s.pid, addr="%s:%d" % addr)
        self.log("session %d open pid=%d for %s:%d" % (s.n, s.pid, addr[0], addr[1]))
        self._send(packer.pack(resp, crypto), addr, "ConnectResponse")
        self._loop.call_later(0.02, self._send_status, s)

    def _find(self, pid):
        for s in self.sessions:
            if s.pid == pid and not s.closed:
                return s
        return None

    def _on_message(self, data, addr):
        hdr = message.header.parse(data)
        s = self._find(hdr.source_participant_id)
        if s is None:
            self.log("message from unknown participant %d at %s:%d dropped" % (hdr.source_participant_id, *addr))
            return
        msg = packer.unpack(data, s.crypto)
        now = self.now()
        s.last_heard = now
        s.addr = addr
        h = msg.header
        seq, mtype = h.sequence_number, h.flags.msg_type
        if h.flags.need_ack:
            self._ack(s, seq)
        if seq in s.seen:
            self.log("session %d: resent seq %d %s (re-acked only)" % (s.n, seq, mtype.name))
            return
        s.seen.add(seq)
        if mtype == MessageType.Ack:
            for n in list(msg.protected_payload.processed_list) + list(msg.protected_payload.rejected_list):
                s.pending.pop(n, None)
        elif mtype == MessageType.LocalJoin:
            self.log("session %d: LocalJoin %r" % (s.n, msg.protected_payload.display_name))
        elif mtype == MessageType.StartChannelRequest:
            self._start_channel(s, msg)
        elif mtype == MessageType.Gamepad:
            self._gamepad(s, h.channel_id, msg.protected_payload.buttons)
        elif mtype == MessageType.MediaCommand:
            p = msg.protected_payload
            cmd = p.command.name if hasattr(p.command, "name") else str(p.command)
            on_media = s.channels.get("SystemMedia") == h.channel_id
            self.event(
                "media",
                session=s.n,
                command=cmd,
                title_id=p.title_id,
                request_id=p.request_id,
                on_media_channel=on_media,
            )
            self.log(
                "session %d: MEDIA %s to title %08x%s" % (s.n, cmd, p.title_id, "" if on_media else " (WRONG CHANNEL)")
            )
        elif mtype == MessageType.Disconnect:
            self._disconnect(s, msg.protected_payload.reason)
        else:
            self.log("session %d: %s seq %d" % (s.n, mtype.name, seq))

    def _ack(self, s, seq):
        m = factory.acknowledge(max(seq - 1, 0), [seq], [], channel_id=ACK_CHANNEL, target_participant_id=s.pid)
        self._emit(s, m, False)

    def _emit(self, s, m, track):
        """Number, pack and send one message; a need_ack message is kept for resending."""
        s.seq += 1
        m.header(sequence_number=s.seq)
        data = packer.pack(m, s.crypto)
        if track:
            s.pending[s.seq] = [data, self.now(), 1]
        self._send(data, s.addr, "%s seq %d" % (m.header.flags.msg_type.name, s.seq))
        return s.seq

    def _start_channel(self, s, msg):
        p = msg.protected_payload
        svc = SERVICES.get(p.service, str(p.service))
        cid = s.next_channel
        s.next_channel += 1
        s.channels[svc] = cid
        s.channel_t = self.now()
        if svc == "SystemBroadcast":
            s.broadcast = True
        self.log(
            "session %d: StartChannel %s -> %d%s"
            % (s.n, svc, cid, "  (input now held until teardown)" if svc == "SystemBroadcast" else "")
        )
        resp = message.struct(
            header=factory._message_header(
                MessageType.StartChannelResponse, need_ack=True, target_participant_id=s.pid
            ),
            protected_payload=message.start_channel_response(
                channel_request_id=p.channel_request_id, target_channel_id=cid, result=SGResultCode.SG_E_SUCCESS
            ),
        )
        self._emit(s, resp, True)

    def _gamepad(self, s, channel_id, buttons):
        code = int(buttons.value if hasattr(buttons, "value") else buttons)
        if s.channels.get("SystemInput") != channel_id:
            self.log(
                "session %d: gamepad on channel %d ignored (SystemInput is %s)"
                % (s.n, channel_id, s.channels.get("SystemInput"))
            )
            return
        before, s.buttons = s.buttons, code
        if before != 0 or code == 0:
            return
        since = self.now() - getattr(s, "channel_t", 0)
        if since < self.input_warmup:
            self.event("dropped", session=s.n, buttons=button_name(code), code=code, since_channel=round(since, 3))
            self.log("session %d: %s DROPPED (%.2f s after the last channel opened)" % (s.n, button_name(code), since))
            return
        if s.broadcast:
            s.held.append((round(self.now(), 3), code))
            self.log("session %d: %s held (SystemBroadcast open)" % (s.n, button_name(code)))
        else:
            self._apply(s, code, None)

    def _apply(self, s, code, sent):
        kw = {"held": sent is not None}
        if sent is not None:
            kw["sent_t"] = sent
        self.event("applied", session=s.n, buttons=button_name(code), code=code, **kw)
        self.log(
            "session %d: APPLIED %s%s"
            % (s.n, button_name(code), " (held since %.3f)" % sent if sent is not None else "")
        )

    def _disconnect(self, s, reason):
        if s.broadcast and self.broadcast_disconnect_delay > 0 and s.closing_at is None:
            s.closing_at = self.now() + self.broadcast_disconnect_delay
            self.log(
                "session %d: Disconnect %s, teardown in %.1f s (SystemBroadcast open)"
                % (s.n, reason.name, self.broadcast_disconnect_delay)
            )
        else:
            self.close(s, "disconnect")

    def close(self, s, reason, apply_held=True):
        if s.closed:
            return
        s.closed, s.close_reason = True, reason
        held = len(s.held)
        for sent, code in s.held:
            if apply_held:
                self._apply(s, code, sent)
        s.held = []
        self.event(
            "close", session=s.n, reason=reason, held=held if apply_held else 0, discarded=0 if apply_held else held
        )
        self.log("session %d closed (%s)" % (s.n, reason))

    # ---- ConsoleStatus ---------------------------------------------------------------------------
    def _status_payload(self):
        return message.console_status(
            live_tv_provider=0,
            major_version=10,
            minor_version=0,
            build_number=25398,
            locale="en-US",
            active_titles=[
                {
                    "title_id": 714681658,
                    "disposition": {"has_focus": True, "title_location": ActiveTitleLocation.Full},
                    "product_id": uuid.UUID(int=0),
                    "sandbox_id": uuid.UUID(int=0),
                    "aum": "Xbox.Dashboard_8wekyb3d8bbwe!Xbox.Dashboard.Application",
                }
            ],
        )

    def _send_status(self, s):
        if s.closed or self.asleep:
            return
        self.status_count += 1
        payload = self._status_payload()
        if self.fragment_every and self.status_count % self.fragment_every == 0:
            raw = payload.build()
            half = len(raw) // 2
            begin = s.seq + 1
            end = begin + 2
            for part in (raw[:half], raw[half:]):
                m = message.struct(
                    header=factory._message_header(
                        MessageType.ConsoleStatus, is_fragment=True, need_ack=True, target_participant_id=s.pid
                    ),
                    protected_payload=message.fragment(sequence_begin=begin, sequence_end=end, data=part),
                )
                self._emit(s, m, True)
            self.log(
                "session %d: ConsoleStatus #%d sent fragmented (seq %d-%d)" % (s.n, self.status_count, begin, end - 1)
            )
        else:
            m = message.struct(
                header=factory._message_header(MessageType.ConsoleStatus, need_ack=True, target_participant_id=s.pid),
                protected_payload=payload,
            )
            seq = self._emit(s, m, True)
            self.log("session %d: ConsoleStatus #%d seq %d" % (s.n, self.status_count, seq))

    # ---- timers ----------------------------------------------------------------------------------
    def tick(self):
        if self.asleep:
            return
        now = self.now()
        for s in self.sessions:
            if s.closed:
                continue
            if s.closing_at is not None and now >= s.closing_at:
                self.close(s, "disconnect")
                continue
            if now - s.last_heard >= self.linger:
                self.close(s, "linger")
                continue
            if now >= s.next_heartbeat:
                s.next_heartbeat = now + HEARTBEAT
                self._emit(s, factory.acknowledge(s.seq, [], [], need_ack=True, target_participant_id=s.pid), True)
            if self.status_every and now >= s.next_status:
                s.next_status = now + self.status_every
                self._send_status(s)
            for seq, p in list(s.pending.items()):
                if now - p[1] >= RESEND_EVERY:
                    if p[2] >= RESEND_MAX:
                        del s.pending[seq]
                        continue
                    p[1], p[2] = now, p[2] + 1
                    self._send(p[0], s.addr, "resend seq %d" % seq)
        while self.queued and not self._blocked():
            crypto, addr = self.queued.pop(0)
            self.log("answering held connect from %s:%d" % addr)
            self._open_session(crypto, addr)

    # ---- control port ----------------------------------------------------------------------------
    def command(self, req):
        cmd = req.get("cmd")
        if cmd == "sleep":
            if not self.asleep:
                for s in self.sessions:
                    self.close(s, "sleep", apply_held=False)
                self.queued = []
                self.asleep = True
                self.log("asleep: silent to everything")
            return {"ok": True, "asleep": True}
        if cmd == "wake":
            self.asleep = False
            self.log("awake")
            return {"ok": True, "asleep": False}
        if cmd == "events":
            since = int(req.get("since", 0))
            return {"ok": True, "events": self.events[since:], "next": len(self.events)}
        if cmd == "sessions":
            now = self.now()
            return {
                "ok": True,
                "asleep": self.asleep,
                "queued": len(self.queued),
                "sessions": [s.summary(now) for s in self.sessions],
            }
        if cmd == "reset":
            for s in self.sessions:
                if not s.closed:
                    s.closed = True
            self._init_state()
            self.log("reset")
            return {"ok": True}
        if cmd == "loss":
            p = float(req.get("p", 0))
            if not 0 <= p <= 1:
                return {"ok": False, "error": "p must be 0..1"}
            self.loss = p
            self.log("loss %.3f" % p)
            return {"ok": True, "loss": p}
        return {"ok": False, "error": "unknown cmd %r (sleep wake events sessions reset loss)" % cmd}

    def _handle_line(self, line):
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                raise ValueError("not an object")
        except ValueError as e:
            return {"ok": False, "error": "bad json: %s" % e}
        return self.command(req)

    # ---- lifecycle -------------------------------------------------------------------------------
    async def _main(self):
        self._loop = asyncio.get_running_loop()
        outer = self

        class Proto(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                outer.transport = transport

            def datagram_received(self, data, addr):
                outer.datagram(data, addr)

        await self._loop.create_datagram_endpoint(Proto, local_addr=(self.bind, self.req_port))
        self.port = self.transport.get_extra_info("sockname")[1]
        servers = []
        if self.req_control is not None:

            async def tcp(reader, writer):
                while True:
                    line = await reader.readline()
                    if not line:
                        break
                    if line.strip():
                        writer.write((json.dumps(outer._handle_line(line)) + "\n").encode())
                        await writer.drain()
                writer.close()

            class CtlUdp(asyncio.DatagramProtocol):
                def connection_made(self, transport):
                    self.transport = transport

                def datagram_received(self, data, addr):
                    self.transport.sendto((json.dumps(outer._handle_line(data)) + "\n").encode(), addr)

            srv = await asyncio.start_server(tcp, self.bind, self.req_control)
            self.control_port = srv.sockets[0].getsockname()[1]
            await self._loop.create_datagram_endpoint(CtlUdp, local_addr=(self.bind, self.control_port))
            servers.append(srv)
        self.log(
            "fake Xbox %s (%s) on %s:%d, control %s, loss %.2f, seed %d, linger %.1f s"
            % (self.name, self.liveid, self.bind, self.port, self.control_port, self.loss, self.seed, self.linger)
        )
        self._ready.set()
        self._stop = asyncio.Event()
        while not self._stop.is_set():
            self.tick()
            try:
                await asyncio.wait_for(self._stop.wait(), 0.05)
            except asyncio.TimeoutError:
                pass
        for s in servers:
            s.close()
        self.transport.close()

    def run_forever(self):
        asyncio.run(self._main())

    def start(self):
        """Run in a background thread (for the tests); returns once the sockets are bound."""

        def run():
            try:
                asyncio.run(self._main())
            finally:
                self._ready.set()

        self._thread = threading.Thread(target=run, daemon=True)
        self._thread.start()
        self._ready.wait(10)
        return self

    def stop(self):
        if self._thread and self._loop:
            self._loop.call_soon_threadsafe(self._stop.set)
            self._thread.join(5)


def main():
    ap = argparse.ArgumentParser(description="Fake Xbox Series X SmartGlass console")
    ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--control", type=int, help="JSON-lines control port (TCP and UDP)")
    ap.add_argument("--loss", type=float, default=0.0, help="drop probability per datagram, each direction")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--linger", type=float, default=10.0, help="seconds of client silence before teardown")
    ap.add_argument(
        "--fragment-every", type=int, default=0, metavar="N", help="send every Nth ConsoleStatus fragmented"
    )
    ap.add_argument("--liveid", default="FD00112233445566")
    ap.add_argument("--name", default="XBOX")
    ap.add_argument(
        "--input-warmup",
        type=float,
        default=0.0,
        metavar="S",
        help="drop a press arriving less than S s after the last channel opened (real console: about 1)",
    )
    ap.add_argument(
        "--broadcast-disconnect-delay",
        type=float,
        default=0.0,
        metavar="S",
        help="a Disconnect on a session with SystemBroadcast open tears down after S seconds (0: at once)",
    )
    ap.add_argument(
        "--status-every", type=float, default=STATUS_EVERY, help="seconds between ConsoleStatus messages (0: never)"
    )
    a = ap.parse_args()
    srv = FakeXbox(
        port=a.port,
        bind=a.bind,
        loss=a.loss,
        seed=a.seed,
        linger=a.linger,
        control=a.control,
        fragment_every=a.fragment_every,
        liveid=a.liveid,
        name=a.name,
        broadcast_disconnect_delay=a.broadcast_disconnect_delay,
        status_every=a.status_every,
        input_warmup=a.input_warmup,
    )
    try:
        srv.run_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
