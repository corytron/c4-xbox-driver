"""Unit tests for tools/build.sh, and for the secret scan's rules for the dev key.

Ported from corytron/c4-appletv-companion@4f065da tools/tests/test_build.py.

build.sh runs for real in a scratch repository: this checkout's tools/build.sh, tools/changelog.py,
tools/check_doc_tabs.py and tools/devserver.py, a changelog with no release yet, a small invented
driver, a fake git on PATH and a fake packager. The fake git answers what build.sh asks (the commit
count, the commit, and the files git tracks, from a list the test keeps, so that no repository is
needed); the fake packager zips the stage the way dp3 does, with fixed timestamps, and a test can tell
it to slip a file into the package or to append lines to driver.lua. What is checked: only the files
git tracks are staged; a release package holds exactly its stage and nothing development-only, by
name (devloop*, devkey*, devcmds*), by DEV-ONLY marker or by a call that opens the Lua command window,
while the call that locks it passes; common/build_kind.lua says the kind of build; no symbolic link
reaches a package; every module a packaged .lua requires by name is in the package (a module that was
never added to git is left out of the stage, and the package could not load); the Documentation tab
carries the changelog and passes the doc-tabs check; every Navigator icon driver.xml declares names the
package's own file name and a PNG of the package of the declared size (no driver of this project has them yet);
a dev build carries the dev key without printing it; and a parallel build packs byte for byte what a
serial one packs.

The dev-key rules of .gitleaks.toml are tested against fake keys made at run time, never the real
key: no test vector here is a literal of the form the rules look for.

Run: python3 -B -m unittest discover -s tools/tests -v
"""

import json
import os
import re
import secrets
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
import zlib

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(TOOLS)
DRIVER = "xbox_test"
SECOND = "xbox_second"

# Stands in for git: the answers tools/build.sh asks for. FAKE_GIT_TRACKED names a file that lists
# the repository-relative paths git tracks, one a line.
FAKE_GIT = r"""#!/usr/bin/env python3
import os
import sys

args = sys.argv[1:]
cwd = os.getcwd()
if args[:1] == ["-C"]:
    cwd, args = args[1], args[2:]
root = os.environ["FAKE_GIT_ROOT"]
with open(os.environ["FAKE_GIT_TRACKED"], encoding="utf-8") as f:
    tracked = [line.rstrip("\n") for line in f if line.strip()]


def emit(paths):
    sys.stdout.write("".join(path + "\0" for path in paths))


if args == ["rev-list", "--count", "HEAD"]:
    print(7)
elif args[:2] == ["status", "--porcelain"]:
    pass
elif args[:1] == ["describe"]:
    sys.exit(128)
elif args == ["rev-parse", "HEAD"]:
    print("0123456789abcdef0123456789abcdef01234567")
elif args == ["ls-files", "-z", "--cached", "--", "."]:
    prefix = os.path.relpath(cwd, root).replace(os.sep, "/") + "/"
    emit(sorted(path[len(prefix):] for path in tracked if path.startswith(prefix)))
elif args == ["ls-files", "-z", "--others", "--exclude-standard", "--", "src"]:
    found = []
    for folder, dirs, files in os.walk(os.path.join(root, "src")):
        for name in files:
            rel = os.path.relpath(os.path.join(folder, name), root).replace(os.sep, "/")
            if rel not in tracked:
                found.append(rel)
    emit(sorted(found))
else:
    sys.stderr.write("fake git: unexpected: %s\n" % " ".join(sys.argv[1:]))
    sys.exit(1)
"""

# Called as dp3 is: --driver-version N --update-modified [--allowexecute] <stage> <out> <proj>.
# FAKE_DP3_PLANT names a file to add to the package; FAKE_DP3_APPEND, text to append to driver.lua.
FAKE_DP3 = r"""
import os, sys, zipfile
args = sys.argv[1:]
version = args[args.index("--driver-version") + 1]
stage, out, _proj = [a for a in args if not a.startswith("--") and a != version]
driver = os.path.basename(stage)
append = os.environ.get("FAKE_DP3_APPEND", "")
if "--allowexecute" in args:
    append += "\nC4:AllowExecute(true)\n\ngIsDevelopmentVersionOfDriver = true\n"


def entry(name):
    return zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))


with zipfile.ZipFile(os.path.join(out, driver + ".c4z"), "w", zipfile.ZIP_DEFLATED) as z:
    for folder, dirs, files in os.walk(stage):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            arc = os.path.relpath(path, stage).replace(os.sep, "/")
            if arc.endswith(".c4zproj"):
                continue
            with open(path, "rb") as f:
                data = f.read()
            if arc == "driver.xml":
                data = data.replace(b"<version>1</version>", b"<version>" + version.encode() + b"</version>")
                data = data.replace(b"01/01/2026 12:00 PM</modified>", b"11/13/2026 01:00 AM</modified>")
            if arc == "driver.lua":
                data += append.encode()
            z.writestr(entry(arc), data, zipfile.ZIP_DEFLATED)
    if os.environ.get("FAKE_DP3_PLANT"):
        z.writestr(entry(os.environ["FAKE_DP3_PLANT"]), b"-- slipped in\n")
"""

