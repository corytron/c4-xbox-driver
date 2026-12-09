# Edge cases: the Control4 side

What Control4 (Director, rooms, Navigators, Composer, the iPhone app) does
that this driver has to live with, and what the driver does about it.
Nothing here is new research: every case comes from what
[`power-design.md`](power-design.md) (PD), [`remote-plan.md`](remote-plan.md)
(RP), [`remote-contract.md`](remote-contract.md) (RC) and
[`reviews/remote-2026-12-08.md`](reviews/remote-2026-12-08.md) (REV) already
record; each case names its section. The Xbox side is
[`edge-cases-xbox.md`](edge-cases-xbox.md); the checklist these cases feed
is [`c4-av-guidelines.md`](c4-av-guidelines.md). Tags: **[verified]** on the
house (build 59, 2026-12-08/09), **[REPORTED]** from Snap One's sample or
library code or a sibling driver, **[assumed]** not seen yet.

Ported in shape from the Apple TV companion's Control4 edge-case notes
(corytron/c4-appletv-companion@4f065da `docs/edge-cases-control4.md`); the
content is this driver's own and much shorter, since the room logic
(`xbox/room.lua`) is that project's, verified on the house.

## 1. Rooms and the room logic

| # | Case | What Control4 does | What the driver does | From |
|---|---|---|---|---|
| R1 | **Which room** | No documented call lists the rooms a device is a source in. | The driver acts on its own room only (`C4:RoomGetId`), with listeners on that room's variables 1000, 1010, 1026, 1027, 1030. | PD 12 |
| R2 | **First callback of a listener** | It reports a current value, not a change. | The first reading after a start is a baseline: no event, no room action. | PD 12 [verified] |
| R3 | **A wake the driver itself caused** | A room that selects the Xbox makes the driver wake the console; the console's wake then looks like a hand wake. | A wake within 20 s of the room selecting the Xbox is Control4's own and selects nothing. | PD 12 |
| R4 | **A person's Room Off, then a console wake** | The room is off by a person's choice. | No room-on within 20 s of a person's Room Off or of the room leaving the Xbox. | PD 12 |
| R5 | **Commands outside the API reference** | `SELECT_VIDEO_DEVICE {deviceid}` and `ROOM_OFF` are Snap One's own sample and library practice, not in the reference; `C4:SendToDevice` confirms nothing. | One command per change, verified by watching variable 1000; at most 6 automatic room commands in 2 minutes. Verified on OS 3.4.3 by the Apple TV driver and on the house. | PD 12 [verified], 12 (Reuse) |
| R6 | **Wake switches from another source?** | A room already on cable TV is someone else's show. | **Switch From Another Source** (default Yes, the owner's choice) decides; a sleep turns a room off only while the Xbox is still its source. | PD 12 (Owner choices) |
| R7 | **Linked rooms and media scenes** | A linked room turns on or off with its partner. | The link and media-scene variables are read and never decisive; the driver acts anyway. Covered by specs, not separately tried on hardware. | PD 12 (the variables listed) |
| R8 | **Shared source** | The console may be selected in more than one room. | Control4's Room Off sends `OFF` only through the proxy path; the driver sends the console to sleep only when no other room has it selected (the room count); the explicit **Power Off Console** action overrides. | PD 4, 5 case 12 |
| R9 | **Wake On Room Select / Sleep At Room Off** | The proxy's ON and OFF already reach the driver for every room. | The room state machine's own versions of these are off; `power.lua` does Control4 to Xbox through ON/OFF. | PD 12 |
| R10 | **The Power On Console action** | It is not a Control4 room wake. | It turns the room on to the Xbox too, like a hand wake. | PD 12 |
| R11 | **Control4 restarts or a driver update** | Director starts every driver again, firing listeners. | A start, an update or a reconnect never acts on its first reading, so a power cut at night does not turn a room on. | PD 12; [`c4-av-guidelines.md`](c4-av-guidelines.md) G49, G54 |

## 2. Navigators, the remote and Composer

