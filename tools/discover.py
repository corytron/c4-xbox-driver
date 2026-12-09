#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Read-only SmartGlass discovery: send one Discovery Request (0xDD00) and print the replies.

Layout from OpenXbox xbox-smartglass-core-python (xbox/sg/packet/simple.py, factory.discovery,
utils/adapters.py): a 6-byte header (type, unprotected payload length, version 0, all uint16
big-endian), then flags uint32, client type uint16 (0x08 Android), min version 0, max version 2.
Port 5050 (docs/research/ip-power.md). The reply (0xDD01) carries flags, type, name and uuid
(uint16-length strings with a NUL), last_error, and a DER certificate whose subject CN is the
console's Live ID. Sends to the broadcast and SSDP multicast addresses (and an address given
with --to). Changes nothing on the console. Results go to stdout and, with --save, to the
gitignored local/discovery.txt: never into a tracked file.

Usage: tools/discover.py [--to ADDRESS] [--wait SECONDS] [--save]
"""

import argparse
import os
import socket
import struct
import time

PORT = 5050
FLAGS = {
    0x01: "AllowConsoleUsers",
    0x02: "AllowAuthenticatedUsers",
    0x04: "AllowAnonymousUsers",
    0x08: "CertificatePending",
}
TYPES = {
    1: "XboxOne",
    2: "Xbox360",
    3: "WindowsDesktop",
    4: "WindowsStore",
    5: "WindowsPhone",
    6: "iPhone",
    7: "iPad",
    8: "Android",
}


def request():
    payload = struct.pack(">IHHH", 0, 0x08, 0, 2)
    return struct.pack(">HHH", 0xDD00, len(payload), 0) + payload


def sgstring(buf, off):
    (n,) = struct.unpack_from(">H", buf, off)
    s = buf[off + 2 : off + 2 + n].decode("utf-8", "replace")
    return s, off + 2 + n + 1


def cert_cn(der):
    """Return the last commonName in the DER (the subject's): OID 2.5.4.3 = 55 04 03."""
    cn, i = None, 0
    while True:
        i = der.find(b"\x06\x03\x55\x04\x03", i)
        if i < 0:
            return cn
        j = i + 5
        tag, n = der[j], der[j + 1]
        if tag in (0x0C, 0x13, 0x16) and n < 0x80:
            cn = der[j + 2 : j + 2 + n].decode("utf-8", "replace")
        i = j


def parse(data):
    ptype, ulen, ver = struct.unpack_from(">HHH", data, 0)
    if ptype != 0xDD01:
        return {"packet": "0x%04X" % ptype}
    off = 6
    flags, ctype = struct.unpack_from(">IH", data, off)
    off += 6
    name, off = sgstring(data, off)
    uuid, off = sgstring(data, off)
    (last_error,) = struct.unpack_from(">I", data, off)
    off += 4
    (clen,) = struct.unpack_from(">H", data, off)
    der = data[off + 2 : off + 2 + clen]
    return {
        "packet": "0xDD01 (header version %d)" % ver,
        "flags": "0x%X %s" % (flags, [v for k, v in FLAGS.items() if flags & k]),
        "type": TYPES.get(ctype, ctype),
        "name": name,
        "uuid": uuid,
        "last_error": last_error,
        "certificate": "%d bytes DER" % len(der),
        "live_id (cert CN)": cert_cn(der),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", action="append", default=[])
    ap.add_argument("--wait", type=float, default=3.0)
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    s.bind(("", 0))
    pkt = request()
    print("request %d bytes: %s" % (len(pkt), pkt.hex(" ")))
    for dst in ["255.255.255.255", "239.255.255.250"] + a.to:
        s.sendto(pkt, (dst, PORT))
    s.settimeout(0.25)
    seen, lines, end = set(), [], time.time() + a.wait
    while time.time() < end:
        try:
            data, (addr, port) = s.recvfrom(4096)
        except socket.timeout:
            continue
        if (addr, data) in seen:
            continue
        seen.add((addr, data))
        info = parse(data)
        lines.append("reply from %s:%d, %d bytes" % (addr, port, len(data)))
        lines += ["  %s: %s" % kv for kv in info.items()]
    if not lines:
        lines = ["no reply within %.1f s" % a.wait]
    print("\n".join(lines))
    if a.save:
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "local")
        os.makedirs(root, exist_ok=True)
        with open(os.path.join(root, "discovery.txt"), "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