DRIVER_XML = """<?xml version="1.0" encoding="UTF-8"?>
<devicedata>
\t<version>1</version>
\t<modified>01/01/2026 12:00 PM</modified>
\t<config>
\t\t<properties>
\t\t\t<property><name>Debug Mode</name><default></default></property>
\t\t\t<!-- DEV-ONLY BEGIN: tools/build.sh strips this block from release builds -->
\t\t\t<property><name>Dev Server</name></property>
\t\t\t<!-- DEV-ONLY END -->
\t\t</properties>
\t</config>
</devicedata>
"""

# The driver's own call that locks the Lua command window: a release carries it.
LOCK = "if not devloop then pcall(C4.AllowExecute, C4, false) end\n"
MANUAL = "<html><body>\n<p>manual</p>\n<!-- CHANGELOG -->\n</body></html>\n"


def driver_sources(driver):
    return {
        "src/%s/driver.xml" % driver: DRIVER_XML,
        # Prose may name the markers' word; only a marker fails the build.
        "src/%s/driver.lua" % driver: "-- driver; Dev Server is a development-only row of driver.xml\n" + LOCK,
        "src/%s/xbox/net.lua" % driver: "return {}\n",
        "src/%s/xbox/devcmds.lua" % driver: "-- development commands\n",
        "src/%s/www/documentation.html" % driver: MANUAL,
        "src/%s/www/images/devices_sm/%s_16.png" % (driver, driver): "\x89PNG\r\n\x1a\nicon",
    }


SOURCES = {
    **driver_sources(DRIVER),
    "src/common/log.lua": "return {}\n",
    "src/common/devloop.lua": "-- the dev loop\n",
    "LICENSE": "Apache License 2.0\n",
    "NOTICE": "notice\n",
    # Not this checkout's: another change to them must not decide these tests.
    "CHANGELOG.md": "# Changelog\n\nEvery release, newest first.\n\n## Unreleased\n",
    ".github/codenames.json": "{}\n",
    ".github/codename-notes.json": "{}\n",
}
COPIED = ("tools/build.sh", "tools/changelog.py", "tools/check_doc_tabs.py", "tools/devserver.py", "tools/manual.py")
RELEASE_FILES = [
    "LICENSE",
    "NOTICE",
    "common/build_kind.lua",
    "common/build_version.lua",
    "common/log.lua",
    "driver.lua",
    "driver.xml",
    "www/documentation.html",
    "www/images/devices_sm/%s_16.png" % DRIVER,
    "xbox/net.lua",
]


class BuildCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.realpath(self.tmp.name)
        self.root = os.path.join(self.base, "repo")
        self.tracked_file = os.path.join(self.base, "tracked.txt")
        self.tracked = []
        for rel in COPIED:
            source = os.path.join(ROOT, rel)
            if not os.path.isfile(source):
                if rel == "tools/devserver.py":
                    continue  # only dev builds need it; DevBuildTest skips without it
                self.skipTest("%s is not in this checkout" % rel)
            os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
            shutil.copyfile(source, os.path.join(self.root, rel))
        for rel, text in SOURCES.items():
            self.write(rel, text)
        bin_dir = os.path.join(self.base, "bin")
        os.makedirs(bin_dir)
        git = os.path.join(bin_dir, "git")
        with open(git, "w", encoding="utf-8") as f:
            f.write(FAKE_GIT)
        os.chmod(git, 0o755)
        self.dp3 = os.path.join(self.base, "dp3.py")
        with open(self.dp3, "w", encoding="utf-8") as f:
            f.write(FAKE_DP3)
        self.key_file = os.path.join(self.base, "keydir", "devkey")
        self.env = dict(
            os.environ,
            PATH=bin_dir + os.pathsep + os.environ.get("PATH", ""),
            DP3=self.dp3,
            JOBS="2",
            FAKE_GIT_ROOT=self.root,
            FAKE_GIT_TRACKED=self.tracked_file,
            C4_XBOX_DEVKEY_FILE=self.key_file,
            C4_XBOX_RELEASE_TAG="",
        )
        for name in ("FAKE_DP3_PLANT", "FAKE_DP3_APPEND", "GITHUB_ACTIONS"):
            self.env.pop(name, None)

    def write(self, rel, text, track=True):
        """Writes a file of the scratch repository; a file under src/ is tracked unless track is false."""
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if track and rel.startswith("src/") and rel not in self.tracked:
            self.tracked.append(rel)
        with open(self.tracked_file, "w", encoding="utf-8") as f:
            f.write("".join(path + "\n" for path in self.tracked))

    def write_bytes(self, rel, data, track=True):
        """write() for a binary file (a PNG)."""
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        if track and rel.startswith("src/") and rel not in self.tracked:
            self.tracked.append(rel)
        with open(self.tracked_file, "w", encoding="utf-8") as f:
            f.write("".join(path + "\n" for path in self.tracked))

    def build(self, *args, **env):
        proc = subprocess.run(
            ["bash", os.path.join(self.root, "tools", "build.sh"), *args],
            capture_output=True,
            text=True,
            env=dict(self.env, **env),
            timeout=120,
        )
        return proc.returncode, proc.stdout, proc.stderr

    def package(self, driver=DRIVER):
        return os.path.join(self.root, "build", driver + ".c4z")

    def names(self, driver=DRIVER):
        with zipfile.ZipFile(self.package(driver)) as z:
            return sorted(z.namelist())

    def read(self, name, driver=DRIVER):
        with zipfile.ZipFile(self.package(driver)) as z:
            return z.read(name)

    def manifest(self):
        with open(os.path.join(self.root, "build", "manifest.json"), encoding="utf-8") as f:
            return json.load(f)


