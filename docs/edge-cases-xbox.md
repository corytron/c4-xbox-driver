# Edge cases: the Xbox side

What the console does that a driver has to live with, and what this driver
does about it. Nothing here is new research: every case is taken from what
[`power-design.md`](power-design.md) (PD), [`remote-plan.md`](remote-plan.md)
(RP), [`remote-contract.md`](remote-contract.md) (RC) and
[`reviews/remote-2026-12-08.md`](reviews/remote-2026-12-08.md) (REV) already
record, and each case names the section it comes from. The Control4 side is
[`edge-cases-control4.md`](edge-cases-control4.md). Tags as in those
documents: **[verified]** on the owner's Series X (2026-12-04 to 2026-12-09),
**[documented]** from a source named there, **[assumed]** not seen yet.

Ported in shape from the Apple TV companion's edge-case notes
(corytron/c4-appletv-companion@4f065da `docs/edge-cases-appletv.md`); the
content is this driver's own.

## A. Power and presence

| # | Case | What the console does | What the driver does | From |
|---|---|---|---|---|
| A1 | **Sleep mode vs Energy saving** | In Sleep (Instant-on) the asleep console is reachable by ping but silent to discovery; in Energy saving it does not listen at all. Either way it answers no discovery while off, so "asleep" and "off the network" look alike. | Power State is On while discovery is answered, Asleep when it is not (two silent checks), Unknown while no address is set or a different Live ID answers. The manual tells the owner to use Sleep; Energy saving also removes any wake from outside. | PD 8 (tests 1, 2), 5 case 1, 11 |
| A2 | **The asleep console never answers discovery** | A sleeping Series X is silent on UDP 5050, so a wake is only seen when it answers again (about 1.2 s after it wakes). | Probe once a second while asleep, every 4 s while awake. One answer is believed (it cannot be false); a sleep needs two silent checks (six lost probes), because a false sleep would turn a room off mid-game. | PD 11, 12 |
| A3 | **Overnight update wakes** | In Sleep mode the console wakes at night to update. On 2026-12-08 a whole night (about 8,000 probes) saw no discovery answer and no SSDP; on 2026-12-12 at about 05:00 the console answered as awake on its own, room follow turned the room on, and the console slept again within two minutes. | **Open (#44):** some update wakes answer discovery and turn the room on at night. `tools/wake_watch.py` records what the console and Xbox Live report at each wake, for a rule that tells an update wake from a person's; no guess until then. | PD 12, 13e (one night only), #44 |
| A4 | **Lost probes** | One probe in about 600 is lost on this LAN, never two in a row. | Three probes 0.5 s apart per check; a sleep needs two silent checks in a row. | PD 11 (10-minute soak) |
| A5 | **Local wake does not work on this console** | The 0xDD02 Power On Request woke nothing, unicast or broadcast, at either header version. | Power on is the cloud `WakeUp`, so it needs the Xbox Live sign-in; without it the driver says so and does nothing else. | PD 8 (test 2b), 10 (test 7a) |
| A6 | **Cloud state lags** | After a `TurnOff` the cloud list still says On for about 2 minutes. | Awake/asleep comes from discovery, not the cloud; the cloud list is read only for the account check, Remote features, SystemUpdate (refuse an off) and the name. A command is confirmed when the console is seen to change (checks at 2, 5, 10, 20, 30 s). | PD 10 (test 7b), 11 |
| A7 | **Off during a system update** | The cloud reports `SystemUpdate`. | Power Off is refused, with the reason in Last Command. | PD 4, 5 case 10 |
| A8 | **Off when already asleep, on when already awake** | Nothing to do. | An off is skipped when discovery says asleep; a wake is always allowed. | PD 5 case 11 |
| A9 | **Console moved or replaced** | The saved address misses; a replaced console has another Live ID. | The address and Live ID are properties the dealer sets; a different Live ID answering reads Unknown and no room action is taken; nothing is rewritten silently. | PD 5 cases 7 to 9, 11 |
| A10 | **Two consoles in one account** | The cloud list returns both. | Match strictly on Live ID, one driver device per console; never "the first in the list". | PD 5 case 9 |
| A11 | **Moved while asleep, woken by hand** | A new DHCP lease: the stored address is silent; the console answers broadcast discovery from its new address. | The 15 s broadcast check hears its Live ID, then `locate` (SSDP, then a unicast check) finds the address; the room turns on up to about 18 s late, once. | [DD 4](discovery-design.md) |
| A12 | **Moved while awake (lease change, router restart)** | The stored address goes silent while the console is on. | Before a sleep is reported, a broadcast check: the Live ID answering elsewhere means a move, not a sleep, so no room off; the new address is adopted and the monitor keeps its state through the reconnection. | [DD 4](discovery-design.md) |
| A13 | **Old address taken by another console** | Another console answers at the stored address with another Live ID. | "mismatch": a search at once; another Live ID is never adopted. | [DD 4](discovery-design.md) |
| A14 | **Old address taken by another device** | Nothing answers SmartGlass at the address. | Reads as asleep until the console wakes and is found (A11). | [DD 4](discovery-design.md) |
| A15 | **Two consoles in the house** | Both answer broadcast and SSDP. | Each driver device keeps its own Live ID and publishes it as the LIVE_ID variable. A device with Live ID empty never claims a console another device of this driver holds; with two free consoles answering it fills nothing and Console Search lists them. The `GetDeviceVariables` shape is verified on the house (2026-12-09). | [DD 4](discovery-design.md) |
| A16 | **Console in Energy saving** | Silent to every search. | As A1; found once it is on. | [DD 4](discovery-design.md) |
| A17 | **Spoofed discovery answers** | Anyone on the LAN can answer discovery. | An answer moves the address only to one where a unicast discovery names the stored Live ID; the remote's session key is still taken only from a reply naming it. A LAN attacker can already do more by answering unicast. | [DD 4](discovery-design.md) |
| A18 | **Xbox Live cannot reach the asleep console** | A WakeUp gets HTTP 200 with `ErrorCallingWNS`; on 2026-12-14 it lasted at least 5 minutes, until the controller woke the console, while Xbox Live still listed it in standby and it still answered on the LAN. Cause unknown. | The normal retries (3 tries within the minute), then Last Command "Xbox Live could not reach the console (3 tries): wake it with the controller" and the event **Xbox Did Not Wake**. The room is never held up: Director switches its inputs itself. A room that asked for the wake is turned back off after Room Off Delay (Room Follows Console On), unless the console woke meanwhile or the room changed; turning the room off and on again starts a fresh wake (#53). | #49, #53 |

## B. Xbox Live sign-in (cloud power)

| # | Case | What happens | What the driver does | From |
|---|---|---|---|---|
| B1 | **Remote features off** | The list shows `remoteManagementEnabled` false; commands are refused. | Read at start-up and shown; no retries against a console that says disabled; Last Command names the reason. | PD 5 case 2 |
| B2 | **Not in this account** | The Live ID is missing from the list. | "Console not in this account"; nothing is sent; no other id is chosen. | PD 5 case 3 |
| B3 | **Password change or security event** | The refresh token is revoked (`invalid_grant`). | One retry later, the stored token kept, then "Sign-in needed"; the local state and remote keep working. | PD 5 case 4 |
| B4 | **Token idle toward 90 days** | The refresh window runs out if unused. | A weekly keep-alive refresh; Sign-in Expires is shown. | PD 5 case 5, 9 |
| B5 | **Internet or Xbox network down** | Cloud calls fail. | Up to 3 tries over about a minute, then "cloud unreachable"; a pending off expires after 60 s so a stale off is never sent hours later. Discovery and the remote are unaffected. | PD 5 case 6, 3.5 |
| B6 | **Microsoft changes the service** | `xccs` is undocumented; unexplained 404s were seen elsewhere. A request with the default Python User-Agent got a 403 from the gateway. | Constants in one module; the driver sends its own User-Agent; an unknown status is shown with a truncated, secret-free body; no silent fallback path. | PD 5 case 15, 8 (test 5) |
| B7 | **Child account, XSTS block, rate limits, Azure registration deleted** | 401 with `XErr`; 429; AADSTS errors. | The text is shown; a 401 is retried once; `Retry-After` honoured; a new Client ID is typed after re-registering. | PD 5 cases 16, 17, 19 |
| B8 | **Controller restored from a backup** | Persisted tokens return; two controllers could each rotate one. | The restored token is untrusted until one refresh succeeds; sign in again on the restored controller. | PD 5 case 13 |
| B9 | **Driver updated in place** | Persisted data survives. | The token is kept; it never goes in a property or a log line. | PD 5 case 14 |

## C. The local remote (SmartGlass session)

| # | Case | What the console does | What the driver does | From |
|---|---|---|---|---|
| C1 | **SystemBroadcast lockout** | With the streaming channel open the console holds all input until it tears the session down 1 to 2 minutes after close, and ignores new ConnectRequests meanwhile. | Open only SystemInput, SystemMedia, SystemText and SystemInputTVRemote, never SystemBroadcast. | PD 13, 13b, 13c [verified]; RP 2 |
| C2 | **Blind ConnectRequest resend** | Every resent request opens another console session; all but one are orphans, and input arrives minutes late. | One ConnectRequest per connect, a 10 s wait, one more attempt after 2 s, then "Unavailable"; never a blind resend. | PD 13 (lockout cause); RC C |
| C3 | **First key dropped before the settle** | With the channels open, a key sent at once or after 0.3 s is lost (only the second key moved); after 1 s both moved. The console sends nothing to wait for. | Wait for all four channels plus 1 s (SETTLE) before the first key; later keys go at once. | PD 13d [verified] |
| C4 | **Keys without a button-release** | Un-acked or acked gamepad state with no Clear was applied late or ignored. | Each key is the button state, then Clear 100 ms later, timestamp 0, no `need_ack`, as the official app does. | PD 13, 13c; RP 2 |
| C5 | **A "Processed" Ack is not an applied key** | The console acked inputs that appeared minutes later. | Ack is not used as the proof; the proof is the console's screen (owner watching). | PD 13 (correction) |
| C6 | **Idle close against console auto-sleep** | An open session may keep the console from sleeping on its own (reported for another implementation), which room follow depends on. | The session closes after Remote Idle Close (s) (60 by default) and at once when the console sleeps; no session is held overnight. | RP 4, 8; PD 13f (idle close 21:09:09) |
| C7 | **Dead or lost session** | The console may stop answering; messages can be lost or dropped. | A 3 s heartbeat; 10 s of silence is a dead session and it closes; keys queued at that moment are dropped (not retried), and Remote Status says why. | RC C; REV m6 |
| C8 | **Disconnect and reload** | A session left without a Disconnect lingers on the console until it times out (minutes in the research runs). | The driver sends a Disconnect (AppClose) when it closes a session. An update or reload does not (there is no `OnDriverDestroyed`, [`c4-av-guidelines.md`](c4-av-guidelines.md) G55). | PD 13; RP 2 |
| C9 | **Discovery reply as key source** | The session key is derived from the console's public key in its discovery reply; any LAN host could send a forged reply. | Only a reply that passes the Live ID check is kept as the key source; a forged or malformed one cannot wedge the connect (fixed, with a spec). | REV M1, M2 and Disposition |
| C10 | **Unauthenticated header-only datagrams** | Empty-payload messages carry no MAC. | A LAN spoofer could only delay the dead timer (resend and idle close still apply). Open, minor, LAN-only. | REV m1 |
| C11 | **Anonymous session is enough** | The discovery reply allows anonymous users; no token is needed for input. | The remote works with no Xbox Live sign-in. | PD 13 |

## D. Media and the console's focus

| # | Case | What happens | What the driver does | From |
|---|---|---|---|---|
| D1 | **Focus changes during a media command** | The transport buttons go to the title in the console's media state or, when it has none, the focused title from ConsoleStatus. The console sent no media state unprompted with Plex playing. | The focused title is the working source; a command sent while focus moves can reach the new title or none. | PD 13f [verified with Plex, 13:00-13:12] |
| D2 | **Skip forward/back** | Same path as the verified Play, Pause, Stop, scan, record. | Sent as NextTrack and PreviousTrack; not separately pressed on hardware (owner waived). | PD 13f |
| D3 | **Button names look crossed** | The library's `Menu` code acts as the two squares and `View` as the three lines on this console. | Menu (Xbox button) = Nexus, Info = the library's `View`, Eject = the library's `Menu`; the colour row red B, green A, yellow Y, blue X. | PD 13f; `driver.lua` KEYS |
| D4 | **Keys while the console is asleep** | Nothing is listening. | A key while Asleep opens nothing (a session opens only when presence says awake). | RP 4 |

## E. Firmware

| # | Case | What happens | What the driver does | From |
|---|---|---|---|---|
| E1 | **A system update changes SmartGlass** | The discovery or session behaviour could change. | "Remote unavailable" is shown and power and room follow keep working; the release checklist's section 4 re-runs the checks after an update. | RP 8; [`release-checklist.md`](release-checklist.md) |
| E2 | **A session left from the research era** | A session opened by a test tool and never closed holds the console's SmartGlass service for minutes. | Restart the console, or wait; the driver itself never leaves one. | PD 13, 13b |
