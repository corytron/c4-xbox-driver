#!/usr/bin/env python3
"""Deploy, record and reconcile the house installation of the Xbox Series X media source driver.

Ported from corytron/c4-appletv-companion@4f065da tools/deploy.py without AWOL's 2.0 cutover (its
commit b83aba7, a move of the projector to a new package), which this driver has no use for: the file
as it stood at that project's 8676759, with this project's names, folders and private-data rules.

The GitOps roles (docs/cicd-gitops-design.md, sections 6, 7 and 7.1):

  desired state   deploy/house.yaml, the source of truth: the release tag and build number the
                  house is meant to run, and the setting to read back after an install. It
                  changes only through a pull request. release: none with build: none is the
                  start state: no release of this driver is meant to be installed yet.
  observed state  the GitHub Deployments of the environment "house": the newest deployment whose
                  latest status is success says which build is installed, since when and from
                  which release, and whether it was a development build. Nothing else records
                  what runs on the controller.
  actuator        the Windows Composer session (docs/composer-remote.md). The controller has no
                  install API, so the Composer click is never automatic: `start` verifies the
                  release and writes the brief the coordinator sends to that session, and `done`
                  or `failed` records what the session reported.

A release is named by its tag: v1.0 for a release, v1.1-beta.1 for a prerelease, which never moves
(docs/prerelease-design.md); deploy/house.yaml may name either, or none. Its packages are the ones
its manifest.json lists, the one list that the src/<driver>/driver.xml directories give the build:
deploy/house.yaml's drivers must be exactly those. Nothing here counts them: one package or several.

Subcommands (exit codes: 0 success or in sync, 1 error, 3 drift; a usage error exits 2):

  validate [--online]
      Schema and value checks of deploy/house.yaml (section 6). --online also downloads the
      release's manifest.json and fails when its build differs from the file's, or its packages
      from the file's drivers; with release: none there is nothing to download.
  start [--tag TAG] [--supersede] [--note TEXT]
      Downloads manifest.json and SHA256SUMS.txt of the release, then every package the manifest
      names (deploy/house.yaml's drivers must be exactly those), into build/release/<tag>/ (a
      fresh directory); verifies every sha256 against both files; that the manifest names this
      tag, says dev: false, carries deploy/house.yaml's build and the tag's commit; that the
      tag's commit is on main (GitHub's compare of the commit with main: identical or ahead, the
      commit itself the merge base); and that each package's provenance attestation names it and
      was made by the release workflow from that very commit, run from main or from this tag, on
      a GitHub-hosted runner: `gh attestation verify <file> --repo OWNER/NAME --signer-workflow
      OWNER/NAME/.github/workflows/release.yml --source-digest <commit> --signer-digest <commit>
      --deny-self-hosted-runners` (gh 2.102.0 or newer), the certificate's ref then checked to be
      refs/heads/main or refs/tags/<tag>. A package without an attestation is refused, and there
      is no option around that. Refuses while a deployment of the environment is still in
      progress unless --supersede marks it inactive, and while deploy/house.yaml names no release
      (the desired state leads).
      Then creates the GitHub Deployment with status in_progress, writes deployment.json and
      BRIEF.md next to the packages, and prints the brief's path and the deployment's URL.
  done [--devices N] [--note TEXT] [--deployment ID] [--tag TAG]
      Re-reads the release's manifest (the assets must not have changed since start, and it must
      still be the release's own), sets the deployment's status to success and runs the drift
      logic, which closes the deploy issue.
  failed --note TEXT [--deployment ID] [--tag TAG]
      Status failure with the note; the open deploy issue gets the note as a comment and stays open.
  record [--tag TAG] --build N|N-dev --at TIME --note TEXT [--no-manifest] [--commit SHA]
      A success deployment for an install made without this tool: payload.recorded is true and
      the install time is kept in the description and in payload.installed_at (GitHub sets
      created_at itself). Without --no-manifest and with a plain --build N it is the release's
      own packages installed by hand: the release's manifest must be the release's and carry
      build N, and its hashes and commit are recorded. With --no-manifest, or a --build that reads
      N-dev (the Driver Version a dev build shows), it is a development or feature-branch build,
      the kind tools/serve_install.py serves to the Windows session: payload.dev is true, no
      package hash is recorded, nothing of the release is read, and status and drift report the
      house off the release whatever its build number, until a release is installed again. A
      development build that no release carries (before the first release, say) takes --commit
      SHA without --tag: the deployment then names the commit.
  status
      Prints desired and observed; exit 0 when tag and build agree and the observed install is
      not a development build, or when deploy/house.yaml names no release and none is recorded
      ("no release installed yet"); 3 on drift.
  drift [--issue]
      status plus the online manifest check; with --issue it keeps at most one open issue
      labelled "deploy": opened on drift, retitled when the desired state changes, closed when the
      observed state catches up or deploy/house.yaml names no release and none is recorded. It
      opens none while deploy/house.yaml names no release. Closed issues are never reopened,
      edited or deleted.

Every --note and every brief is refused when it holds private data (docs/scaffold-design.md,
section 2), by the rules tools/gh-discussion.py applies to what it posts: an address in the house
subnet, any other IPv4 address that is not a placeholder or a textbook example, a MAC address
outside the documentation range, an e-mail address outside the documentation domains, a password or
secret or token written after the word that names it, an Xbox Live Authorization header, a JSON Web
Token, a Microsoft account refresh token, and a console Live ID, console UUID or client id that is
not the placeholder.

Standard library only. GitHub is reached through `gh` (gh api, gh release download, gh issue);
every call goes through run_gh(), which the unit tests replace with a fake. The repository is
the one `gh repo view` resolves from the current directory, or --repo OWNER/NAME. Serial on
purpose: it talks to GitHub, one call at a time.
"""

import argparse
import base64
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

EXIT_OK, EXIT_ERROR, EXIT_DRIFT = 0, 1, 3

ENVIRONMENT = "house"
# What start downloads first: the manifest names the release's packages, which come next.
META_FILES = ("manifest.json", "SHA256SUMS.txt")
HOUSE_KEYS = ("environment", "release", "build", "drivers", "debug_mode")
# Optional: the last day of a debugging window (owner 2026-12-19: Debug Mode On on the house for
# 30 days to catch rare events in the Composer log). Required with debug_mode: On, never with Off.
OPTIONAL_KEYS = ("debug_until",)
DEBUG_WINDOW_DAYS = 31
# release: none and build: none, the start state (docs/cicd-gitops-design.md, section 6): no
# release of this driver is meant to be installed yet.
NONE = "none"

# The properties the Windows session reads back on every device after an install. Every
# src/<driver>/driver.xml declares both, Debug Mode as a list with the item Off, the one value
# deploy/house.yaml's debug_mode takes (tools/tests/test_deploy.py reads them from there).
VERSION_PROPERTY = "Driver Version"
DEBUG_PROPERTY = "Debug Mode"
# The row only a development build shows (docs/dev-loop.md): a release install has none.
DEV_SERVER_PROPERTY = "Dev Server"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOUSE_FILE = os.path.join(ROOT, "deploy", "house.yaml")
RELEASE_DIR = os.path.join(ROOT, "build", "release")
# Where the Windows session keeps what it fetches and what it shoots (docs/composer-remote.md).
WINDOWS_DRIVERS = "C:\\c4-xbox\\drivers"
WINDOWS_SHOTS = "C:\\c4-xbox\\shots"

# Provenance: every attestation of a package must be signed by this workflow of the repository,
# as `gh attestation verify --signer-workflow` checks. gh pins the whole workflow path only from
# 2.102.0 on: 2.51.0 to 2.101.0 matched the start of it (GHSA-wjmr-j3rp-mh2g), older versions
# lack the option.
SIGNER_WORKFLOW = ".github/workflows/release.yml"
GH_MIN_FOR_VERIFY = (2, 102, 0)
# The refs a release workflow run may have been started from (docs/cicd-gitops-design.md,
# section 5): "Run workflow" on main, or a pushed release tag (then refs/tags/<that tag>), whose
# commit must be on main all the same (check_on_main).
MAIN_REF = "refs/heads/main"
TAG_REF_PREFIX = "refs/tags/"
GITHUB_HOSTED = "github-hosted"

# Release tags v1.0 and prerelease tags v1.1-beta.1 (docs/prerelease-design.md): for
# deploy/house.yaml's release, --tag and the deploy issue's title, always matched whole.
TAG_PATTERN = r"v[0-9]+\.[0-9]+(?:-beta\.[1-9][0-9]*)?"
TAG_RE = re.compile(TAG_PATTERN)
TAG_SHAPE = "v1.0 (a release) or v1.1-beta.1 (a prerelease)"
# A driver is a directory src/<name>/ that holds a driver.xml, and its package is <name>.c4z
# (docs/prerelease-design.md). The pattern keeps a name usable as a file name, in a command line
# and in the brief's PowerShell.
DRIVER_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_-]*")
PACKAGE_SUFFIX = ".c4z"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
# --build as record takes it: the number, or the Driver Version a development build shows.
RECORD_BUILD_RE = re.compile(r"([1-9][0-9]*)(-dev)?")
DESCRIPTION_LIMIT = 140  # GitHub's limit for a deployment status description
STATUS_IN_PROGRESS = "Packages verified; install through Composer pending"