class ReleaseBuildTest(BuildCase):
    def test_a_release_package_is_its_stage_without_development_files(self):
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        self.assertIn("built build/%s.c4z (version 7)" % DRIVER, out)
        self.assertEqual(self.names(), RELEASE_FILES, "devloop and devcmds go; build_kind and build_version come")
        xml = self.read("driver.xml").decode()
        self.assertNotIn("Dev Server", xml)
        self.assertNotIn("DEV-ONLY", xml)
        self.assertIn("<version>7</version>", xml)
        self.assertEqual(self.read("driver.lua").decode(), SOURCES["src/%s/driver.lua" % DRIVER], "the lock passes")
        self.assertEqual(self.read("common/build_version.lua"), b'return "7"\n')
        self.assertEqual(self.read("common/build_kind.lua"), b'return "release"\n')
        manifest = self.manifest()
        self.assertIs(manifest["dev"], False)
        self.assertEqual((manifest["tag"], manifest["version"], manifest["build"]), (None, None, 7))
        self.assertEqual(list(manifest["packages"]), [DRIVER + ".c4z"])
        self.assertIn("wrote build/manifest.json (build 7)", out)

    def test_the_documentation_tab_carries_the_changelog(self):
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        doc = self.read("www/documentation.html").decode()
        self.assertNotIn("<!-- CHANGELOG -->", doc)
        self.assertIn('<h2 id="changelog">Changelog</h2>', doc)
        self.assertIn("<p>No release yet.</p>", doc)
        with open(os.path.join(self.root, "src", DRIVER, "www", "documentation.html"), encoding="utf-8") as f:
            self.assertEqual(f.read(), MANUAL, "src/ keeps the marker")

    def test_a_tab_without_a_manual_or_a_marker_is_a_placeholder_with_a_warning(self):
        self.write("src/%s/www/documentation.html" % DRIVER, MANUAL.replace("<!-- CHANGELOG -->\n", ""))
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        self.assertIn(
            "warning: docs/driver-manual.md is missing: the Documentation tab of %s is a placeholder" % DRIVER,
            out + err,
        )
        doc = self.read("www/documentation.html").decode()
        self.assertIn("not part of this build", doc)
        self.assertIn('<h2 id="changelog">Changelog</h2>', doc)

    def test_the_tab_is_rendered_from_docs_driver_manual(self):
        self.write(
            "docs/driver-manual.md",
            "# Demo driver\n\nSubtitle.\n\n## Setup\n\n- one **bold** step\n- two `code` step\n",
        )
        # A tracked tab that is not the manual rendered fails the build and says how to fix it.
        code, out, err = self.build()
        self.assertEqual(code, 1, out)
        self.assertIn("src/%s/www/documentation.html is not docs/driver-manual.md rendered" % DRIVER, out + err)
        self.assertFalse(os.path.exists(self.package()))
        rendered = subprocess.run(
            [
                sys.executable,
                "-I",
                os.path.join(TOOLS, "manual.py"),
                "--file",
                os.path.join(self.root, "docs/driver-manual.md"),
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        self.write("src/%s/www/documentation.html" % DRIVER, rendered)
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        doc = self.read("www/documentation.html").decode()
        self.assertIn("<h1>Demo driver</h1>", doc)
        self.assertIn('<h2 id="setup">Setup</h2>', doc)
        self.assertIn("<li>one <b>bold</b> step</li>", doc)
        self.assertNotIn("<!-- CHANGELOG -->", doc)
        self.assertIn('<h2 id="changelog">Changelog</h2>', doc)
        self.assertLess(doc.index("Setup"), doc.index("Changelog"), "the changelog is at the bottom")

    def test_a_manual_that_is_not_in_the_subset_fails_the_build(self):
        self.write("docs/driver-manual.md", "# Demo\n\n<script>alert(1)</script>\n")
        code, out, err = self.build()
        self.assertEqual(code, 1, out)
        self.assertIn("docs/driver-manual.md:3: no HTML in the manual", out + err)
        self.assertFalse(os.path.exists(self.package()))

    def test_a_manual_with_two_markers_or_with_a_script_fails(self):
        for manual, reason in (
            (MANUAL + "<!-- CHANGELOG -->\n", "needs exactly one <!-- CHANGELOG --> line"),
            (MANUAL.replace("<p>manual</p>", "<script>alert(1)</script>"), "a <script> element"),
        ):
            with self.subTest(reason=reason, manual=manual):
                self.write("src/%s/www/documentation.html" % DRIVER, manual)
                code, out, err = self.build()
                self.assertEqual(code, 1, out)
                self.assertIn(reason, out + err)
                self.assertFalse(os.path.exists(self.package()))

    def test_a_module_the_controller_provides_is_no_missing_module(self):
        driver = "src/%s/driver.lua" % DRIVER
        self.write(driver, SOURCES[driver] + 'local openssl = require("openssl")\n')
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)
        self.write(driver, SOURCES[driver] + 'local x = require("openssl.extra")\n')
        code, out, err = self.build()
        self.assertEqual(code, 1, out)
        self.assertIn("driver.lua requires openssl.extra, which is not in the package", out + err)

    def test_only_tracked_files_are_staged(self):
        self.write("src/%s/xbox/scratch.lua" % DRIVER, "-- an agent's scratch\n", track=False)
        self.write("src/common/new.lua.orig", "-- left over\n", track=False)
        os.remove(os.path.join(self.root, "src", DRIVER, "xbox", "net.lua"))  # tracked, deleted
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        for path in ("src/%s/xbox/scratch.lua" % DRIVER, "src/common/new.lua.orig"):
            self.assertIn("warning: %s is not tracked by git: it is left out of every package" % path, err)
        names = self.names()
        self.assertNotIn("xbox/scratch.lua", names)
        self.assertNotIn("common/new.lua.orig", names)
        self.assertNotIn("xbox/net.lua", names)

    def test_a_new_development_module_named_by_the_rule_never_ships(self):
        self.write("src/%s/xbox/devcmds_extra.lua" % DRIVER, "-- more development commands\n")
        self.write("src/%s/xbox/DevLoop_helper.lua" % DRIVER, "-- any case\n")
        self.write("src/common/devcmds/tool.lua", "-- a directory of them\n")
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.names(), RELEASE_FILES)

    def test_a_dev_only_marker_left_in_lua_fails_the_build(self):
        for text in ("-- <!-- DEV-ONLY BEGIN\nreturn {}\n", "return {} -- DEV-ONLY END\n"):
            with self.subTest(text=text):
                self.write("src/%s/xbox/net.lua" % DRIVER, text)
                code, out, err = self.build()
                self.assertEqual(code, 1)
                self.assertIn(
                    "release build still carries development items in %s (a DEV-ONLY marker in xbox/net.lua)" % DRIVER,
                    out + err,
                )
                self.assertFalse(os.path.exists(self.package()))

    def test_the_bare_word_dev_only_in_lua_fails_the_build_as_the_release_workflow_does(self):
        # The Release workflow refuses the word anywhere in a packaged .lua file, comments included (v1.0-beta.1's
        # first run failed on a comment that CI had let through).
        self.write("src/%s/xbox/net.lua" % DRIVER, "-- a DEV-ONLY row of driver.xml\nreturn {}\n")
        code, out, err = self.build()
        self.assertEqual(code, 1)
        self.assertIn("carries a DEV-ONLY marker", out + err)

    def test_the_lock_passes_and_every_call_that_opens_the_window_fails(self):
        passes = (
            "pcall(C4.AllowExecute, C4, false)\n",
            "C4:AllowExecute(false)\n",
            "-- see 22_miscellaneous/_2-AllowExecute.md\n",
        )
        fails = (
            "C4:AllowExecute(true)\n",
            "C4:AllowExecute( true )\n",
            "C4.AllowExecute(C4, true)\n",
            "pcall(C4.AllowExecute, C4, true)\n",
            "gIsDevelopmentVersionOfDriver = true\n",
        )
        for line in passes + fails:
            with self.subTest(line=line):
                self.write("src/%s/xbox/net.lua" % DRIVER, "return {}\n" + line)
                code, out, err = self.build()
                if line in passes:
                    self.assertEqual(code, 0, err)
                else:
                    self.assertEqual(code, 1, out)
                    self.assertIn("xbox/net.lua opens the Lua command window", out + err)

    def test_every_module_a_packaged_lua_requires_is_in_the_package(self):
        driver = "src/%s/driver.lua" % DRIVER
        lock = SOURCES[driver]
        # present in the package: a literal require of a module that ships, in each spelling
        self.write(driver, lock + 'local net = require("xbox.net")\nlocal log = require "common.log"\n')
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)
        # a module that is not tracked is left out of the stage, and the build must not pretend otherwise
        self.write("src/%s/xbox/new.lua" % DRIVER, "return {}\n", track=False)
        self.write(driver, lock + 'local new = require("xbox.new")\n')
        code, out, err = self.build()
        self.assertEqual(code, 1, out)
        self.assertIn("driver.lua requires xbox.new, which is not in the package as xbox/new.lua", out + err)
        self.assertIn("is not tracked by git", err, "the warning is still there, and now it is not the only word")
        self.assertFalse(os.path.exists(self.package()) and self.names().count("xbox/new.lua"))
        # a module that requires one that is missing, another that requires it, and each is named once
        self.write(
            "src/%s/xbox/net.lua" % DRIVER,
            'local x = require("xbox.missing")\nlocal y = require("xbox.missing")\n',
        )
        self.write(driver, lock)
        code, out, err = self.build()
        self.assertEqual(code, 1, out)
        self.assertEqual((out + err).count("xbox/net.lua requires xbox.missing, which is not in the package"), 1)
        # a directory module is a module too
        self.write("src/%s/xbox/pkg/init.lua" % DRIVER, "return {}\n")
        self.write("src/%s/xbox/net.lua" % DRIVER, 'local x = require("xbox.pkg")\n')
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)

    def test_what_is_no_require_of_a_module_is_not_one(self):
        driver = "src/%s/driver.lua" % DRIVER
        lock = SOURCES[driver]
        for text in (
            '-- the driver does require("xbox.hub") of nobody\n',
            '--[[ require("xbox.hub") ]]\n',
            '--[==[\nrequire("xbox.hub")\n]==]\n',
            'local ok, kind = pcall(require, "common.build_kind")\n',
            'local ok, version = pcall(require, "common.build_version")\n',
            'local function optional(name) return pcall(require, name) end\noptional("common.devloop")\n',
            'local s = "require(xbox.hub)"\n',
        ):
            with self.subTest(text=text):
                self.write(driver, lock + text)
                code, out, err = self.build()
                self.assertEqual(code, 0, out + err)

    def test_a_release_build_is_excused_the_development_modules_it_strips(self):
        driver = "src/%s/driver.lua" % DRIVER
        self.write(driver, SOURCES[driver] + 'local loop = require("common.devloop")\n')
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("common/devloop.lua", self.names())

    def test_an_icon_driver_xml_names_must_be_in_the_package(self):
        icons = (
            "<version>1</version>\n"
            '\t<small image_source="c4z">images/devices_sm/%s_16.png</small>\n'
            '\t<large image_source="c4z">images/devices_lg/%s_32.png</large>' % (DRIVER, DRIVER)
        )
        self.write("src/%s/driver.xml" % DRIVER, DRIVER_XML.replace("<version>1</version>", icons))
        code, out, err = self.build()
        self.assertEqual(code, 1, out)
        self.assertIn("names the icon images/devices_lg/%s_32.png" % DRIVER, out + err)
        self.assertNotIn("names the icon images/devices_sm/", out + err)
        self.write("src/%s/www/images/devices_lg/%s_32.png" % (DRIVER, DRIVER), "\x89PNG\r\n\x1a\nicon")
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)

    def test_what_the_packager_slips_in_fails_the_build(self):
        for plant, reason in (
            ("common/devloop.lua", "common/devloop.lua is a development-only file"),
            ("xbox/devcmds.lua", "xbox/devcmds.lua is a development-only file"),
            ("extra.lua", "extra.lua is in the package but not in the stage"),
        ):
            with self.subTest(plant=plant):
                code, out, err = self.build(FAKE_DP3_PLANT=plant)
                self.assertEqual(code, 1, out)
                self.assertIn(reason, out + err)
        code, out, err = self.build(FAKE_DP3_APPEND="\nC4:AllowExecute(true)\n")
        self.assertEqual(code, 1, out)
        self.assertIn("driver.lua differs from the stage", out + err)
        self.assertIn("driver.lua opens the Lua command window", out + err)

    def test_a_symbolic_link_under_src_is_refused_before_anything_is_built(self):
        secret = os.path.join(self.base, "hosts.yml")
        with open(secret, "w", encoding="utf-8") as f:
            f.write("not for a package\n")
        os.symlink(secret, os.path.join(self.root, "src", DRIVER, "www", "images", "x.png"))
        os.symlink(os.path.join(self.root, "src", "common"), os.path.join(self.root, "src", DRIVER, "linked"))
        code, out, err = self.build()
        self.assertEqual(code, 1)
        self.assertIn("these are symbolic links: src/%s/linked src/%s/www/images/x.png" % (DRIVER, DRIVER), err)
        self.assertNotIn("not for a package", out + err)
        self.assertFalse(os.path.exists(os.path.join(self.root, "build")), "refused before anything")

    def test_a_linked_input_is_refused(self):
        for name in ("LICENSE", ".github/codename-notes.json"):
            with self.subTest(name=name):
                path = os.path.join(self.root, name)
                outside = os.path.join(self.base, os.path.basename(name))
                os.rename(path, outside)
                os.symlink(outside, path)
                code, out, err = self.build()
                self.assertEqual(code, 1)
                self.assertIn("these are symbolic links: %s" % name, err)
                os.remove(path)
                os.rename(outside, path)

    def test_a_key_file_in_src_is_refused(self):
        self.write("src/%s/xbox/DevKey.lua.bak" % DRIVER, "-- a copy\n", track=False)
        code, out, err = self.build()
        self.assertEqual(code, 1)
        self.assertIn("src/%s/xbox/DevKey.lua.bak must not exist" % DRIVER, err)

    def test_a_missing_input_is_refused(self):
        os.remove(os.path.join(self.root, "NOTICE"))
        code, out, err = self.build()
        self.assertEqual(code, 1)
        self.assertIn("NOTICE is missing: every package carries LICENSE and NOTICE", err)

    def test_a_changelog_that_fails_check_stops_the_build(self):
        self.write("CHANGELOG.md", "# Changelog\n\n## Unreleased\n\n### Removed\n- A thing.\n")
        code, out, err = self.build()
        self.assertEqual(code, 1)
        self.assertIn("unknown category 'Removed'", err)
        self.assertFalse(os.path.exists(self.package()))

    def test_the_first_prerelease_of_the_project(self):
        """A 1.0 beta before any release: the tag names it, the tab shows the Unreleased entry as the
        prerelease, and the manifest names the tag."""
        self.write("CHANGELOG.md", SOURCES["CHANGELOG.md"] + "\n### Added\n- The Xbox driver (#3).\n")
        self.write(".github/codenames.json", '{"1.0": "Example"}\n')
        self.write(".github/codename-notes.json", '{"1.0": "Example is what 1.0 is called in these tests."}\n')
        code, out, err = self.build(C4_XBOX_RELEASE_TAG="v1.0-beta.1")
        self.assertEqual(code, 0, err)
        self.assertIn("wrote build/manifest.json (build 7, v1.0-beta.1)", out)
        manifest = self.manifest()
        self.assertEqual((manifest["tag"], manifest["version"]), ("v1.0-beta.1", "1.0-beta.1"))
        doc = self.read("www/documentation.html").decode()
        self.assertRegex(doc, r"<h3>1\.0 beta 1 &quot;Example&quot; \(prerelease\), build 7 \(\d{4}-\d\d-\d\d\)</h3>")
        # A tag whose X.Y has no codename stops the build.
        code, out, err = self.build(C4_XBOX_RELEASE_TAG="v2.0-beta.1")
        self.assertEqual(code, 1)
        self.assertIn("2.0 has no codename in .github/codenames.json", err)

    def test_usage_errors(self):
        for args, env, message in (
            (("--serve",), {}, "unknown argument: --serve"),
            ((), {"JOBS": "0"}, "JOBS must be a whole number from 1"),
            ((), {"JOBS": "two"}, "JOBS must be a whole number from 1"),
        ):
            with self.subTest(args=args, env=env):
                code, out, err = self.build(*args, **env)
                self.assertEqual(code, 2)
                self.assertIn(message, err)

    def test_no_driver_is_an_error(self):
        shutil.rmtree(os.path.join(self.root, "src", DRIVER))
        code, out, err = self.build()
        self.assertEqual((code, err), (1, "build.sh: no src/*/driver.xml\n"))