| # | Case | What happens | What the driver does | From |
|---|---|---|---|---|
| N1 | **`<transports>` blanks the iPhone remote** | Declared transports (builds 52 to 55) emptied the media-player remote's top row and drew no button bar, even after Refresh Navigators (the Vizio driver saw the same). | `<transports>` is never declared. Without it the remote shows Menu, Cancel, Info, Eject, a transport grid and four colour buttons. | PD 13f [verified] |
| N2 | **Navigator refresh** | A button-related change in `driver.xml` (capabilities, the remote's rows) is not seen until Navigators refresh. | Every such install ends with File > Refresh Navigators (the iPhone app may need closing and opening); a capabilities change also needs a controller reboot. | PD 13f; [`composer-checklist.md`](composer-checklist.md) |
| N3 | **Capabilities frozen by the first device** | A change to capabilities, connections, events or variables in an update can corrupt projects. | The frame is frozen with the device on the house; a spec compares it with `driver.xml`. | [`release-checklist.md`](release-checklist.md) section 0 |
| N4 | **No Guide button, fixed labels** | The iPhone media-player remote has neither. | Menu is mapped to the Xbox button instead (Nexus). A known limit. | PD 13f |
| N5 | **Colour row and transport buttons** | The proxy sends PROGRAM_A to PROGRAM_D and the transport commands. | Red B, green A, yellow Y, blue X; transport buttons become SmartGlass media commands to the title in focus. | PD 13f |
| N6 | **A proxy command the driver does not use** | Navigators send names no page lists (volume, search, ...). | Logged at debug level and ignored; `STOP_` forms are ignored silently; `START_` forms are taken as the key. | `driver.lua` ReceivedFromProxy |
| N7 | **Proxy command before the driver is ready** | A key can arrive before `OnDriverLateInit` has built the remote. | The command is dropped, not raised (fixed, with a spec). | REV m5 and Disposition |
| N8 | **Keys queue while a session opens** | The first key opens a session; later keys arrive meanwhile. | Up to 10 keys wait; a key pressed in the 2 s retry gap waits and goes after the next connect; beyond that keys are dropped. | RC C; REV m6 |
| N9 | **The proxy's POWER_STATE variable** | The proxy variable stays 0 while the console is awake. | Nothing visible depends on it; the driver's own POWER_STATE and AWAKE variables and the Power State property are the truth. An open item. | PD 13f (Open) |

## 3. Properties, events and persistence

| # | Case | What happens | What the driver does | From |
|---|---|---|---|---|
| P1 | **Properties updated by the driver** | `C4:UpdateProperty` does not fire `OnPropertyChanged`. | The driver does not rely on that; Sign-in Code and Sign-in URL are shown only while a sign-in is pending. | PD 2.3 |
| P2 | **Secrets in properties and logs** | A property is readable by anyone who can print the driver's properties. | Tokens are persisted as encrypted driver data; no token, key or `XBL3.0` header goes in a property, an action parameter or a log line. | PD 2.3, 2.4, 4 |
| P3 | **Persistence across an update in place** | Persisted data survives an update. | The sign-in is kept; deleting and re-adding the device loses it, so the update is always in place. | PD 5 case 14; [`composer-remote.md`](composer-remote.md) rule 20 |
| P4 | **Timer and event rate** | Director skips timers when it falls behind and runs at most four `C4:url` transfers at once. | One probe set at a time, cloud reads only after a command, at start and on request. | PD 11, 3.5; [`dev-loop.md`](dev-loop.md) |
| C-net1 | **Multicast or broadcast not passed (VLANs, Wi-Fi isolation, IGMP snooping)** | The searches get no answer. | A typed IP Address keeps working as before; Console Search says no console answered. | [DD 4](discovery-design.md) |
| C-net2 | **OS 3.x gives no sender address** | `ReceivedFromNetwork` carries the data only. | Addresses come from the SSDP LOCATION header, then a unicast check of that address. | [DD 4](discovery-design.md) |
| C-net3 | **Controller with two interfaces** | **[assumed]** multicast and broadcast leave by the default interface. | Not handled; a typed IP Address still works. | [DD 4](discovery-design.md) |

## 4. Security notes

- **Discovery replies are unauthenticated.** The session key comes from the
  public key in a 0xDD01 reply, and the certificate is self-issued, so the
  Live ID check is a sanity pin, not authentication. Effect of a forgery:
  a failed connect, never a leak (the driver sends only to the configured
  address, and an anonymous session carries no credentials). REV M2.
- **The fuzz run** (1.55 million mutated or truncated datagrams into the
  decoder in 8 s) raised nothing and hung nowhere. REV, first paragraph.
- **Open, minor, not fixed:** header-only datagrams refresh the dead timer
  (LAN only), the MAC compare is not constant-time (no oracle), the
  fragment reassembly is unbounded but unused, no replay suppression.
  REV Disposition.