# Texts that never leave the VM (the repository is public; docs/scaffold-design.md, section 3).
# The rules are tools/gh-discussion.py's, the kinds of private data .gitleaks.toml keeps out of the
# repository, so that both tools refuse the same text: every match refuses a note or a brief unless
# its rule lets it pass. What passes: the placeholders (the console 10.0.2.160, a second one
# 10.0.2.161, the controller 10.0.2.10, the VMs 192.0.2.7 and 192.0.2.8, the console's Live ID
# FD00112233445566 and UUID DE305D54-75B4-431B-ADB2-EB6B9E546014, the secrets TEST-KEY-NOT-REAL,
# TEST-TOKEN-NOT-REAL, TESTCODE and UHS, and the RFC 8032 and RFC 7748 test vectors) and what names
# no device or person.
# Stricter than .gitleaks.toml, which lets the manuals' examples through: 192.168.x.x and 10.10.10.10
# are refused, being LAN addresses a real one may be. A reason names the kind and the line, never the data.
#
# The house subnet, in every spelling: the prefix itself (also "10.0.1.x"), zero-padded or
# hexadecimal octets, and the three-part short form (10.0. and a last number from 256 to 511).
HOUSE_SUBNET_RE = re.compile(
    r"(?<![0-9.])10\.0\.1\."
    r"|\b0{0,2}10\.0{1,3}\.0{0,2}1\.(?:[0-9]{1,3}|0x[0-9a-f]{1,2})\b"
    r"|\b0x0a\.0x0{1,2}\.0x0?1\.0x[0-9a-f]{1,2}\b"
    r"|\b10\.0\.(?:2(?:5[6-9]|[6-9][0-9])|[34][0-9]{2}|5(?:0[0-9]|1[01]))\b",
    re.IGNORECASE,
)
# A dotted IPv4 address: four numbers of one to three digits, not part of a longer dotted number.
IPV4_RE = re.compile(r"(?<![0-9])(?<![0-9]\.)([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})(?!\.?[0-9])")
# The placeholders of the consoles and the controller (the VM and the Windows VM are in TEST-NET-1),
# and the textbook 1.2.3.4.
PASSING_ADDRESSES = frozenset(
    tuple(int(octet) for octet in address.split("."))
    for address in ("10.0.2.160", "10.0.2.161", "10.0.2.10", "1.2.3.4")
)
DOCUMENTATION_NETWORKS = frozenset(((192, 0, 2), (198, 51, 100), (203, 0, 113)))  # RFC 5737, TEST-NET-1 to 3
# Six pairs of hex digits joined by one separator, colons or hyphens throughout.
MAC_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4}(?![0-9A-Fa-f])")
# RFC 7042's documentation range 00:00:5e:00:53:00 to 00:00:5e:00:53:ff, the all-zero address and
# the broadcast address name no device.
PASSING_HARDWARE = re.compile(r"00005e0053[0-9a-f]{2}|0{12}|f{12}")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
DOCUMENTATION_DOMAINS = ("example.com", "example.net", "example.org")  # RFC 2606, also their subdomains
RESERVED_TOP_LEVEL = ("example", "invalid", "test", "localhost")  # RFC 2606 and RFC 6761
NOREPLY_DOMAIN = "users.noreply.github.com"  # GitHub's per-user noreply addresses
# Senders that name no person, as (mailbox, domain): a git remote, GitHub's noreply and the noreply
# of the commit trailers.
PASSING_MAILBOXES = (("git", "github.com"), ("noreply", "github.com"), ("noreply", "anthropic.com"))
# A secret written after the word that names it and a colon or an equals sign ("password: x",
# "refresh_token=x"), quoted or not: a password, a client secret, an Xbox Live or Microsoft account
# access, refresh or device token (named as compound words, so that prose about tokens passes), or
# the user hash an XSTS token comes with.
SECRET_RE = re.compile(
    r"(?i)\b(?:pass(?:word|wd|phrase)|client[_ -]?secret|user[_ -]?hash"
    r"|(?:access|refresh|device|auth|xsts|id)[_ -]?token)\b"
    r"[ \t]{0,3}[:=][ \t]{0,3}[\"'`]?([^\s\"'`,;|)\]]+)"
)
# What a secret value may be and still name no secret: the placeholder (also with a suffix, "-2"), a
# key of the RFC 8032 (Ed25519, section 7.1, tests 1 to 3) or RFC 7748 (X25519, section 6.1) test
# vectors, a word for no value, a placeholder or a variable (<...>, ${...}, $NAME, %NAME%, {...}), or
# a masked value (asterisks, dots, bullets, an ellipsis).
PASSING_SECRET = re.compile(
    r"TEST-(?:KEY|TOKEN)-NOT-REAL(?:-[0-9A-Z]+)?|TESTCODE|UHS"
    r"|(?i:9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
    r"|d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    r"|4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb"
    r"|3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c"
    r"|c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7"
    r"|fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025"
    r"|77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"
    r"|8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
    r"|5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"
    r"|de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f)"
    r"|(?i:none|empty|blank|unset|off|no|null|nil|n/a|-+|\(none\)|\(empty\)|\(blank\))"
    r"|[<${%].*"
    r"|[*.•…·]+"
)
# An Xbox Live Authorization header, "XBL3.0 x=<user hash>;<XSTS token>": the placeholder token passes,
# any other does not. A JSON Web Token (three dot-separated base64url parts, the first two starting
# eyJ) and a Microsoft account refresh token ("M.C507_BAY.0.U.-...") never pass.
XBL_HEADER_RE = re.compile(r"XBL3\.0 x=[^;\s]+;([A-Za-z0-9._~+/=-]+)")
JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")
REFRESH_TOKEN_RE = re.compile(r"\bM\.[A-Z]\d{2,4}_[A-Za-z0-9.!*$_-]{20,}")
# The console's Live ID, a 16-hex id beginning F, after the word that names it ("Live ID: F...",
# liveid=..., "console id"), and the UUIDs that name a console or an Azure app registration (uuid,
# device id, client id) as mDNS-style key=value, a log line or JSON has them. The placeholders pass:
# FD00112233445566, the reference library's sample console UUID, and the all-zero UUID.
CONSOLE_IDENTITY_RE = re.compile(
    r"(?i)\b(?:live[ _-]?id|console[ _-]?id|(?:console[ _-]?|device[ _-]?|client[ _-]?)?uuid"
    r"|device[ _-]?id|client[ _-]?id)"
    r"\b[\"'`]?[ \t]{0,3}[:=][ \t]{0,3}[\"'`]?"
    r"(F[0-9a-f]{15}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?![0-9a-f])"
)
PASSING_CONSOLE_IDENTITY = re.compile(
    r"(?i:fd00112233445566|de305d54-75b4-431b-adb2-eb6b9e546014|0{8}-0{4}-0{4}-0{4}-0{12})"
)


def ipv4_passes(match):
    """Whether the IPv4 rule lets an address through: a placeholder or 1.2.3.4, an address of a
    documentation network, one that is never a host on someone's network (0.x.x.x, which also holds
    four-part version numbers; loopback; 224.x.x.x and above: multicast groups, netmasks, broadcast),
    or no address at all (a number over 255). An address in the house subnet is left to that rule,
    which names it."""
    octets = tuple(int(number) for number in match.groups())
    if max(octets) > 255 or octets[:3] == (10, 0, 1):
        return True
    if octets in PASSING_ADDRESSES or octets[:3] in DOCUMENTATION_NETWORKS:
        return True
    return octets[0] in (0, 127) or octets[0] >= 224


def mac_passes(match):
    return PASSING_HARDWARE.fullmatch(re.sub(r"[:-]", "", match.group(0)).lower()) is not None


def email_passes(match):
    mailbox, _at, domain = match.group(0).lower().rpartition("@")
    if (mailbox, domain) in PASSING_MAILBOXES or domain == NOREPLY_DOMAIN:
        return True
    if any(domain == name or domain.endswith("." + name) for name in DOCUMENTATION_DOMAINS):
        return True
    return domain.rpartition(".")[2] in RESERVED_TOP_LEVEL


def secret_passes(match):
    return PASSING_SECRET.fullmatch(match.group(1)) is not None


def xbl_header_passes(match):
    return match.group(1).startswith("TEST-TOKEN-NOT-REAL")


def console_identity_passes(match):
    return PASSING_CONSOLE_IDENTITY.fullmatch(match.group(1)) is not None


def never_passes(match):
    return False


# (pattern, what it is, whether a match passes). Every other match refuses the text.
PRIVATE_PATTERNS = (
    (HOUSE_SUBNET_RE, "an address in the house subnet 10.0.1.x", never_passes),
    (IPV4_RE, "an IPv4 address that is neither a documented placeholder nor a textbook example", ipv4_passes),
    (MAC_RE, "a MAC address outside the documentation range 00:00:5e:00:53:xx", mac_passes),
    (EMAIL_RE, "an e-mail address outside the documentation domains", email_passes),
    (
        SECRET_RE,
        "a password, secret or token after the word that names it "
        "(the placeholders are TEST-KEY-NOT-REAL and TEST-TOKEN-NOT-REAL)",
        secret_passes,
    ),
    (XBL_HEADER_RE, "an Xbox Live Authorization header with a token other than TEST-TOKEN-NOT-REAL", xbl_header_passes),
    (JWT_RE, "a JSON Web Token", never_passes),
    (REFRESH_TOKEN_RE, "a Microsoft account refresh token", never_passes),
    (
        CONSOLE_IDENTITY_RE,
        "a console Live ID, console UUID or client id that is not the placeholder (FD00112233445566)",
        console_identity_passes,
    ),
)


class DeployError(Exception):
    """A user-facing error: printed to stderr, exit 1."""


class GhError(DeployError):
    """gh exited non-zero. http_status is the code gh names on stderr ("HTTP 404"), or None."""

    def __init__(self, args, returncode, stdout, stderr):
        self.gh_args = list(args)
        self.returncode = returncode
        self.stdout = stdout or ""
        self.stderr = stderr or ""
        match = re.search(r"HTTP (\d{3})", self.stderr)
        self.http_status = int(match.group(1)) if match else None
        detail = self.stderr.strip() or self.stdout.strip()[:300] or "exit %d" % returncode
        super().__init__("gh %s failed: %s" % (" ".join(self.gh_args[:3]), detail))


