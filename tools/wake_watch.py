#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/edge-cases-xbox.md A3): never packaged,
# never run by the checks.
"""Long-running wake watcher: what does the console report when it wakes on its own (overnight update
wakes in Sleep mode) compared with a wake by a person?

Every --every seconds one unicast SmartGlass discovery (0xDD00) goes to the console; an answer whose
certificate CN is its Live ID means awake, --misses silent probes in a row mean asleep. While silent, a
broadcast discovery every --rescan seconds follows a changed address. On each wake it records:
  - the discovery answer (flags, type, name),
  - Xbox Live's powerState for the console (lists/devices; tokens of tools/signin.py, refreshed when
    near expiry), and
  - the console's own status over a short SmartGlass session (tools/sg_probe.py status: one
    ConnectRequest, the four official channels, Disconnect AppClose after about a second),
at +CAPTURES seconds after the wake while it stays awake, then Live's powerState again at sleep. A
person's daytime wakes are recorded the same way: they are the comparison.

Output: local/wake-watch/events.jsonl (one JSON object per line) and local/wake-watch/watch.log. No
token is ever written there. Runs for days or weeks as a systemd --user service
(tools/wake_watch.service), with a cron line as backstop (tools/wake_watch.cron) for when the user
manager is gone (an out-of-memory kill took it on 2026-12-14); a lock keeps it to one copy.
`--summary` prints the wakes recorded so far.

Usage: tools/wake_watch.py [--address A] [--every 5] [--misses 3] [--rescan 600]
       tools/wake_watch.py --summary
"""

import argparse
import calendar
import fcntl
import json
import os
import re
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import discover  # noqa: E402
import signin  # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(TOOLS, "..", "local")
OUT = os.path.join(ROOT, "wake-watch")
SGPY = os.path.join(ROOT, "sgvenv", "bin", "python")
CAPTURES = (3, 60, 300, 900)  # seconds after a wake, each only while the console is still awake
CHANNELS = "SystemInput,SystemInputTVRemote,SystemMedia,SystemText"  # never SystemBroadcast
HEARTBEAT = 6 * 3600


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def log(line):
    with open(os.path.join(OUT, "watch.log"), "a") as f:
        f.write("%s %s\n" % (now_iso(), line))


def event(kind, **kw):
    rec = {"t": now_iso(), "kind": kind, "hour": time.localtime().tm_hour}
    rec.update(kw)
    with open(os.path.join(OUT, "events.jsonl"), "a") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n")
    log("%s %s" % (kind, json.dumps(kw, sort_keys=True)[:300]))


def live_id():
    ids = re.findall(r"\b[0-9A-F]{16}\b", open(os.path.join(ROOT, "discovery.txt")).read())
    if not ids:
        sys.exit("no Live ID in local/discovery.txt (run tools/discover.py --save)")
    return ids[-1]


def is_console(data, lid):
    try:
        info = discover.parse(data)
    except Exception:  # noqa: BLE001
        return None
    if not info or lid not in json.dumps(info):
        return None
    return info


def probe(sock, addr, lid, timeout):
    sock.sendto(discover.request(), (addr, discover.PORT))
    end = time.time() + timeout
    while time.time() < end:
        sock.settimeout(max(0.01, end - time.time()))
        try:
            data, (src, _) = sock.recvfrom(4096)
        except socket.timeout:
            break
        if src == addr:
            info = is_console(data, lid)
            if info:
                return info
    return None


def rescan(sock, lid, wait=3.0):
    """Broadcast and multicast discovery; the address the console answers from, or None."""
    for dst in ("255.255.255.255", "239.255.255.250"):
        sock.sendto(discover.request(), (dst, discover.PORT))
    end = time.time() + wait
    while time.time() < end:
        sock.settimeout(max(0.01, end - time.time()))
        try:
            data, (src, _) = sock.recvfrom(4096)
        except socket.timeout:
            break
        if is_console(data, lid):
            return src
    return None


def tokens_fresh():
    path = os.path.join(ROOT, "xbox-tokens.json")
    t = json.load(open(path))
    not_after = t.get("xsts", {}).get("NotAfter", "")
    exp = calendar.timegm(time.strptime(not_after[:19], "%Y-%m-%dT%H:%M:%S")) if not_after else 0  # UTC
    if exp - time.time() < 600:
        cid = open(os.path.join(ROOT, "client-id.txt")).read().strip()
        r = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "signin.py"), cid, "--refresh"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=120,
        )
        if r.returncode != 0:
            return None, "token refresh failed (exit %d)" % r.returncode
        t = json.load(open(path))
    return t, None


