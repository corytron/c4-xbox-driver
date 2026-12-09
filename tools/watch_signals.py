#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Watch the console's passive and TCP signals for --for seconds: SSDP NOTIFY messages it multicasts
(alive / byebye), and once a second whether TCP ports 2869 and 10247 accept a connection.
Read-only. Prints each change with the time since start.

Usage: tools/watch_signals.py ADDRESS [--for 90]
"""

import argparse
import select
import socket
import struct
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("address")
    ap.add_argument("--for", dest="duration", type=float, default=90)
    a = ap.parse_args()
    m = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    m.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    m.bind(("", 1900))
    m.setsockopt(
        socket.IPPROTO_IP,
        socket.IP_ADD_MEMBERSHIP,
        struct.pack("4sl", socket.inet_aton("239.255.255.250"), socket.INADDR_ANY),
    )
    t0 = time.time()
    ports = {2869: None, 10247: None}
    next_tcp = t0
    while time.time() - t0 < a.duration:
        r, _, _ = select.select([m], [], [], 0.1)
        if r:
            data, src = m.recvfrom(4096)
            if src[0] == a.address:
                lines = data.decode(errors="replace").splitlines()
                nts = next((l for l in lines if l.upper().startswith("NTS:")), "")  # noqa: E741
                nt = next((l for l in lines if l.upper().startswith("NT:")), "")  # noqa: E741
                print("%7.2f s  SSDP %s %s %s" % (time.time() - t0, lines[0] if lines else "", nts, nt), flush=True)
        if time.time() >= next_tcp:
            next_tcp += 1
            for p in ports:
                s = socket.socket()
                s.settimeout(0.5)
                ok = s.connect_ex((a.address, p)) == 0
                s.close()
                if ok != ports[p]:
                    print("%7.2f s  tcp %d %s" % (time.time() - t0, p, "open" if ok else "closed/filtered"), flush=True)
                    ports[p] = ok


if __name__ == "__main__":
    main()