# ---------------------------------------------------------------------------
# Talking to GitHub: everything goes through run_gh
# ---------------------------------------------------------------------------


def run_gh(args, input=None):
    """The one place that runs gh. Returns stdout; raises GhError when gh exits non-zero."""
    try:
        proc = subprocess.run(["gh", *args], input=input, capture_output=True, text=True)
    except FileNotFoundError:
        raise DeployError("gh is not installed or not on PATH") from None
    if proc.returncode != 0:
        raise GhError(args, proc.returncode, proc.stdout, proc.stderr)
    return proc.stdout


def api(path, method="GET", body=None):
    """One REST call; the decoded JSON reply, or None for an empty one."""
    args = ["api"]
    if method != "GET":
        args += ["-X", method]
    args.append(path)
    data = None
    if body is not None:
        args += ["--input", "-"]
        data = json.dumps(body)
    out = run_gh(args, input=data)
    if not out.strip():
        return None
    try:
        return json.loads(out)
    except ValueError as err:
        raise DeployError("gh api %s returned something that is not JSON (%s)" % (path, err)) from err


def api_optional(path, missing=(404,)):
    """A GET that answers None when GitHub answers with one of the `missing` statuses."""
    try:
        return api(path)
    except GhError as err:
        if err.http_status in missing:
            return None
        raise


def resolve_repo(spec):
    """OWNER/NAME from --repo or from the checkout gh sees."""
    if spec:
        parts = spec.split("/")
        if len(parts) != 2 or not all(parts):
            raise DeployError("--repo wants OWNER/NAME, got %r" % spec)
        return spec
    try:
        info = json.loads(run_gh(["repo", "view", "--json", "nameWithOwner"]))
    except GhError as err:
        raise DeployError("gh repo view failed (run inside the repository or pass --repo): %s" % err) from err
    return info["nameWithOwner"]


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clip(text, limit=DESCRIPTION_LIMIT):
    """One line of at most `limit` characters, for a deployment status description."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def private_findings(text):
    """Why `text` may not leave the VM: one reason per rule that finds something, naming the line
    of its first finding."""
    found = []
    for pattern, meaning, passes in PRIVATE_PATTERNS:
        for match in pattern.finditer(text):
            if passes(match):
                continue
            line = text.count("\n", 0, match.start()) + 1
            found.append("%s (line %d)" % (meaning, line))
            break
    return found


def refuse_private(text, what):
    problems = private_findings(text or "")
    if problems:
        raise DeployError("%s holds private data: %s" % (what, "; ".join(problems)))


def is_tag(text):
    """Whether text, whole, is a release tag (v1.0) or a prerelease tag (v1.1-beta.1)."""
    return isinstance(text, str) and TAG_RE.fullmatch(text) is not None


def is_prerelease(tag):
    """Whether a tag that is_tag() accepts names a prerelease."""
    return "-beta." in tag


def package_driver(name):
    """The driver of a package name <driver>.c4z, or None when name is not one."""
    if isinstance(name, str) and name.endswith(PACKAGE_SUFFIX):
        driver = name[: -len(PACKAGE_SUFFIX)]
        if DRIVER_RE.fullmatch(driver):
            return driver
    return None


def listing(names):
    """Names as English: "a", "a and b", "a, b and c"."""
    names = list(names)
    return names[0] if len(names) == 1 else "%s and %s" % (", ".join(names[:-1]), names[-1])


def ref_name(ref):
    """A deployment's tag as the output shows it; a commit (a recorded build that no release
    carries) as "commit" and its first seven digits."""
    if isinstance(ref, str) and COMMIT_RE.match(ref):
        return "commit %s" % ref[:7]
    return str(ref)


# ---------------------------------------------------------------------------
# Desired state: deploy/house.yaml
# ---------------------------------------------------------------------------


def parse_house(text):
    """The flat `key: value` subset of section 6: comments, blank lines, a trailing comment, quotes."""
    values = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, rest = line.partition(":")
        key = key.strip()
        if not sep or not key:
            raise DeployError("deploy/house.yaml line %d is not `key: value`: %s" % (number, line))
        value = re.sub(r"(^|\s)#.*$", "", rest).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key in values:
            raise DeployError("deploy/house.yaml line %d repeats the key %s" % (number, key))
        values[key] = value
    return values


def _integer(value):
    return int(value) if re.fullmatch(r"-?\d+", value or "", re.ASCII) else None


def drivers_problems(text):
    """What is wrong with deploy/house.yaml's drivers by itself: driver names, each once. Whether they
    are the right drivers is the release's question (check_drivers): the file may name an older
    release than the tree builds, with other drivers."""
    names = text.split()
    if not names:
        return ["drivers must name the release's drivers, separated by spaces, not %r" % text]
    problems = []
    bad = [name for name in names if not DRIVER_RE.fullmatch(name)]
    if bad:
        problems.append(
            "drivers must be driver names, the directories src/<name>/ that hold a driver.xml (xbox_series_x, "
            "not xbox_series_x.c4z), not %s" % ", ".join(repr(name) for name in bad)
        )
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        problems.append("drivers names %s more than once" % ", ".join(repeated))
    return problems


def validate_house(values, today=None):
    """The problems with a parsed house file; an empty list when it is valid."""
    problems = []
    for key in HOUSE_KEYS:
        if key not in values:
            problems.append("missing key %s" % key)
    for key in values:
        if key not in HOUSE_KEYS and key not in OPTIONAL_KEYS:
            problems.append("unknown key %s" % key)
    if "environment" in values and values["environment"] != ENVIRONMENT:
        problems.append("environment must be %s, not %r" % (ENVIRONMENT, values["environment"]))
    release = values.get("release")
    if "release" in values and release != NONE and not is_tag(release):
        problems.append(
            "release must look like %s, or be %s (no release installed yet), not %r" % (TAG_SHAPE, NONE, release)
        )
    if "build" in values:
        build = values["build"]
        if release == NONE:
            if build != NONE:
                problems.append("build must be none while release is none (no release, so no build), not %r" % build)
        else:
            number = _integer(build)
            if number is None or number <= 0:
                hint = ": none goes with release: none only" if build == NONE else ""
                problems.append(
                    "build must be a positive integer, the release's build number, not %r%s" % (build, hint)
                )
    if "drivers" in values:
        problems.extend(drivers_problems(values["drivers"]))
    if "debug_mode" in values:
        problems.extend(debug_problems(values["debug_mode"], values.get("debug_until"), today))
    return problems


def debug_text(house):
    """debug_mode as the brief and validate show it: Off, or On until its last day."""
    if house["debug_mode"] == "On":
        return "On (until %s)" % house["debug_until"]
    return house["debug_mode"]


def debug_problems(mode, until, today=None):
    """debug_mode is Off, or On for a window that ends on debug_until (YYYY-MM-DD), at most
    DEBUG_WINDOW_DAYS ahead. Once the day has passed the file fails validation, so the window
    cannot be forgotten: the fix is debug_mode: Off and no debug_until."""
    today = today or datetime.date.today()
    if mode == "Off":
        if until is not None:
            return ["debug_until goes with debug_mode: On only; remove it with debug_mode: Off"]
        return []
    if mode != "On":
        return ["debug_mode must be Off, or On with debug_until, not %r" % mode]
    if until is None:
        return ["debug_mode: On needs debug_until: YYYY-MM-DD, the last day of the debugging window"]
    try:
        day = datetime.date.fromisoformat(until) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", until, re.ASCII) else None
    except ValueError:
        day = None
    if day is None:
        return ["debug_until must be a date YYYY-MM-DD, not %r" % until]
    if day < today:
        return ["debug_mode: On ended on %s (debug_until): set debug_mode: Off and remove debug_until" % until]
    if (day - today).days > DEBUG_WINDOW_DAYS:
        return ["debug_until must be at most %d days ahead, not %s" % (DEBUG_WINDOW_DAYS, until)]
    return []


def load_house(path):
    """The validated desired state; raises DeployError naming every problem."""
    try:
        with open(path, encoding="utf-8") as handle:
            values = parse_house(handle.read())
    except OSError as err:
        raise DeployError("cannot read %s: %s" % (path, err)) from err
    problems = validate_house(values)
    if problems:
        raise DeployError("%s is not valid:\n  %s" % (display_path(path), "\n  ".join(problems)))
    return values


def names_release(house):
    """Whether a validated house file names a release (release: none names none)."""
    return house["release"] != NONE


def desired(house):
    """(tag, build) of a validated house file that names a release."""
    return house["release"], int(house["build"])


# ---------------------------------------------------------------------------
# The release's assets: download and verification
# ---------------------------------------------------------------------------


def download_assets(repo, tag, names, directory):
    """gh release download of the named assets into directory. Returns the names that are missing."""
    args = ["release", "download", tag, "--repo", repo, "--dir", directory, "--clobber"]
    for name in names:
        args += ["--pattern", name]
    try:
        run_gh(args)
    except GhError as err:
        if "no assets match" not in err.stderr:
            raise
    return [name for name in names if not os.path.isfile(os.path.join(directory, name))]


def read_manifest(path):
    """build/manifest.json as the release workflow attaches it (section 5.2), shape-checked."""
    try:
        with open(path, encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError) as err:
        raise DeployError("cannot read %s: %s" % (path, err)) from err
    if not isinstance(manifest, dict) or manifest.get("schema") != 1:
        schema = manifest.get("schema") if isinstance(manifest, dict) else None
        raise DeployError("manifest.json: unknown schema %r (this tool reads schema 1)" % (schema,))
    if not isinstance(manifest.get("build"), int) or manifest["build"] <= 0:
        raise DeployError("manifest.json: build must be a positive integer, not %r" % (manifest.get("build"),))
    if not isinstance(manifest.get("commit"), str) or not COMMIT_RE.match(manifest["commit"]):
        raise DeployError("manifest.json: commit must be a 40-digit sha, not %r" % (manifest.get("commit"),))
    packages = manifest.get("packages")
    if not isinstance(packages, dict) or not packages:
        raise DeployError("manifest.json: packages must be an object that names at least one package")
    for name in sorted(packages):
        if package_driver(name) is None:
            raise DeployError("manifest.json: %r is not a package name (<driver>.c4z)" % (name,))
        entry = packages[name]
        digest = entry.get("sha256") if isinstance(entry, dict) else None
        if not isinstance(digest, str) or not SHA256_RE.match(digest.lower()):
            raise DeployError("manifest.json: no sha256 for %s" % name)
    return manifest


def manifest_packages(manifest):
    """The release's packages, sorted: the names its manifest.json lists (checked by read_manifest)."""
    return sorted(manifest["packages"])