def png(width, height):
    """A real PNG file of width x height, transparent RGBA: signature, IHDR, IDAT, IEND."""

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    rows = b"".join(b"\x00" + b"\x00" * 4 * width for _ in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


# Navigator icons in the form the AWOL project's driver declares them, for two of the sizes (the check is the same
# for each): tools/build.sh's guard of the package, ready for when this driver gets them.
NAV_ICON = '\t\t\t<Icon width="{w}" height="{h}">controller://driver/{driver}/icons/device/experience_{n}.png</Icon>\n'
NAV_SIZES = (70, 90)


def navigator_xml(icons=None, driver=DRIVER, state=False):
    """DRIVER_XML with a <capabilities> holding navigator_display_option, one Icon a size (or the given lines)."""
    if icons is None:
        icons = "".join(NAV_ICON.format(w=n, h=n, n=n, driver=driver) for n in NAV_SIZES)
    if state:
        icons = '\t\t\t<state id="Default">\n' + icons + "\t\t\t</state>\n"
    capabilities = (
        "\t<capabilities>\n"
        '\t\t<navigator_display_option proxybindingid="5001">\n'
        "\t\t<display_icons>\n" + icons + "\t\t</display_icons>\n"
        "\t\t</navigator_display_option>\n"
        "\t</capabilities>\n"
    )
    return DRIVER_XML.replace("\t<config>\n", capabilities + "\t<config>\n", 1)


class NavigatorIconTest(BuildCase):
    """A package whose display_icons name a file it lacks, another driver's file name, or a size that is not the
    PNG's is refused; the right set passes, in a state group as well."""

    def setUp(self):
        super().setUp()
        for n in NAV_SIZES:
            self.write_bytes("src/%s/www/icons/device/experience_%d.png" % (DRIVER, n), png(n, n))

    def refused(self, *reasons):
        code, out, err = self.build()
        self.assertEqual(code, 1, out + err)
        for reason in reasons:
            self.assertIn(reason, out + err)
        return out + err

    def test_the_declared_set_passes_and_ships(self):
        for state in (False, True):
            with self.subTest(state=state):
                self.write("src/%s/driver.xml" % DRIVER, navigator_xml(state=state))
                code, out, err = self.build()
                self.assertEqual(code, 0, out + err)
                for n in NAV_SIZES:
                    self.assertEqual(self.read("www/icons/device/experience_%d.png" % n), png(n, n))

    def test_a_file_the_package_lacks_is_refused(self):
        os.remove(os.path.join(self.root, "src", DRIVER, "www", "icons", "device", "experience_90.png"))
        self.tracked.remove("src/%s/www/icons/device/experience_90.png" % DRIVER)
        self.write("src/%s/driver.xml" % DRIVER, navigator_xml())
        report = self.refused(
            "display_icons names controller://driver/%s/icons/device/experience_90.png, which is not "
            "www/icons/device/experience_90.png in the package" % DRIVER
        )
        self.assertNotIn("experience_70", report)

    def test_an_untracked_file_is_not_in_the_package_either(self):
        self.tracked.remove("src/%s/www/icons/device/experience_70.png" % DRIVER)
        self.write("src/%s/driver.xml" % DRIVER, navigator_xml())
        self.refused("which is not www/icons/device/experience_70.png in the package")

    def test_another_drivers_file_name_or_case_is_refused(self):
        for other in ("xbox_other", DRIVER.upper(), DRIVER + "_old"):
            with self.subTest(other=other):
                self.write("src/%s/driver.xml" % DRIVER, navigator_xml(driver=other))
                self.refused(
                    "the driver %s, not this package's own file name %s" % (other, DRIVER),
                )

    def test_an_address_that_is_not_into_the_package_is_refused(self):
        for address, reason in (
            ("https://example.com/experience_70.png", "not controller://driver/%s/<a file under www/>" % DRIVER),
            ("icons/device/experience_70.png", "not controller://driver/%s/<a file under www/>" % DRIVER),
            ("", "not controller://driver/%s/<a file under www/>" % DRIVER),
            ("controller://driver/%s/../driver.xml" % DRIVER, "is no path under www/"),
            ("controller://driver/%s/icons//experience_70.png" % DRIVER, "is no path under www/"),
        ):
            with self.subTest(address=address):
                line = '\t\t\t<Icon width="70" height="70">%s</Icon>\n' % address
                self.write("src/%s/driver.xml" % DRIVER, navigator_xml(icons=line))
                self.refused(reason)

    def test_a_width_or_height_that_is_not_the_pngs_is_refused(self):
        for w, h in ((90, 70), (70, 90), (70, None), ("070", 70)):
            with self.subTest(width=w, height=h):
                line = NAV_ICON.format(w=w, h=h, n=70, driver=DRIVER)
                if h is None:
                    line = line.replace(' height="None"', "")
                self.write("src/%s/driver.xml" % DRIVER, navigator_xml(icons=line))
                self.refused(
                    "gives www/icons/device/experience_70.png the width %s and height %s, but the PNG is 70x70" % (w, h)
                )

    def test_a_file_that_is_not_a_png_or_another_size_is_refused(self):
        self.write("src/%s/driver.xml" % DRIVER, navigator_xml())
        self.write_bytes("src/%s/www/icons/device/experience_70.png" % DRIVER, b"GIF89a not a png at all, long enough")
        self.refused("www/icons/device/experience_70.png, which driver.xml's display_icons names, is not a PNG file")
        self.write_bytes("src/%s/www/icons/device/experience_70.png" % DRIVER, png(64, 64))
        self.refused("width 70 and height 70, but the PNG is 64x64")
        self.write_bytes("src/%s/www/icons/device/experience_70.png" % DRIVER, png(70, 70))
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)

    def test_a_driver_without_navigator_icons_is_not_asked_for_them(self):
        code, out, err = self.build()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("display_icons", out + err)


