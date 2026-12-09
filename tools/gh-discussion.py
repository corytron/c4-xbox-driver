#!/usr/bin/env python3
"""Post to this repository's GitHub Discussions through `gh api graphql`.

Ported from corytron/c4-appletv-companion@4f065da tools/gh-discussion.py.

  gh-discussion.py --category "Show and tell" --title "2026-12-02 — Subject" --body-file report.md [--pin]
  gh-discussion.py --comment 12 --body-file reply.md
  gh-discussion.py --check --category General --title "…" --body-file draft.md

The first form creates a discussion and prints its URL. --pin asks GitHub to
pin it; the GraphQL API has no pinDiscussion mutation as of 2026-10-27, so the
result says to pin it from the discussion's menu in the browser (the attempt
stays in case GitHub adds the mutation). The second form appends the body as
a comment to discussion number 12 and prints the comment's URL. --check runs
every check (repository, category, title, body) and prints what would be
posted, without posting anything.

A body or title is refused when it holds private data, the kinds that
.gitleaks.toml keeps out of the repository (docs/scaffold-design.md, section 3):
  - an address in the house subnet 10.0.1.x: anything starting with 10.0.1.,
    and such an address with zero-padded or hexadecimal octets or in the
    three-part short form;
  - any other IPv4 address that is neither a documented placeholder nor a
    textbook example: what passes is the console 10.0.2.160 (a second one
    10.0.2.161), the controller 10.0.2.10, the documentation networks of
    RFC 5737 (192.0.2.x, which holds the VM 192.0.2.7 and the Windows VM
    192.0.2.8, 198.51.100.x and 203.0.113.x), 0.x.x.x (also four-part version
    numbers), loopback, 224.x.x.x and above (multicast groups, netmasks,
    broadcast) and the textbook 1.2.3.4. Stricter than .gitleaks.toml, which
    lets the manuals' examples through: 192.168.x.x and 10.10.10.10 are
    refused, being LAN addresses a tester's real ones may be;
  - a MAC address, written with colons or hyphens, outside the documentation
    range 00:00:5e:00:53:xx of RFC 7042, other than the all-zero and the
    broadcast address: the box's addresses name it for good;
  - an e-mail address, unless it is in a documentation domain (example.com,
    .net or .org, or the reserved .example, .invalid, .test and .localhost), a
    GitHub noreply address, git@github.com or the noreply sender of a commit
    trailer;
  - a password, client secret or token (access, refresh, device, auth, xsts or id token) or
    user hash written after the word that names it and a colon or an equals sign
    ("refresh_token: ..."), unless it is the placeholder TEST-KEY-NOT-REAL,
    TEST-TOKEN-NOT-REAL, TESTCODE or UHS, a key of the RFC 8032 or RFC 7748 test
    vectors, a word for no value (none, empty, off, ...), a placeholder or
    variable (<...>, $NAME, %NAME%, {...}) or a masked value;
  - an Xbox Live Authorization header ("XBL3.0 x=<user hash>;<token>") whose token is
    not TEST-TOKEN-NOT-REAL, a JSON Web Token, and a Microsoft account refresh token
    ("M.C507_..."), whatever surrounds them;
  - a console identity: a Live ID (16 hex digits beginning F), or a UUID after a
    uuid, device id or client id, unless it is the placeholder FD00112233445566,
    the sample console UUID DE305D54-75B4-431B-ADB2-EB6B9E546014 or the all-zero UUID.
A reason names the kind and the line, never the data. A body is also refused
over GitHub's limit of 65,536 characters. Replace the data with the
placeholders or trim the text and run again. A title that one of the
repository's latest 100 discussions already carries is refused as well, so a
retry after a server error cannot post twice (GitHub has answered "Something
went wrong" after creating the discussion all the same);
--allow-duplicate-title posts anyway.

The repository is the one `gh repo view` resolves from the current directory,
or --repo owner/name. Standard library only; needs `gh` logged in with the
repo scope (`gh auth status`). Serial on purpose: one post at a time.

Exit codes: 0 success, 1 error (gh failed, unknown category, bad arguments),
2 body or title refused (private data, too long, or a title already used).
"""

import argparse
import json
import re
import subprocess
import sys

EXIT_OK, EXIT_ERROR, EXIT_REFUSED = 0, 1, 2
BODY_LIMIT = 65536

# ---------------------------------------------------------------------------
# Private data (docs/scaffold-design.md, section 3): never posted. The same rules as
# tools/deploy.py's (tools/tests/test_deploy.py holds them to it).
# ---------------------------------------------------------------------------