def check_drivers(house, manifest, tag):
    """deploy/house.yaml's drivers against the release's packages (docs/prerelease-design.md):
    exactly the same drivers, or a DeployError."""
    wanted = sorted(house["drivers"].split())
    shipped = sorted(package_driver(name) for name in manifest["packages"])
    if wanted != shipped:
        raise DeployError(
            "deploy/house.yaml names the drivers %s, but the release %s carries %s (manifest.json): drivers: "
            "must name exactly the release's packages" % (" ".join(wanted), tag, ", ".join(manifest_packages(manifest)))
        )


def fetch_manifest(repo, tag):
    """The release's manifest.json as a dict, or None when the release carries none."""
    with tempfile.TemporaryDirectory(prefix="deploy-manifest-") as tmp:
        if download_assets(repo, tag, ["manifest.json"], tmp):
            return None
        return read_manifest(os.path.join(tmp, "manifest.json"))


def parse_sums(path):
    """SHA256SUMS.txt (sha256sum output) as {file name: digest}."""
    sums = {}
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) >= 2:
                    sums[parts[1].lstrip("*")] = parts[0].lower()
    except OSError as err:
        raise DeployError("cannot read %s: %s" % (path, err)) from err
    return sums


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_packages(directory, manifest):
    """Every package's sha256 against SHA256SUMS.txt and manifest.json. Returns {name: sha256}."""
    sums = parse_sums(os.path.join(directory, "SHA256SUMS.txt"))
    names = manifest_packages(manifest)
    hashes = {}
    problems = []
    for name in names:
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            problems.append("%s is missing" % name)
            continue
        actual = sha256_file(path)
        hashes[name] = actual
        if name not in sums:
            problems.append("SHA256SUMS.txt does not list %s" % name)
        elif sums[name] != actual:
            problems.append("%s: sha256 %s, but SHA256SUMS.txt says %s" % (name, actual, sums[name]))
        entry = manifest["packages"][name]
        if entry["sha256"].lower() != actual:
            problems.append("%s: sha256 %s, but manifest.json says %s" % (name, actual, entry["sha256"]))
        if isinstance(entry.get("bytes"), int) and entry["bytes"] != os.path.getsize(path):
            problems.append("%s: %d bytes, but manifest.json says %d" % (name, os.path.getsize(path), entry["bytes"]))
    extra = sorted(set(sums) - set(names))
    if extra:
        problems.append("SHA256SUMS.txt lists %s, which manifest.json does not" % ", ".join(extra))
    if problems:
        raise DeployError("the packages failed verification:\n  %s" % "\n  ".join(problems))
    return hashes


def identity_problems(manifest, tag):
    """What makes a manifest not a release's own: it must name exactly this tag and say dev: false.
    A VM build between releases names no tag (null), and a hand-made manifest may leave dev out."""
    problems = []
    if manifest.get("dev") is not False:
        problems.append(
            "manifest.json says dev: %s, not false; only a release build is installed as the production driver"
            % json.dumps(manifest.get("dev"))
        )
    if manifest.get("tag") != tag:
        problems.append("manifest.json names the tag %s, not %s" % (json.dumps(manifest.get("tag")), tag))
    return problems


def check_manifest(manifest, tag, build, commit):
    """manifest.json against the tag, the desired build and the tag's commit."""
    problems = identity_problems(manifest, tag)
    if manifest["build"] != build:
        problems.append(
            "the release %s carries build %d but deploy/house.yaml says build %d: "
            "change deploy/house.yaml first (the desired state leads)" % (tag, manifest["build"], build)
        )
    if commit and manifest["commit"] != commit:
        problems.append(
            "manifest.json commit %s is not the commit the tag %s points at (%s)" % (manifest["commit"], tag, commit)
        )
    if problems:
        raise DeployError("the release %s does not match:\n  %s" % (tag, "\n  ".join(problems)))


def tag_commit(repo, tag):
    """The commit a tag points at; an annotated tag is dereferenced through git/tags."""
    ref = api_optional("repos/%s/git/ref/tags/%s" % (repo, tag))
    if ref is None:
        raise DeployError("no tag %s in %s" % (tag, repo))
    obj = ref["object"]
    for _hop in range(3):
        if obj["type"] != "tag":
            break
        obj = api("repos/%s/git/tags/%s" % (repo, obj["sha"]))["object"]
    if obj["type"] != "commit":
        raise DeployError("tag %s points at a %s, not a commit" % (tag, obj["type"]))
    return obj["sha"]


def check_commit(repo, commit):
    """That GitHub has the commit (a deployment's ref must name one it has); a DeployError otherwise."""
    if api_optional("repos/%s/commits/%s" % (repo, commit), missing=(404, 422)) is None:
        raise DeployError(
            "no commit %s in %s: a deployment names a commit GitHub has, so push its branch first" % (commit, repo)
        )


def check_on_main(repo, commit):
    """The tag's commit must be on main: GitHub's compare of the commit with main says identical,
    or main ahead of it, with the commit as the merge base. So the release workflow that ran from
    it is one that main reviewed; a tag pushed on a commit off main is refused whatever the
    workflow file of that commit checks."""
    data = api_optional("repos/%s/compare/%s...main?per_page=1" % (repo, commit), missing=(404, 422))
    if not isinstance(data, dict):
        raise DeployError(
            "GitHub cannot compare the tag's commit %s with main: a release is built from main only" % commit
        )
    status = data.get("status")
    base = _field(data, "merge_base_commit", "sha")
    if status not in ("identical", "ahead") or base != commit:
        raise DeployError(
            "the tag's commit %s is not on main (GitHub compares it with main as %r, merge base %s): a release is "
            "built from main only" % (commit, status, base)
        )


def attestation_check(repo, name, digest):
    """Provenance for one package: None when GitHub has no attestation for the digest, otherwise
    {"count", "predicate_types"} after checking that a subject carries the digest."""
    data = api_optional("repos/%s/attestations/sha256:%s" % (repo, digest))
    attestations = (data or {}).get("attestations") or []
    if not attestations:
        return None
    matched = 0
    predicate_types = set()
    for attestation in attestations:
        envelope = (attestation.get("bundle") or {}).get("dsseEnvelope") or {}
        payload = envelope.get("payload")
        if not payload:
            raise DeployError("an attestation for %s carries no DSSE payload" % name)
        try:
            statement = json.loads(base64.b64decode(payload + "=" * (-len(payload) % 4)))
        except (ValueError, TypeError) as err:
            raise DeployError("an attestation for %s has an unreadable payload: %s" % (name, err)) from err
        subjects = statement.get("subject") or []
        if any(((s.get("digest") or {}).get("sha256") or "").lower() == digest for s in subjects):
            matched += 1
            predicate_types.add(statement.get("predicateType") or "unknown predicate")
    if not matched:
        raise DeployError(
            "%d attestation(s) found for %s, but none names its digest %s as a subject"
            % (len(attestations), name, digest)
        )
    return {"count": matched, "predicate_types": sorted(predicate_types)}


def signer_workflow(repo):
    """The --signer-workflow value: OWNER/NAME/.github/workflows/release.yml."""
    return "%s/%s" % (repo, SIGNER_WORKFLOW)


def gh_version():
    """gh's version as three integers, from `gh --version`."""
    out = run_gh(["--version"])
    match = re.search(r"gh version (\d+)\.(\d+)\.(\d+)", out)
    if not match:
        raise DeployError("cannot read gh's version from `gh --version`: %r" % out.strip()[:80])
    return tuple(int(part) for part in match.groups())


def require_gh_for_verify():
    """The installed gh's version as text, once it is one whose --signer-workflow pins the whole
    workflow path; a DeployError otherwise."""
    version = gh_version()
    if version < GH_MIN_FOR_VERIFY:
        raise DeployError(
            "gh %s cannot check who signed the attestations: `gh attestation verify --signer-workflow` needs gh "
            "%s or newer (2.51.0 to 2.101.0 match only the start of the workflow path, GHSA-wjmr-j3rp-mh2g; older "
            "versions lack the option). Install a current gh (https://github.com/cli/cli/releases) and run start "
            "again" % (".".join(map(str, version)), ".".join(map(str, GH_MIN_FOR_VERIFY)))
        )
    return ".".join(map(str, version))


