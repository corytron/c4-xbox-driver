# Scaffold contract (#1)

Status: contract, 2026-12-09, issue #1, branch `feature/scaffold-1`. The one text every agent of this port builds against.

The repository `corytron/c4-xbox-driver` went public on 2026-12-09 with a short README, LICENSE and NOTICE only. The owner wants it at the standard of the other driver repositories, **with the Hue driver as the reference** (`corytron/c4-hue-driver`, `~/projects/c4-hue-driver`, `main`). The newest port of that kit is the Apple TV companion (`corytron/c4-appletv-companion`, `~/projects/c4-appletv-companion`, read at commit `4f065da`), which recorded its own port in its `docs/scaffold-design.md`. **Apple TV is the source of this port; Hue decides any question of quality or completeness Apple TV leaves open.** Below, "ATV" means that checkout at that commit and "Hue" means the Hue checkout at `main`. Read both read-only; never edit them.

**Adapt, never copy blindly.** Every ATV- or Apple-specific name, feature, number, port, history line and placeholder goes. Every rule, check and safeguard stays unless this contract says otherwise. Apple-specific pieces (`tools/proto/`, pyatv, `src/appletv_companion/atv/`, Companion and AirPlay specs, `tools/gpu/` roomsim glue) are **not** ported. Each ported file's header comment or docstring names its upstream (`Ported from corytron/c4-appletv-companion@4f065da <path>`) wherever the format allows comments.

**This is not a skeleton.** Unlike ATV's port, the driver already exists, runs on the owner's controller (build 59) and every behaviour in it was verified on hardware (`docs/power-design.md` §13 to §13f). **Driver behaviour must not change.** The only driver-side additions are the dev-loop hook (in `--dev` builds only), the Documentation tab and whatever luacheck requires (style only, no logic change). Every existing spec keeps passing.

## 1. The driver, in short (what the docs describe)

"Series X Media Source (community)", one package `build/xbox_series_x.c4z` from `src/xbox_series_x/`, proxy `media_player` (binding 5001), minimum OS 3.3.0, uses lua-openssl (`require 'openssl'`, OS 3.4.1+ on the house controller). What it does, all verified on the house (2026-12-08/09):
- **Awake / asleep from the console itself**: SmartGlass discovery (0xDD00/0xDD01) on UDP 5050, unicast to the IP Address property, through UDP binding 6001. No cloud for state. Power State: On / Asleep / Unknown, following the monitor.
- **Room follows the console** (Room Follows Console, Switch From Another Source, Room Off Delay): a hand wake turns the room on to the Xbox; a sleep turns the room off if it is still on the Xbox. The asleep console never answers discovery, overnight update wakes included (power-design §13e).
- **Local remote** (Remote, Remote Idle Close, Remote Status): an anonymous SmartGlass session (ECDH P-256, AES-128-CBC, HMAC-SHA256) opened on the first key, the four official channels only (never SystemBroadcast), 1 s settle before the first key, 3 s heartbeat, closed after Remote Idle Close s and when the console sleeps. Navigator buttons: D-pad, Select = A, Cancel = B, Menu = Xbox button, Info = three-line menu, Eject = View (two squares), colour row red B / green A / yellow Y / blue X, transport buttons as SmartGlass media commands to the playing or focused app (play, pause, stop, skip, scan, record).
- **Cloud power (optional)**: Xbox Live device-code sign-in (Start Xbox Live Sign-in, Sign-in Code/URL/Expires/Status, Sign Out), then WakeUp/TurnOff through xccs; tokens persist on the controller, refresh tokens rotate. Power On/Off Console and Read Console State actions; events Xbox Woke, Xbox Slept, Turned Room On, Turned Room Off.
- **Known limits**: the iPhone media-player remote has no Guide button and fixed labels; `<transports>` must never be declared (it blanks the iPhone remote, §13f); a Navigator refresh is needed after any button change; skip forward/back were not separately pressed on hardware (owner waived).

Process facts: verification ran through the owner's Windows Composer peer and the VM tools in `tools/`; the GPU simulation lives outside this repo (`~/projects/gpu-toolkit`, xboxsim and xboxremote) and is mentioned only as "a separate simulation with parity tests", never by path.

## 2. Names and numbers

