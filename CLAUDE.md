# Control4 ⇄ Xbox Series X driver
@~/projects/.c4-shared/CLAUDE.md

Control4 DriverWorks driver "Series X Media Source (community)" for an Xbox Series X: awake/asleep from the console itself on the LAN (SmartGlass discovery), the room following the console's own wake and sleep, a local SmartGlass remote for every Navigator button (navigation, Xbox button, A/B/X/Y, media commands) and optional power on/off through Xbox Live. Free, open source (Apache-2.0, public `corytron/c4-xbox-driver`). Devops kit ported from the Hue project (`~/projects/c4-hue-driver`, the reference for what this file leaves open) via the Apple TV port; `docs/scaffold-design.md` records how.

## Rules specific to this repo
- Standing approval: act and report. Ask only for a real design choice or something needing Cory's hands (a press on the controller or the iPhone remote, a look at the TV, a controller reboot).
- This driver acts on its own (turns rooms on and off, opens SmartGlass sessions): edge cases first (`docs/edge-cases-*.md`). A session must never keep the console from its own idle sleep (Remote Idle Close).
- **SmartGlass: reference first.** Behaviour questions are answered from xbox-smartglass-core-python (code, tests, its official-app capture in `local/sgcore-master/tests/data/`) before any guess or hardware test; note where the library is wrong (it is archived). Never invent SmartGlass messages. The library runs only on this VM (`local/sgvenv`, Python 3.9) and in the CI `fake` job, never in the driver.
- **Protocol rules measured on the console** (power-design §13c-§13f): only the four official channels, never SystemBroadcast; one ConnectRequest per attempt; 1 s settle before the first key; keys as button then Clear 0.1 s later, timestamp 0, no ack; Disconnect AppClose on close; media commands to the playing or focused title. `<transports>` is never declared (it blanks the iPhone remote).
- **Control4 AV guidelines**: checklist `docs/c4-av-guidelines.md`; departures written with reason.
- **Every driver change is mirrored in the simulation** (gpu-toolkit `xboxsim`, `xboxremote`: parity run, then 10^7 trials) in the same sitting. The simulation is named in public text only as "a separate simulation with parity tests".
- No long test waits (about a minute at most). Hands-on tests: one ask, say what to watch first, wait for the answer, next. Every install of a button-related change ends with File > Refresh Navigators before Cory tests.
- Private data (public repo): no LAN addresses, Live IDs, console UUIDs or certificates, Xbox Live tokens, device codes, user hashes, C4 device ids, room or project names in any tracked file, issue, PR, commit or Discussion. Placeholders in `docs/scaffold-design.md` §3. Tokens, captures and notes in `local/` (gitignored; the `secrets` check fails if tracked). A leak in a PR stays in history: the 2026-12-09 scrub needed a force-push.
- Composer files on the Windows VM live in `C:\c4-xbox\`. Controller OS 3.4.x (lua-openssl from 3.4.1), must also work on 4.x.

## Commands
- `tools/setup-checks.sh` once, then `tools/check.sh` before every commit (CI's jobs; `--strict`, `--only <name>...`; `fake` needs `local/sgvenv`). Alone: `luacheck src tests tools`, `busted tests`, `local/sgvenv/bin/python -m pytest tools/fake_xbox -q`.
- `tools/build.sh` → `build/xbox_series_x.c4z`; `--dev` adds the dev loop (never production, never hand out).
- Dev loop: `tools/devserver.py` (8086), `tools/devctl.py`, `docs/dev-loop.md`. Key `~/.config/c4-xbox-driver/devkey`: never print or commit.
- VM research tools: `tools/discover.py`, `probe.py`, `watch_signals.py`, `signin.py`, `command.py`, `sg_probe.py`, `wake_watch.py` (long-running wake recorder, a user service), `sg_lua_remote.lua` (the driver's own Lua over real UDP), `tools/fake_xbox/`. Output under `local/`.
- Deploy (`docs/cicd-gitops-design.md`): the house runs a GitHub release; `python3 tools/deploy.py start|done|failed|status|record`; off-tool installs via `python3 -I tools/serve_install.py <packages>` (8102) then `deploy.py record --no-manifest`.
- Board: 8 "Xbox driver" (`gh project item-add 8 --owner corytron --url <issue>`).
- State: `docs/status.md`. Index: `docs/README.md`. Facts: `docs/power-design.md` §13-§13f, `docs/remote-plan.md`, `docs/remote-contract.md`.

Layout: `src/xbox_series_x/` (`xbox/`, `common/`), `tests/`, `tools/`, `deploy/`, `docs/`, `local/`.
