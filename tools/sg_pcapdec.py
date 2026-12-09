# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
import sys
from binascii import unhexlify

import dpkt
from xbox.sg import packer
from xbox.sg.crypto import Crypto

c = Crypto.from_shared_secret(
    unhexlify(
        "82bba514e6d19521114940bd65121af234c53654a8e67add7710b3725db44f7730ed8e3da7015a09fe0f08e9bef3853c0506327eb77c9951769d923d863a2f5e"
    )
)
t0 = None
for ts, buf in dpkt.pcap.Reader(open(sys.argv[1], "rb")):
    eth = dpkt.ethernet.Ethernet(buf)
    ip = eth.data
    udp = ip.data
    t0 = t0 or ts
    d = "->" if udp.dport == 5050 else "<-"
    try:
        m = packer.unpack(bytes(udp.data), c)
        h = m.header
        if h.pkt_type.name == "Message":
            s = f"seq={h.sequence_number} {h.flags.msg_type.name} ch={h.channel_id:#x} ack={int(h.flags.need_ack)} src={h.source_participant_id} tgt={h.target_participant_id}"  # noqa: E501
            pp = m.protected_payload
            if h.flags.msg_type.name in (
                "Ack",
                "Gamepad",
                "LocalJoin",
                "StartChannelRequest",
                "Disconnect",
                "StartChannelResponse",
            ):
                s += " " + str(dict((k, v) for k, v in pp.items() if not k.startswith("_")))[:260]
        else:
            s = h.pkt_type.name
    except Exception as e:
        s = f"undecoded {len(udp.data)}B {type(e).__name__}"
    print(f"{ts - t0:8.3f} {d} {s}")
