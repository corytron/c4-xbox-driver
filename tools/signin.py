#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Tests 4 and 5 of docs/power-design.md: device-code sign-in to Xbox Live, then the console list.

Standard library only. Flow per design section 2.2 (A-E) and 3.2-3.3:
  A. device code from login.microsoftonline.com/consumers (scope XboxLive.signin offline_access)
  B. poll the token endpoint until the owner signs in on a phone
  C. Xbox user token (unsigned, contract 1, RpsTicket "d=<access token>")
  D. XSTS token for relying party http://xboxlive.com
  E. GET xccs /lists/devices with "XBL3.0 x=<uhs>;<xsts>"

Writes the user code to local/signin-code.txt as soon as it has one. Tokens and the raw device
list go to gitignored local/ (mode 600). Stdout carries only redacted results: ids, gamertag
and xuid replaced, so it can be pasted into the test log.

Usage: tools/signin.py CLIENT_ID [--refresh]   (--refresh: skip A-B, use local/xbox-tokens.json)
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "local")
LOGIN = "https://login.microsoftonline.com/consumers/oauth2/v2.0/"
SCOPE = "XboxLive.signin offline_access"
USER_AGENT = "c4-xbox-driver/1.0"  # the default Python-urllib agent drew a gateway 403 (test 5)