def _field(data, *keys):
    """data[keys[0]][keys[1]]..., or None as soon as a level is not an object."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def verify_policy(repo, commit):
    """The flags of `gh attestation verify` after the file: the release workflow of `repo`, run from
    `commit` (the tag's, on main) as both the source and the workflow file, on GitHub's own
    runners. The ref is checked afterwards (verify_attestation): --source-ref takes one value, and
    a release may come from main or from its pushed tag."""
    return [
        "--repo",
        repo,
        "--signer-workflow",
        signer_workflow(repo),
        "--source-digest",
        commit,
        "--signer-digest",
        commit,
        "--deny-self-hosted-runners",
        "--format",
        "json",
    ]


def verify_attestation(repo, name, path, tag, commit):
    """`gh attestation verify` of one downloaded package: its attestations must verify through
    Sigstore, name the release workflow of `repo` as their signer, and come from a run of that
    workflow at `commit` started from main or from `tag`, on a GitHub-hosted runner. Returns the
    signing certificates' identities (the SANs, workflow@ref); raises DeployError when gh refuses,
    reports nothing verified, or names another signer, commit, ref or runner."""
    workflow = signer_workflow(repo)
    args = ["attestation", "verify", path] + verify_policy(repo, commit)
    try:
        out = run_gh(args)
    except GhError as err:
        lines = (err.stderr.strip() or err.stdout.strip() or "exit %d" % err.returncode).splitlines()
        detail = " / ".join(lines[-3:])
        raise DeployError(
            "%s: gh attestation verify refused it (the signer must be %s, building %s on a GitHub-hosted runner): %s"
            % (name, workflow, commit, detail)
        ) from err
    try:
        results = json.loads(out)
    except ValueError as err:
        raise DeployError("%s: gh attestation verify printed something that is not JSON (%s)" % (name, err)) from err
    if not isinstance(results, list) or not results:
        raise DeployError("%s: gh attestation verify reported no verified attestation" % name)
    # gh has checked these already; checked again so that a gh that matches loosely cannot pass a
    # lookalike workflow, another commit, another ref or another runner. GitHub compares owner and
    # name without case; the path is a file name, and the ref and the commit are compared exactly.
    host_repo = "https://github.com/%s/" % repo
    refs = (MAIN_REF, TAG_REF_PREFIX + tag)
    signers = set()
    for result in results:
        certificate = _field(result, "verificationResult", "signature", "certificate")
        san = _field(certificate, "subjectAlternativeName")
        if not (
            isinstance(san, str)
            and san[: len(host_repo)].lower() == host_repo.lower()
            and san[len(host_repo) :] in ["%s@%s" % (SIGNER_WORKFLOW, ref) for ref in refs]
        ):
            raise DeployError(
                "%s: a verified attestation names the signer %r, not %s@%s or @%s" % (name, san, workflow, *refs)
            )
        source_ref = _field(certificate, "sourceRepositoryRef")
        source_digest = _field(certificate, "sourceRepositoryDigest")
        if source_ref not in refs or source_digest != commit:
            raise DeployError(
                "%s: a verified attestation was made from %r at %r, not from %s or %s at %s"
                % (name, source_ref, source_digest, MAIN_REF, refs[1], commit)
            )
        runner = _field(certificate, "runnerEnvironment")
        if runner != GITHUB_HOSTED:
            raise DeployError(
                "%s: a verified attestation's certificate has runnerEnvironment %r, not %r"
                % (name, runner, GITHUB_HOSTED)
            )
        signers.add(san)
    return sorted(signers)


# ---------------------------------------------------------------------------
# Observed state: the deployments of the environment
# ---------------------------------------------------------------------------


def payload_of(deployment):
    """A deployment's payload as a dict (GitHub returns it as given: an object or a JSON string)."""
    payload = deployment.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    return payload if isinstance(payload, dict) else {}


def environment_page(repo):
    return "https://github.com/%s/deployments/%s" % (repo, ENVIRONMENT)


class Deployments:
    """The deployments of the environment and their statuses, fetched once per run."""

    def __init__(self, repo):
        self.repo = repo
        self._deployments = None
        self._statuses = {}

    def _newest_first(self, items):
        return sorted(items, key=lambda item: (item.get("created_at") or "", item.get("id") or 0), reverse=True)

    def all(self):
        if self._deployments is None:
            listed = api("repos/%s/deployments?environment=%s&per_page=100" % (self.repo, ENVIRONMENT)) or []
            self._deployments = self._newest_first(listed)
        return self._deployments

    def get(self, deployment_id):
        deployment = api_optional("repos/%s/deployments/%s" % (self.repo, deployment_id))
        if deployment is None:
            raise DeployError("no deployment %s in %s" % (deployment_id, self.repo))
        return deployment

    def latest_status(self, deployment_id):
        if deployment_id not in self._statuses:
            listed = api("repos/%s/deployments/%s/statuses?per_page=100" % (self.repo, deployment_id)) or []
            ordered = self._newest_first(listed)
            self._statuses[deployment_id] = ordered[0] if ordered else None
        return self._statuses[deployment_id]

    def observed(self):
        """The newest deployment whose latest status is success, as {"tag", "build", "dev",
        "deployment", "status"}; None when the environment has no successful deployment. "tag" is
        the release tag, or the commit of a recorded build that no release carries; "dev" whether
        it was recorded as a development build (payload.dev true, and only true)."""
        for deployment in self.all():
            status = self.latest_status(deployment["id"])
            if status and status.get("state") == "success":
                payload = payload_of(deployment)
                build = payload.get("build")
                return {
                    "tag": payload.get("tag") or deployment.get("ref"),
                    "build": int(build) if _integer(str(build)) is not None else build,
                    "dev": payload.get("dev") is True,
                    "deployment": deployment,
                    "status": status,
                }
        return None

    def active(self):
        """(deployment, state) of an install still under way: latest status in_progress, pending or
        queued, or no status at all (the create succeeded and nothing after it); else None."""
        for deployment in self.all():
            status = self.latest_status(deployment["id"])
            state = status.get("state") if status else "pending"
            if state in ("in_progress", "pending", "queued"):
                return deployment, state
        return None

    def create(self, tag, build, commit, packages, note, extra=None):
        """A deployment of a release tag, or with tag None of the commit (a recorded build that no
        release carries): the deployment's ref is then the commit, and its payload's tag null."""
        payload = {"tag": tag, "build": build, "commit": commit, "packages": packages, "note": note or ""}
        payload.update(extra or {})
        body = {
            "ref": tag or commit,
            "environment": ENVIRONMENT,
            "auto_merge": False,
            "required_contexts": [],
            "production_environment": True,
            "description": "Build %d (%s) to the house" % (build, ref_name(tag or commit)),
            "payload": payload,
        }
        deployment = api("repos/%s/deployments" % self.repo, "POST", body)
        if not isinstance(deployment, dict) or "id" not in deployment:
            raise DeployError("GitHub did not return a deployment: %r" % (deployment,))
        self._deployments = None
        return deployment

    def set_status(self, deployment_id, state, description):
        body = {"state": state, "description": clip(description)}
        status = api("repos/%s/deployments/%s/statuses" % (self.repo, deployment_id), "POST", body)
        self._deployments = None
        self._statuses.pop(deployment_id, None)
        return status


# ---------------------------------------------------------------------------
# The deploy issue (drift logic, section 7.1)
# ---------------------------------------------------------------------------


def open_deploy_issues(repo):
    out = run_gh(
        [
            "issue",
            "list",
            "--repo",
            repo,
            "--label",
            "deploy",
            "--state",
            "open",
            "--json",
            "number,title,url",
            "--limit",
            "100",
        ]
    )
    issues = json.loads(out) if out.strip() else []
    # Only the drift issue itself, recognised by the title issue_title() gives it: another issue
    # that merely carries the label (a tooling bug about deploys, say) is never edited or closed.
    issues = [issue for issue in issues if DEPLOY_ISSUE_TITLE.fullmatch(issue.get("title") or "")]
    return sorted(issues, key=lambda issue: issue["number"])


def create_issue(repo, title, body):
    out = run_gh(
        ["issue", "create", "--repo", repo, "--title", title, "--label", "deploy", "--body-file", "-"], input=body
    )
    return out.strip()


def edit_issue(repo, number, title, body):
    run_gh(["issue", "edit", str(number), "--repo", repo, "--title", title, "--body-file", "-"], input=body)


def comment_issue(repo, number, body):
    run_gh(["issue", "comment", str(number), "--repo", repo, "--body-file", "-"], input=body)


def close_issue(repo, number, comment):
    run_gh(["issue", "close", str(number), "--repo", repo, "--comment", comment])


# issue_title()'s two forms and nothing else (docs/prerelease-design.md), matched whole: "Deploy
# v1.0 (build 42) to the house", "Deploy v1.1-beta.1 (build 57) to the house".
DEPLOY_ISSUE_TITLE = re.compile(r"Deploy %s \(build [0-9]+\) to the house" % TAG_PATTERN)


def issue_title(tag, build):
    return "Deploy %s (build %d) to the house" % (tag, build)


def observed_build(observed):
    """'build N', or 'development build N' for an install recorded as a development build."""
    return "%sbuild %s" % ("development " if observed.get("dev") else "", observed["build"])


def describe_observed(observed):
    if observed is None:
        return "none: no release installed yet (no deployment of environment %s is recorded as success)" % ENVIRONMENT
    deployment, status = observed["deployment"], observed["status"]
    return "%s %s, deployment %s, success %s: %s" % (
        ref_name(observed["tag"]),
        observed_build(observed),
        deployment.get("id"),
        status.get("created_at"),
        status.get("description") or "",
    )


def observed_url(observed):
    return observed["deployment"].get("url") or "deployment %s" % observed["deployment"].get("id")


def issue_body(repo, tag, build, observed):
    if observed is None:
        seen = "no deployment of environment `%s` has been recorded as success yet." % ENVIRONMENT
    else:
        seen = '%sbuild **%s** (%s), recorded as success on %s by deployment %s (%s): "%s".' % (
            "a development " if observed.get("dev") else "",
            observed["build"],
            ref_name(observed["tag"]),
            observed["status"].get("created_at"),
            observed["deployment"].get("id"),
            observed_url(observed),
            observed["status"].get("description") or "",
        )
    prerelease = ""
    if is_prerelease(tag):
        prerelease = (
            "%s is a prerelease, a build for testing (docs/prerelease-design.md); going back to a stable release "
            "is another pull request that changes `deploy/house.yaml`.\n" % tag
        )
    return (
        "**Desired** (`deploy/house.yaml` on `main`): release **%s**, build **%d**.\n"
        "**Observed** (GitHub Deployments, environment `%s`): %s\n"
        "%s"
        "\n"
        "Release: https://github.com/%s/releases/tag/%s\n"
        "Environment: %s\n"
        "\n"
        "To deploy, on the VM:\n"
        "\n"
        "    python3 tools/deploy.py start            # verifies the release's packages and provenance, "
        "records the deployment, writes build/release/%s/BRIEF.md\n"
        "    # send the brief to the Windows Composer session (docs/composer-remote.md); it installs through Composer\n"
        '    python3 tools/deploy.py done --devices N # or: python3 tools/deploy.py failed --note "..."\n'
        "\n"
        "The Composer click is the Windows session's: the controller has no install API and nothing here installs "
        'anything by itself. A build that changes a driver\'s `<capabilities>` makes Composer ask "Restart Director?"; '
        "answering Yes does not load it, and the owner must reboot the controller from System Manager afterwards.\n"
        "\n"
        "Opened by `tools/deploy.py drift --issue` (docs/cicd-gitops-design.md, section 7.1); it is closed by the tool "
        "when a deployment records build %d of the release.\n"
        % (tag, build, ENVIRONMENT, seen, prerelease, repo, tag, environment_page(repo), tag, build)
    )


def reconcile(repo, house, observed, with_issue):
    """Print desired and observed; with_issue keeps the one deploy issue in step. Exit code 0 or 3."""
    if not names_release(house):
        return reconcile_no_release(repo, observed, with_issue)
    tag, build = desired(house)
    print("desired   %s build %d (deploy/house.yaml)" % (tag, build))
    print("observed  %s" % describe_observed(observed))
    # A development build is off the release whatever its number: `record --no-manifest` or
    # `--build N-dev` marks it, and only a release install (start and done, or record of the
    # release's own packages) ends it.
    drift = observed is None or observed["build"] != build or observed["tag"] != tag or observed.get("dev")
    if drift:
        seen = "none" if observed is None else "%s (%s)" % (observed_build(observed), ref_name(observed["tag"]))
        print("drift: desired build %d (%s), observed %s" % (build, tag, seen))
    else:
        print("in sync: build %d (%s)" % (build, tag))
    if not with_issue:
        return EXIT_DRIFT if drift else EXIT_OK
    issues = open_deploy_issues(repo)
    if drift:
        title = issue_title(tag, build)
        body = issue_body(repo, tag, build, observed)
        if not issues:
            print("opened deploy issue %s" % create_issue(repo, title, body))
        else:
            issue = issues[0]
            if issue["title"].strip() == title:
                print("deploy issue #%d is current: %s" % (issue["number"], issue.get("url", "")))
            else:
                edit_issue(repo, issue["number"], title, body)
                comment_issue(
                    repo,
                    issue["number"],
                    'desired state changed: now %s (build %d); this issue was "%s".' % (tag, build, issue["title"]),
                )
                print('updated deploy issue #%d to "%s"' % (issue["number"], title))
            for extra in issues[1:]:
                print(
                    "warning: a second open deploy issue #%d is left alone (close it by hand)" % extra["number"],
                    file=sys.stderr,
                )
        return EXIT_DRIFT
    for issue in issues:
        close_issue(
            repo, issue["number"], "Build %d (%s) recorded as deployed: %s" % (build, tag, observed_url(observed))
        )
        print("closed deploy issue #%d" % issue["number"])
    return EXIT_OK


def reconcile_no_release(repo, observed, with_issue):
    """reconcile() while deploy/house.yaml names no release (section 7.1). Nothing recorded is the
    start state, in sync: an open deploy issue is closed, none is opened. A recorded install (a
    release, or a development build) is drift that no deploy issue can carry, since the issue names
    a release to install."""
    print("desired   none: no release (deploy/house.yaml, release: none)")
    print("observed  %s" % describe_observed(observed))
    if observed is not None:
        print(
            "drift: deploy/house.yaml names no release, but %s (%s) is recorded as installed"
            % (observed_build(observed), ref_name(observed["tag"]))
        )
        if with_issue:
            print(
                "warning: no deploy issue is opened for this drift (the issue names a release to install, and "
                "deploy/house.yaml names none): set release and build to the release the house should run, in a "
                "pull request (docs/cicd-gitops-design.md, section 7.1)",
                file=sys.stderr,
            )
        return EXIT_DRIFT
    print("in sync: no release installed yet")
    if with_issue:
        for issue in open_deploy_issues(repo):
            close_issue(
                repo,
                issue["number"],
                "deploy/house.yaml names no release (release: none) and no install is recorded: nothing to deploy.",
            )
            print("closed deploy issue #%d" % issue["number"])
    return EXIT_OK


def online_check(repo, house, strict):
    """deploy/house.yaml's build against the release's manifest.json. A release without a manifest
    is an error when strict (validate --online) and a warning otherwise (drift)."""
    tag, build = desired(house)
    manifest = fetch_manifest(repo, tag)
    if manifest is None:
        message = "release %s carries no manifest.json, so its build cannot be checked against deploy/house.yaml" % tag
        if strict:
            raise DeployError(message + " (a release cut by the release workflow has one)")
        print("warning: " + message, file=sys.stderr)
        return None
    if manifest["build"] != build:
        raise DeployError(
            "deploy/house.yaml says build %d, but the release %s carries build %d (manifest.json)"
            % (build, tag, manifest["build"])
        )
    check_drivers(house, manifest, tag)
    return manifest


# ---------------------------------------------------------------------------
# The brief for the Windows Composer session
# ---------------------------------------------------------------------------


def render_brief(repo, tag, build, commit, house, deployment, hashes, attestations, note, verified_with=None):
    base = "https://github.com/%s/releases/download/%s/" % (repo, tag)
    folder = "%s\\%s" % (WINDOWS_DRIVERS, tag)
    packages = sorted(hashes)
    drivers = [package_driver(name) for name in packages]
    one = len(packages) == 1
    lines = []
    add = lines.append
    if is_prerelease(tag):
        add("# Install build %d (%s, a prerelease) on the house" % (build, tag))
    else:
        add("# Install build %d (%s) on the house" % (build, tag))
    add("")
    add(
        "Deployment %s on the GitHub environment `%s`, created %s by `tools/deploy.py start` (%s; environment page %s)."
        % (
            deployment.get("id"),
            ENVIRONMENT,
            deployment.get("created_at"),
            deployment.get("url"),
            environment_page(repo),
        )
    )
    if is_prerelease(tag):
        add("")
        add(
            "%s is a prerelease: a build for testing, marked Pre-release on GitHub and never Latest "
            "(docs/prerelease-design.md). Going back to a stable release is another pull request that changes "
            "deploy/house.yaml, then the same install with that release's files." % tag
        )
    add("")
    add("The owner's standing approval covers this install: act without asking again.")
    add(
        "The rules that are not approvals stay (docs/composer-remote.md): read first, click second; stop on surprises "
        "and report; no ALT taps; System Manager is out of reach."
    )
    if note:
        add("")
        add('Note from the coordinator: "%s"' % note)
    add("")
    add(
        "This brief carries no LAN address, no MAC address, no console identity and no token. The controller "
        "and the console are the ones Composer already shows."
    )
    add("")
    add("## 1. Download and verify (PowerShell)")
    add("")
    if one:
        add("Fetch the release's package (%s) into `%s\\` and check its sha256:" % (packages[0], folder))
    else:
        add(
            "Fetch the %d packages of the release (%s) into `%s\\` and check every sha256:"
            % (len(packages), listing(packages), folder)
        )
    add("")
    add("```powershell")
    add("[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12")
    add("$dir = '%s'" % folder)
    add("New-Item -ItemType Directory -Force -Path $dir | Out-Null")
    for name in packages:
        add("Invoke-WebRequest -UseBasicParsing -Uri '%s%s' -OutFile \"$dir\\%s\"" % (base, name, name))
    add("$expected = @{")
    for name in packages:
        add("    '%s' = '%s'" % (name, hashes[name]))
    add("}")
    add("foreach ($name in $expected.Keys) {")
    add('    $hash = (Get-FileHash "$dir\\$name" -Algorithm SHA256).Hash.ToLower()')
    add('    if ($hash -ne $expected[$name]) { throw "sha256 mismatch for $name: $hash" }')
    add('    "$name OK $hash"')
    add("}")
    add("```")
    add("")
    add("Expected sha256 (the same values are in the release's SHA256SUMS.txt and manifest.json):")
    add("")
    add("| File | URL | sha256 |")
    add("| --- | --- | --- |")
    for name in packages:
        add("| %s | %s%s | `%s` |" % (name, base, name, hashes[name]))
    add("")
    add("A hash that differs ends the round: report it and install nothing.")
    add("")
    add("## 2. Install in Composer Pro")
    add("")
    if one:
        add(
            '1. Driver ▸ "Add or Update Driver or Agent…"; pick `%s` in `%s\\`. Composer updates every existing '
            "device of this driver in place." % (packages[0], folder)
        )
    else:
        files = "both files" if len(packages) == 2 else "all %d files" % len(packages)
        add(
            '1. Driver ▸ "Add or Update Driver or Agent…"; pick %s from `%s\\` at once (%s). Composer '
            "updates every existing device of these drivers in place." % (files, folder, listing(packages))
        )
    add(
        "2. Never delete and re-add a device: its state would be lost, and every connection and programming line "
        "that names it with it."
    )
    add(
        '3. If Composer asks "Overwrite Driver or Agent?" with the reason "Current version is newer", once per '
        "package, answer Yes for exactly these package names and say so in the report: the house runs a newer "
        "development or feature-branch build (one tools/serve_install.py served), and this install goes back to the "
        "release. Any other dialog ends the round."
    )
    add(
        '4. If Composer asks "Restart Director?", answer Yes and say so in the report: the build changed a driver\'s '
        "`<capabilities>`, and the devices run the new code only after the owner reboots the controller from System "
        "Manager (the Windows session cannot)."
    )
    add(
        "5. Re-orient after the update (Composer reloads the project view): re-select each device and open its "
        "Properties tab before reading."
    )
    add("")
    add("## 3. Read back and report")
    add("")
    add(
        "- Every device's `%s` = %d (every device of the %s %s); name any device that shows another value. A value "
        "that ends in `-dev` (%d-dev) is a development build, not this release: report it."
        % (VERSION_PROPERTY, build, "driver" if one else "drivers", listing(drivers), build)
    )
    add(
        "- Every device's `%s` = %s (deploy/house.yaml%s); report a device that differs, do not change it."
        % (
            DEBUG_PROPERTY,
            house["debug_mode"],
            ", a debugging window until %s" % house["debug_until"] if house["debug_mode"] == "On" else "",
        )
    )
    add(
        "- No device has a `%s` row (only a development build has one); report a device that does."
        % DEV_SERVER_PROPERTY
    )
    add(
        "- Every other read-only row of each device (the driver's status texts) exactly as Composer shows it, "
        "and any dialog Composer shows or `[ERROR]` line in a device's Lua tab during the install."
    )
    add("- Exact texts as UIA reports them; screenshots under %s\\." % WINDOWS_SHOTS)
    add("")
    add(
        "The coordinator then records the result on the VM with `python3 tools/deploy.py done --devices N` "
        '(or `python3 tools/deploy.py failed --note "..."`).'
    )
    add("")
    add("## 4. Provenance")
    add("")
    for name in packages:
        found = attestations[name]
        add(
            "- %s: provenance verified, signed by %s (%s)."
            % (name, ", ".join(found.get("signers") or ["?"]), ", ".join(found["predicate_types"]))
        )
    add(
        "- Verified on the VM with gh %s: `gh attestation verify <file> %s` for each package, the certificate's "
        "ref then checked to be %s or %s%s and its runner %s; a package that fails it is refused before the "
        "deployment exists."
        % (verified_with, " ".join(verify_policy(repo, commit)[:-2]), MAIN_REF, TAG_REF_PREFIX, tag, GITHUB_HOSTED)
    )
    add("- Build %d, commit %s, on main; release https://github.com/%s/releases/tag/%s." % (build, commit, repo, tag))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Files under build/release/<tag>/
# ---------------------------------------------------------------------------


def release_dir(tag):
    return os.path.join(RELEASE_DIR, tag)


def display_path(path):
    """A path relative to the repository when it is inside it, absolute otherwise."""
    relative = os.path.relpath(path, ROOT)
    return relative if not relative.startswith("..") else os.path.abspath(path)


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def note_deployment(record, **fields):
    """Add fields to build/release/<tag>/deployment.json when it exists."""
    path = record.get("_path")
    if not path or not os.path.isfile(path):
        return
    data = read_json(path)
    data.update(fields)
    write_json(path, data)


def resolve_deployment(args, house, deployments):
    """The deployment `done` or `failed` is about: --deployment ID from GitHub, otherwise the
    deployment.json `start` wrote for the tag (--tag, or deploy/house.yaml's release)."""
    if args.deployment:
        deployment = deployments.get(args.deployment)
        payload = payload_of(deployment)
        build = _integer(str(payload.get("build")))
        if build is None:
            raise DeployError(
                "deployment %s carries no build in its payload; it was not created by this tool" % args.deployment
            )
        return {
            "id": deployment["id"],
            "url": deployment.get("url"),
            "tag": payload.get("tag") or deployment.get("ref"),
            "build": build,
        }
    if args.tag is None and not names_release(house):
        raise DeployError(
            "deploy/house.yaml names no release (release: none): name the deployment with --deployment ID, or the "
            "release whose deployment.json to read with --tag"
        )
    tag = args.tag or house["release"]
    path = os.path.join(release_dir(tag), "deployment.json")
    if not os.path.isfile(path):
        raise DeployError(
            "no %s: run `deploy.py start` first, or pass --deployment ID "
            "(gh api repos/<owner>/<repo>/deployments?environment=%s)" % (display_path(path), ENVIRONMENT)
        )
    record = read_json(path)
    record["_path"] = path
    return record


def parse_time(text):
    """An ISO 8601 time with its offset, as given (kept verbatim in the record)."""
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError as err:
        raise DeployError("--at must be an ISO 8601 time such as 2026-12-02T21:04:00-05:00, not %r" % text) from err
    if parsed.tzinfo is None:
        raise DeployError("--at needs a UTC offset (2026-12-02T21:04:00-05:00), not %r" % text)
    return text


def check_tag_option(tag):
    """--tag, when given, is a release or prerelease tag (it names a release and a directory)."""
    if tag is not None and not is_tag(tag):
        raise DeployError("--tag must look like %s, not %r" % (TAG_SHAPE, tag))


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------


def cmd_validate(args):
    house = load_house(args.file)
    settings = "drivers %s, debug_mode %s" % (house["drivers"], debug_text(house))
    if not names_release(house):
        print("%s: valid (release none: no release installed yet; %s)" % (display_path(args.file), settings))
        if args.online:
            print("release none: no release named, nothing to check online")
        return EXIT_OK
    tag, build = desired(house)
    print("%s: valid (%s build %d; %s)" % (display_path(args.file), tag, build, settings))
    if args.online:
        repo = resolve_repo(args.repo)
        manifest = online_check(repo, house, strict=True)
        print(
            "release %s: manifest.json build %d matches (commit %s), and its packages are the drivers: %s"
            % (tag, manifest["build"], manifest["commit"], ", ".join(manifest_packages(manifest)))
        )
    return EXIT_OK


def cmd_start(args):
    house = load_house(args.file)
    if not names_release(house):
        raise DeployError(
            "deploy/house.yaml names no release (release: none): a pull request that sets release and build to the "
            "release to install comes first (the desired state leads), then start"
        )
    tag = args.tag or house["release"]
    check_tag_option(tag)
    build = int(house["build"])
    if args.note:
        refuse_private(args.note, "--note")
    repo = resolve_repo(args.repo)
    deployments = Deployments(repo)

    active = deployments.active()
    if active and not args.supersede:
        deployment, state = active
        payload = payload_of(deployment)
        raise DeployError(
            "deployment %s (%s build %s) is still %s: finish it with `deploy.py done` or "
            "`deploy.py failed --note ...`, "
            "or pass --supersede to mark it inactive"
            % (deployment["id"], ref_name(payload.get("tag") or deployment.get("ref")), payload.get("build"), state)
        )

    directory = release_dir(tag)
    shutil.rmtree(directory, ignore_errors=True)
    os.makedirs(directory)
    missing = download_assets(repo, tag, META_FILES, directory)
    if missing:
        hint = ""
        if "manifest.json" in missing:
            hint = " (the Release workflow attaches it to every release it cuts; cut the release with it, from main)"
        raise DeployError("the release %s lacks %s%s" % (tag, ", ".join(missing), hint))
    # The packages are the ones the manifest names (docs/prerelease-design.md), and the desired
    # state must name the same drivers before anything else is downloaded.
    manifest = read_manifest(os.path.join(directory, "manifest.json"))
    packages = manifest_packages(manifest)
    check_drivers(house, manifest, tag)
    missing = download_assets(repo, tag, packages, directory)
    if missing:
        raise DeployError("the release %s lacks %s, which its manifest.json names" % (tag, ", ".join(missing)))
    print("downloaded %d files into %s" % (len(META_FILES) + len(packages), display_path(directory)))

    hashes = verify_packages(directory, manifest)
    commit = tag_commit(repo, tag)
    check_manifest(manifest, tag, build, commit)
    print("verified build %d, commit %s: every sha256 matches SHA256SUMS.txt and manifest.json" % (build, commit))
    check_on_main(repo, commit)
    print("commit %s is on main" % commit)

    # Every package carries an attestation (every release the Release workflow cuts does), and every
    # one must verify: who signed, from which commit, which ref and on which runner.
    attestations = {}
    unattested = []
    for name in packages:
        found = attestation_check(repo, name, hashes[name])
        attestations[name] = found
        if found is None:
            unattested.append(name)
        else:
            print(
                "attestation %s: %d, subject matches (%s)" % (name, found["count"], ", ".join(found["predicate_types"]))
            )
    if unattested:
        raise DeployError(
            "no provenance attestation for %s (GET repos/%s/attestations/sha256:<digest>): every release the "
            "Release workflow cuts carries one, so these packages did not come from it; find out how they got "
            "into the release before anything is installed" % (", ".join(unattested), repo)
        )
    verified_with = require_gh_for_verify()
    for name in packages:
        signers = verify_attestation(repo, name, os.path.join(directory, name), tag, commit)
        attestations[name]["signers"] = signers
        print("attestation %s: verified (gh %s), signed by %s" % (name, verified_with, ", ".join(signers)))

    if active:
        deployment, state = active
        deployments.set_status(
            deployment["id"],
            "inactive",
            "Superseded on %s by a new start of %s (build %d) from the VM" % (now_iso(), tag, build),
        )
        print("superseded deployment %s (%s -> inactive)" % (deployment["id"], state))

    deployment = deployments.create(tag, build, commit, hashes, args.note)
    record = {
        "id": deployment["id"],
        "url": deployment.get("url"),
        "tag": tag,
        "build": build,
        "commit": commit,
        "created": deployment.get("created_at"),
        "repo": repo,
        "environment": ENVIRONMENT,
        "environment_page": environment_page(repo),
        "packages": hashes,
        "note": args.note or "",
    }
    write_json(os.path.join(directory, "deployment.json"), record)
    print("deployment %s created: %s" % (deployment["id"], deployment.get("url")))
    deployments.set_status(deployment["id"], "in_progress", STATUS_IN_PROGRESS)

    brief = render_brief(repo, tag, build, commit, house, deployment, hashes, attestations, args.note, verified_with)
    refuse_private(brief, "the brief")
    brief_path = os.path.join(directory, "BRIEF.md")
    with open(brief_path, "w", encoding="utf-8") as handle:
        handle.write(brief)
    print(display_path(brief_path))
    print(deployment.get("url"))
    return EXIT_OK


def cmd_done(args):
    house = load_house(args.file)
    check_tag_option(args.tag)
    if args.note:
        refuse_private(args.note, "--note")
    repo = resolve_repo(args.repo)
    deployments = Deployments(repo)
    record = resolve_deployment(args, house, deployments)
    tag, build = record["tag"], int(record["build"])

    manifest = fetch_manifest(repo, tag)
    if manifest is None:
        raise DeployError("the release %s carries no manifest.json any more; not recording success" % tag)
    problems = identity_problems(manifest, tag)
    if problems:
        raise DeployError("the release %s changed after start: %s; not recording success" % (tag, "; ".join(problems)))
    if manifest["build"] != build:
        raise DeployError(
            "the release %s now carries build %d, but deployment %s recorded build %d: the assets changed after "
            "start; run `deploy.py start` again" % (tag, manifest["build"], record["id"], build)
        )
    recorded = record.get("packages") or {}
    current = {name: entry["sha256"].lower() for name, entry in manifest["packages"].items()}
    changed = []
    if recorded:  # a package added, removed or rebuilt since start
        changed = sorted(name for name in set(recorded) | set(current) if recorded.get(name) != current.get(name))
    if changed:
        raise DeployError(
            "the release %s replaced %s after start; run `deploy.py start` again" % (tag, ", ".join(changed))
        )

    devices = "%d devices" % args.devices if args.devices is not None else "every device"
    description = "Driver Version %d on %s, settings as deploy/house.yaml" % (build, devices)
    if args.note:
        description += "; " + args.note
    deployments.set_status(record["id"], "success", description)
    print("deployment %s: success (%s)" % (record["id"], clip(description)))
    note_deployment(record, finished=now_iso(), result="success", devices=args.devices)
    return reconcile(repo, house, deployments.observed(), with_issue=True)


def cmd_failed(args):
    house = load_house(args.file)
    check_tag_option(args.tag)
    refuse_private(args.note, "--note")
    repo = resolve_repo(args.repo)
    deployments = Deployments(repo)
    record = resolve_deployment(args, house, deployments)
    deployments.set_status(record["id"], "failure", args.note)
    print("deployment %s: failure (%s)" % (record["id"], clip(args.note)))
    note_deployment(record, finished=now_iso(), result="failure", failure_note=args.note)
    for issue in open_deploy_issues(repo):
        comment_issue(
            repo,
            issue["number"],
            "Install of build %s (%s) failed (deployment %s): %s"
            % (record["build"], ref_name(record["tag"]), record["id"], args.note),
        )
        print("commented on deploy issue #%d (it stays open)" % issue["number"])
    return EXIT_OK


def cmd_record(args):
    house = load_house(args.file)
    check_tag_option(args.tag)
    match = RECORD_BUILD_RE.fullmatch(args.build)
    if not match:
        raise DeployError("--build must be a positive integer, or N-dev for a development build, not %r" % args.build)
    build = int(match.group(1))
    # A development or feature-branch build: never the release's packages, whatever its number.
    dev = args.no_manifest or match.group(2) is not None
    installed_at = parse_time(args.at)
    refuse_private(args.note, "--note")
    if args.commit and not COMMIT_RE.match(args.commit):
        raise DeployError("--commit must be a 40-digit sha")
    if args.tag is None and not (dev and args.commit):
        raise DeployError(
            "record needs --tag, the release the install came from; a development build that no release carries (a "
            "--dev build or a feature-branch build, before any release exists say) takes --commit SHA instead, with "
            "--no-manifest or --build N-dev, and the deployment then names the commit"
        )
    repo = resolve_repo(args.repo)
    deployments = Deployments(repo)
    if args.tag is None:
        check_commit(repo, args.commit)  # the commit is the deployment's ref
    else:
        tag_commit(repo, args.tag)  # the tag must exist: it is the deployment's ref

    packages = {}
    commit = args.commit
    if dev:
        # Nothing of the release is read or copied: its hashes would make a dev build look like it.
        print(
            "recording build %d as a development build (not the packages of %s): status and drift report the house "
            "off the release until a release is installed" % (build, ref_name(args.tag or commit)),
            file=sys.stderr,
        )
    else:
        manifest = fetch_manifest(repo, args.tag)
        if manifest is None:
            raise DeployError(
                "the release %s carries no manifest.json; record a build that is not the release's with --no-manifest"
                % args.tag
            )
        problems = identity_problems(manifest, args.tag)
        if problems:
            raise DeployError("the release %s is not a release build: %s" % (args.tag, "; ".join(problems)))
        if manifest["build"] != build:
            raise DeployError(
                "the release %s carries build %d, not %d; record an out-of-band build with --no-manifest"
                % (args.tag, manifest["build"], build)
            )
        packages = {name: manifest["packages"][name]["sha256"].lower() for name in manifest_packages(manifest)}
        commit = commit or manifest["commit"]

    extra = {"recorded": True, "installed_at": installed_at, "dev": dev}
    deployment = deployments.create(args.tag, build, commit, packages, args.note, extra)
    print("deployment %s created: %s" % (deployment["id"], deployment.get("url")))
    kind = "development build %d-dev" % build if dev else "Driver Version %d" % build
    deployments.set_status(
        deployment["id"], "success", "Recorded: %s installed %s; %s" % (kind, installed_at, args.note)
    )
    print("deployment %s: success (recorded; installed %s)" % (deployment["id"], installed_at))
    return reconcile(repo, house, deployments.observed(), with_issue=True)


def cmd_status(args):
    house = load_house(args.file)
    repo = resolve_repo(args.repo)
    return reconcile(repo, house, Deployments(repo).observed(), with_issue=False)


def cmd_drift(args):
    house = load_house(args.file)
    repo = resolve_repo(args.repo)
    if names_release(house):
        online_check(repo, house, strict=False)
    return reconcile(repo, house, Deployments(repo).observed(), with_issue=args.issue)


# ---------------------------------------------------------------------------


def parse_args(argv):
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", metavar="OWNER/NAME", help="the repository (default: the one gh resolves here)")
    common.add_argument(
        "--file", default=HOUSE_FILE, metavar="PATH", help="the desired-state file (default deploy/house.yaml)"
    )

    parser = argparse.ArgumentParser(
        prog="deploy.py",
        description="Deploy, record and reconcile the house installation (docs/cicd-gitops-design.md, section 7).",
        epilog="Exit codes: 0 success or in sync, 1 error, 3 drift (status, drift, done, record).",
    )
    sub = parser.add_subparsers(dest="command", metavar="command")
    sub.required = True

    p = sub.add_parser(
        "validate", parents=[common], help="check deploy/house.yaml (schema and values; --online: the release too)"
    )
    p.add_argument("--online", action="store_true", help="also fetch the release's manifest.json and compare its build")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser(
        "start",
        parents=[common],
        help="verify the release's assets and provenance, create the deployment, write the brief",
    )
    p.add_argument("--tag", help="the release tag (default: release from deploy/house.yaml)")
    p.add_argument("--supersede", action="store_true", help="mark a deployment still in progress inactive and go on")
    p.add_argument("--note", help="quoted in the brief and kept in the deployment's payload")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("done", parents=[common], help="record success and close the deploy issue")
    p.add_argument("--devices", type=int, help="how many devices showed the new Driver Version")
    p.add_argument("--note", help="appended to the status description")
    p.add_argument(
        "--deployment", type=int, metavar="ID", help="the deployment (default: build/release/<tag>/deployment.json)"
    )
    p.add_argument("--tag", help="whose deployment.json to read (default: release from deploy/house.yaml)")
    p.set_defaults(func=cmd_done)

    p = sub.add_parser("failed", parents=[common], help="record failure; the deploy issue stays open with the note")
    p.add_argument("--note", required=True, help="what the Windows session saw and which build the house still runs")
    p.add_argument(
        "--deployment", type=int, metavar="ID", help="the deployment (default: build/release/<tag>/deployment.json)"
    )
    p.add_argument("--tag", help="whose deployment.json to read (default: release from deploy/house.yaml)")
    p.set_defaults(func=cmd_failed)

    p = sub.add_parser(
        "record", parents=[common], help="record an install made without this tool as a success deployment"
    )
    p.add_argument(
        "--tag",
        help="the release tag the install came from (without it: a development build that no release carries, "
        "named by --commit)",
    )
    p.add_argument(
        "--build",
        required=True,
        help="the build number the devices show as Driver Version (N, or N-dev for a development build)",
    )
    p.add_argument("--at", required=True, metavar="TIME", help="when it was installed, ISO 8601 with offset")
    p.add_argument("--note", required=True, help="what was installed and how")
    p.add_argument(
        "--no-manifest",
        action="store_true",
        help="a development or feature-branch build, not the release's packages: recorded as dev, off the release",
    )
    p.add_argument("--commit", help="the commit the build was made from (default: the manifest's, or none)")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("status", parents=[common], help="desired versus observed; exit 3 on drift")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser(
        "drift", parents=[common], help="status with the online check; --issue keeps the deploy issue in step"
    )
    p.add_argument("--issue", action="store_true", help="open, update or close the one issue labelled deploy")
    p.set_defaults(func=cmd_drift)

    return parser.parse_args(argv)


def main(argv):
    args = parse_args(argv)
    try:
        return args.func(args)
    except DeployError as err:
        print("error: %s" % err, file=sys.stderr)
        return EXIT_ERROR
    except (OSError, KeyError, ValueError, TypeError) as err:
        print("error: %s: %s" % (type(err).__name__, err), file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
