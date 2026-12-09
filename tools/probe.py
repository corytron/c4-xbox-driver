#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Local awake/asleep probe: unicast SmartGlass discovery (0xDD00) to the console every --every seconds,
logging each answer (0xDD01 whose certificate CN is the Live ID) or silence, with the time since start.
Read-only: discovery never changes the console's state.

Usage: tools/probe.py ADDRESS [--every 0.25] [--for 60] [--timeout 0.2] [--quiet]
Prints one line per state change (awake/silent) with the time, and a summary: probes, answers,
first answer, last answer, longest silence while otherwise answering, answer latency percentiles.
"""

import argparse
import os
import select
import socket
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import discover  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("address")
    ap.add_argument("--every", type=float, default=0.25)
    ap.add_argument("--for", dest="duration", type=float, default=60)
    ap.add_argument("--timeout", type=float, default=0.2)
    a = ap.parse_args()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("", 0))
    req = discover.request()
    t0 = time.time()
    state, n, answers, lat, first, last = None, 0, 0, [], None, None
    gaps, cur_gap_start = [], None
    while time.time() - t0 < a.duration:
        sent = time.time()
        s.sendto(req, (a.address, 5050))
        n += 1
        got = False
        end = sent + a.timeout
        while time.time() < end:
            r, _, _ = select.select([s], [], [], max(0, end - time.time()))
            if not r:
                break
            data, src = s.recvfrom(4096)
            if src[0] == a.address and data[:2] == b"\xdd\x01":
                got = True
                lat.append((time.time() - sent) * 1000)
                break
        t = sent - t0
        if got:
            answers += 1
            first = first if first is not None else t
            if cur_gap_start is not None and last is not None:
                gaps.append(t - cur_gap_start)
            cur_gap_start = None
            last = t
        elif cur_gap_start is None:
            cur_gap_start = t
        new = "awake" if got else "silent"
        if new != state:
            print("%7.2f s  %s" % (t, new), flush=True)
            state = new
        time.sleep(max(0, sent + a.every - time.time()))
    lat.sort()
    pct = lambda p: lat[min(len(lat) - 1, int(p * len(lat)))] if lat else float("nan")  # noqa: E731
    print(
        "probes %d, answers %d, first %s, last %s, longest gap between answers %.2f s, latency ms p50 %.1f p99 %.1f max %.1f"  # noqa: E501
        % (
            n,
            answers,
            "%.2f s" % first if first is not None else "-",
            "%.2f s" % last if last is not None else "-",
            max(gaps) if gaps else 0,
            pct(0.5),
            pct(0.99),
            lat[-1] if lat else float("nan"),
        )
    )


if __name__ == "__main__":
    main()