def save(name, data):
    path = os.path.join(ROOT, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(data if isinstance(data, str) else json.dumps(data, indent=1))
    return path


def call(url, form=None, body=None, headers=None, method=None):
    """Return (status, parsed json or text, response headers)."""
    h = {"User-Agent": USER_AGENT}
    h.update(headers or {})
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = body.encode()
        h["Content-Type"] = "application/json"
        h["Accept"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            status, raw, rh = r.status, r.read().decode(), dict(r.headers)
    except urllib.error.HTTPError as e:
        status, raw, rh = e.code, e.read().decode(errors="replace"), dict(e.headers)
    try:
        return status, json.loads(raw) if raw else {}, rh
    except ValueError:
        return status, raw, rh


def redact(obj, secrets):
    text = json.dumps(obj, indent=1) if not isinstance(obj, str) else obj
    for s, label in secrets:
        if s:
            text = text.replace(s, label)
    text = re.sub(r"\b[0-9A-F]{16}\b", "<16-HEX-ID>", text)
    return text


def device_code_signin(client_id):
    st, dc, _ = call(LOGIN + "devicecode", form={"client_id": client_id, "scope": SCOPE})
    if st != 200:
        sys.exit("A. devicecode failed %s: %s" % (st, dc))
    msg = "Go to %s and enter %s (expires in %s s)" % (dc["verification_uri"], dc["user_code"], dc["expires_in"])
    save("signin-code.txt", msg + "\n")
    print("A.", msg, flush=True)
    interval = int(dc.get("interval", 5))
    deadline = time.time() + int(dc["expires_in"])
    while time.time() < deadline:
        time.sleep(interval)
        st, tok, _ = call(
            LOGIN + "token",
            form={
                "client_id": client_id,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": dc["device_code"],
            },
        )
        err = tok.get("error") if isinstance(tok, dict) else None
        if st == 200:
            print(
                "B. signed in: access token expires_in=%s, refresh token %s, scope=%r"
                % (tok.get("expires_in"), "present" if tok.get("refresh_token") else "MISSING", tok.get("scope")),
                flush=True,
            )
            return tok
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval += 5
            continue
        sys.exit("B. token failed %s: %s %s" % (st, err, tok.get("error_description", "")[:300]))
    sys.exit("B. code expired before sign-in")


def refresh(client_id, rt):
    st, tok, _ = call(
        LOGIN + "token",
        form={"client_id": client_id, "grant_type": "refresh_token", "refresh_token": rt, "scope": SCOPE},
    )
    if st != 200:
        sys.exit("refresh failed %s: %s" % (st, tok))
    print(
        "B'. refreshed: expires_in=%s, refresh token %s"
        % (tok.get("expires_in"), "ROTATED" if tok.get("refresh_token") not in (None, rt) else "unchanged"),
        flush=True,
    )
    return tok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("client_id")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args()
    os.makedirs(ROOT, exist_ok=True)

    if a.refresh:
        with open(os.path.join(ROOT, "xbox-tokens.json")) as f:
            tok = refresh(a.client_id, json.load(f)["msa"]["refresh_token"])
    else:
        tok = device_code_signin(a.client_id)

    # C. user token
    st, ut, _ = call(
        "https://user.auth.xboxlive.com/user/authenticate",
        headers={"x-xbl-contract-version": "1"},
        body=json.dumps(
            {
                "RelyingParty": "http://auth.xboxlive.com",
                "TokenType": "JWT",
                "Properties": {
                    "AuthMethod": "RPS",
                    "SiteName": "user.auth.xboxlive.com",
                    "RpsTicket": "d=" + tok["access_token"],
                },
            }
        ),
    )
    print(
        "C. user.auth status %s, IssueInstant=%s NotAfter=%s"
        % (
            st,
            ut.get("IssueInstant") if isinstance(ut, dict) else "-",
            ut.get("NotAfter") if isinstance(ut, dict) else "-",
        ),
        flush=True,
    )
    if st != 200:
        save("xbox-tokens.json", {"msa": tok})
        sys.exit("C. failed: %s" % str(ut)[:400])
    uhs = ut["DisplayClaims"]["xui"][0]["uhs"]

    # D. XSTS
    st, xs, _ = call(
        "https://xsts.auth.xboxlive.com/xsts/authorize",
        headers={"x-xbl-contract-version": "1"},
        body='{"RelyingParty":"http://xboxlive.com","TokenType":"JWT","Properties":{"UserTokens":["%s"],"SandboxId":"RETAIL"}}'
        % ut["Token"],
    )
    if st != 200:
        save("xbox-tokens.json", {"msa": tok, "user": ut})
        sys.exit("D. xsts failed %s: %s" % (st, xs))
    xui = xs["DisplayClaims"]["xui"][0]
    secrets = [(xui.get("gtg"), "<GAMERTAG>"), (xui.get("xid"), "<XUID>"), (uhs, "<UHS>")]
    print(
        "D. xsts status 200, IssueInstant=%s NotAfter=%s, claims keys=%s"
        % (xs.get("IssueInstant"), xs.get("NotAfter"), sorted(xui.keys())),
        flush=True,
    )
    save("xbox-tokens.json", {"msa": tok, "user": ut, "xsts": xs, "saved": time.time()})

    # E. device list
    auth = "XBL3.0 x=%s;%s" % (uhs, xs["Token"])
    url = "https://xccs.xboxlive.com/lists/devices?queryCurrentDevice=false&includeStorageDevices=false"
    for ver in ("2", "1", "4"):
        st, dl, rh = call(
            url,
            headers={
                "Authorization": auth,
                "x-xbl-contract-version": ver,
                "skillplatform": "RemoteManagement",
                "Accept": "application/json",
            },
        )
        print("E. lists/devices contract %s -> %s" % (ver, st), flush=True)
        if st == 200:
            break
        print("   body:", redact(dl, secrets)[:600], flush=True)
        print("   www-authenticate:", rh.get("WWW-Authenticate"), flush=True)
    save("devices.json", dl if isinstance(dl, str) else json.dumps(dl, indent=1))
    if st != 200:
        sys.exit(1)

    live = None
    disc = os.path.join(ROOT, "discovery.txt")
    if os.path.exists(disc):
        m = re.findall(r"\b[0-9A-F]{16}\b", open(disc).read())
        live = m[-1] if m else None
    for d in dl.get("result", []):
        print(
            "   console: id %s discovery Live ID, powerState=%r, remoteManagementEnabled=%r, consoleType=%r"
            % (
                "MATCHES"
                if live and d.get("id") == live
                else "differs from"
                if live
                else "(no discovery id to compare with)",
                d.get("powerState"),
                d.get("remoteManagementEnabled"),
                d.get("consoleType"),
            )
        )
    print(
        "E. redacted list:\n" + redact(dl, secrets + [(d.get("name"), "<CONSOLE-NAME>") for d in dl.get("result", [])])
    )


if __name__ == "__main__":
    main()
