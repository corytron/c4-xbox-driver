"""Unit tests for tools/setup-checks.sh's lua-openssl lane (docs/scaffold-design.md, section 1), run with
stand-ins for lua5.1, luarocks, curl, apt-get, dpkg and dpkg-query on a PATH that holds nothing else but
the basic utilities, and a temporary HOME; and for the CI and Release workflows, which must install
libssl-dev and run `tools/setup-checks.sh --lua-openssl` before every lua-test, with one list of pinned
rocks between them.

The script itself, and the real build, ran on the VM for the Apple TV project on 2026-12-04 (an empty HOME:
libssl-dev unpacked,
the source rock verified and built in about 8 s; again: "already installed").

Ported from corytron/c4-appletv-companion@4f065da tools/tests/test_setup_checks.py.

Run: python3 -m unittest discover -s tools/tests -v
"""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(TOOLS)
SCRIPT = os.path.join(TOOLS, "setup-checks.sh")
WORKFLOWS = os.path.join(ROOT, ".github", "workflows")
BASH = shutil.which("bash")

with open(SCRIPT, encoding="utf-8") as handle:
    SCRIPT_TEXT = handle.read()
PINNED_SHA256 = re.search(r"^LUA_OPENSSL_SHA256=([0-9a-f]{64})$", SCRIPT_TEXT, re.M).group(1)
PINNED_VERSION = re.search(r"^LUA_OPENSSL_VERSION=([0-9.]+)$", SCRIPT_TEXT, re.M).group(1)
ROCK_NAME = "openssl-%s-1.src.rock" % PINNED_VERSION
# The source rock luarocks itself fetched on the VM, when this machine has it: the test of a whole
# install feeds it to the script, which checks it against the pin.
CACHED_ROCK = os.path.expanduser(os.path.join("~", ".cache", "luarocks", "https___luarocks.org", ROCK_NAME))

# The utilities the script runs besides the stand-ins, linked into a directory of their own so that the
# real lua5.1 and luarocks (in /usr/bin) stay out of reach.
UTILITIES = (
    "awk", "cat", "cp", "cut", "dirname", "env", "grep", "head", "install", "ln", "ls", "mkdir", "mktemp",
    "mv", "rm", "sed", "sha256sum", "sort", "tar", "touch", "tr", "uname", "wc",
)  # fmt: skip

# The stand-ins log every call (one line: the name and its arguments) to $STUB_LOG.
STUBS = {
    "luarocks": r"""
echo "luarocks $*" >>"$STUB_LOG"
case " $* " in
	*" path "*)
		echo "export LUA_PATH='./?.lua;$HOME/.luarocks/share/lua/5.1/?.lua'"
		echo "export LUA_CPATH='./?.so;$HOME/.luarocks/lib/lua/5.1/?.so'"
		echo "export PATH='/nowhere'"
		;;
	*" config "*) echo "$STUB_LUA_INCDIR" ;;
	*" install "*) touch "$STUB_STATE/installed" ;;
esac
""",
    "lua5.1": r"""
echo "lua5.1" >>"$STUB_LOG"
if [ -e "$STUB_STATE/installed" ] || [ -n "$STUB_HAVE" ]; then
	printf '%s\t%s' "${STUB_HAVE:-0.8.5}" "$HOME/.luarocks/lib/lua/5.1/openssl.so"
fi
""",
    "curl": r"""
echo "curl $*" >>"$STUB_LOG"
out=""
while [ $# -gt 0 ]; do
	if [ "$1" = --output ]; then out="$2"; fi
	shift
done
if [ -n "$STUB_ROCK" ]; then cp "$STUB_ROCK" "$out"; else echo "not the rock" >"$out"; fi
""",
    "apt-get": r"""
echo "apt-get $*" >>"$STUB_LOG"
touch "libssl-dev_3.0.0-test_amd64.deb"
""",
    "dpkg": r"""
echo "dpkg $*" >>"$STUB_LOG"
mkdir -p "$3/usr/include/openssl" "$3/usr/lib/x86_64-linux-gnu"
touch "$3/usr/include/openssl/evp.h"
""",
    "dpkg-query": r"""
echo "dpkg-query $*" >>"$STUB_LOG"
echo "ii 3.0.0-test"
""",
}


