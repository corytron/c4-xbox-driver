# Xbox Series X remote control from a Control4 driver: research (2026-12-08)

Web/source research only; nothing was sent to any Xbox or Microsoft endpoint.
Tags: [documented: src] = read in source/docs; [reported: src] = third-party report; [unknown] = no evidence found.

## 1. Cloud xccs commands (the path we already use for power)

Source files read (raw GitHub, master/dev as of 2026-12-08):
- OpenXbox/xbox-webapi-python `xbox/webapi/api/provider/smartglass/__init__.py` (lines cited below) and `models.py`
- tr4nt0r/python-xbox (`pythonxbox`, the maintained fork HA now uses) `src/pythonxbox/api/provider/smartglass/__init__.py`, identical command set
- home-assistant/core `homeassistant/components/xbox/remote.py`, `media_player.py`

### Common envelope [documented: xbox-webapi-python smartglass/__init__.py:365-398]
POST https://xccs.xboxlive.com/commands
Headers: `x-xbl-contract-version: 4`, `skillplatform: RemoteManagement` (the library sends this extra header, lines 25-28; we have not been using it for Power: confirm whether it matters), plus Authorization `XBL3.0 x=<uhs>;<xsts>`.
```json
{"destination":"Xbox","type":"<TYPE>","command":"<COMMAND>","sessionId":"<uuid4, one per client>","sourceId":"com.microsoft.smartglass","parameters":[ {...} ],"linkedXboxId":"<liveid>"}
```
`parameters` is `[{}]` when there are none. Response is a CommandResponse; HA checks `status.error_code == "OK"` (remote.py). Op status is pollable via GET /opStatus (contract-version 3, headers x-xbl-opId, x-xbl-deviceId) [documented: __init__.py:103-123].

