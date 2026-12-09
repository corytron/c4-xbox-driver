#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Generate tests/fixtures/sg_vectors.lua from the OpenXbox reference (xbox-smartglass-core-python 1.3).

Run: local/sgvenv/bin/python -I tools/sg_vectors.py
Every expected value below comes from the reference packer/parser, never from sg.lua. The Lua
spec (tests/spec/sg_spec.lua) feeds the same inputs to sg.lua and compares byte for byte.
Representation used in the fixture (same as sg.lua): binary values are Lua strings, 64-bit
values are 8-byte big-endian strings, datagrams are lowercase hex ("hex" keys).

Four groups:
  capture    every packet of sg_capture.pcap decoded by the reference (secret from tests/conftest.py)
  encode     packets built by the reference packer with fixed keys, IVs and sequence numbers
  kdf        a fixed P-256 private key and console public key -> the reference expanded secret
  discovery  a real Series X discovery reply (read-only UDP, 2026-12-08) parsed by the reference
"""

import os
import sys
import uuid
from binascii import unhexlify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "local", "sgvenv", "lib", "python3.9", "site-packages"))

import dpkt  # noqa: E402
import xbox.sg.console  # noqa: E402,F401 (import order: console first avoids a cycle)
from construct import Container  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.hazmat.primitives.serialization import load_pem_private_key  # noqa: E402
from xbox.sg import (  # noqa: E402
    enum,
    factory,
    packer,
    protocol,  # noqa: E402
)
from xbox.sg.constants import AndroidClientInfo, MessageTarget  # noqa: E402
from xbox.sg.crypto import Crypto  # noqa: E402
from xbox.sg.enum import MessageType, PublicKeyType  # noqa: E402
from xbox.sg.packet import message, simple  # noqa: E402

PCAP = os.path.join(ROOT, "local", "sgcore-master", "tests", "data", "sg_capture.pcap")
OUT = os.path.join(ROOT, "tests", "fixtures", "sg_vectors.lua")
CAPTURE_SECRET = unhexlify(
    "82bba514e6d19521114940bd65121af234c53654a8e67add7710b3725db44f77"
    "30ed8e3da7015a09fe0f08e9bef3853c0506327eb77c9951769d923d863a2f5e"
)

# Fixed P-256 pair (the Phase 0a probe's): our private key and a console public key.
PRIV_PEM = """-----BEGIN PRIVATE KEY-----
MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgHy49TFtqeYgfLj1M
W2p5iB8uPUxbanmIHy49TFtqeYihRANCAAS9fHO4iy6bTO2mICKy2ovhMZOltW7c
JuffeELiTNC16wYFrae9qDrGorgNfjFAQPpH/xa4O6yFztsBRFG7fOca
-----END PRIVATE KEY-----
"""
CONSOLE_PUB = unhexlify(
    "04160b0615159ebbdf7fd4b1194d42b2986c6b2cccad799521b8b326292b6419b3"
    "93a20e124ad2a56ecea74f8dae84d8d91d0f5ac4a33f221226d1681cd12552ca"
)

# A Discovery Response (0xDD01): the reference library's own sample
# (xbox-smartglass-core-python tests/data/packets/discovery_response, MIT), not this house's console.
DISCOVERY_HEX = "dd0102440002000000020001000758626f784f6e6500002444453330354435342d373542342d343331422d414442322d45423642394535343630313400000000000207308202033081eca003020102020101300d06092a864886f70d01010b0500300f310d300b06035504030c0452757374301e170d3137303933303135323534325a170d3138303933303135323534325a30163114301206035504030c0b46464646464646464646463059301306072a8648ce3d020106082a8648ce3d030107034200041815d5382df79bd792a8d8342fbc717eacef6a258f779279e5463573e06bf84c6a88fac904870bf3a26f856e65f483195c4323eef47a048f23a031da6bd0929da32f302d300b0603551d0f04040302030830130603551d25040c300a06082b0601050507030230090603551d2304023000300d06092a864886f70d01010b050003820101000358f27cfcf7b5e6957aaf8182c637a0d77be65476859bc794c9cfd96630df690705d8a809345d2deca92fb38bf98fd0c32e334b58cb784f104f1f37fa861aefd1976aa35f358bab8e4a5b85360dbc49d2bdb82a59ca955791af6161b76f38b78f2d429e0a697d938dec14cf8d204affda862c4ef5a0ec18b108a85bdd109da776773fff1f5ad46f4d58eec8ea55a4ed973e6b1bb0341ce487cd79c955afd284f38af19e90b4088d6e0e1b98f220eadb4148057518f79ae58dd7dc05cb601f1fe8771b4c65d2c346e653715809fe02f14fc87a32056d61ce622b0f4c0ff88b43b429995af94745bd29d30a38f38a47718ae031f9b5ae3493618b5e3b124c440e"  # noqa: E501

U64_FIELDS = {"channel_id", "target_channel_id", "timestamp", "device_capabilities"}
ALL_ONES = b"\xff" * 8
CH_ACK = (0x1000000000000000).to_bytes(8, "big")


class Hex(object):
    def __init__(self, b):
        self.b = bytes(b)


# --- Lua serializer -------------------------------------------------------------------------
def lua_str(b):
    if isinstance(b, str):
        b = b.encode("utf-8")
    out = []
    for c in b:
        if 32 <= c < 127 and chr(c) not in '"\\':
            out.append(chr(c))
        else:
            out.append("\\%03d" % c)
    return '"' + "".join(out) + '"'


def lua(v, ind=0):
    pad = "\t" * (ind + 1)
    if isinstance(v, Hex):
        return '"%s"' % v.b.hex()
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v == 0 and str(v).startswith("-"):
            return "(1 / -math.huge)"  # Lua 5.1 folds a literal -0.0 to +0
        return repr(v)
    if isinstance(v, (bytes, str)):
        return lua_str(v)
    if v is None:
        return "nil"
    if isinstance(v, (list, tuple)):
        if not v:
            return "{}"
        return "{\n" + "".join(pad + lua(x, ind + 1) + ",\n" for x in v) + "\t" * ind + "}"
    if isinstance(v, dict):
        if not v:
            return "{}"
        return "{\n" + "".join(pad + "%s = %s,\n" % (k, lua(x, ind + 1)) for k, x in v.items()) + "\t" * ind + "}"
    raise TypeError(type(v))


def conv(v, name=None):
    """Reference value -> the representation sg.lua uses."""
    if isinstance(v, (Container, dict)):
        return {k: conv(x, k) for k, x in v.items() if not k.startswith("_")}
    if isinstance(v, (list, tuple)):
        return [conv(x) for x in v]
    if isinstance(v, uuid.UUID):
        return v.bytes
    if hasattr(v, "value") and not isinstance(v, (int, bool)):
        v = v.value
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v.to_bytes(8, "big") if name in U64_FIELDS else v
    return v


def cs_body(pp):
    """ConsoleStatus body in the Lua shape (disposition flattened)."""
    b = conv(pp)
    for t in b["active_titles"]:
        d = t.pop("disposition")
        t["has_focus"] = d["has_focus"]
        t["title_location"] = d["title_location"]
    return b


KNOWN = {
    "Ack",
    "LocalJoin",
    "StartChannelRequest",
    "StartChannelResponse",
    "ConsoleStatus",
    "Gamepad",
    "Disconnect",
    "MediaCommand",
}


# --- Group 1: the capture ---------------------------------------------------------------------
def group_capture():
    crypto = Crypto.from_shared_secret(CAPTURE_SECRET)
    out = []
    for ts, buf in dpkt.pcap.Reader(open(PCAP, "rb")):  # noqa: B007
        udp = dpkt.ethernet.Ethernet(buf).data.data
        raw = bytes(udp.data)
        m = packer.unpack(raw, crypto)
        h = m.header
        name = h.flags.msg_type.name
        e = {
            "dir": "to_console" if udp.dport == 5050 else "from_console",
            "hex": Hex(raw),
            "seq": h.sequence_number,
            "src": h.source_participant_id,
            "tgt": h.target_participant_id,
            "channel": h.channel_id.to_bytes(8, "big"),
            "need_ack": bool(h.flags.need_ack),
            "is_fragment": bool(h.flags.is_fragment),
            "type": name,
        }
        if name == "ConsoleStatus":
            e["body"] = cs_body(m.protected_payload)
        elif name in KNOWN:
            e["body"] = conv(m.protected_payload)
        out.append(e)
    return out


# --- Group 2: reference packer, fixed keys -----------------------------------------------------
class CaptureJoin(object):
    """The LocalJoin the official Android app sent in the capture (sg.ANDROID_JOIN)."""

    DeviceType = enum.ClientType.Android
    NativeWidth = 600
    NativeHeight = 1024
    DpiX = 160
    DpiY = 160
    DeviceCapabilities = enum.DeviceCapabilities.All
    ClientVersion = 160916000
    OSMajor = 22
    OSMinor = 0
    DisplayName = "com.microsoft.xboxone.smartglass.beta"


def finish(crypto, pm, name, seq, src, tgt, channel, mtype, body, extra=None):
    pm.header(
        sequence_number=seq,
        target_participant_id=tgt,
        source_participant_id=src,
        channel_id=int.from_bytes(channel, "big"),
    )
    datagram = packer.pack(pm, crypto)
    m = {
        "seq": seq,
        "src": src,
        "tgt": tgt,
        "channel": channel,
        "need_ack": bool(pm.header.flags.need_ack),
        "type": mtype,
        "body": body,
    }
    if extra:
        m.update(extra)
    return {"name": name, "m": m, "hex": Hex(datagram)}


def u64(n):
    return n.to_bytes(8, "big")


def group_encode(crypto):
    out = []
    core = u64(0)

    def join(name, info, seq, src):
        body = {
            "device_type": info.DeviceType.value,
            "native_width": info.NativeWidth,
            "native_height": info.NativeHeight,
            "dpi_x": info.DpiX,
            "dpi_y": info.DpiY,
            "device_capabilities": ALL_ONES,
            "client_version": info.ClientVersion,
            "os_major_version": info.OSMajor,
            "os_minor_version": info.OSMinor,
            "display_name": info.DisplayName,
        }
        out.append(finish(crypto, factory.local_join(info), name, seq, src, 0, core, "LocalJoin", body))

    join("localjoin capture", CaptureJoin, 1, 31)
    join("localjoin reference android", AndroidClientInfo, 2, 7)

    for nm, u in (
        ("SystemInput", MessageTarget.SystemInputUUID),
        ("SystemMedia", MessageTarget.SystemMediaUUID),
        ("SystemText", MessageTarget.SystemTextUUID),
        ("SystemInputTVRemote", MessageTarget.SystemInputTVRemoteUUID),
    ):
        rid = len(out)
        out.append(
            finish(
                crypto,
                factory.start_channel(rid, 0, u, 0),
                "startchannel " + nm,
                10 + rid,
                31,
                0,
                core,
                "StartChannelRequest",
                {"channel_request_id": rid, "title_id": 0, "service": u.bytes, "activity_id": 0},
            )
        )
    out.append(
        finish(
            crypto,
            factory.start_channel(9, 0x1C0F4A9D, MessageTarget.SystemInputUUID, 3),
            "startchannel ids",
            30,
            31,
            0,
            core,
            "StartChannelRequest",
            {
                "channel_request_id": 9,
                "title_id": 0x1C0F4A9D,
                "service": MessageTarget.SystemInputUUID.bytes,
                "activity_id": 3,
            },
        )
    )

    for nm, low, pl, rl, ch in (
        ("ack empty", 0, [], [], core),
        ("ack lists", 4, [5, 6, 9], [7], core),
        ("ack from console", 6, [8], [], CH_ACK),
        ("ack big", 0xFFFFFFF0, [1, 0xFFFFFFFF], [2, 3, 4], core),
    ):
        out.append(
            finish(
                crypto,
                factory.acknowledge(low, pl, rl),
                nm,
                40 + len(out),
                31,
                0,
                ch,
                "Ack",
                {"low_watermark": low, "processed_list": pl, "rejected_list": rl},
            )
        )

    B = {k: v.value for k, v in enum.GamePadButton.__members__.items()}
    pads = [
        ("gamepad A", B["PadA"], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0),
        ("gamepad up+B", B["DPadUp"] | B["PadB"], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0),
        ("gamepad clear", 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0),
        ("gamepad guide", B["Nexu"], 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0x0123456789ABCDEF),
        ("gamepad all buttons", 0x3FFF, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 5),
        ("gamepad floats", B["DPadDown"], 0.5, 1.0, -1.0, 0.1, -0.333, 3.4e38, 1),
        ("gamepad float edges", B["Menu"], 1e-40, -1e-45, 16777216.0, 1.1754944e-38, 123456.789, -0.0, 2),
    ]
    for nm, btn, lt, rt, lx, ly, rx, ry, ts in pads:
        pm = factory.gamepad(ts, btn, lt, rt, lx, ly, rx, ry)
        # the reference rounds to float32 when it packs; expected values are those float32s
        import struct

        f = lambda x: struct.unpack(">f", struct.pack(">f", x))[0]  # noqa: E731
        out.append(
            finish(
                crypto,
                pm,
                nm,
                100 + len(out),
                31,
                0,
                core,
                "Gamepad",
                {
                    "timestamp": u64(ts),
                    "buttons": btn,
                    "left_trigger": f(lt),
                    "right_trigger": f(rt),
                    "left_thumbstick_x": f(lx),
                    "left_thumbstick_y": f(ly),
                    "right_thumbstick_x": f(rx),
                    "right_thumbstick_y": f(ry),
                },
            )
        )

    # MediaCommand on the SystemMedia channel (Pause to Plex's title paused it, 2026-12-09)
    from xbox.sg.enum import MediaControlCommand as MCC

    media_ch = (149).to_bytes(8, "big")
    for nm, rid, title, cmd in (
        ("media pause", 1, 0x6CDAC599, MCC.Pause),
        ("media next", 7, 0xFFFFFFFF, MCC.NextTrack),
        ("media rewind", 2**40, 1, MCC.Rewind),
    ):
        pm = factory.media_command(rid, title, cmd, None)
        out.append(
            finish(
                crypto,
                pm,
                nm,
                150 + len(out),
                31,
                0,
                media_ch,
                "MediaCommand",
                {"request_id": u64(rid), "title_id": title, "command": cmd.value},
            )
        )

    for nm, reason, err in (
        ("disconnect poweroff", 2, 0),
        ("disconnect appclose", 4, 5),
        ("disconnect big err", 0, 0x80004005),
    ):
        out.append(
            finish(
                crypto,
                factory.disconnect(reason, err),
                nm,
                200 + len(out),
                31,
                0,
                core,
                "Disconnect",
                {"reason": reason, "error_code": err},
            )
        )

    # ConsoleStatus: whole, and the same payload split in three fragments (seq 300-302)
    status = Container(
        live_tv_provider=0,
        major_version=10,
        minor_version=0,
        build_number=25398,
        locale="en-US",
        active_titles=[
            Container(
                title_id=714681658,
                disposition=Container(has_focus=True, title_location=3),
                product_id=uuid.UUID(int=0),
                sandbox_id=uuid.UUID("a1b2c3d4-0000-4000-8000-0123456789ab"),
                aum="Xbox.Home_8wekyb3d8bbwe!Xbox.Home.Application",
            ),
            Container(
                title_id=1030770725,
                disposition=Container(has_focus=False, title_location=1),
                product_id=uuid.UUID(int=0),
                sandbox_id=uuid.UUID(int=0),
                aum="Microsoft.Video!App",
            ),
        ],
    )
    body = cs_body(status)
    pm = message.struct(
        header=factory._message_header(MessageType.ConsoleStatus, need_ack=True),
        protected_payload=message.console_status(**{k: v for k, v in status.items()}),
    )
    out.append(finish(crypto, pm, "consolestatus whole", 299, 0, 31, core, "ConsoleStatus", body))
    payload = message.console_status.build(status)
    parts = [payload[:60], payload[60:120], payload[120:]]
    frags = []
    for i, part in enumerate(parts):
        pm = factory.message_fragment(MessageType.ConsoleStatus, 300, 303, part, need_ack=True)
        e = finish(
            crypto,
            pm,
            "consolestatus fragment %d" % i,
            300 + i,
            0,
            31,
            core,
            "ConsoleStatus",
            {"sequence_begin": 300, "sequence_end": 303, "data": part},
            {"is_fragment": True},
        )
        out.append(e)
        frags.append(e)
    return out, {"fragments": [f["hex"] for f in frags], "body": body, "payload": payload}


def group_connect(crypto):
    cid = uuid.UUID("de305d54-75b4-431b-adb2-eb6b9e546014")
    iv = bytes(range(0xA0, 0xB0))
    out = []
    for num in (0, 5):
        pm = factory.connect(cid, PublicKeyType.EC_DH_P256, crypto.pubkey_bytes, iv, "", "", num, num, num + 1)
        out.append(
            {
                "name": "connect anonymous %d" % num,
                "uuid": cid.bytes,
                "request_num": num,
                "iv": iv,
                "hex": [Hex(packer.pack(pm, crypto))],
            }
        )
    # Authenticated and long enough to fragment (not used in Phase 1; kept so the code path is pinned)
    ivs = [bytes([0x10 * (i + 1)] * 16) for i in range(8)]
    it = iter(ivs)
    crypto.generate_iv = lambda seed=None: next(it)
    userhash = "1234567890123456789"
    jwt = "eyJ" + "A" * 2500
    msgs = protocol._fragment_connect_request(
        crypto, cid, PublicKeyType.EC_DH_P256, crypto.pubkey_bytes, userhash, jwt, 7
    )
    del crypto.generate_iv
    out.append(
        {
            "name": "connect fragmented",
            "uuid": cid.bytes,
            "request_num": 7,
            "iv": ivs[: len(msgs)],
            "userhash": userhash,
            "jwt": jwt,
            "hex": [Hex(packer.pack(m, crypto)) for m in msgs],
        }
    )
    return out


def group_connect_response(crypto):
    """ConnectResponse as the console sends it (the reference can pack one with the same keys)."""
    out = []
    for nm, res, pairing, pid in (("success", 0, 0, 31), ("pending", 1, 2, 0), ("anon disabled", 3, 1, 0xFFFFFFFF)):
        iv = bytes([0x40 + len(out)] * 16)
        pm = simple.struct(
            header=simple.header(pkt_type=enum.PacketType.ConnectResponse),
            unprotected_payload=simple.connect_response_unprotected(iv=iv),
            protected_payload=simple.connect_response_protected(
                connect_result=res, pairing_state=pairing, participant_id=pid
            ),
        )
        out.append(
            {
                "name": nm,
                "hex": Hex(packer.pack(pm, crypto)),
                "connect_result": res,
                "pairing_state": pairing,
                "participant_id": pid,
            }
        )
    return out


# --- Group 3: ECDH and KDF ---------------------------------------------------------------------
def make_crypto():
    priv = load_pem_private_key(PRIV_PEM.encode(), None)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), CONSOLE_PUB)
    return Crypto(pub, privkey=priv)


def group_kdf(crypto):
    s = crypto.shared_secret
    return {
        "private_pem": PRIV_PEM,
        "console_pubkey": CONSOLE_PUB,
        "our_pubkey": b"\x04" + crypto.pubkey_bytes,
        "expanded": s,
        "enc_key": s[:16],
        "iv_key": s[16:32],
        "hash_key": s[32:],
    }


# --- Group 4: a real discovery reply -------------------------------------------------------------
def group_discovery():
    raw = unhexlify(DISCOVERY_HEX)
    m = packer.unpack(raw)
    p = m.unprotected_payload
    pub = p.cert.pubkey.public_numbers()
    point = b"\x04" + pub.x.to_bytes(32, "big") + pub.y.to_bytes(32, "big")
    return {
        "hex": Hex(raw),
        "flags": p.flags.value,
        "client_type": p.type.value,
        "name": p.name,
        "uuid": str(p.uuid).upper(),
        "last_error": p.last_error,
        "liveid": p.cert.liveid,
        "pubkey": point,
        "cert_der": p.cert.dump(),
    }


def main():
    crypto = make_crypto()
    enc, frag = group_encode(crypto)
    data = {
        "capture_secret": CAPTURE_SECRET,
        "capture": group_capture(),
        "encode": enc,
        "fragmented_status": frag,
        "connect": group_connect(crypto),
        "connect_response": group_connect_response(crypto),
        "kdf": group_kdf(crypto),
        "discovery": group_discovery(),
        "android_join": enc[0]["m"]["body"],
    }
    text = "-- GENERATED by tools/sg_vectors.py from the xbox-smartglass-core-python reference. Do not edit.\n"
    text += "return " + lua(data) + "\n"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="\n") as f:
        f.write(text)
    print(
        "wrote %s: %d capture, %d encode, %d connect, %d bytes"
        % (OUT, len(data["capture"]), len(enc), len(data["connect"]), len(text))
    )


if __name__ == "__main__":
    main()
