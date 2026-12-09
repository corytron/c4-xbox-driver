# The docs folder

What each file here is for, and whether it describes the driver as it is now
or is a dated record. Every Markdown file of this folder, of `research/` and
of `reviews/` is listed once.

One rule runs through all of them: [`status.md`](status.md) is the single
page of the present. Every other note keeps its history as written, with
dated "Superseded" or "Current" lines where behaviour changed later. Where a
note and `status.md` disagree about the present, `status.md` and the code
win.

The dealer's manual is [`driver-manual.md`](driver-manual.md); `tools/build.sh`
renders it into the driver's Documentation tab in Composer. What each
release changed is in [`CHANGELOG.md`](../CHANGELOG.md); the working rules of
the AI sessions that build the driver are in [`CLAUDE.md`](../CLAUDE.md).

Labels used below: **current** = kept true for the driver and the tools as
they are; **contract** = the specification a piece was built against, with
dated notes where it changed later; **research** = a dated note of what was
found, with its sources; **record** = a dated note that stays as written.

The folder holds the feature contracts and test log of the driver (power,
then the local remote), the research behind them, the one code review, and
the process documents of the author's Hue driver
([corytron/c4-hue-driver](https://github.com/corytron/c4-hue-driver)), ported
through his Apple TV companion
([corytron/c4-appletv-companion](https://github.com/corytron/c4-appletv-companion))
by the scaffold (#1).

## Start here

- [`status.md`](status.md) (current): what runs on the house, what is
  verified, what is open.
- [`driver-manual.md`](driver-manual.md) (current): the dealer and owner
  manual: setup, every property and action, the Navigator button map, room
  follow, Xbox Live sign-in, troubleshooting, limits.

## Feature contracts

- [`power-design.md`](power-design.md) (contract, with the test log): power
  and room follow: Xbox Live sign-in and cloud power, awake/asleep from the
  console itself, the room follows the console, the media remote over the LAN
  and the Navigator buttons (sections 13 to 13f), every hardware result with
  its date. Read by the section.
- [`remote-plan.md`](remote-plan.md) (contract): the plan for the local
  SmartGlass remote: protocol rules, crypto on the controller, the design,
  tests, phases, Phase 0 results.
- [`remote-contract.md`](remote-contract.md) (contract): the build contract
  of the remote's pieces (`sg.lua`, the fake console, `remote.lua`).
- [`scaffold-design.md`](scaffold-design.md) (contract): the port of the
  Hue process kit through the Apple TV companion (#1): names, numbers,
  placeholders, ownership.
- [`c4-av-guidelines.md`](c4-av-guidelines.md) (current): the Control4 AV
  checklist (71 rows) for a media source that switches rooms and sends
  navigation, each met, departed (D1 to D7), not applicable or open.

## Edge cases

- [`edge-cases-xbox.md`](edge-cases-xbox.md) (current): the Xbox side: sleep
  against Energy saving, overnight update wakes, lost probes, cloud sign-in,
  the SystemBroadcast lockout, the first key before the settle, idle close
  against auto-sleep, focus during media commands.
- [`edge-cases-control4.md`](edge-cases-control4.md) (current): the Control4
  side: room logic and its guards, `<transports>` blanking the iPhone remote,
  Navigator refresh, proxy commands, persistence, security notes.

## Research and reviews

- [`research/ip-power.md`](research/ip-power.md) (research): powering the
  Series X on and off over IP: SmartGlass wake, why Sleep mode is needed.
- [`research/power-off-paths.md`](research/power-off-paths.md) (research):
  power-off paths: pure-Lua P-256 or a LAN middle man.
- [`research/remote-control.md`](research/remote-control.md) (research):
  remote control of the Xbox from a driver: local and cloud options.
- [`research/smartglass-session.md`](research/smartglass-session.md)
  (research): the local SmartGlass session lifecycle across implementations.
- [`research/smartglass-input-wire.md`](research/smartglass-input-wire.md)
  (research): the gamepad wire format, acks and disconnect, compared across
  implementations.
- [`reviews/remote-2026-12-08.md`](reviews/remote-2026-12-08.md) (record):
  the review of the local remote's code, its two major findings and their
  disposition.

## Runbooks

How the work is done; each is kept in step with the tools. Ported with the
scaffold (#1) from the Apple TV companion.

- [`release-checklist.md`](release-checklist.md) (current): what a build
  must pass on the development machine, the dev loop, Composer and with the
  owner at the console; the frame the first device froze; how a release is
  named, cut and brought to the house; prereleases.
- [`composer-checklist.md`](composer-checklist.md) (current): the steps only
  Composer, a Navigator or the console can show, each with its result.
- [`composer-remote.md`](composer-remote.md) (current): how the Windows
  Claude Code session drives Composer Pro: the rules learned, the helper
  module, the workflow.
- [`dev-loop.md`](dev-loop.md) (current): the development loop: a `--dev`
  build fetches its Lua from `tools/devserver.py` (port 8086), reloads
  itself and ships its log back; dev packages reach the Windows session
  through `tools/serve_install.py` (port 8102); every bundle signed with the
  dev key.
- [`cicd-gitops-design.md`](cicd-gitops-design.md) (contract): CI, the
  Release workflow, provenance, `deploy/house.yaml`, the house's desired
  against observed state, the repository's settings.
- [`changelog-design.md`](changelog-design.md) (contract): the one
  `CHANGELOG.md`, its checks, the release notes and the Documentation tab's
  changelog.
- [`prerelease-design.md`](prerelease-design.md) (contract): prereleases
  for testers: versions, tags, notes, feedback, a prerelease before 1.0.
