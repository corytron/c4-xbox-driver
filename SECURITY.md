# Security policy

This is a personal project for one Control4 home, offered as is under the
Apache License 2.0. Security reports are welcome all the same and are
handled in good faith, on a best-effort basis.

## Supported versions

**None yet: there is no release** (2026-12-09). Once there is, only the
**latest release** on the
[Releases page](https://github.com/corytron/c4-xbox-driver/releases) is
supported: the `xbox_series_x.c4z` attached to it, identified by the build
number it shows as **Driver Version** in Composer. Older builds get no fixes;
update in place through Composer's *Add or Update Driver or Agent...*
([README, Updating](README.md#updating)). Prereleases for testers
(`X.Y-beta.N`) are not supported versions: what you find in one goes to its
Beta feedback form, or, when it is security-sensitive, privately as below.
Development builds (`tools/build.sh --dev`) are for the developer's own test
system, carry the developer's dev-loop key, and are never supported as a
production driver; their Driver Version reads the build number followed by
`-dev`, so one can be told from the release of the same number.

## Reporting a vulnerability

Please do not open a public issue for anything security-sensitive. Use
GitHub's private vulnerability reporting on this repository (**Security >
Report a vulnerability**, or
<https://github.com/corytron/c4-xbox-driver/security/advisories/new>). If
that is not available to you, contact the author privately through his
GitHub profile, [@corytron](https://github.com/corytron), instead of posting
details anywhere public.

Include the build number (Driver Version), the Control4 OS version, the
console's model and OS version, what you found and how to reproduce it.
Replace your LAN addresses and the console's Live ID with the placeholders
([CONTRIBUTING.md](CONTRIBUTING.md) lists them). Never send a token, a
sign-in code, your Azure app's client id or your Microsoft account's
password: whoever holds a token can act as your Xbox Live account.

## The threat model

The driver talks to two things: the console, on the local network, and,
only when someone has signed it in, Microsoft's Xbox Live services. The
design notes ([`docs/power-design.md`](docs/power-design.md) for power and
sign-in, [`docs/remote-contract.md`](docs/remote-contract.md) for the
remote) say what it sends and accepts; this section says what that means
for security.

### What the console offers on the local network

- **Discovery is open and unauthenticated.** An awake console answers a
  SmartGlass discovery request (UDP port 5050) from anyone on the network
  with its name, its Live ID and its certificate; an asleep one is silent.
  The driver sends one to the console's typed address every few seconds
  (every second while it is asleep) and reads only whether an answer comes
  and whose Live ID it names. Anything that can answer from that address
  can make the driver believe the console is awake (and turn the room on to
  it, if Room Follows Console is on); it cannot make the driver send
  anything but more discovery requests and, on a key press, a session
  request.
- **The remote session is anonymous: there is no pairing.** With Remote
  features on, the console accepts a SmartGlass session from any device on
  the network that asks, without an account or a PIN. The session is
  encrypted (an ECDH P-256 exchange with the console's certificate key, then
  AES-128-CBC with HMAC-SHA256), so someone on the network can neither read
  it nor inject into it, but **anyone on your network can open a session of
  their own and do what the driver does**: move around the console's
  menus, press its buttons, pause or stop what is playing. That is the
  console's own threat model, set by its Remote features setting
  (Settings › Devices & connections › Remote features), not this driver's.
  The driver makes a fresh key pair for every session and stores no key.
- **The session cannot turn the console on or off.** Nothing local wakes a
  Series X from Sleep (the published wake packet did not, on the author's
  console), and the driver sends no local power-off. Power goes only through
  Xbox Live, below.

### What Xbox Live involves (only when signed in)

- **Sign-in is the owner's choice and the owner's app.** Each installation
  registers its own Azure app (a public client, personal Microsoft accounts
  only, no permissions granted) and types its client id into **Client ID**;
  no client id is built into the driver. **Start Xbox Live Sign-in** shows a
  device code and a Microsoft URL in Composer; the account holder signs in
  on a phone or computer, on Microsoft's own page. The driver never sees a
  password.
- **Tokens stay on the controller.** The refresh token (valid for up to 90
  days, replaced at every use), the short-lived access, user and XSTS tokens
  and the gamertag are kept in the controller's encrypted persistent store
  for the driver (`C4:PersistSetValue` with encryption on), never in a
  Composer property, a log line (Debug Mode On included) or a status text.
  **Sign Out** deletes them. A Composer backup of the project and the
  controller's own storage hold them in that encrypted form; treat both like
  anything else that can act as the account. What the tokens allow is what
  the Xbox Live scope `XboxLive.signin` allows the signed-in account: list
  the account's consoles, wake one and put it to sleep, and the other Xbox
  Live calls that account can make.
- **The hosts.** `login.microsoftonline.com` (device code and tokens),
  `user.auth.xboxlive.com` and `xsts.auth.xboxlive.com` (Xbox Live tokens)
  and `xccs.xboxlive.com` (the console list and the WakeUp and TurnOff
  commands), all over HTTPS, with the controller's own certificate checks,
  never switched off; a redirect is never followed, so the authorization
  header goes nowhere else. Nothing else leaves the local network.

### What counts

- **The tokens.** Any way to read a token out of a release build (a
  property, an action, the Lua output, an error text, a crafted answer from
  a host), to make it send a token anywhere but the four hosts above, or to
  make it sign in, stay signed in after Sign Out, or start a sign-in without
  a click, is a vulnerability.
- **What the driver talks to.** A release build talks to the console's
  typed address (UDP 5050: discovery, and the SmartGlass session while the
  remote is in use) and, when signed in, to the four Xbox Live hosts. A way
  to make it talk to anything else, open a port on the controller, or send
  a session message other than the four official channels' input and media
  commands counts.
- **What the driver does to rooms and to the console.** It turns its own
  room on to the Xbox and off again only by the rules its properties set,
  and wakes or sleeps the console only on a Control4 room command, the
  Power On Console and Power Off Console actions, or programming. A way to
  make it act on another room, switch a room away from another source with
  Switch From Another Source set to No, wake or sleep the console on its
  own, or repeat a command in a loop counts.
- **What the driver accepts from the network.** Anything at the console's
  address can answer discovery and the session; any host on the way can
  answer HTTPS if the controller's certificate checks fail open. What the
  driver takes in is meant to be bounded before it is used (lengths,
  numbers; JSON is decoded under `pcall`) and cleaned before it reaches a
  Composer row or the log, and a session message that fails its HMAC is
  dropped. A crafted
  datagram or answer that crashes or hangs the driver, forges a log line, or
  makes it believe a console other than the one named by **Live ID**
  counts.
- **What reaches the driver from inside Control4.** Control4 does not tell
  a driver which driver sent it a command, so any driver in the same
  project, or programming, can send the device commands, and the driver
  cannot authenticate them. The controller, and whoever can change its
  project in Composer, are inside the trust boundary. Composer's actions run
  only when they arrive as Composer sends them (`LUA_ACTION`). No command
  may read out a token or make the driver send a message of the caller's
  choosing to the console or to Xbox Live.
- **The development loop.** Development builds (`--dev`) fetch driver code
  from a developer's machine (`tools/devserver.py`, port 8086, plain HTTP on
  the LAN) and run actions queued with `tools/devctl.py`. The controller
  acts only on bundles and command lists signed with HMAC-SHA256 under the
  developer's dev key, which never crosses the wire, and the server's admin
  token is new at every start; but each development package carries the
  key, so a development package is never handed to anyone and never
  installed as the production driver. A development or test package is
  served to the controller only for the one download of its install, from a
  temporary folder under a random path (`tools/serve_install.py`, port
  8102). A release build carries none of it: not the dev-loop module, the
  key, the development commands or the development-only parts of
  `driver.xml`, and `tools/build.sh` refuses to package a release build that
  still has one. A released package that carries any of it, or a way to
  make a release build fetch or run code from the network, is a
  vulnerability.
- **Private data leaving the house.** The console's address and Live ID,
  the client id, the gamertag and the tokens are the owner's. The project's
  own tooling refuses LAN addresses, MAC addresses, Live IDs, tokens, e-mail
  addresses and passwords written beside their name in what it posts to
  GitHub (`tools/gh-discussion.py`, `tools/deploy.py`), the screenshot
  tooling in what it lets out of the Windows machine
  (`tools/composer/Shots.ps1`), and the `secrets` check in the repository.
  A way past any of them counts.
- **The release packages.** A package attached to a release that was not
  built and attested by the Release workflow from `main`, or a way to make
  that workflow build from anything else, counts.

Not covered here: Control4 OS, Composer Pro and Director belong to Snap
One; the console, its SmartGlass service and Xbox Live to Microsoft;
xbox-smartglass-core, which the development tools and the fake console
use, to OpenXbox. Report problems in them there. That anyone on the local
network can open a SmartGlass session to a console with Remote features on
is the console's design, not a vulnerability of this driver.

## What is checked automatically

Set up with the repository on 2026-12-09; [`docs/status.md`](docs/status.md)
says which of it is switched on today.

- **Secrets and private data.** Every pull request and every push to `main`
  runs `gitleaks` with the repository's rules (`.gitleaks.toml`) over the
  working tree and the git history of the commit under test; locally,
  `tools/check.sh` runs the same rules over the tree and the history of
  every local branch and tag, and fails if git tracks anything under
  `local/`, where the author keeps his private notes, captures and the
  tokens of his sign-in tests. A real key, token (an Xbox Live
  authorization header, a Microsoft refresh or access token, a JWT), private
  key, LAN address, MAC address, Live ID, console UUID or client id that is
  not a placeholder, e-mail address, or password or serial number written
  beside its name fails it. The three fixed test keys of the SmartGlass
  reference vectors are the only private keys allowed (NOTICE). GitHub's
  secret scanning and push protection are on as well.
- **The Documentation tab.** Composer shows the driver's Documentation tab
  in a web view, so the `doc-tabs` check (in `tools/check.sh` and CI's
  tooling job) refuses a script, a frame, an embedded object, an `on…=`
  attribute, or a source or stylesheet that is not a relative path in it.
- **Code scanning.** GitHub's CodeQL default setup scans the Python tooling
  and the workflows on every pull request, every push to `main` and weekly,
  and OpenSSF Scorecard's findings land beside them on the Security tab.
  After each push to `main` the code scanning triage workflow waits for the
  scans of that commit and keeps one issue labelled `security`, *Code
  scanning: N open alert(s) on main*: opened when alerts appear, updated
  when the set changes, closed when none remain. It never dismisses an
  alert: the maintainer fixes each through a pull request or dismisses it
  with its reason, and checks secret scanning alerts separately, since the
  workflow's token cannot read them. CodeQL has no Lua support: the driver
  is covered by luacheck and the busted specs.
- **Pinned dependencies.** Every GitHub Action in the workflows is pinned to
  a full commit SHA. Dependabot proposes updates once a week, grouped, no
  sooner than 7 days after an upstream release (its cooldown; security
  updates are not delayed), and Dependabot security updates are on. Action
  updates merge on their own once the four required checks pass; updates of
  the Python check tools, pinned with the sha256 of every file in
  `tools/requirements-checks.txt`, are reviewed by hand. The reference
  library and its dependencies, which only the non-required `fake` CI job
  installs, are pinned the same way in `.github/requirements-fake.txt` and
  moved by hand. Snap One's packager and the luarocks tools are pinned in
  the workflows (a commit, exact versions) and moved by hand after reading
  their changes.
- **OpenSSF Scorecard** rates the repository's practices (pinned actions,
  branch protection, token permissions, signed releases) on every push to
  `main`, when branch protection changes, and weekly:
  <https://scorecard.dev/viewer/?uri=github.com/corytron/c4-xbox-driver>.
- **Build provenance.** The Release workflow checks the tag, lints and tests
  in one job, and builds the package from a clean checkout in another,
  which installs none of the lint and test tools; all of them have
  read-only access. A last job, which runs no third-party code, compares
  every packaged file with the commit it was built from, then signs one
  build-provenance attestation for the package; the bundle is also attached
  to the release as `attestations.sigstore.json`, and its in-toto envelope
  as `xbox-drivers.intoto.jsonl`. Verify a download with

  ```sh
  gh attestation verify xbox_series_x.c4z --repo corytron/c4-xbox-driver \
    --signer-workflow corytron/c4-xbox-driver/.github/workflows/release.yml \
    --source-digest <commit> --signer-digest <commit> --deny-self-hosted-runners
  ```

  where `<commit>` is the `commit` from the release's `manifest.json`, and
  check the checksum against `SHA256SUMS.txt`. The two digests tie the
  package to the commit it was built from and to that commit's own Release
  workflow. Use GitHub CLI 2.102.0 or newer: `--signer-workflow` is what
  makes the Release workflow the only accepted signer, and older versions
  either lack it or match only the start of the workflow's path
  (GHSA-wjmr-j3rp-mh2g). `tools/deploy.py start` runs the same check before
  an install on the author's house, checks that the tag's commit is on
  `main`, and refuses a package that fails any of it. A package that fails
  either check was not built by this repository's Release workflow: do not
  install it, and report it.

## What to expect

A personal project: no service level, no bounty. The author reads reports
as soon as he can, confirms receipt, and fixes a confirmed problem in a new
build on the Releases page, with a release note saying what changed. You are
credited there if you want to be. Please allow a reasonable time before
publishing details.
