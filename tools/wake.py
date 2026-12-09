#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Send the SmartGlass Power On Request (0xDD02) to wake a sleeping console.

Layout from OpenXbox xbox-smartglass-core-python (factory.power_on: PowerOnRequest, header
version 0, unprotected payload = the Live ID as an SGString: uint16 big-endian length, the
bytes, one NUL). Port 5050. Sends --count copies to the console's address (and the broadcast
address with --broadcast), --gap seconds apart, then pings the console to report whether it
answers. This WAKES the console: run it only when the owner has said so.

Usage: tools/wake.py LIVE_ID ADDRESS [--version 0|2] [--count 5] [--gap 0.1] [--broadcast]
"""

import argparse
import socket
import struct
import time

PORT = 5050


def packet(live_id, version):
    b = live_id.encode("ascii")
    payload = struct.pack(">H", len(b)) + b + b"\x00"
    return struct.pack(">HHH", 0xDD02, len(payload), version) + payload


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("live_id")
    ap.add_argument("address")
    ap.add_argument("--version", type=int, default=0, choices=(0, 2))
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--gap", type=float, default=0.1)
    ap.add_argument("--broadcast", action="store_true")
    a = ap.parse_args()
    pkt = packet(a.live_id, a.version)
    print("power-on request %d bytes, header version %d" % (len(pkt), a.version))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    dsts = [a.address] + (["255.255.255.255"] if a.broadcast else [])
    for _ in range(a.count):
        for d in dsts:
            s.sendto(pkt, (d, PORT))
        time.sleep(a.gap)
    print("sent %d x to %s" % (a.count, ", ".join(dsts)))


if __name__ == "__main__":
    main()