class ParallelBuildTest(BuildCase):
    """Two drivers built at once pack what they pack one after the other, and report in order."""

    def setUp(self):
        super().setUp()
        for rel, text in driver_sources(SECOND).items():
            self.write(rel, text)

    def packages(self):
        found = {}
        for driver in (DRIVER, SECOND):
            with open(self.package(driver), "rb") as f:
                found[driver] = f.read()
        return found

    def test_parallel_builds_byte_for_byte_the_serial_ones(self):
        code, serial_out, err = self.build(JOBS="1")
        self.assertEqual(code, 0, err)
        serial = self.packages()
        serial_manifest = self.manifest()["packages"]
        code, parallel_out, err = self.build(JOBS="4")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.packages(), serial)
        self.assertEqual(self.manifest()["packages"], serial_manifest)
        self.assertEqual(parallel_out, serial_out)
        self.assertEqual(
            [line for line in parallel_out.splitlines() if line.startswith("built ")],
            ["built build/%s.c4z (version 7)" % SECOND, "built build/%s.c4z (version 7)" % DRIVER],
            "in the order of src/*/driver.xml",
        )
        self.assertEqual(list(serial_manifest), [SECOND + ".c4z", DRIVER + ".c4z"])

    def test_a_failing_driver_fails_the_build_with_every_report(self):
        self.write("src/%s/www/documentation.html" % SECOND, MANUAL + "<!-- CHANGELOG -->\n")
        for jobs in ("1", "4"):
            with self.subTest(jobs=jobs):
                code, out, err = self.build(JOBS=jobs)
                self.assertEqual(code, 1)
                self.assertIn("needs exactly one <!-- CHANGELOG --> line", out)
                self.assertFalse(os.path.exists(self.package(SECOND)))
        # With JOBS=1 the first driver that fails (xbox_second comes before xbox_test) stops the build
        # before the next one starts.
        if os.path.exists(self.package(DRIVER)):
            os.remove(self.package(DRIVER))
        code, out, err = self.build(JOBS="1")
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(self.package(DRIVER)))
        self.assertNotIn("built build/%s.c4z" % DRIVER, out)


