# Research tool (docs/remote-contract.md): never packaged; its tests run as `tools/check.sh --only fake`.
"""The driver's own Lua (xbox/presence.lua's discovery request, xbox/sg.lua, xbox/remote.lua) against
the fake console over real UDP, through tools/sg_lua_remote.lua. Run with the other fake tests:
local/sgvenv/bin/python -m pytest tools/fake_xbox -q
"""

import os
import subprocess

import pytest
from test_fake_xbox import ctl, fake, kinds  # noqa: F401  (fake starts the server on a free port)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def lua_remote(port, keys, hold=0.3, gap=0.4, timeout=60, extra=""):
    cmd = (
        'eval "$(luarocks --local --lua-version=5.1 path)"; '
        f"exec lua5.1 tools/sg_lua_remote.lua 127.0.0.1 {port} {keys} --hold {hold} --gap {gap} {extra}"
    )
    p = subprocess.run(["bash", "-c", cmd], cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def applied(srv):
    return [e["buttons"] for e in kinds(srv, "applied")]


def test_keys_applied_live_in_order_and_session_closed_by_disconnect():
    with fake() as srv:
        code, out = lua_remote(srv.port, "DPadRight,DPadLeft,PadA")
        assert code == 0, out
        assert applied(srv) == ["DPadRight", "DPadLeft", "PadA"], out
        assert all(not e.get("held") for e in kinds(srv, "applied")), out
        assert len(kinds(srv, "open")) == 1, out
        closes = kinds(srv, "close")
        assert [c["reason"] for c in closes] == ["disconnect"], out


def test_never_opens_system_broadcast():
    with fake() as srv:
        code, out = lua_remote(srv.port, "DPadUp", hold=1.0)
        assert code == 0, out
        for s in ctl(srv, "sessions")["sessions"]:
            assert not s["broadcast"], s


def test_asleep_console_no_session_and_clean_failure():
    with fake() as srv:
        ctl(srv, "sleep")
        code, out = lua_remote(srv.port, "DPadRight", timeout=20)
        assert code == 1, out
        assert "no discovery reply" in out
        assert kinds(srv, "open") == []


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_loss_never_duplicates_keys_and_at_most_two_connects(seed):
    # 15 % loss each way: a key may be lost with the session, but never applied twice, and the
    # remote opens at most its two connect attempts (one ConnectRequest each).
    with fake(loss=0.15, seed=seed) as srv:
        code, out = lua_remote(srv.port, "DPadRight,DPadLeft", timeout=90)
        got = applied(srv)
        assert len(got) == len(set(got)), out
        assert set(got) <= {"DPadRight", "DPadLeft"}, out
        assert len(kinds(srv, "open")) <= 2, out
        if code == 0:
            assert got == ["DPadRight", "DPadLeft"] or len(got) < 2, out


def test_first_key_survives_the_consoles_input_warmup():
    # The real console drops a press sooner than about 1 s after the channels open; remote.lua
    # waits SETTLE (1 s). With the settle removed the first key must be lost, so this catches a
    # regression in either direction.
    with fake(input_warmup=0.8) as srv:
        code, out = lua_remote(srv.port, "DPadRight,DPadLeft")
        assert code == 0, out
        assert applied(srv) == ["DPadRight", "DPadLeft"], out
    with fake(input_warmup=0.8) as srv:
        code, out = lua_remote(srv.port, "DPadRight,DPadLeft", gap=1.0, extra="--settle 0")
        assert applied(srv) == ["DPadLeft"], out
        assert [e["buttons"] for e in kinds(srv, "dropped")] == ["DPadRight"], out


def test_media_command_reaches_the_focused_title_on_the_media_channel():
    # The fake's ConsoleStatus has title 714681658 in focus; Pause and NextTrack go to it, acked,
    # in order with a key around them.
    with fake() as srv:
        code, out = lua_remote(srv.port, "DPadRight,Pause,NextTrack")
        assert code == 0, out
        media = kinds(srv, "media")
        assert [m["command"] for m in media] == ["Pause", "NextTrack"], out
        assert all(m["title_id"] == 714681658 and m["on_media_channel"] for m in media), out
        assert applied(srv) == ["DPadRight"], out