@unittest.skipUnless(BASH, "bash is not installed")
class LuaOpensslLane(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        self.log = os.path.join(self.tmp, "calls.log")
        incdir = os.path.join(self.tmp, "lua5.1-include")
        stubs = os.path.join(self.tmp, "stubs")
        utilities = os.path.join(self.tmp, "utilities")
        for folder in (self.home, self.state, incdir, stubs, utilities):
            os.makedirs(folder)
        open(os.path.join(incdir, "lua.h"), "w").close()
        open(self.log, "w").close()
        for name in UTILITIES:
            found = shutil.which(name)
            if found:
                os.symlink(found, os.path.join(utilities, name))
        os.symlink(BASH, os.path.join(utilities, "bash"))
        for name, body in STUBS.items():
            path = os.path.join(stubs, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\n" + body.lstrip("\n"))
            os.chmod(path, 0o755)
        self.env = {
            "HOME": self.home,
            "PATH": stubs + os.pathsep + utilities,
            "STUB_LOG": self.log,
            "STUB_STATE": self.state,
            "STUB_LUA_INCDIR": incdir,
        }
        self.stubs = stubs

    def run_script(self, *args, **env):
        done = subprocess.run(
            [BASH, SCRIPT, *args],
            env=dict(self.env, **env),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            cwd=self.tmp,
        )
        return done.returncode, done.stdout, done.stderr

    def calls(self, name=None):
        with open(self.log, encoding="utf-8") as handle:
            lines = [line.rstrip("\n") for line in handle]
        return [line for line in lines if name is None or line.split(" ", 1)[0] == name]

    def test_an_unknown_argument_is_a_usage_error(self):
        code, _, err = self.run_script("--nope")
        self.assertEqual(code, 2)
        self.assertIn("usage: tools/setup-checks.sh [--lua-openssl]", err)

    def test_already_installed_is_left_alone(self):
        code, out, err = self.run_script("--lua-openssl", STUB_HAVE=PINNED_VERSION)
        self.assertEqual(code, 0, err)
        self.assertIn(
            "lua-openssl %s: already installed (%s/.luarocks/lib/lua/5.1/openssl.so)" % (PINNED_VERSION, self.home), out
        )
        self.assertIn("versions:\n  lua-openssl %s" % PINNED_VERSION, out)
        self.assertEqual(self.calls("curl") + self.calls("apt-get"), [])
        self.assertNotIn("install", " ".join(self.calls("luarocks")))

    def test_another_version_gets_the_pinned_one_built(self):
        self.write_rock(b"stand-in")
        code, _, err = self.run_script("--lua-openssl", STUB_HAVE="0.9.9")
        self.assertNotEqual(code, 0)
        self.assertIn("sha256 mismatch", err, "it went on to fetch the pinned rock")

    def test_a_rock_with_another_hash_is_never_built(self):
        code, out, err = self.run_script("--lua-openssl")
        self.assertEqual(code, 1, out)
        self.assertIn("sha256 mismatch for %s: expected %s" % (ROCK_NAME, PINNED_SHA256), err)
        self.assertIn("not installed", err)
        self.assertTrue(self.calls("curl"))
        self.assertIn("https://luarocks.org/%s" % ROCK_NAME, self.calls("curl")[0])
        self.assertNotIn("install", " ".join(self.calls("luarocks")))

    def test_without_lua_the_lua_openssl_mode_fails(self):
        os.remove(os.path.join(self.stubs, "lua5.1"))
        code, _, err = self.run_script("--lua-openssl")
        self.assertEqual(code, 1)
        self.assertIn("lua-openssl needs lua5.1 and luarocks on PATH", err)
        self.assertEqual(self.calls("curl"), [])

    def test_without_lua_headers_it_says_which_package(self):
        os.remove(os.path.join(self.env["STUB_LUA_INCDIR"], "lua.h"))
        code, _, err = self.run_script("--lua-openssl")
        self.assertEqual(code, 1)
        self.assertIn("install liblua5.1-0-dev", err)
        self.assertEqual(self.calls("curl"), [])

    def write_rock(self, data):
        path = os.path.join(self.tmp, ROCK_NAME)
        with open(path, "wb") as handle:
            handle.write(data)
        self.env["STUB_ROCK"] = path
        return path

    @unittest.skipUnless(os.path.isfile(CACHED_ROCK), "no cached %s on this machine" % ROCK_NAME)
    def test_the_verified_rock_is_built_for_the_user_with_the_proven_flags(self):
        with open(CACHED_ROCK, "rb") as handle:
            data = handle.read()
        if hashlib.sha256(data).hexdigest() != PINNED_SHA256:
            self.skipTest("the cached rock is not the pinned one")
        self.write_rock(data)
        code, out, err = self.run_script("--lua-openssl")
        self.assertEqual(code, 0, err)
        self.assertIn("lua-openssl %s: installed (" % PINNED_VERSION, out)
        self.assertIn("source rock sha256 verified", out)
        installs = [call for call in self.calls("luarocks") if " install " in call]
        self.assertEqual(len(installs), 1)
        install = installs[0]
        for part in ("--local", "--lua-version=5.1", "--deps-mode=none", "/" + ROCK_NAME, "-std=gnu99",
                     "-Wno-error=incompatible-pointer-types", "-Wno-error=int-conversion",
                     "-Wno-error=implicit-function-declaration", "LIBFLAG=-shared -L"):  # fmt: skip
            self.assertIn(part, install)
        if "OPENSSL_DIR=/usr " in install:
            self.assertIn("OpenSSL headers from the system's libssl-dev", out)
            self.assertEqual(self.calls("apt-get"), [])
        else:
            prefix = os.path.join(self.home, ".local", "ssl-dev", "usr")
            self.assertIn("OPENSSL_DIR=%s " % prefix, install)
            self.assertIn("OPENSSL_INCDIR=%s/include " % prefix, install)
            self.assertIn("-I%s/include/x86_64-linux-gnu" % prefix, install)
            self.assertEqual(self.calls("apt-get"), ["apt-get download libssl-dev=3.0.0-test"])
            libdir = os.path.join(prefix, "lib", "x86_64-linux-gnu")
            for lib in ("libssl", "libcrypto"):
                self.assertEqual(
                    os.readlink(os.path.join(libdir, lib + ".so")), "/usr/lib/x86_64-linux-gnu/%s.so.3" % lib
                )
        # Run again: nothing more is fetched or built.
        before = len(self.calls())
        code, out, _ = self.run_script("--lua-openssl")
        self.assertEqual(code, 0)
        self.assertIn("already installed", out)
        self.assertEqual(
            [call.split(" ")[0] for call in self.calls()[before:] if call.startswith(("curl", "apt-get"))], []
        )


def jobs_of(path):
    """The jobs of a workflow file: name -> the text of its block (the lines under `  name:`)."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    body = text.split("\njobs:\n", 1)[1]
    found = {}
    for block in re.split(r"\n(?=  [A-Za-z0-9_-]+:\n)", "\n" + body):
        match = re.match(r"\n?  ([A-Za-z0-9_-]+):\n", block)
        if match:
            found[match.group(1)] = block
    return found


class Workflows(unittest.TestCase):
    FILES = ("ci.yml", "release.yml")

    def test_every_job_that_runs_lua_test_installs_lua_openssl_first(self):
        for name in self.FILES:
            jobs = jobs_of(os.path.join(WORKFLOWS, name))
            testing = {
                job: text for job, text in jobs.items() if re.search(r"tools/check\.sh .*--only .*lua-test", text)
            }
            with self.subTest(workflow=name):
                self.assertTrue(testing, "no job runs lua-test")
            for job, text in testing.items():
                with self.subTest(workflow=name, job=job):
                    apt = re.search(r"apt-get install -y [^\n]*\blibssl-dev\b", text)
                    setup = text.find("run: tools/setup-checks.sh --lua-openssl")
                    check = re.search(r"tools/check\.sh .*lua-test", text)
                    self.assertTrue(apt, "libssl-dev is not installed")
                    self.assertNotEqual(setup, -1, "tools/setup-checks.sh --lua-openssl is not run")
                    self.assertLess(apt.start(), setup)
                    self.assertLess(setup, check.start())

    def test_the_pinned_rocks_are_one_list(self):
        # ci.yml's fake job installs the same list plus luasocket (the fake console's tests run the
        # driver's Lua over real UDP); every other job's list is the one list.
        lists = {}
        for name in self.FILES:
            for job, text in jobs_of(os.path.join(WORKFLOWS, name)).items():
                rocks = re.findall(r"^\s+rock (\S+) (\S+)$", text, re.M)
                if rocks:
                    lists[(name, job)] = rocks
        self.assertTrue(lists.get(("ci.yml", "test")))
        one = lists[("ci.yml", "test")]
        for (name, job), rocks in lists.items():
            with self.subTest(workflow=name, job=job):
                if (name, job) == ("ci.yml", "fake"):
                    self.assertEqual(rocks, one + [("luasocket", "3.1.0-1")])
                else:
                    self.assertEqual(rocks, one)

    def test_check_sh_asks_busted_for_openssl(self):
        with open(os.path.join(TOOLS, "check.sh"), encoding="utf-8") as handle:
            self.assertIn("tools/parallel.py busted --require openssl tests", handle.read())


if __name__ == "__main__":
    unittest.main()