class DevBuildTest(BuildCase):
    def setUp(self):
        super().setUp()
        if not os.path.isfile(os.path.join(self.root, "tools", "devserver.py")):
            self.skipTest("tools/devserver.py is not in this checkout")

    def test_a_dev_build_is_excused_no_module_the_package_lacks(self):
        driver = "src/%s/driver.lua" % DRIVER
        # the development modules a dev build ships are there to be required
        self.write(
            driver, SOURCES[driver] + 'local loop = require("common.devloop")\nlocal c = require("xbox.devcmds")\n'
        )
        code, out, err = self.build("--dev")
        self.assertEqual(code, 0, err)
        # and a development-only name that is not in the package is as missing as any other
        self.write(driver, SOURCES[driver] + 'local c = require("common.devcmds")\n')
        code, out, err = self.build("--dev")
        self.assertEqual(code, 1, out)
        self.assertIn(
            "driver.lua requires common.devcmds, which is not in the package as common/devcmds.lua", out + err
        )
        self.write(driver, SOURCES[driver] + 'local c = require("common.devcmds")\n')
        code, out, err = self.build()
        self.assertEqual(code, 0, "a release build strips such a module and is excused it: " + out + err)

    def test_a_dev_build_carries_the_key_without_printing_it(self):
        self.write("CHANGELOG.md", SOURCES["CHANGELOG.md"] + "\n### Added\n- The Xbox driver (#3).\n")
        code, out, err = self.build("--dev")
        self.assertEqual(code, 0, err)
        self.assertIn("built build/%s.c4z (version 7, DEV build, carries the dev key)" % DRIVER, out)
        with open(self.key_file, encoding="ascii") as f:
            key = f.read().strip()  # this test's own key, made by devserver.py --ensure-key
        self.assertRegex(key, r"^[0-9a-f]{64}$")
        self.assertNotIn(key, out + err)
        names = self.names()
        for name in ("common/devkey.lua", "common/devloop.lua", "xbox/devcmds.lua"):
            self.assertIn(name, names)
        self.assertEqual(self.read("common/devkey.lua"), ('return "%s"\n' % key).encode())
        self.assertEqual(self.read("common/build_kind.lua"), b'return "dev"\n')
        self.assertIn(b"Dev Server", self.read("driver.xml"))
        self.assertTrue(self.read("driver.lua").endswith(b"gIsDevelopmentVersionOfDriver = true\n"))
        self.assertEqual(stat.S_IMODE(os.stat(self.package()).st_mode), 0o600)
        self.assertIn(b"<h3>Unreleased (development build 7)</h3>", self.read("www/documentation.html"))
        self.assertIs(self.manifest()["dev"], True)
        self.assertFalse(
            os.path.exists(os.path.join(self.root, "build", "stage", DRIVER, "common", "devkey.lua")),
            "no key left in the stage",
        )
        self.assertFalse(os.path.exists(os.path.join(self.root, "build", "serve")), "nothing is served from build/")
        # The next build, a release, carries none of it.
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.names(), RELEASE_FILES)
        self.assertEqual(self.read("common/build_kind.lua"), b'return "release"\n')