### Remote keys: type Shell, command InjectKey [documented: __init__.py:283-297]
parameters `[{"keyType": "<KEY>"}]`. Full InputKeyType list [documented: models.py:171-183]:
`Guide, Menu, View, A, B, X, Y, Up, Down, Left, Right, Nexus`  (exactly 12; nothing else).
HA exposes the same 12 as raw remote commands [documented: HA remote.py `InputKeyType`; HA docs https://www.home-assistant.io/integrations/xbox].

Examples:
```json
{"destination":"Xbox","type":"Shell","command":"InjectKey","sessionId":"...","sourceId":"com.microsoft.smartglass","parameters":[{"keyType":"A"}],"linkedXboxId":"..."}
{"destination":"Xbox","type":"Shell","command":"InjectKey","sessionId":"...","sourceId":"com.microsoft.smartglass","parameters":[{"keyType":"Up"}],"linkedXboxId":"..."}
{"destination":"Xbox","type":"Shell","command":"InjectKey","sessionId":"...","sourceId":"com.microsoft.smartglass","parameters":[{"keyType":"Nexus"}],"linkedXboxId":"..."}
```
Guide vs Nexus: both exist; which opens the guide on Series X is [unknown] (needs a hardware test). HA issue reports "No Xbox button / Start / Back" on the remote entity (home-assistant/core #107052, #122984, both closed stale, no fix) [reported]; those are about HA's UI list, not the API.

### Other Shell commands [documented: __init__.py]
- GoHome: type Shell, command GoHome, parameters [{}] (244-253)
- GoBack: type Shell, command GoBack, parameters [{}] (255-265)
- ShowGuideTab: type Shell, command ShowGuideTab, `[{"tabName":"Guide"}]` (GuideTab enum has only `Guide`) (267-281)
- InjectString (text entry): type Shell, command InjectString, `[{"replacementString":"text"}]` (299-311)
- Launch app: type Shell, command ActivateApplicationWithOneStoreProductId, `[{"oneStoreProductId":"<id>"}]` (313-332)

### Media: type Media [documented: __init__.py:198-242]
Commands, all with parameters `[{}]`: `Play`, `Pause`, `Previous`, `Next`.
NOT present in the library: Stop, Rewind, FastForward, Seek, PlayPauseToggle. Whether the service accepts them is [unknown] (the library only covers what the SmartGlass app used; could be probed on hardware, e.g. type Media command Stop).
Media commands act on the currently active media app (HA media_player.py maps PLAY/PAUSE/NEXT/PREVIOUS features; it hides NEXT/PREVIOUS in some states, lines ~138-147).

### Audio: type Audio [documented: __init__.py:160-196]
- `Mute`, `Unmute`: type Audio, parameters [{}] (separate commands, NOT a toggle)
- Volume: type Audio, command Volume, `[{"direction":"Up"|"Down","amount":"1"}]` (amount is a STRING) (182-196; VolumeDirection enum lines 166-168)
These control the console's HDMI-CEC / TV volume path; actual effect on a given AVR/TV is [unknown] on our setup. HA media_player uses them (async_volume_up/down, mute).

### TV: type TV, command ShowGuide, parameters [{}] [documented: __init__.py:334-343]. No channel up/down in the library.

### Latency, rate limits, failures
- HA remote default inter-command delay is `DEFAULT_DELAY_SECS` (value not verified here; believed 0.4 s), configurable via `delay_secs`; HA docs example uses `delay_secs: 0.1` [documented: HA remote.py and https://www.home-assistant.io/actions/remote.send_command/]. This implies the client side expects each call to be an independent round trip.
- Per-key latency and rate limit: [unknown]. No published figure. Expect one HTTPS round trip to Microsoft (our design budget: hundreds of ms to ~1+ s); the console receives it via its cloud push channel. Needs a hardware measurement.
- Series X: a HA community thread shows a Series X user hitting an error at `components/xbox/remote.py:82` [reported: community.home-assistant.io, snippet only, cause not confirmed]. No issue found stating specific keys fail on Series X. HA issue #75311 / #46255 / #42588 are auth/404 problems, not key problems [reported].
- Console must be on and signed in for keys (only Power WakeUp works from standby); behavior when asleep is [unknown].
- Console-side setting needed for cloud commands (remote features enabled): [unknown], not verified. Our Series X already accepts cloud power.

## 2. Local SmartGlass (OpenXbox/xbox-smartglass-core-python)

- Repo is archived, last push 2021-06-11, latest release 1.3.0 (2020-11-02), written for Xbox One [documented: `gh api repos/OpenXbox/xbox-smartglass-core-python`; PyPI]. No Series X-specific claim anywhere in README/issues. No issue or report found (2021-2026) either saying it works or that Microsoft disabled it. Series X local SmartGlass works at the discovery level on OUR console (0xDD00/0xDD01 per our own tests); connect/input is [unknown].
- Channels [documented: xbox/sg/enum.py `ServiceChannel`]: Core 0, SystemInput 1, SystemInputTVRemote 2, SystemMedia 3, SystemText 4, SystemBroadcast 5, Ack 6, Title 7.
- SystemInput gamepad bitmask [documented: enum.py:325-347 `GamePadButton`]: Clear 0x0, Enroll 0x1, Nexu 0x2, Menu 0x4, View 0x8, PadA 0x10, PadB 0x20, PadX 0x40, PadY 0x80, DPadUp 0x100, DPadDown 0x200, DPadLeft 0x400, DPadRight 0x800, LeftShoulder 0x1000, RightShoulder 0x2000, LeftThumbStick 0x4000, RightThumbStick 0x8000; plus l/r trigger and thumbstick axes (manager.py `InputManager.gamepad_input`, lines 141-170). Send a press then `Clear`.
- SystemMedia commands [documented: enum.py:290-311 `MediaControlCommand`, bit flags]: Play 0x2, Pause 0x4, PlayPauseToggle 0x8, Stop 0x10, Record 0x20, NextTrack 0x40, PreviousTrack 0x80, FastForward 0x100, Rewind 0x200, ChannelUp 0x400, ChannelDown 0x800, Back 0x1000, View 0x2000, Menu 0x4000, Seek 0x8000. This is the only place Stop/FF/Rewind exist. Needs an active media session on the console (MediaState) [documented: manager.py MediaManager].
- Crypto [documented: xbox/sg/crypto.py header lines 10-30, 40-42, 126]: ECDH P-256 (SECP256R1; P-384/P-521 also defined) over the console's public key from the DiscoveryResponse certificate; shared secret salted via two hash steps (`kdf_salts`), SHA-512, split into AES-128-CBC key (bytes 0-16), IV key (16-32), HMAC-SHA256 key (32-64); PKCS7 padding. The client's public key goes in ConnectRequest.
- Auth [documented: console.py:361-392, 660-666]: `connect(userhash, xsts_token)`; if the console flag `AllowAnonymousUsers` is set, userhash/xsts may be omitted (anonymous), else raises "Anonymous connection not allowed". The flag is shown in the discovery response (PrimaryDeviceFlag). Whether Series X honors anonymous mode / whether it is enabled by default is [unknown]. Issue #29 (closed 2020) "Can not connect as anonymous anymore when my xbox is set to anonymous_connection_allowed" - a power-cycle fixed it [reported: github.com/OpenXbox/xbox-smartglass-core-python/issues/29]. Issue #55 (open, 2021): analog gamepad input "nothing happens" [reported]. The xsts here is the same token family we already mint (RP http://xboxlive.com); the SmartGlass connect uses the userhash+xsts in the ConnectRequest, not a TLS client cert.
- Protocol docs: https://github.com/OpenXbox/smartglass-documentation (index.md; pages cryptography/, basics/, channels/ at https://openxbox.org/smartglass-documentation/) [documented].
- Control4 feasibility: Lua on the controller needs P-256 ECDH + AES-CBC + HMAC-SHA256 + SHA-512. C4's Lua may provide some AES/HMAC/SHA via `C4:Encode/Decode`, `C4:Hash`, `C4:Encrypt`; P-256 ECDH has no known native support [unknown; check C4 Lua API docs], so a pure-Lua P-256 would be needed (slow, but ~1 key exchange per session is plausible). Highest effort, uncertain payoff.
- "SmartGlass app retirement": Microsoft retired Xbox 360 SmartGlass apps in 2018 and the Xbox One SmartGlass Windows app earlier [documented: windowscentral.com/microsoft-retires-xbox-360-smartglass-apps, mspoweruser.com]. I found NO source saying the console-side local SmartGlass protocol was disabled; the current Xbox mobile app still advertises remote control [Wikipedia Xbox (app)], which likely uses the same cloud/LAN mechanisms. [unknown] whether the Xbox app uses local LAN on Series X.

## 3. IR

- Series X|S have a hidden IR receiver behind the front sync/pair button; Xbox One Media Remotes work, PDP Talon is IR; NO IR blaster [documented: https://www.windowscentral.com/xbox-series-x-and-xbox-series-s-still-have-ir-receiver-will-work-xbox-one-media-remotes ; https://www.purexbox.com/news/2020/10/the_xbox_series_x_still_has_an_ir_receiver_its_just_hidden ; Larry Hryb statement].
- Protocol/codes: Xbox One media remote codes not found in probonopd/irdb (only the ORIGINAL Xbox DVD remote, protocol GXB device 10, and Xbox 360 entries under codes/Microsoft/) [documented: gh api repos/probonopd/irdb/contents/codes/Microsoft]. Original Xbox DVD remote = RC-6 mode 6A 32-bit per Linux kernel docs https://docs.kernel.org/6.9/userspace-api/media/rc/rc-protos.html; Xbox 360/One remote protocol (believed RC-6/MCE-family) is [unknown]. Practical route: capture from a real Xbox One/Series media remote via C4 learn, or look in Pronto/IR libraries (Global Cache iTach DB, RemoteCentral, DriverCentral).
- Control4 stock drivers: a "video game pack" on DriverCentral (Chowmain, last updated 2018) lists Xbox One/Series-style entries [reported: drivercentral.io/platforms/control4-drivers/no-control-video-game-pack-for-control4-chowmain/]. A Control4 Reddit thread says Series X|S IR works with IR-flashed codes [reported: r/Control4 "PS5 control" Feb 2025]. Whether Control4 ships a stock Xbox Series X IR driver is [unknown] (check Composer driver search). An RTI network driver "david-bowdler-xbox" exists (Xbox One, claims Series likely works; uses Microsoft cloud) [reported: driverstore.rticontrol.com/driver/david-bowdler-xbox, login-gated].
- IR gives the full media remote keyset (incl. FF/Rew/Stop/Play/Pause/volume/Xbox button) with ~instant latency, but requires an emitter in line of sight of the front button, which is an install-time requirement and presumably out of scope here.

## 4. Other local/undocumented

- UPnP/DLNA: the console advertises MediaRenderer (AVTransport/RenderingControl); port 2869 TCP is listed as reserved on Xbox [documented: https://devdocs.xbox.com/build/console-features/networking/reserved-ports-networking.md]. It is the "Play To" target (Windows Media Player/Emby/Plex DLNA push open the Xbox's media app) [reported: emby.media/community/topic/20407, 15080]. Whether AVTransport Play/Pause/Stop/Seek works on arbitrary media apps: only reports say transport control from third-party controllers "did not work" [reported: community.ezlo.com/t/dlna-plugin-and-xbox-one/182223]. It would at best control a Play To session, not Netflix/YouTube/Disc/Plex. For an ordinary control-point this is [unknown] on Series X and probably not useful for a general remote; testable read-only by fetching the device description XML (a GET to the console's UPnP location from SSDP) - not done here.
- Xbox app's own LAN protocol: [unknown]; nothing public beyond SmartGlass (UDP 5050 + encrypted channels; plain-text discovery and power-on only) [documented: smartglass-documentation index.md].
- Xbox Device Portal / REST API (dev mode only, ports 11443) is a separate dev-mode feature, not applicable to retail consoles [unknown for this use; not researched].

## Recommendation

1. Primary: extend the existing cloud path with `Shell/InjectKey` for the 12 keys + GoHome/GoBack, `Media/Play|Pause|Next|Previous`, `Audio/Volume|Mute|Unmute`. Zero new crypto, same auth, same envelope. Mapping to the Xbox Media Remote: d-pad=Up/Down/Left/Right, OK=A, Back=B (or GoBack), Menu=Menu, View=View, Xbox=Nexus/Guide, Home=GoHome, Play/Pause/Next/Prev=Media, Vol=Audio.
2. Missing from cloud: Stop, FF, Rewind (and Seek). Test whether the cloud accepts Media/Stop|FastForward|Rewind; else only SystemMedia (local, heavy crypto) or IR can do them.
3. Local SmartGlass input is a later option only if cloud latency is unacceptable; it needs P-256 ECDH in Lua and is unverified on Series X.

## Open questions for hardware tests
1. Round-trip latency per InjectKey (A, Up, Nexus) and sustained rate (e.g. 5 Up presses at 100/200/400 ms spacing): any 429 or dropped keys?
2. Does Nexus vs Guide open the guide on Series X? Does `skillplatform: RemoteManagement` matter?
3. Do Media/Stop|FastForward|Rewind return OK?
4. Do Audio/Volume work through the Series X's CEC/HDMI path in this install?
