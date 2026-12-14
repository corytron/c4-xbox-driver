# Control4 driver for Xbox Series X

<img src="src/xbox_series_x/www/icons/xbox_series_x_512.png" alt="The driver's icon: a low-poly Xbox Series X" width="128" align="right">

[![CI](https://github.com/corytron/c4-xbox-driver/actions/workflows/ci.yml/badge.svg)](https://github.com/corytron/c4-xbox-driver/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/corytron/c4-xbox-driver/badge)](https://scorecard.dev/viewer/?uri=github.com/corytron/c4-xbox-driver)
[![Latest release](https://img.shields.io/github/v/release/corytron/c4-xbox-driver)](https://github.com/corytron/c4-xbox-driver/releases/latest)
[![Changelog](https://img.shields.io/badge/changelog-CHANGELOG.md-blue)](CHANGELOG.md)
[![License](https://img.shields.io/github/license/corytron/c4-xbox-driver)](LICENSE)

**Documents:** [Owner's manual](docs/driver-manual.md) (the driver's
Documentation tab) · [Changelog](CHANGELOG.md) ·
[Current state](docs/status.md) · [Design notes](docs/README.md) ·
[Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) ·
[Code of conduct](CODE_OF_CONDUCT.md) · [License](LICENSE) and [notice](NOTICE)

> **No release yet.** The driver runs on the author's controller (OS 3.4.3)
> with an Xbox Series X, as a development build installed by hand, and
> everything listed below was seen working there. 1.0 is being prepared;
> [`docs/status.md`](docs/status.md) says where the work stands. OS 4.x has
> not been tried. Keep a Composer backup before you install it.

**Series X Media Source (community)** is a Control4 DriverWorks driver that
makes an Xbox Series X an ordinary media source in its Control4 room. It
reads whether the console is awake from the console itself over the local
network, turns the room on when someone wakes the Xbox with its controller
and off when the Xbox goes to sleep, and sends the Navigator's buttons to
the console. Optionally, after a one-time Xbox Live sign-in, Control4 can
turn the console on and off as well. One `.c4z` package,
`xbox_series_x.c4z`.

An independent personal project for one Control4 home, offered as is. It is
not affiliated with, endorsed by or supported by Microsoft or Snap One
(Control4); see
[License, trademarks and provenance](#license-trademarks-and-provenance).
To try it: [what you need](#what-you-need), [download](#download),
[install](#install-in-composer-pro).

## What it does

### The driver

| Driver | Package | What it is in Control4 |
| --- | --- | --- |
| **Series X Media Source (community)** | `xbox_series_x.c4z` | One Xbox Series X in the room it feeds: a media source (`media_player` proxy) with an HDMI output for picture and sound, its own icon on Navigators, a remote for the Navigator, and events for programming. |

### Features

- **Awake or asleep, from the console.** The driver asks the console at its
  address, over the local network, whether it is awake (SmartGlass
  discovery on UDP port 5050): once a second while it sleeps, every 4
  seconds while it is awake. An awake console answers at once and names
  itself by its Live ID; an asleep one is silent. **Power State** reads On,
  Asleep or Unknown. A wake is seen in about 1 to 3 seconds; a sleep needs
  two silent checks in a row, so one lost answer never turns a room off. No
  cloud and no sign-in are involved.
- **The room follows the console.** Press the Xbox button on the
  controller and the room comes on with the Xbox as its source, also from
  another source if you allow it. When the console goes to sleep (from its
  power menu or its own timer) while it is still the room's source, the
  room turns off after a short delay. See [Room follow](#room-follow).
- **A remote from Control4, on the local network.** The Navigator's D-pad,
  Select, Cancel, Menu, Info, Eject, colour and transport buttons go to the
  console over an encrypted SmartGlass session, opened on the first button
  and closed after a minute without one. No account and no pairing are
  needed. See [The Navigator buttons](#the-navigator-buttons).
- **Power on and off through Xbox Live (optional).** Once signed in with
  the console owner's Microsoft account, a room that selects the Xbox wakes
  it, and Room Off puts it to sleep unless another room still uses it; the
  actions Power On Console and Power Off Console do the same from
  programming. See [Cloud power and sign-in](#cloud-power-and-sign-in).
- **Programming.** Events Xbox Woke, Xbox Slept, Turned Room On and Turned
  Room Off, and the variables POWER_STATE and AWAKE.
- **Plain status texts.** Power State, Remote Status, Last Command, Last
  Room Action and Sign-in Status say what the driver did, and why when it
  did nothing.

Control4 stays the source of truth: the room's sources, power and volume
are Control4's to orchestrate, and the driver behaves the way Control4's own
AV devices do ([`docs/c4-av-guidelines.md`](docs/c4-av-guidelines.md)
records where it departs and why).

## Status and compatibility

[`docs/status.md`](docs/status.md) is the one-page current state: what the
house runs, what was verified on hardware, and what is open. Every open item
is an [issue](https://github.com/corytron/c4-xbox-driver/issues); what each
release changed is in the [changelog](CHANGELOG.md).

### What you need

The [manual](docs/driver-manual.md), "What you need", has the details.

- A Control4 controller on **OS 3.4.1 or newer**, and Composer Pro (the
  driver declares 3.4.1: the remote and the sign-in need the lua-openssl
  library that controllers carry from that version). Tested on OS 3.4.3 with
  Composer Pro 3.4.2; OS 4.x has not been tried.
- An **Xbox Series X** on the same network as the controller, preferably
  on Ethernet. No fixed address is needed: the driver finds the console on
  the network (broadcast and SSDP) and follows it when the router hands it
  a new address. Other Xbox models have not been tried.
- On the console, **Power mode: Sleep** (Settings › General › Power
  options), not Energy-saving: in Energy-saving the console does not listen
  on the network at all, so the room cannot follow it and nothing can wake
  it.
- On the console, **Remote features** enabled (Settings › Devices &
  connections › Remote features).
- The console's **Live ID**, 16 characters starting with F: on the console,
  Settings › System › Console info, the line **XBOX network device ID**.
- Only for power on and off from Control4: internet access from the
  controller, the Microsoft account that owns the console, and an Azure app
  registration of your own (each installation its own; never a shared one).
  Registering is free, but most Hotmail and Outlook.com accounts first need a
  **free Azure account, whose signup asks for a credit card** to verify you
  (it is not charged). The manual walks through it.

### Limits

- One device per console, acting on the room it is installed in.
- Turning the console on and off needs the Xbox Live sign-in: the console
  in Sleep does not answer the published local wake packet, and nothing
  local turns it off. Microsoft publishes no contract for the service the
  commands go through, and it could change.
- Finding and following the console needs broadcast and multicast between
  the controller and the console (one network, no Wi-Fi client
  isolation); without them, type IP Address and reserve it in your router.
  A console that changes address while asleep is found when it wakes, and
  the room follows it up to about 20 seconds late, once.
- The media-player remote of the Control4 app has no Guide button, and its
  labels are Control4's (Menu, Info, Eject), not the Xbox's.
- No volume, no app launching, no now-playing: the room's volume goes to
  the receiver or display as before.
- Skip forward and back take the same path as play, pause and scan but were
  not pressed separately on hardware.
- A personal project, offered as is: there is no support obligation, and
  your Control4 dealer may not support third-party drivers. Try it on a test
  system first and keep a Composer backup.

## Download

The releases are on the
[Releases page](https://github.com/corytron/c4-xbox-driver/releases). The
newest release, marked **Latest**, is the one to install; there is none
yet. Prereleases for testers (below) may come before a version.

### What a release contains

Releases are numbered `X.Y`, tagged `vX.Y` and named; each release's notes
open with what its name means. Every release is built and attached by the
repository's Release workflow
([`release.yml`](.github/workflows/release.yml)) from `main`, never by hand,
and carries the driver and four more files:

- `xbox_series_x.c4z`: the driver.
- `SHA256SUMS.txt`: the package's checksum.
- `manifest.json`: what was built: `tag` and `version`, `build`, `commit`,
  `built_at`, `dev` (`false` in a release), and the package's `sha256` and
  size.
- `attestations.sigstore.json`: the Sigstore bundle of the build provenance
  the Release workflow signed for the package.
- `xbox-drivers.intoto.jsonl`: the same provenance as in-toto JSON lines.

The **build number** is the integer the driver shows as **Driver Version**
in Composer once installed (Control4 needs an integer there); the release
notes and `manifest.json` name it. A version can be published again as a
newer build: the Release workflow then moves the tag `vX.Y` and replaces the
files, and Driver Version tells the builds apart.

### Verify a download

In the folder that holds the downloaded files, with GitHub CLI 2.102.0 or
newer:

```sh
sha256sum -c SHA256SUMS.txt
gh attestation verify xbox_series_x.c4z --repo corytron/c4-xbox-driver \
  --signer-workflow corytron/c4-xbox-driver/.github/workflows/release.yml
```

The first command checks the file against its checksum; the second confirms
that the package was built and signed by this repository's Release workflow,
and fails otherwise. Add `--source-digest` with the `commit` from
`manifest.json` to confirm the commit as well, or
`--bundle attestations.sigstore.json` to check against the attached bundle
instead of the copy on GitHub. Older GitHub CLI versions match
`--signer-workflow` only as a prefix (advisory GHSA-wjmr-j3rp-mh2g). A
package that fails either check was not built by the Release workflow: do
not install it, and report it ([SECURITY.md](SECURITY.md)).

### Prereleases

Prereleases for testers (`X.Y-beta.N`) are on the same Releases page,
marked **Pre-release**, and come before the version they test. They are
never **Latest** and their tags never move. Their notes say how to install
one, how to go back, and how to report with the
[Beta feedback form](https://github.com/corytron/c4-xbox-driver/issues/new?template=beta-feedback.yml).

## Install in Composer Pro

The driver's **Documentation** tab in Composer is the owner's manual (its
source is [`docs/driver-manual.md`](docs/driver-manual.md)); its Setup
section has every step. In short:

1. Install the package through **Driver > Add or Update Driver or
   Agent...**.
2. Add **Series X Media Source (community)** in the room the Xbox feeds
   (Items pane, Search). Connect its **HDMI Out** and **HDMI Audio Out** to
   the input of the receiver or display the Xbox is plugged into, so the
   room has it as a media source.
3. Turn the console on. Within a few seconds the driver fills **Live ID**
   and **IP Address** itself and **Console Search** says what it found. With
   more than one Xbox in the house it fills nothing and lists them: type
   this room's Live ID and the driver finds its address. **Power State**
   then reads On or Asleep.
4. **File > Refresh Navigators**, so touch screens and the Control4 app
   show the Xbox and its remote.
5. Optional: sign in to Xbox Live for power on and off
   ([below](#cloud-power-and-sign-in)).

### Updating

An update goes **in place** onto the existing device through the same
**Add or Update Driver or Agent...** menu. **Never delete and re-add the
device:** its Xbox Live sign-in, its settings and every connection and
programming line that names it go with it. After every update, run
**File > Refresh Navigators**: the Navigators read the remote's buttons only
then.

If Composer asks **Restart Director?**, the new build changes the driver's
capabilities. Answer Yes, then **reboot the controller from System Manager**
(Tools > System Manager): the new code loads only with the reboot, and until
then the device keeps the old Driver Version. The release notes say when a
release needs this. Builds that change only Lua or connections take effect
at once.

## Configure

Every property on the device's **Properties** tab. Click the row's Set
button after changing one; the read-only rows are the driver's.

| Property | What it is |
| --- | --- |
| **Driver Version** | The build number (an integer; a development build ends in `-dev`). Read-only. |
| **Client ID** | The Application (client) ID of your own Azure app registration. Needed only for the Xbox Live sign-in; a client id is not a secret, but it is yours. |
| **Live ID** | The console's 16-character Live ID. Filled by the driver when exactly one console answers; once set, never changed by the driver. The driver believes only a console that answers with this id. |
| **IP Address** | The console's address. Filled and kept current by the driver: when the console answers from another address with the same Live ID, the driver moves there. |
| **Console Search** | What the driver's last search for the console found, and when. Read-only. |
| **Console Name** | The console's name in your Microsoft account, once signed in. Read-only. |
| **Power State** | On, Asleep or Unknown, read from the console itself. Unknown means no check was possible (no address, no connection) or a different console answered at that address. Read-only. |
| **Last Command** | What the last power command did, or why it was not sent (sign-in needed, Remote features off, console in a system update, cloud unreachable). Read-only. |
| **Consoles In Account** | The Live IDs of the consoles in the signed-in account, to help you find yours. Read-only. |
| **Sign-in Status** | Not signed in, Waiting for code, Signed in as your gamertag, or Sign-in needed with the reason. Read-only. |
| **Sign-in Code** | The code to type on Microsoft's sign-in page; shown only while a sign-in waits. Read-only. |
| **Sign-in URL** | The page to open on a phone or computer; shown only while a sign-in waits. Read-only. |
| **Sign-in Expires** | When the sign-in would lapse if unused; the driver renews it every week. Read-only. |
| **Room Follows Console** | On (default): a wake turns the room on to the Xbox, a sleep turns it off. Off: the room is left alone; events and Power State stay. |
| **Switch From Another Source** | Yes (default): a wake also switches a room that is on another source to the Xbox. No: only a room that is off is turned on. |
| **Room Off Delay (s)** | Seconds between the console falling asleep and the room turning off, 0 to 300 (default 2). |
| **Last Room Action** | What the driver last did to the room, or why it did nothing. Read-only. |
| **Remote** | On (default): Navigator buttons go to the console. Off: none are sent and no session is opened. |
| **Remote Idle Close (s)** | Seconds without a button after which the session to the console closes, 10 to 600 (default 60). The next button opens it again. |
| **Remote Status** | Off, Connecting, Connected, Idle, Closed with a reason, or Unavailable with a reason. Read-only. |
| **Debug Mode** | Off (default) or On: On writes the driver's steps to the device's Lua tab. Turn it off again afterwards. |

The **Actions** tab has **Start Xbox Live Sign-in**, **Sign Out**, **Power
On Console**, **Power Off Console** and **Read Console State** (asks Xbox
Live for the console's state and refreshes Console Name and Consoles In
Account).

## Use it

### The Navigator buttons

The media-player remote on touch screens, the Control4 app and the remote
control send these to the console. Refresh Navigators after installing or
updating, or the remote may show no buttons.

| Navigator button | On the Xbox |
| --- | --- |
| Up, Down, Left, Right | D-pad |
| Select | A |
| Cancel (Back) | B |
| Menu | The Xbox button (opens the guide) |
| Info | The three-line menu button |
| Eject | The two-square View button |
| Page Up, Page Down | The left and right bumpers |
| Red, Green, Yellow, Blue | B, A, Y, X (the controller's buttons by colour) |
| Play, Pause, Stop | Media commands to the app that is playing or in front |
| Skip forward, Skip back, Scan forward, Scan back, Record | Media commands, as above |

The first button after a quiet spell opens the session and goes out about a
second later (the console drops a button sent sooner); the next ones go at
once. After **Remote Idle Close** seconds without a button, and when the
console sleeps, the session closes. Nothing is sent to a sleeping console.
The media commands were checked with a video app (Plex); an app that does
not take media commands ignores them.

### Room follow

- **A hand wake.** Someone presses the Xbox button. The driver sees the
  console answer, fires **Xbox Woke** and turns the room on with the Xbox as
  its source (switching from another source when **Switch From Another
  Source** is Yes), then fires **Turned Room On**.
- **A sleep.** The console goes to sleep. After two silent checks the
  driver fires **Xbox Slept**, waits **Room Off Delay**, and turns the room
  off only if the Xbox is still its source; then **Turned Room Off**.
- **A wake that does not happen.** A room selects the Xbox, but Xbox Live
  cannot pass the wake to the console. The room switches anyway, since
  Control4 does that itself; the driver tries twice more, then fires **Xbox
  Did Not Wake**, and Last Command says to wake it with the controller.
  With Room Follows Console On, the room is then turned back off after Room
  Off Delay, never left on with no picture; a controller wake meanwhile keeps
  it on, and turning the room off and on again simply tries again.
- **What it holds back.** No room-on within 20 seconds after a person
  turned the room off or moved it away from the Xbox; no room change for a
  wake that Control4 itself asked for; at most 6 automatic room commands in
  2 minutes; and the first reading after a start or an update is never
  acted on. The console's overnight update wakes are silent on the
  network, so the room does not come on at night. **Last Room Action** says
  which rule applied.
- **Which room.** The room the device is installed in, and only that one.

### Cloud power and sign-in

Waking the console and putting it to sleep from Control4 go through
Microsoft's Xbox Live service, the same route the Xbox phone app uses: on
this console the local wake packet does nothing, and there is no local
off. Everything else stays on your network and works without it.

1. Register your own app in the Azure portal (portal.azure.com, Microsoft
   Entra ID › App registrations › New registration): account type
   **Personal Microsoft accounts only**, no redirect address; then under
   Authentication set **Allow public client flows** to Yes and Save. Copy
   the **Application (client) ID** (not the tenant or object ID) into
   **Client ID**. If the portal says your account has no access or that
   registrations outside a directory are not supported, which is usual for
   Hotmail and Outlook.com accounts, first sign up for a **free Azure
   account** with the same Microsoft account: the signup asks for a credit
   card to verify you and does not charge it. Every installation registers
   its own app; the driver ships none, and one must not be shared.
2. Run **Start Xbox Live Sign-in**. **Sign-in Code** and **Sign-in URL**
   appear.
3. On a phone or computer, open the URL, type the code and sign in with the
   Microsoft account that owns the console (the console must have Remote
   features on). **Then accept the "Allow this app to access your info?"
   page.** Without that, nothing happens: Sign-in Status stays *Waiting for
   code* with no error until the code expires.
4. **Sign-in Status** reads *Signed in as* your gamertag, **Console Name**
   fills in, and **Consoles In Account** lists the Live IDs of your
   consoles.

From then on, a room that selects the Xbox wakes it, and a Room Off puts it
to sleep about 3 seconds later unless another room still has it selected.
**Power Off Console** skips that room count. Before an off the driver reads
the console's state: an asleep console is left alone, and one in a system
update is not turned off. A command that cannot be sent within a minute is
dropped rather than sent late. Each step shows in **Last Command**.

The sign-in is kept on the controller, encrypted, and survives updates and
restarts. Microsoft ends an unused sign-in after 90 days, so the driver
renews it once a week; a password change can end it sooner, and **Sign-in
Status** then reads *Sign-in needed*. **Sign Out** deletes it.

## Privacy

What leaves your network, and when:

- **Not signed in** (the default): nothing. The driver talks only to the
  console on UDP port 5050, for discovery and, while the remote is in use,
  for the encrypted SmartGlass session. To find the console it also sends
  a DIAL search (SSDP, UDP 1900 multicast) and SmartGlass discovery as a
  LAN broadcast; both stay on your network.
- **Signed in:** HTTPS calls to Microsoft only, to
  `login.microsoftonline.com` (the sign-in and the weekly token renewal),
  `user.auth.xboxlive.com` and `xsts.auth.xboxlive.com` (Xbox Live tokens)
  and `xccs.xboxlive.com` (the console list and the WakeUp and TurnOff
  commands, which carry the console's Live ID). They happen at sign-in,
  once a week, on **Read Console State**, and for each power command; the
  console's awake and asleep state never comes from them. Microsoft sees
  them as your account using its Xbox Live service.

The driver sends nothing to the author, to GitHub or anywhere else, and has
no update check. Tokens stay in the controller's encrypted store and never
appear in a property or the Lua output. [SECURITY.md](SECURITY.md) has the
details, including what the anonymous remote session means: anyone on your
network can open one to a console with Remote features on, as the driver
does.

## Documentation

- **In Composer.** The device's Documentation tab is the full owner's
  manual, rendered from [`docs/driver-manual.md`](docs/driver-manual.md) by
  the build; it ends with the full list of releases.
- **[`CHANGELOG.md`](CHANGELOG.md)**: every release and what it changed.
- **[`docs/status.md`](docs/status.md)**: what runs and what is open.
- **[`docs/`](docs/README.md)**: the design notes behind the driver: power,
  sign-in and the hardware test log
  ([`docs/power-design.md`](docs/power-design.md)), the local remote
  ([`docs/remote-plan.md`](docs/remote-plan.md)), the Control4 AV
  guidelines it follows ([`docs/c4-av-guidelines.md`](docs/c4-av-guidelines.md)),
  the corner cases on the Xbox and the Control4 side, and the research on
  SmartGlass and Xbox Live.
- **For releases and installs:**
  [`docs/release-checklist.md`](docs/release-checklist.md) and the Composer
  checklist [`docs/composer-checklist.md`](docs/composer-checklist.md).

## Help and security

### Troubleshooting

The manual's Troubleshooting table goes through every symptom. The usual
ones:

- **Power State stays Unknown:** read **Console Search**. "No console
  answered" with the console on means broadcast and multicast do not reach
  it (separate VLANs, Wi-Fi client isolation): put both on one network, or
  type IP Address and reserve it in your router. Unknown also means a
  different console answered at that address.
- **Power State says Asleep while the console is on:** the console is in
  Energy-saving mode, unplugged or off the network; set its power mode to
  Sleep.
- **The room does not follow:** Room Follows Console is On, the device is
  in the room you expect, and **Last Room Action** says why it held back.
- **Navigator buttons do nothing:** Remote is On, Power State is On, and
  **Remote Status** says what the session is doing; the first button takes
  about a second.
- **The Control4 app's remote shows no buttons after an update:** File >
  Refresh Navigators, then close and reopen the app.
- **Power On or Power Off does nothing:** **Sign-in Status**, then **Last
  Command**, which names the reason.

Questions go to
[Discussions](https://github.com/corytron/c4-xbox-driver/discussions).

### Reporting a problem

Open an issue with the
[bug report form](https://github.com/corytron/c4-xbox-driver/issues/new?template=bug_report.yml),
or the [Beta feedback form](https://github.com/corytron/c4-xbox-driver/issues/new?template=beta-feedback.yml)
for a prerelease. They ask for the **Driver Version**, the Control4 OS
version, the console's model and OS version, how it is set up, the texts of
**Power State**, **Remote Status**, **Last Command**, **Last Room Action**
and **Sign-in Status**, and the relevant lines of the Lua output (the
device's Lua tab in Composer; **Debug Mode** On if asked, and Off again
afterwards). Replace your LAN addresses and the console's Live ID with
placeholders ([CONTRIBUTING.md](CONTRIBUTING.md) lists them), and never
paste a sign-in code, a token or your client id.

### Security

Report anything security-sensitive privately, never in a public issue:
[`SECURITY.md`](SECURITY.md) says how, what counts and what is checked
automatically.

## Contributing

Bug reports and pull requests are welcome;
[CONTRIBUTING.md](CONTRIBUTING.md) says what a contribution has to respect,
lists the checks, and has the pull request checklist. Everyone taking part
follows the [code of conduct](CODE_OF_CONDUCT.md).

### Build from source

[`tools/build.sh`](tools/build.sh) packages the driver with Snap One's
public driver packager, which you clone yourself (nothing of Snap One's is
vendored here):

```sh
git clone https://github.com/snap-one/drivers-driverpackager ~/c4-tools/drivers-driverpackager
tools/build.sh          # -> build/xbox_series_x.c4z and build/manifest.json
tools/build.sh --dev    # development build: dev loop, Lua command window, the dev key; never install or share it as production
```

It needs bash, a full clone of this repository (the build number is the
commit count, so a shallow clone stamps the wrong one), Python 3 and `lxml`,
which the packager imports (`python3-lxml` on Debian and Ubuntu); set
`DP3=/path/to/dp3/driverpackager.py` if the packager lives elsewhere. CI and
the Release workflow fetch the packager at commit
`16eef8beb70303606f066524cda516b2aa7ce38d`. The package carries the
`LICENSE` and `NOTICE` files. A release build leaves out the development
modules and the `DEV-ONLY` parts of `driver.xml`, and `tools/build.sh`
refuses to package one that still has them.

Lint and tests run on Lua 5.1 with `luacheck`, `busted`, `dkjson` and
lua-openssl 0.8.5 from luarocks (the versions CI pins are in
[`.github/workflows/ci.yml`](.github/workflows/ci.yml)); the specs run the
driver against a fake DriverWorks runtime and check the SmartGlass layer
against vectors made with the reference library. A fake console
([`tools/fake_xbox/`](tools/fake_xbox/README.md)), built on that library on
Python 3.9, answers SmartGlass the way the real console was measured to, and
its tests run the driver's own remote Lua against it over UDP; a separate
simulation with parity tests mirrors the power and sign-in logic.
[`tools/check.sh`](tools/check.sh) runs every check CI runs, on every core;
[CONTRIBUTING.md](CONTRIBUTING.md#checks) lists them and how to install
their tools.

### Repository layout

```
src/xbox_series_x/  the driver: driver.lua, driver.xml, xbox/ (its modules: presence and the
                    monitor (awake or asleep), room (room follow), sg (the SmartGlass protocol
                    layer) and remote (the session), auth, power and http (Xbox Live)), common/
                    (the author's shared Lua modules; devloop for development builds only),
                    www/ (the Documentation tab, the icons)
tests/              busted specs (spec/), the fake DriverWorks runtime (helpers/), the
                    SmartGlass reference vectors with fixed test keys (fixtures/)
tools/              build.sh; check.sh (every check, as CI runs it) and setup-checks.sh (its
                    tools, the Python ones hash-pinned in requirements-checks.txt); parallel.py;
                    lua_limits.py; deploy.py (the house: release download and verification, the
                    deployment record, the brief) and serve_install.py; changelog.py;
                    check_links.py and check_doc_tabs.py; the dev loop (devserver.py,
                    devctl.py); the GitHub tooling (labels_sync.py, code_scanning_issue.py,
                    gh-discussion.py); the unit tests of the Python tools in tests/; the Windows
                    session's Composer automation (composer/, collect.py); the fake console
                    (fake_xbox/); the research tools of the power and remote work (discover.py,
                    probe.py, watch_signals.py, wake.py, signin.py, command.py, sg_*.py,
                    controller_probe_sg.lua, sg_lua_remote.lua); make_icons.py
deploy/             house.yaml: the desired state of the author's house
docs/               status, the manual's source, the contracts, edge cases, research, process
                    notes (see docs/README.md)
.github/            the workflows (CI, Release, labels, Scorecard, code scanning triage,
                    Dependabot auto-merge), the labels, the release-note templates, the release
                    names and their meanings, the fake console's hash-pinned Python packages,
                    Dependabot's settings, the issue and pull request templates, CODEOWNERS
```

At the top level: [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE),
[`CHANGELOG.md`](CHANGELOG.md), [`CONTRIBUTING.md`](CONTRIBUTING.md),
[`SECURITY.md`](SECURITY.md), [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md),
[`CLAUDE.md`](CLAUDE.md) (the working rules of the AI sessions that build
and test the driver) and the settings of luacheck (`.luacheckrc`), busted
(`.busted`), ruff (`ruff.toml`) and gitleaks (`.gitleaks.toml`).

### How a change reaches the house

The author's house is the one installation, and it is run from the
repository ([`docs/cicd-gitops-design.md`](docs/cicd-gitops-design.md)):

1. A change is a pull request that closes an issue. Four checks must pass
   before it can merge: *Lint and test (Lua 5.1)*, *Build the .c4z
   packages*, *Tooling checks (shell, Python, XML, workflows)* and *Secrets
   and private data*; the branch must be up to date with `main` and every
   review conversation resolved. `main` takes nothing else, and the rule
   binds the maintainer too. A fifth job runs the fake console's tests and
   is not required.
2. A release or prerelease is cut from `main` by the Release workflow
   (Actions ▸ Release ▸ Run workflow ▸ version, or a pushed tag on a commit
   of `main`): it lints, tests, builds, writes the notes from
   `CHANGELOG.md`, and attaches the package, the checksum, the manifest and
   the attestations described above.
3. [`deploy/house.yaml`](deploy/house.yaml) says which release and build the
   house should run (`release: none` until the first release is installed).
   Changing it is a pull request of its own.
4. The `house` environment on the repository's
   [Environments page](https://github.com/corytron/c4-xbox-driver/deployments/house)
   records what was actually installed; `tools/deploy.py` compares the two
   and keeps one issue labelled `deploy` open while they differ.
5. `python3 tools/deploy.py start` downloads the release, verifies the
   checksum, the manifest and the attestations, records the deployment and
   writes a brief; the author's Windows Composer session installs the
   package from the GitHub release URL through *Add or Update Driver or
   Agent...* (the controller has no install API, so this click is never
   automatic); `python3 tools/deploy.py done` records the result, which
   closes the issue.

What the house runs is therefore read off the Environments page, not off
this file. The release steps are in
[`docs/release-checklist.md`](docs/release-checklist.md), the Composer
steps in [`docs/composer-checklist.md`](docs/composer-checklist.md).

## License, trademarks and provenance

Licensed under the **Apache License, Version 2.0**; see [`LICENSE`](LICENSE)
and [`NOTICE`](NOTICE). The software is provided "AS IS", without warranties
or conditions of any kind. It turns rooms on and off and, when signed in,
wakes an Xbox or puts it to sleep through a Control4 controller; try it on a
test system first, keep a Composer backup, and understand that your dealer
may not support third-party drivers.

Xbox, Xbox Series X and Xbox Live are trademarks of the Microsoft group of
companies. Control4, Composer and DriverWorks are trademarks of Snap One,
LLC. This project is not affiliated with, endorsed by or supported by
Microsoft or Snap One; "for Xbox Series X" describes compatibility and
nothing more, and no logo of Microsoft, Xbox or Snap One is used. The
driver's icon is the project's own drawing.

How the driver speaks SmartGlass was learned by reading
[xbox-smartglass-core-python](https://github.com/OpenXbox/xbox-smartglass-core-python)
by OpenXbox (MIT License, Copyright (c) 2020 OpenXbox), cited in the design
notes, including the capture of the official app in its test data, and by
observing the author's own console. No code of the library is copied here:
the driver's Lua is this project's own, and [`NOTICE`](NOTICE) credits the
library, which runs only on the development machine and in one CI job (the
test vectors and the fake console). The session uses published standards:
ECDH on P-256, AES-128-CBC and HMAC-SHA256. The Xbox Live calls follow
Microsoft's published device-code sign-in (Microsoft Learn) and the shapes
the open-source Xbox libraries send, cited in
[`docs/power-design.md`](docs/power-design.md); your use of Xbox Live is
subject to Microsoft's terms. Nothing of Microsoft's (documents or software)
is included. Composer Pro and DriverWorks are licensed by Snap One to
Control4 dealers; the driver is written against Snap One's DriverWorks
documentation as published on GitHub, and nothing from Snap One's SDK
repositories (code, libraries or documentation text) is included here. The
shared modules in `src/xbox_series_x/common/` are the author's own, shared
with his other Control4 drivers under the same license.

Written by Cory Fair with AI pair-programming (Anthropic's Claude, through
Claude Code; see the `Co-Authored-By` trailers in the history). The
copyright is Cory Fair's.