class DevKeyScanTest(unittest.TestCase):
    """.gitleaks.toml's rules for the dev key, against fake keys in the form tools/build.sh --dev writes."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(ROOT, ".gitleaks.toml")
        if not os.path.isfile(path):
            raise unittest.SkipTest(".gitleaks.toml is not in this checkout")
        with open(path, "rb") as f:
            rules = {rule["id"]: rule for rule in tomllib.load(f).get("rules", [])}
        if "dev-key" not in rules or "dev-key-file" not in rules:
            raise unittest.SkipTest(".gitleaks.toml has no dev-key and dev-key-file rules")
        cls.content = rules["dev-key"]
        cls.path = rules["dev-key-file"]

    def key_file_text(self):
        """What build.sh writes into common/devkey.lua, around a fake key made here."""
        return 'return "%s"\n' % secrets.token_hex(32)

    def test_the_content_rule_matches_the_key_files_form(self):
        pattern = re.compile(self.content["regex"])
        self.assertTrue(pattern.search(self.key_file_text()))
        for text in ("return '%s'" % secrets.token_hex(32), 'return("%s")' % secrets.token_hex(32)):
            self.assertTrue(pattern.search(text), text)
        for text in (
            'local mac = "%s"' % secrets.token_hex(32),  # a test vector, not a key file
            'return "%s"' % secrets.token_hex(31),
            "return devloop",
        ):
            self.assertFalse(pattern.search(text), text)
        self.assertIn("return", self.content["keywords"])

    def test_the_path_rule_matches_files_named_after_the_key(self):
        pattern = re.compile(self.path["path"])
        for path in ("src/common/devkey.lua", "tests/devkey.lua", "docs/DevKey.lua.bak", "devkey"):
            self.assertTrue(pattern.search(path), path)
        for path in ("src/common/device.lua", "src/x/www/images/devices_sm/x.png", "docs/devkey-notes/a.md"):
            self.assertFalse(pattern.search(path), path)

    @unittest.skipUnless(shutil.which("gitleaks"), "gitleaks is not installed (tools/setup-checks.sh)")
    def test_gitleaks_finds_a_fake_key_and_nothing_in_clean_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            caught = os.path.join(tmp, "caught")
            for rel, text in (
                ("src/common/devkey.lua", self.key_file_text()),
                ("tests/notes.lua", "local function k()\n\t" + self.key_file_text() + "end\n"),
            ):
                os.makedirs(os.path.dirname(os.path.join(caught, rel)), exist_ok=True)
                with open(os.path.join(caught, rel), "w", encoding="utf-8") as f:
                    f.write(text)
            clean = os.path.join(tmp, "clean")
            os.makedirs(os.path.join(clean, "src", "common"))
            with open(os.path.join(clean, "src", "common", "log.lua"), "w", encoding="utf-8") as f:
                f.write("return {}\n")
            found = {}
            for name, folder in (("caught", caught), ("clean", clean)):
                report = os.path.join(tmp, name + ".json")
                proc = subprocess.run(
                    [
                        "gitleaks",
                        "dir",
                        folder,
                        "--config",
                        os.path.join(ROOT, ".gitleaks.toml"),
                        "--no-banner",
                        "--redact",
                        "--report-format",
                        "json",
                        "--report-path",
                        report,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                with open(report, encoding="utf-8") as f:
                    findings = json.load(f)
                found[name] = (
                    proc.returncode,
                    sorted((item["RuleID"], os.path.relpath(item["File"], folder)) for item in findings),
                )
        self.assertEqual(
            found["caught"],
            (
                1,
                [
                    ("dev-key", "src/common/devkey.lua"),
                    ("dev-key", "tests/notes.lua"),
                    ("dev-key-file", "src/common/devkey.lua"),
                ],
            ),
        )
        self.assertEqual(found["clean"], (0, []))


if __name__ == "__main__":
    unittest.main()