| What | Value |
| --- | --- |
| Repository | `corytron/c4-xbox-driver`, public; project board **8** "Xbox driver" |
| Local checkout | `~/projects/c4-xbox-driver` |
| Driver directory, package | `src/xbox_series_x/` → `build/xbox_series_x.c4z` |
| Driver name in Composer | "Series X Media Source (community)" (unchanged; the device in the house must update in place) |
| Lua module prefixes | `common.` (shared, the owner's own code) and `xbox.` (this driver, `src/xbox_series_x/xbox/`) |
| Dev key | `~/.config/c4-xbox-driver/devkey`; environment override `C4_XBOX_DEVKEY_FILE`; HMAC domain `c4-xbox-devloop/1` |
| Dev server (`tools/devserver.py`) | port **8086** |
| Install server (`tools/serve_install.py`) | port **8102** |
| Screenshot receiver (`tools/collect.py`) | port **8103** |
| Windows-session folder | `C:\c4-xbox\` (`drivers\<tag>\`, `shots\`) |
| CI artifact | `xbox-drivers-build-<run>` |
| Label replacing ATV's `apple-api` | `xbox-api`: "Xbox protocols (SmartGlass, Xbox Live)" |
| Codenames | `.github/codenames.json` and `.github/codename-notes.json` stay `{}`; the coordinator fills them before 1.0 |
| Deploy desired state | `deploy/house.yaml` with `release: none` |

Ports in use by sibling projects, never to be reused: 8080 to 8085, 8090, 8092 to 8099, 8101.

## 3. Placeholders and private data (the repository is public)

| Real thing | Placeholder |
| --- | --- |
| Console address | `10.0.2.160` (a second console `10.0.2.161`) |
| Controller | `10.0.2.10` |
| VM, Windows VM | `192.0.2.7`, `192.0.2.8` |
| Console Live ID | `FD00112233445566` |
| Console UUID | `DE305D54-75B4-431B-ADB2-EB6B9E546014` (the reference library's sample) |
| Azure client id | `00000000-0000-0000-0000-000000000000` |
| Tokens, device codes, user hash | `TEST-TOKEN-NOT-REAL`, `TESTCODE`, `UHS` |
| Control4 device ids | this driver 9010, its proxy 9011, room 9100 |
| Room names | "Room A", "Room B" |

ATV's private-data rules in `.gitleaks.toml`, `deploy.py` and `gh-discussion.py` are kept with these placeholders in their allowlists. Add rules: `xbox-live-id` (a 16-hex id beginning `F` in a Live ID / liveid / console id context that is not the placeholder), `xbox-token` (an `XBL3.0 x=` header with a real-looking token, a `M.C`-style refresh token, a JWT). `local/` stays gitignored, and the `secrets` check fails if git tracks anything there. The three fixed test keys already allowlisted in `.gitleaksignore` (reference vectors) stay allowed.

## 4. Checks and CI

`tools/check.sh [--strict] [--only <name>...]` runs ATV's checks in ATV's order, plus one job **`fake`**: `tools/fake_xbox/` pytest (it needs the reference library; CI installs `xbox-smartglass-core==1.3.0` on Python 3.9 in that job only, and `check.sh` skips it with a notice when the venv `local/sgvenv` is absent). The required CI jobs keep ATV's names exactly; `fake` is an extra, non-required job. Python under `tools/` is linted by ruff, including `tools/fake_xbox/`; imports of `xbox.sg` are third-party and the other checks must not require them.

## 5. The driver additions

`src/xbox_series_x/driver.lua` gains, like ATV: the dev-loop hook (`common.devloop`, only in `--dev` builds) and nothing else. `driver.xml` gains the Documentation tab (`www/documentation.html`, generated by `tools/build.sh` from Markdown the way ATV does it, with the changelog at its bottom) and keeps every property, action, event, capability and binding as it is. No `<transports>`. Version stays the commit count; `--dev` builds show `<build>-dev`.

## 6. Ownership (one writer per file)

| Agent | Owns |
| --- | --- |
| A, repo and GitHub | `LICENSE`, `NOTICE`, `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `ruff.toml`, `.gitleaks.toml`, `.gitleaksignore`, `.gitignore`, `deploy/house.yaml`, everything under `.github/` |
| B, tooling | everything under `tools/` **except** the existing research tools (`command.py`, `controller_probe_sg.lua`, `discover.py`, `make_icons.py`, `probe.py`, `sg_*.py`, `sg_lua_remote.lua`, `signin.py`, `wake.py`, `watch_signals.py`, `fake_xbox/`), which only get lint fixes and a header line; plus `tools/tests/` |
| C, driver and Lua | `.busted`, `.luacheckrc`, `src/`, `tests/` |
| D, documents | `docs/` **except** `power-design.md`, `remote-plan.md`, `remote-contract.md`, `scaffold-design.md`, `research/`, `reviews/` (the coordinator's, read-only to D); the process documents ported from ATV (`cicd-gitops-design.md`, `changelog-design.md`, `prerelease-design.md`, `release-checklist.md`, `dev-loop.md`, `composer-remote.md`, `composer-checklist.md`), a `docs/c4-av-guidelines.md` (ATV's, adapted to a media source that switches rooms and sends navigation), `docs/edge-cases-xbox.md` and `docs/edge-cases-control4.md` (from what power-design and the reviews already record, not new research), the dealer manual source for the Documentation tab (`docs/driver-manual.md`), `docs/README.md`, `docs/status.md` |
| Coordinator | `CLAUDE.md`, this contract, the coordinator's docs above, integration, commits |

No agent runs `git`. Others are editing the rest of the checkout at the same time.

## 7. Done

`tools/setup-checks.sh` (once), then `tools/check.sh --strict` passes, `tools/build.sh` and `tools/build.sh --dev` each produce `build/xbox_series_x.c4z`, every existing spec and fake-console test passes, and `python3 tools/check_links.py --unlinked` lists nothing a visitor needs. Then the coordinator commits, opens the PR, turns on branch protection with the required checks, Discussions, CodeQL default setup and the Scorecard workflow, syncs the labels, sets the repository topics, and cuts 1.0 by `docs/release-checklist.md`.
