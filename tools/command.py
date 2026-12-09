#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Test 7 (docs/power-design.md section 6): send one cloud power command and read the console back.

Uses the tokens tools/signin.py saved in local/xbox-tokens.json (refreshing them first when the XSTS
is within 5 minutes of NotAfter, through signin.py --refresh). Sends WakeUp or TurnOff to the console
whose Live ID is in local/discovery.txt, prints the response with ids replaced, then lists the
console at 5, 10 and 20 s. This WAKES or SLEEPS the console: run it only when the owner has said so.

Usage: tools/command.py WakeUp|TurnOff
"""

import json
import os
import re
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import signin  # noqa: E402

ROOT = signin.ROOT


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in ("WakeUp", "TurnOff"):
        sys.exit(__doc__)
    t = json.load(open(os.path.join(ROOT, "xbox-tokens.json")))
    uhs = t["user"]["DisplayClaims"]["xui"][0]["uhs"]
    auth = "XBL3.0 x=%s;%s" % (uhs, t["xsts"]["Token"])
    live = re.findall(r"\b[0-9A-F]{16}\b", open(os.path.join(ROOT, "discovery.txt")).read())[-1]
    sid_path = os.path.join(ROOT, "session-id.txt")
    if not os.path.exists(sid_path):
        signin.save("session-id.txt", str(uuid.uuid4()))
    sid = open(sid_path).read().strip()
    secrets = [(live, "<LIVE-ID>"), (uhs, "<UHS>")]
    body = (
        '{"destination":"Xbox","type":"Power","command":"%s","sessionId":"%s","sourceId":"com.microsoft.smartglass",'
        '"parameters":[{}],"linkedXboxId":"%s"}'
    ) % (cmd, sid, live)
    headers = {"Authorization": auth, "x-xbl-contract-version": "4", "skillplatform": "RemoteManagement"}
    t0 = time.time()
    st, res, _ = signin.call("https://xccs.xboxlive.com/commands", body=body, headers=headers)
    print("%s -> HTTP %s in %.2f s" % (cmd, st, time.time() - t0), flush=True)
    print(signin.redact(res, secrets), flush=True)
    url = "https://xccs.xboxlive.com/lists/devices?queryCurrentDevice=false&includeStorageDevices=false"
    for at in (5, 10, 20):
        time.sleep(max(0, t0 + at - time.time()))
        st, dl, _ = signin.call(
            url,
            headers={
                "Authorization": auth,
                "x-xbl-contract-version": "2",
                "skillplatform": "RemoteManagement",
                "Accept": "application/json",
            },
        )
        state = (
            [d.get("powerState") for d in (dl.get("result") or []) if d.get("id") == live]
            if isinstance(dl, dict)
            else []
        )
        print("+%2d s list HTTP %s powerState=%s" % (at, st, state[0] if state else "?"), flush=True)


if __name__ == "__main__":
    main()
