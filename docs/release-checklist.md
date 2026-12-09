# Release checklist: what a build must pass before it is called good

Ported 2026-12-09 with the scaffold (#1) from the Apple TV companion's release
checklist (corytron/c4-appletv-companion@4f065da `docs/release-checklist.md`,
itself the Hue project's,
[corytron/c4-hue-driver](https://github.com/corytron/c4-hue-driver),
`docs/release-checklist.md`), adapted to this driver. The owner's rule: after any code
change that is more than a text, test for functional regressions on the dev
loop **and** on the real system before the code is called good. Three
passes, in this order (then section 4 once after each console system update
that changes anything the driver relies on, and section 5 once after each
controller OS upgrade); every line is a check with its expected result.
Results go into the build's issue (hardware findings as comments), and
[`status.md`](status.md) sums them up.

Unlike the Apple TV project's checklist, this one is written against a driver
that already runs: every behaviour named below was verified on the house on
2026-12-08 and 2026-12-09 and is recorded in
[`power-design.md`](power-design.md), sections 11 to 13f; the checklist
repeats it as the regression pass. The first release (1.0) is cut by "How a
release is cut" below.

Three rules hold for every pass on the house (`CLAUDE.md`): nothing that
needs more than about a minute of waiting blocks a build (questions only
time answers, an overnight update wake among them, are left to the real
driver's log); nothing holds a connection to the console overnight for a
test; and anything that changes what the console or the room does (a wake,
a sleep, a room turned on or off, a key sent to the console) runs only after
the owner has said the room is free, one step at a time, and puts the
console and the room back as it found them.

## 0. On this VM

- `tools/check.sh --strict --only lua-lint lua-test lua-limits shell
  python-lint python-test xml workflows secrets house changelog links
  doc-tabs` passes (every check but `powershell`, which needs `pwsh`; CI
  runs that one): `luacheck src tests tools` clean, `busted tests` green, no
  Lua function over 180 locals or 50 upvalues, the shell and Python tooling
  clean (`tools/fake_xbox/` included), every
  `driver.xml` well-formed, the workflows clean under actionlint and zizmor,
  gitleaks clean over the tree and the history of every local ref
  (branches, tags, stashes, remote-tracking refs: on the VM the check reads
  `git log --all`, so a stale ref holding old history fails it until it is
  removed) and nothing tracked under `local/`, `deploy/house.yaml` valid,
  `CHANGELOG.md` and the codename files valid, every link in the Markdown
  files and the Documentation tab working, and nothing in the Documentation
  tab that runs or fetches from outside the package. `tools/setup-checks.sh`
  first if a tool is missing.
- `tools/build.sh` (release) and `tools/build.sh --dev`: no release package
  holds `common/devloop.lua` or `common/devkey.lua` or a development-only
  module, and no release `driver.xml` a `DEV-ONLY` block (`tools/build.sh`
  refuses to package a release stage that still has one). Each dev package
  has the dev loop, carries the dev key as `common/devkey.lua` and is
  written 0600. The number of actions each build shows is
  `unzip -p build/xbox_series_x.c4z driver.xml | grep -c '<action>'`, the same as in `src/xbox_series_x/driver.xml`.
  `build/manifest.json` names the build, the commit, `"dev": false` or
  `true`, and each package's checksum and size. Afterwards run
  `tools/build.sh` once more, so that no dev package stays in `build/`.
- `unzip -l build/xbox_series_x.c4z` lists `LICENSE` and `NOTICE`
  (Apache 2.0, section 4), and `unzip -p build/xbox_series_x.c4z
  www/documentation.html | grep -c '<!-- CHANGELOG -->'` is 0: the
  Documentation tab ends with the changelog rendered in place of its marker
  line.
- No LAN address, MAC address, Live ID, Xbox Live token or sign-in code,
  Azure client id, Control4 device id, room or project name in `src/`,
  `docs/`, `tools/`, `tests/`: the `secrets` check (gitleaks with
  `.gitleaks.toml`, its `xbox-live-id` and `xbox-token` rules among them)
  covers the tree and the history; the placeholders of
  [`scaffold-design.md`](scaffold-design.md), section 3 (console 10.0.2.160
  and 10.0.2.161, controller 10.0.2.10, VM 192.0.2.7, Windows VM 192.0.2.8,
  Live ID `FD00112233445566`, UUID `DE305D54-75B4-431B-ADB2-EB6B9E546014`,
  client id `00000000-0000-0000-0000-000000000000`, `TEST-TOKEN-NOT-REAL`,
  `TESTCODE`, `UHS`, Control4 device ids 9010, 9011 and 9100, rooms "Room A"
  and "Room B"), the three fixed reference test keys of `.gitleaksignore`,
  RFC 7042's documentation range of MACs, and e-mail addresses at the
  documentation domains are the only ones allowed (`.gitleaks.toml` names
  every exception and why). Captures, probe logs and token files stay in
  `local/`.
- **The frame.** What the first device on a controller froze can never be
  changed afterwards: the proxy (`media_player`, binding 5001), the
  connections (UDP 6001), the capabilities, event ids and names, the order of
  the variables, conditional and command names
  ([`c4-av-guidelines.md`](c4-av-guidelines.md), rows G1, G30 and G60). A
  spec compares the frame with `driver.xml`, failing on a change or a
  removal. **`<transports>` is never declared** (it blanks the iPhone remote,
  [`power-design.md`](power-design.md), section 13f). A build that changes
  `<capabilities>` is deployed with `tools/deploy.py start --note` naming
  the reboot, and the changelog says so for dealers.

## 1. Dev loop on the house (a dev build)

Build the `--dev` package with `tools/build.sh --dev` from the commit under
test and install it through the Windows session the way `CLAUDE.md`
(Deploy) describes for a dev build: served by `python3 -I
tools/serve_install.py build/xbox_series_x.c4z` (only that file, under a
random path, on port 8102 until it was downloaded; never `http.server` over
`build/` or `build/release/`), briefed with the URL and sha256 it prints,
recorded afterwards with `python3 tools/deploy.py record ... --no-manifest`
(or `--build <N>-dev`) as a development build ("Deploy to the house"
below). The device's `Driver Version` reads `<N>-dev`. `tools/devserver.py`
running (port 8086), the device's `Dev Server` set to the `host:port` it
prints, and `tools/devctl.py status` showing the driver polling
([`dev-loop.md`](dev-loop.md)). Then, through `tools/devctl.py run`, with
the shipped log as the evidence (`Debug Mode` On, back to Off after):

1. **Startup.** Power State reads On or Asleep within a few seconds of the
   driver loading (discovery to the IP Address, UDP binding 6001), Unknown
   only while no answer has come and no sleep has been seen; the first
   reading turns no room on (it is a baseline). With `Debug Mode` On the log
   shows each probe with its time.
2. **A wake by hand** (the console's own controller, Xbox button) while the
   listed room is off: Xbox Woke fires within about 1 to 3 s, the room
   comes on with the Xbox as its source once and nothing is sent twice. With
   the room on another source, it switches (Switch From Another Source =
   Yes; the setting No leaves it).
3. **A sleep by hand** (power menu): Xbox Slept after two silent checks;
   after Room Off Delay the room turns off, only while the Xbox is still its
   source.
4. **Control4 Room Off** with the console awake and Sleep At Room Off as
   set: the room turns off and nothing turns it back on (the guards of
   [`power-design.md`](power-design.md), section 12: no room-on within 20 s
   of a person's Room Off, at most 6 automatic room commands in 2 minutes).
5. **A room picks the Xbox** while the console sleeps: with Xbox Live
   sign-in done the driver wakes it, marks the wake as Control4's and
   switches no other room; without sign-in it says so in its status text
   and does nothing else.
6. **The remote.** A key from a Navigator opens the session (Remote Status
   shows it), the first key lands after the 1 s settle, a burst of 5 Rights
   moves exactly 5, and the session closes Remote Idle Close seconds after
   the last key (60 s default) and at once when the console sleeps.
   SystemBroadcast is never opened.
7. **Media commands.** Play, Pause, Stop, skip and scan act on the app in
   front (the focused title from the console's status when it sends no media
   state).
8. **The connection.** The console restarted, its network cable pulled and
   put back: the driver says Unknown, then finds it again by discovery; a
   console asleep is probed once a second, an awake one every 4 s, and
   nothing is sent that opens a session without a key being pressed.
9. **No error line** in the log through the whole session, and no token,
   sign-in code or Live ID in any shipped line (the dev loop's redactor,
   [`dev-loop.md`](dev-loop.md#development-commands)).
10. **Ending.** The session ends the same day with no dev build connected
    to the console (a release install, or the build of the last verified
    commit, as the brief says), and `deploy.py record` says what was
    installed.

## 2. Release build on the house (Windows session, Composer)

Install the release files from the GitHub release through `tools/deploy.py
start` and the brief it writes ("Deploy to the house" below); no "Restart
Director?" unless a capability changed (then the owner reboots the
controller from System Manager). The install is an update **in place** of
the device already on the house (never delete and re-add: a re-added device
has a new id, no Xbox Live sign-in and no connections). Read:

1. `Driver Version` on every device of this driver = the build (a value
   ending in `-dev` is a development build, not the release); `Debug Mode`
   reads Off (a dev-loop session often leaves it On, and Director keeps the
   value through the release install).
2. The Properties page: no development-only rows (those between the
   `DEV-ONLY` markers of `driver.xml`, `Dev Server` among them); IP Address,
   Live ID, Room Follows Console, Remote, Remote Idle Close as before the
   update; the Xbox Live sign-in still holds (Sign-in Status as before, no
   new code asked).
3. The Actions tab: the release's actions only, as many as section 0
   counts.
4. The Documentation tab opens, shows the manual and ends with the
   changelog.
5. The Lua tab of the device during the install: no `[ERROR]` line.
6. Connections and programming: every binding and every programming line
   that names the device are still there after the update in place; after
   any button-related change File > Refresh Navigators.
7. The update itself switched nothing: no room turned on or off, the console
   neither woken nor put to sleep, no key sent (a start or an update takes a
   first reading and never acts on it).

## 3. The owner, at the console, on a Navigator and a Control4 remote

With the room free, one step at a time:

1. Wake the console with its own controller: the room comes on with the Xbox
   within a few seconds; the screen and the Navigator agree.
2. Put it to sleep from its power menu: the room turns off after Room Off
   Delay.
3. Room Off from a Navigator: the room turns off; a later hand wake turns
   the room on again (the main feature works a second time, not only once).
4. Pick the Xbox on a Navigator while the console sleeps (with the cloud
   sign-in done): the console wakes and shows its home screen.
5. On the Navigator of the Xbox's room: D-pad moves, Select = A, Cancel = B,
   Menu = the Xbox button, Info = the three-line menu, Eject = View (two
   squares), the colour row red B / green A / yellow Y / blue X, and
   Play, Pause, Stop and scan on the app in front; every key lands once.
6. Another source in the room, then a hand wake: the room switches to the
   Xbox (Switch From Another Source = Yes), or stays (No).
7. The iPhone Control4 app's remote shows the Menu, Cancel, Info and Eject
   row, the transport grid and the four colour buttons; no Guide button
   exists there, which is a known limit.
8. Remote Idle Close: leave the remote alone for the time set; Remote Status
   shows the session closed and the next key opens it again.

## 4. After a console system update

The console updates itself in Sleep mode overnight, and an update can change
what the driver relies on: discovery on UDP 5050, the SmartGlass channels,
the sleep behaviour. That any of them changes is assumed until seen; the
research notes ([`edge-cases-xbox.md`](edge-cases-xbox.md)) list the cases.
Once per new system version, before a build is called good on it:

1. Before anyone touches the console, the device's rows: Power State follows
   the console after the update's restart (Unknown only while it restarts),
   and a console that no longer answers discovery is reported Unknown, never
   Asleep.
2. The console's settings, read by the owner one screen at a time: Power
   mode (Sleep, not Energy saving), Remote features on, the console
   still found by the driver (Console Search names it).
3. Sections 1 and 3 on the new system version, a hand wake first.
4. The system version and the result go into the build's issue and
   [`status.md`](status.md).

## 5. After a controller OS upgrade

Once per new controller OS version, before a build is called good on it:

1. `Driver Version` shows the build, not a "needs controller OS" text.
2. lua-openssl is still there (`require 'openssl'`; the house runs OS 3.4.1
   or later) and the remote's session opens: one key from a Navigator.
3. Sections 1 to 3 on the new OS, in particular that the UDP binding 6001
   still receives the console's discovery answer.
4. The OS version and the result go into the build's issue and
   [`status.md`](status.md).

A build passes when every line reads as expected; anything else becomes an
issue naming the build number ([`status.md`](status.md) "Open" points at
it), and the release waits.

## Naming

- **Versions and tags.** A release is a version `X.Y`, tagged `vX.Y`,
  published as a GitHub release titled `X.Y "<codename>"` with the Release
  workflow's assets: every package of the manifest (today
  `xbox_series_x.c4z`), `SHA256SUMS.txt`, `manifest.json` and the
  provenance in two forms ("How a release is cut" below). A later build of
  the same version is cut by running the workflow with that version again:
  it moves the tag and replaces the attached files. When a new version
  number starts is the owner's decision. A prerelease is `X.Y-beta.N`,
  whose tag never moves ("Prerelease" below).
- **Codenames.** Each X.Y has a codename, kept by every build and beta of
  that X.Y, in [`.github/codenames.json`](../.github/codenames.json), and a
  public blurb, one line that opens the notes of every build of the X.Y and
  says what the name means, in
  [`.github/codename-notes.json`](../.github/codename-notes.json). Both are
  added in one pull request before the first build of the X.Y, its first
  prerelease included. Both files start as `{}`: the Release workflow
  refuses every version whose X.Y they do not name, so nothing is released
  before 1.0 has its name and blurb. How a name is chosen is the owner's
  rule and never written in the repository.
- **Build numbers.** The driver file carries the build number, the commit
  count, as `Driver Version` (Control4 needs an integer there; a dev build
  shows `<N>-dev`); it is named in the release's `manifest.json`, in the
  release notes (step 4 below) and in `deploy/house.yaml` (`build:`). The
  README names no build and links to the Releases and Environments pages,
  and [`status.md`](status.md) names the build it describes.

**How a release is cut** ([`.github/workflows/release.yml`](../.github/workflows/release.yml); contract
[`cicd-gitops-design.md`](cicd-gitops-design.md), section 5):

1. Merge the code into `main`. Nothing is edited for the release itself.
2. Start the Release workflow: on the repository's Actions page, **Release ▸
   Run workflow**, enter the version (`1.0`, `1.1`, ...). The workflow
   builds `main`'s head and, once the packages are built and attested, tags
   it `v<version>` itself, force-moving an existing tag, in the same run (a
   run that fails earlier leaves the tag where it was). Pushing the tag by
   hand (`git tag -f -a vX.Y -m "X.Y" <commit on main>`, `git push --force
   origin vX.Y`) starts the same build; a tag that is not on `main` is
   refused.
3. The workflow's tag job checks the tag; its test job lints and tests with
   the pinned luarocks tools; its build job, on a fresh runner where no rock
   was installed, builds with read-only access and the pinned packager; its
   publish job, which runs no third-party code, checks what the build job
   handed over, compares every packaged file with the commit, signs the
   provenance and attaches to the release of the tag, creating it when
   missing, with the title and notes written from `CHANGELOG.md` (step 4):
   every package of `manifest.json`, `SHA256SUMS.txt`, `manifest.json` (tag,
   version, build, commit, build time, each package's sha256 and size),
   `attestations.sigstore.json`, the signed build provenance, and
   `xbox-drivers.intoto.jsonl`, the same provenance as in-toto JSON
   lines. A run for a moved tag replaces every file.
4. The release's title and notes come from [`CHANGELOG.md`](../CHANGELOG.md)
   on every run ([`changelog-design.md`](changelog-design.md)): before
   dispatching, make sure its `## Unreleased` entry lists what this build
   changes (a run with an empty entry fails in the build job, before
   anything is published), and for the first build of a new X.Y that its
   codename and blurb are in the two codename files (the workflow's first
   job refuses a run without them, before anything is built). Before the
   first release, read the "What you get" and "Requirements" of
   [`.github/release-notes.md`](../.github/release-notes.md) against the driver and its manual (the
   console's power mode and the driver finding it, the optional Xbox Live sign-in,
   the minimum OS) and add the OS and Composer versions section 2 passed
   on. Check the release page: five assets with
   one package, the title `<version> "<codename>"`, the notes' first heading
   with this build and the blurb as their first paragraph. After the
   release, the desired-state pull request also runs `python3
   tools/changelog.py stamp --version X.Y --build N --date YYYY-MM-DD`, so
   `CHANGELOG.md` names the build that was published, and the Documentation
   tab ends with the same list.
5. Nothing is built on the VM for an install: the house gets these same
   files, downloaded from the release by `tools/deploy.py start` (next
   section).

## Deploy to the house

The house installation is run from the repository (contract
[`cicd-gitops-design.md`](cicd-gitops-design.md), sections 6 and 7):
[`deploy/house.yaml`](../deploy/house.yaml) is the desired state, a GitHub
Deployment on the environment `house` is the observed state, and the
Composer click stays with the Windows session and is never automatic, since
the controller has no install API. Until the first release the file says
`release: none` and `build: none` (the house runs a build made from the
repository, build 59 on 2026-12-09), and with no Deployment recorded that is no drift: the drift
workflow opens no issue. After a release exists:

1. **Say what the house should run.** A pull request edits
   `deploy/house.yaml`: `release:` to the tag, `build:` to the release's
   build number (from its `manifest.json`), `drivers:` to exactly the
   packages of that manifest, `debug_mode: Off`. CI's `house` check
   validates the file offline (`python3 tools/deploy.py validate`;
   `validate --online` also compares `build:` and `drivers:` with the
   release's `manifest.json`); merge the pull request.
2. **No drift issue.** The drift workflow was removed (#65): nothing opens the deploy issue on a merge; `python3 tools/deploy.py drift --issue` does it on request.
3. **Prepare and record the intent.** On the VM, `python3 tools/deploy.py
   start`, with `--note "changes <capabilities>: the owner reboots the
   controller from System Manager after the install"` when the build changes
   a `driver.xml` `<capabilities>` block, and `--supersede` when an earlier
   deployment is still in progress. It downloads `manifest.json`,
   `SHA256SUMS.txt` and every package the manifest names from the release
   into `build/release/<tag>/`, verifies every sha256 against both files;
   that the manifest names this tag, says `dev: false`, and carries the
   file's build and the tag's commit; that the tag's commit is on `main`
   (GitHub's compare of the commit with `main`); and that each package's
   provenance attestation verifies with `gh attestation verify <file>
   --repo corytron/c4-xbox-driver --signer-workflow
   corytron/c4-xbox-driver/.github/workflows/release.yml
   --source-digest <commit> --deny-self-hosted-runners --format json`, its
   certificate naming `refs/heads/main` or `refs/tags/<tag>` and the tag's
   commit, so the Release workflow and nothing else signed it, from that
   commit and nothing older. It then creates the Deployment with status
   `in_progress` and writes `build/release/<tag>/BRIEF.md` (which names the
   signer and the gh that checked it) and `deployment.json`. A build the
   release does not carry, a manifest whose `tag` is not this tag or whose
   `dev` is not `false`, a commit off `main`, a package without an
   attestation or whose attestation fails, and a deployment of `house`
   still in progress (without `--supersede`) are refused. The check needs
   gh 2.102.0 or newer (2.51.0 to 2.101.0 match only the start of the
   workflow path, GHSA-wjmr-j3rp-mh2g; Ubuntu's own gh has no `gh
   attestation`), and `start` refuses an older one. `--tag` names another
   release than `deploy/house.yaml`'s.
4. **Send the brief.** `BRIEF.md` goes to the Windows Composer session as it
   is ([`composer-remote.md`](composer-remote.md)): the GitHub download URL
   and sha256 of every file, the PowerShell that fetches them into
   `C:\c4-xbox\drivers\<tag>\` and checks them with `Get-FileHash`, the
   Composer steps (Driver ▸ "Add or Update Driver or Agent…", every package
   at once, in place, never delete and re-add a device; "Overwrite Driver or
   Agent?" with "Current version is newer", once per package, answered Yes
   when the house runs a newer dev or feature-branch build), what to read
   back, the note, and the standing-approval sentence. It carries no LAN
   address, MAC address or console identifier.
5. **What the Windows session reads back.** Every device's `Driver Version`
   equals the build (a value ending in `-dev` is a development build, not
   the release), and no `Dev Server` row; `Debug Mode` and the other
   properties `deploy/house.yaml` names match it; no `[ERROR]` line in a
   device's Lua tab during the install; and whether Composer asked "Restart
   Director?". If it did, the build changed capabilities: answering Yes
   loads nothing, the owner **reboots the controller from System Manager**
   (it runs elevated; the Windows session cannot operate it), and the
   session reads `Driver Version` again afterwards.
6. **Record the result.** `python3 tools/deploy.py done --devices <count>`
   (with `--note` for anything worth keeping) re-reads the release's
   manifest, refuses when its assets changed since `start`, sets the
   deployment to `success` and closes the deploy issue with a comment
   naming the deployment; `python3 tools/deploy.py failed --note "<what the
   session saw; which build the house still runs>"` sets it to `failure`
   and adds the note to the deploy issue, which stays open. Both read
   `build/release/<tag>/deployment.json`; `--deployment ID` names the
   deployment instead.
7. **Check.** `python3 tools/deploy.py status` exits 0 when desired and
   observed agree (3 on drift, 1 on an error), and the `house` environment
   on the
   [Environments page](https://github.com/corytron/c4-xbox-driver/deployments/house)
   lists every install, newest first. [`status.md`](status.md) and the
   README point there rather than naming the build.

An install made any other way is recorded after the fact with `python3
tools/deploy.py record --tag vX.Y --build N --at <ISO 8601 time with
offset, such as 2026-12-20T21:04:00-05:00> --note "..."`, so that the
observed state stays true. Without `--no-manifest` that is the release's
own packages installed by hand: its manifest must carry build N. A build
the release does not carry (a `--dev` build for the dev loop, a
feature-branch build for a hardware test; served by
`tools/serve_install.py`) takes `--no-manifest`, or `--build N-dev` as its
device shows it, and `--commit <sha>` names its commit (before the first
release, `--commit` without `--tag`): it is recorded as a development build
with no package hash, whatever its build number, and `status` and the drift
run show the house off its desired state until a release is installed
again (`CLAUDE.md`, Deploy).

## Prerelease

A prerelease puts a build in a tester's hands, or on the house, before the
release that carries it (contract [`prerelease-design.md`](prerelease-design.md)).
It is built, checked, attested and published as a release is ("How a
release is cut" above), from `main` only. What differs:

1. **Version and tag.** `X.Y-beta.N`: `X.Y` is the version still to come,
   later than every version in `CHANGELOG.md`, and `N` counts from 1, a new
   number for every build a tester gets. Start the Release workflow with
   that version (Release ▸ Run workflow ▸ `1.0-beta.1`): it tags `main`'s
   head `v1.0-beta.1`. The tag never moves, so a version whose tag exists
   fails before anything is built; take the next `N`. A prerelease carries
   its X.Y's codename and blurb; a new X.Y needs both in the codename files
   first, or the workflow refuses it. A prerelease may come before the first
   release, as `1.0-beta.N`: its notes then follow no release, and they
   send a tester back to the build that was on the house rather than to
   release files
   ([`prerelease-design.md`](prerelease-design.md#7-a-prerelease-before-the-first-release)).
2. **Changelog.** Nothing changes in `CHANGELOG.md`: the notes come from the
   same `## Unreleased` entry, which holds everything since the last
   release, and a prerelease is never stamped (`changelog.py stamp` refuses
   one); the release lists it all later. An empty `Unreleased` fails the
   run, as for a release.
3. **What GitHub shows.** The release is marked Pre-release and never
   Latest, so `releases/latest` and the README's download links keep serving
   the release (before 1.0 they have none to serve). Check the title,
   `1.0 beta 1 "<codename>" (build N)`, the Pre-release mark, and the
   assets: every package, `SHA256SUMS.txt`, `manifest.json` and the two
   provenance files. The notes come from
   [`.github/prerelease-notes.md`](../.github/prerelease-notes.md): the
   blurb of its X.Y, what it is, the release it follows (or that there is
   none yet), the changes, how to install, how to go back, where to report,
   how to verify, the license.
4. **Feedback.** The tester gets the release page's link. Reports come
   through the "Beta feedback" issue form
   ([`.github/ISSUE_TEMPLATE/beta-feedback.yml`](../.github/ISSUE_TEMPLATE/beta-feedback.yml),
   label `beta-feedback`);
   feedback that arrives another way is filed with the same form, with
   "Reported another way" filled in. A fix is an ordinary pull request, then
   the next beta number.
5. **The house**, when it runs the prerelease too: a desired-state pull
   request sets `deploy/house.yaml` to it (`release: v1.0-beta.1`, its
   build, and `drivers:` exactly the packages of its `manifest.json`), then
   "Deploy to the house" above runs as for a release: the drift issue reads
   `Deploy v1.0-beta.1 (build N) to the house`, and the brief says it is a
   prerelease. Going back to the release is another desired-state pull
   request; before 1.0 the way back is the build of the last verified commit,
   installed over the device in place
   ([`prerelease-design.md`](prerelease-design.md#7-a-prerelease-before-the-first-release)),
   which the Windows session does.
6. **The release.** When testing is done, cut `X.Y` itself ("How a release
   is cut"): its notes carry the same `Unreleased` entry, and its
   desired-state pull request stamps `CHANGELOG.md`.