def live_power(lid):
    """Xbox Live's powerState for the console, or an error text. Nothing secret is returned."""
    try:
        t, err = tokens_fresh()
        if err:
            return {"error": err}
        auth = "XBL3.0 x=%s;%s" % (t["user"]["DisplayClaims"]["xui"][0]["uhs"], t["xsts"]["Token"])
        st, dl, _ = signin.call(
            "https://xccs.xboxlive.com/lists/devices?queryCurrentDevice=false&includeStorageDevices=false",
            headers={
                "Authorization": auth,
                "x-xbl-contract-version": "2",
                "skillplatform": "RemoteManagement",
                "Accept": "application/json",
            },
        )
        if st != 200 or not isinstance(dl, dict):
            return {"error": "lists/devices HTTP %s" % st}
        for d in dl.get("result", []):
            if str(d.get("id", "")).upper() == lid:
                keep = ("powerState", "playPath", "consoleStreamingEnabled", "remoteManagementEnabled")
                return {k: d.get(k) for k in keep if k in d}
        return {"error": "console not in lists/devices"}
    except Exception as e:  # noqa: BLE001
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:120])}


def sg_status(addr):
    """The console's own status over one short SmartGlass session (tools/sg_probe.py status)."""
    env = dict(os.environ, SG_CHANNELS=CHANNELS, XBOX_ADDRESS=addr)
    try:
        r = subprocess.run(
            [SGPY, os.path.join(TOOLS, "sg_probe.py"), "status", "--address", addr],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        out = r.stdout + r.stderr
    except subprocess.TimeoutExpired as e:
        out = "TIMEOUT after 60 s\n" + ((e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""))
    # the status is printed across many lines (the library's Container): keep all of it
    lines = out.splitlines()
    first = next((i for i, ln in enumerate(lines) if ln.startswith("discovered")), 0)
    keep = [ln for ln in lines[first:] if not ln.startswith(("disconnected",))]
    return keep[:80] or lines[-5:]


def capture(addr, lid, label):
    event("capture", at=label, live=live_power(lid), status=sg_status(addr), address=addr)


def summary():
    path = os.path.join(OUT, "events.jsonl")
    if not os.path.exists(path):
        sys.exit("nothing recorded yet")
    for line in open(path):
        e = json.loads(line)
        if e["kind"] in ("wake", "sleep", "capture", "moved", "start"):
            extra = ""
            if e["kind"] == "capture":
                st = " ".join(
                    s.strip() for s in e.get("status", []) if not s.startswith(("discovered", "connect", "sent"))
                )
                extra = " live=%s %s" % ((e.get("live") or {}).get("powerState", e.get("live")), st[:400])
            elif e["kind"] == "sleep":
                extra = " awake %ss live=%s" % (e.get("awake_s"), e.get("live"))
            print("%s %-7s%s" % (e["t"], e["kind"], extra))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--address", help="console address (default: local/wake-watch/address.txt, else a scan)")
    ap.add_argument("--every", type=float, default=5)
    ap.add_argument("--misses", type=int, default=3)
    ap.add_argument("--rescan", type=float, default=600)
    ap.add_argument("--summary", action="store_true")
    a = ap.parse_args()
    if a.summary:
        return summary()
    os.makedirs(OUT, exist_ok=True)
    # one watcher at a time: the systemd unit and the cron backstop (tools/wake_watch.cron) may both start it
    lock = open(os.path.join(OUT, "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0
    lid = live_id()
    addr_file = os.path.join(OUT, "address.txt")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    sock.bind(("", 0))  # an ephemeral port on every interface: broadcast replies come back to it
    addr = a.address or (open(addr_file).read().strip() if os.path.exists(addr_file) else None) or rescan(sock, lid)
    if not addr:
        sys.exit("console address unknown: pass --address while it is awake")
    open(addr_file, "w").write(addr + "\n")
    event("start", address=addr, every=a.every, misses=a.misses)

    state, misses, woke_at, pending = None, 0, 0.0, []
    last_rescan = last_beat = time.time()
    probes = answers = 0
    while True:
        t0 = time.time()
        info = probe(sock, addr, lid, min(1.0, a.every))
        probes += 1
        if info:
            answers += 1
            misses = 0
            if state != "awake":
                woke_at = time.time()
                event("wake", address=addr, discovery=info, after=state)
                state = "awake"
                pending = list(CAPTURES)
        else:
            misses += 1
            if misses >= a.misses and state != "asleep":
                if state == "awake":
                    event("sleep", awake_s=round(time.time() - woke_at), live=live_power(lid))
                else:
                    event("asleep", note="first state since start")
                state, pending = "asleep", []
            if state == "asleep" and time.time() - last_rescan >= a.rescan:
                last_rescan = time.time()
                found = rescan(sock, lid)
                if found and found != addr:
                    event("moved", old=addr, new=found)
                    addr = found
                    open(addr_file, "w").write(addr + "\n")
        if state == "awake" and pending and time.time() - woke_at >= pending[0]:
            capture(addr, lid, "+%ds" % pending.pop(0))
        if time.time() - last_beat >= HEARTBEAT:
            last_beat = time.time()
            event("alive", state=state, probes=probes, answers=answers, address=addr)
        time.sleep(max(0.0, a.every - (time.time() - t0)))


if __name__ == "__main__":
    main()
