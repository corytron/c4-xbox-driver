# Status of the Series X Media Source driver (2026-12-09)

The single page that says what is built, what runs on the house, and what is
open. Contracts and design notes keep their history; where they and this
page disagree about the present, this page and the code win.

**Build 59 runs on the house since 2026-12-09.** The driver follows the
console's real power state from the console itself, turns its room on and off
with it, and steers the Xbox from the Navigator over the home network. It was
verified on hardware on 2026-12-08 and 2026-12-09 and is not released yet:
the first release, 1.0, waits for its codename, and `deploy/house.yaml` says
`release: none`. The repository went public on 2026-12-09 and the scaffold
(#1, [`scaffold-design.md`](scaffold-design.md)) brings its process to the
standard of the author's Hue driver.

## What runs on the house

- **Build 59** of "Series X Media Source (community)" (placeholder device id
  9010, proxy 9011) in the console's room ("Room A"), installed in place over
  the earlier builds.
- **Controller:** OS 3.4.1 or later (lua-openssl is needed), managed with
  Composer Pro 3.4.2 on the Windows machine.
- **The console:** a Series X on Sleep power mode with Remote features on;
  its address is found and followed by the driver (#17).
- **Not signed in to Xbox Live on the house**, so cloud power (Power On
  Console, Power Off Console, a room that picks a sleeping Xbox) is not in
  use there; everything else is.

## Verified on hardware

Detail and dates in [`power-design.md`](power-design.md).

- **Awake and asleep from the console itself**: SmartGlass discovery on UDP
  5050 through the controller's UDP binding; Power State On, Asleep, Unknown;
  a wake is seen in about 1 to 3 s, a sleep after two silent checks (sections
  11 and 12).
- **Room follows the console**: a hand wake turns the room on to the Xbox
  (12:45:59 on 2026-12-09); a sleep turns it off after Room Off Delay, only
  while the Xbox is its source (sections 12 and 13f).
- **Overnight**: the asleep console never answers discovery, update wakes
  included; the room did not come on at night (section 13e).
- **Local remote**: an anonymous SmartGlass session on the four official
  channels, never SystemBroadcast; first key after a 1 s settle; a burst of 5
  Rights moves exactly 5; idle close 60 s after the last key; closed when the
  console sleeps (sections 13c, 13d, 13f).
- **Navigator buttons**: Menu = Xbox button, Cancel = B, Info = three-line
  menu, Eject = View (two squares), colour row red B / green A / yellow Y /
  blue X, D-pad, Select = A; transport buttons Play, Pause, Stop, scan and
  record act on the app in front (checked with Plex). `<transports>` is never
  declared: it blanked the iPhone remote (section 13f).
- **Cloud sign-in and commands** were verified from the VM on 2026-12-08
  (device-code sign-in, device list, WakeUp, TurnOff; tests 4, 5, 7a, 7b of
  section 8 and 10); the driver's own implementation has not been used on the
  house (see Open).
- **Process**: the specs and a fake console pass; a separate simulation with
  parity tests mirrors the auth, power and remote logic.

## Open

- **Cloud sign-in not done on the house.** The driver's sign-in and its power
  commands have run in specs and from the VM, not on the controller (the
  controller's TLS to the four Microsoft hosts, persistence across a Director
  restart, and what the proxy expects from ON/OFF remain to be seen there;
  [`composer-checklist.md`](composer-checklist.md), steps 21 to 23).
- **The proxy's POWER_STATE variable stays 0** while the console is awake;
  nothing visible depends on it (section 13f).
- **Skip forward and back were not separately pressed** on hardware; the
  owner waived the check (same path as the verified Play, Pause, Stop, scan,
  record).
- **First release, 1.0**, pending its codename and blurb
  (`.github/codenames.json`, `.github/codename-notes.json`, both `{}`), then
  [`release-checklist.md`](release-checklist.md).
- **No `OnDriverDestroyed`**: an update or reload does not send a Disconnect
  to an open session ([`c4-av-guidelines.md`](c4-av-guidelines.md) G55).
- **Review items not fixed** (minor, LAN-only): header-only datagrams refresh
  the dead timer, no replay suppression
  ([`reviews/remote-2026-12-08.md`](reviews/remote-2026-12-08.md)).
- **Known limits**: the iPhone remote has no Guide button and fixed labels;
  finding the console needs broadcast and multicast on the LAN; power mode
  must be Sleep.

## Decided

- Power state and the remote stay on the LAN; only waking and sleeping use
  Xbox Live, an exception to the owner's no-internet rule for this driver
  (power-design section 1).
- No `<transports>` ever; every button-related install ends with Refresh
  Navigators; a capabilities change needs a controller reboot.
- Updates are in place; the device is never deleted and re-added.
- Room Follows Console and Switch From Another Source default to On (the
  owner's choice, 2026-12-08).
- Driver behaviour does not change in the scaffold (#1); only the dev-loop
  hook, the Documentation tab and lint fixes are added.

## Where to look

[`README.md`](README.md) indexes the folder. The manual is
[`driver-manual.md`](driver-manual.md); the checklists are
[`release-checklist.md`](release-checklist.md) and
[`composer-checklist.md`](composer-checklist.md).