# The house subnet, in every spelling: the prefix itself (also "10.0.1.x"), zero-padded or
# hexadecimal octets, and the three-part short form (10.0. and a last number from 256 to 511).
# Nothing in it passes. (Spelled out here, an address of that form would itself be a finding.)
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


# (pattern, what it is, whether a match passes). Every other match refuses the post.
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

REPO_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    id
    discussionCategories(first: 25) { nodes { id name slug } }
  }
}
"""

CREATE_MUTATION = """
mutation($repositoryId: ID!, $categoryId: ID!, $title: String!, $body: String!) {
  createDiscussion(input: {repositoryId: $repositoryId, categoryId: $categoryId, title: $title, body: $body}) {
    discussion { id number url }
  }
}
"""

PIN_MUTATION = """
mutation($discussionId: ID!) {
  pinDiscussion(input: {discussionId: $discussionId}) { discussion { number } }
}
"""

TITLES_QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    discussions(first: 100, orderBy: {field: CREATED_AT, direction: DESC}) { nodes { number title url } }
  }
}
"""

DISCUSSION_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    discussion(number: $number) { id url title }
  }
}
"""

COMMENT_MUTATION = """
mutation($discussionId: ID!, $body: String!) {
  addDiscussionComment(input: {discussionId: $discussionId, body: $body}) { comment { url } }
}
"""


class GhError(Exception):
    """A user-facing error: printed to stderr, exit 1."""


# ---------------------------------------------------------------------------
# Talking to gh
# ---------------------------------------------------------------------------


def run_gh(args, stdin=None):
    try:
        return subprocess.run(["gh"] + args, input=stdin, capture_output=True, text=True)
    except FileNotFoundError:
        raise GhError("gh is not installed or not on PATH") from None


def graphql(query, variables):
    """Run one GraphQL document with variables; return its `data` or raise."""
    payload = json.dumps({"query": query, "variables": variables})
    proc = run_gh(["api", "graphql", "--input", "-"], stdin=payload)
    data = None
    if proc.stdout.strip():
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            data = None
    if isinstance(data, dict) and data.get("errors"):
        messages = "; ".join(str(e.get("message", e)) for e in data["errors"])
        raise GhError("GraphQL: " + messages)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip() or "exit %d" % proc.returncode
        raise GhError("gh api graphql failed: " + detail)
    if not isinstance(data, dict) or "data" not in data:
        raise GhError("gh api graphql returned no data: " + proc.stdout[:200])
    return data["data"]


def resolve_repo(spec):
    """owner, name from --repo or from the checkout gh sees."""
    if spec:
        parts = spec.split("/")
        if len(parts) != 2 or not all(parts):
            raise GhError("--repo wants owner/name, got %r" % spec)
        return parts[0], parts[1]
    proc = run_gh(["repo", "view", "--json", "owner,name"])
    if proc.returncode != 0:
        raise GhError("gh repo view failed (run it inside the repository or pass --repo): " + proc.stderr.strip())
    info = json.loads(proc.stdout)
    return info["owner"]["login"], info["name"]


def repo_and_categories(owner, name):
    repo = graphql(REPO_QUERY, {"owner": owner, "name": name})["repository"]
    if repo is None:
        raise GhError("repository %s/%s not found or not readable" % (owner, name))
    return repo["id"], repo["discussionCategories"]["nodes"]


def existing_with_title(owner, name, title):
    """The latest discussions whose title equals `title`."""
    nodes = graphql(TITLES_QUERY, {"owner": owner, "name": name})["repository"]["discussions"]["nodes"]
    return [d for d in nodes if d["title"].strip() == title.strip()]


def pick_category(categories, wanted):
    key = wanted.strip().lower()
    for cat in categories:
        if key in (cat["name"].lower(), cat["slug"].lower()):
            return cat
    names = ", ".join(c["name"] for c in categories)
    raise GhError("no discussion category %r; the repository has: %s" % (wanted, names))


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------


def refusals(text, what):
    """Reasons to refuse `text`, one per kind of private data it holds, each naming the first
    offending line (never the data itself, so the reason can be quoted anywhere)."""
    found = []
    for pattern, meaning, passes in PRIVATE_PATTERNS:
        for match in pattern.finditer(text):
            if not passes(match):
                line = text.count("\n", 0, match.start()) + 1
                found.append("%s holds %s (line %d)" % (what, meaning, line))
                break
    return found


def read_body(path):
    if path == "-":
        body = sys.stdin.read()
    else:
        with open(path, encoding="utf-8") as handle:
            body = handle.read()
    if not body.strip():
        raise GhError("the body is empty")
    return body


def check_text(body, title):
    problems = refusals(body, "the body")
    if title is not None:
        problems += refusals(title, "the title")
    if len(body) > BODY_LIMIT:
        problems.append("the body is %d characters; GitHub allows %d (trim it)" % (len(body), BODY_LIMIT))
    return problems


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def create(args, body):
    owner, name = resolve_repo(args.repo)
    repo_id, categories = repo_and_categories(owner, name)
    category = pick_category(categories, args.category)
    same = existing_with_title(owner, name, args.title)
    if same and not args.allow_duplicate_title:
        print(
            "refused: a discussion with this title exists: %s (--allow-duplicate-title posts anyway)" % same[0]["url"],
            file=sys.stderr,
        )
        return EXIT_REFUSED
    if args.check:
        print(
            "OK: would post to %s in %s/%s: %r (%d characters%s)"
            % (category["name"], owner, name, args.title, len(body), ", then pin it" if args.pin else "")
        )
        return EXIT_OK
    result = graphql(
        CREATE_MUTATION,
        {
            "repositoryId": repo_id,
            "categoryId": category["id"],
            "title": args.title,
            "body": body,
        },
    )
    discussion = result["createDiscussion"]["discussion"]
    print(discussion["url"])
    if args.pin:
        try:
            graphql(PIN_MUTATION, {"discussionId": discussion["id"]})
            print("pinned", file=sys.stderr)
        except GhError as err:
            if "pinDiscussion" in str(err):
                print(
                    "not pinned: GitHub's API has no pinDiscussion mutation; pin it from the "
                    "discussion's menu in the browser",
                    file=sys.stderr,
                )
            else:
                print("not pinned: %s" % err, file=sys.stderr)
    return EXIT_OK


def comment(args, body):
    owner, name = resolve_repo(args.repo)
    repo = graphql(DISCUSSION_QUERY, {"owner": owner, "name": name, "number": args.comment})["repository"]
    discussion = repo and repo.get("discussion")
    if not discussion:
        raise GhError("no discussion #%d in %s/%s" % (args.comment, owner, name))
    if args.check:
        print(
            "OK: would comment on #%d %r in %s/%s (%d characters)"
            % (args.comment, discussion["title"], owner, name, len(body))
        )
        return EXIT_OK
    result = graphql(COMMENT_MUTATION, {"discussionId": discussion["id"], "body": body})
    print(result["addDiscussionComment"]["comment"]["url"])
    return EXIT_OK


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="gh-discussion.py",
        description="Create a GitHub discussion, or comment on one, through gh api graphql.",
        epilog=__doc__.split("\n\n", 1)[1],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--category", help="category name or slug (Announcements, General, Ideas, Polls, Q&A, Show and tell)"
    )
    parser.add_argument("--title", help="the discussion's title, YYYY-MM-DD — subject")
    parser.add_argument(
        "--body-file", required=True, metavar="PATH", help="Markdown file holding the body; - reads standard input"
    )
    parser.add_argument("--pin", action="store_true", help="ask GitHub to pin the new discussion (see below)")
    parser.add_argument(
        "--allow-duplicate-title", action="store_true", help="post even if a discussion with the same title exists"
    )
    parser.add_argument(
        "--comment", type=int, metavar="NUMBER", help="append the body as a comment to this discussion instead"
    )
    parser.add_argument("--repo", metavar="OWNER/NAME", help="the repository (default: the one gh resolves here)")
    parser.add_argument(
        "--check", action="store_true", help="run the checks and print what would be posted; post nothing"
    )
    args = parser.parse_args(argv)
    if args.comment is not None:
        if args.category or args.title or args.pin or args.allow_duplicate_title:
            parser.error("--comment takes only --body-file (and --repo, --check)")
    else:
        if not args.category or not args.title:
            parser.error("--category and --title are required to create a discussion")
    return args


def main(argv):
    args = parse_args(argv)
    try:
        body = read_body(args.body_file)
        problems = check_text(body, args.title)
        if problems:
            for problem in problems:
                print("refused: " + problem, file=sys.stderr)
            return EXIT_REFUSED
        if args.comment is not None:
            return comment(args, body)
        return create(args, body)
    except GhError as err:
        print("error: %s" % err, file=sys.stderr)
        return EXIT_ERROR
    except (OSError, KeyError, ValueError) as err:
        print("error: %s" % err, file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
