# Powering the Xbox Series X on and off over IP from Control4

Research note, 2026-12-04. Read-only desk research; nothing here was tested on the house console. Placeholders only: console 192.0.2.50, Live ID FD00112233445566.

Labels: [verified on Series X|S] = a primary source shows it on Series hardware (none found); [verified on Xbox One only]; [documented] = stated by a project or vendor doc, no test shown; [assumed] = inferred or snippet-only.

## 1. Answer up front

- ON, local: the only credible path is one unauthenticated UDP packet (SmartGlass "Power On Request", type 0xDD02, carrying the Live ID) to port 5050. Proven on Xbox One / One X only [verified on Xbox One only]; Series X|S support is claimed by READMEs, not shown by any test log [documented]. Confidence it works on this console: moderate, unproven until the hardware test in section 6.
- ON needs the console in "Sleep" (old Instant-On) with remote features on. In "Shutdown (energy saving)" no network wake works by any channel [documented: Microsoft news 2023, Home Assistant docs, Homey, Gladys].
- OFF, local: the protocol has a PowerOff message (0x39), but it is encrypted (ECDH P-256, AES-128-CBC, HMAC-SHA256) inside a SmartGlass session. No source shows it working on a Series X|S [assumed unsupported]; Homey, Home Assistant and Gladys all route Series off through the Xbox Live cloud. Confidence local OFF is possible: low.
- Cloud (xccs.xboxlive.com) does both, with a Microsoft sign-in; reported as context only, never recommended (owner forbids internet reliance).
- The one commercial Control4 IP driver (The Driver Cave, $50) claims local off but cloud-linked on for Series; how its off works is unexplained. IR is the field-proven baseline on Series S/X.

## 2. The options

### 2.1 SmartGlass local power-on (UDP 5050, Live ID packet)
- How: packet type 0xDD02, plaintext, payload = Live ID as SGString (uint16 length, ASCII, NUL), no reply. Sent to broadcast 255.255.255.255, multicast 239.255.255.250 and the console's unicast IP, a few tries 0.1 s apart. [documented] https://openxbox.org/smartglass-documentation/simple_message/ ; code: OpenXbox/xbox-smartglass-core-python `xbox/sg/factory.py` `power_on` and `xbox/sg/protocol.py` `power_on(liveid, addr, tries=2)` [verified in code, Xbox One era], https://github.com/OpenXbox/xbox-smartglass-core-python (archived 2021-10-20).
- Local, no account. ON only.
- Series X status: Homey, StefanScanteie/xbox-tv-homeassistant and Gladys claim local wake on Series [documented] (https://github.com/kaohlive/com.xbox.smartglass, https://github.com/StefanScanteie/xbox-tv-homeassistant, https://gladysassistant.com/docs/integrations/external/xbox/). Hardware evidence is Xbox One X only: https://gist.github.com/Kyngo/a5d4aa7867f647b67b93cc9e50f3341b (2021-01, sleeping One X) [verified on Xbox One only]. homebridge-xbox-tv issue #180 (Aug 2023, Series X) says "On works, Off doesn't" but does not say which mechanism [assumed, ambiguous]: https://github.com/grzegorz914/homebridge-xbox-tv/issues/180.
- Header version conflict: OpenXbox factory uses version 0 [verified in code]; StefanScanteie's `smartglass.py` builds the header with version 2 [documented, unverified by me]; a TapTether PR raises the same conflict with no hardware result: https://github.com/ssnanda/taptether-source/pull/81. Test both.
- Console settings: Power mode Sleep (Series) / Instant-On (One); Remote features enabled; "Allow connections from any device" in Xbox app preferences [documented: homebridge-xbox-tv README, Home Assistant docs]. Microsoft wording of the last setting not confirmed (support.xbox.com is JS-rendered).
- Needs: Live ID (Settings, System, Console info; or CN of the discovery certificate) and the console IP.
- DriverWorks: pure Lua byte packing plus UDP send; no crypto. Effort small; risk is only "does it wake a Series X".

### 2.2 SmartGlass authenticated channel for power-off
- How: Discovery (0xDD00 request, 0xDD01 response with a DER X.509 certificate, Subject CN = Live ID, Primary Device Flags incl. AllowAnonymousUsers 0x04), then Connect Request 0xCC00 with a client P-256 public key, IV, and protected userhash + XSTS token, then a Message 0xD00D of type PowerOff 0x39, channel 0, payload Live ID. Crypto: ECDH with the console key, salted secret, SHA-512, bytes 0-15 AES key, 16-31 IV key, 32-63 HMAC key; AES-128-CBC; HMAC-SHA256. [documented] https://openxbox.org/smartglass-documentation/cryptography/ and `/message/`; `factory.py` `power_off`.
- Anonymous vs signed-in: `console.py` `connect(userhash=None, xsts_token=None)` allows anonymous only if the console sets AllowAnonymousUsers; `power_off` itself has no connect/auth check and needs only the protocol object [verified in code, Xbox One era; verifier]. So packets are encrypted but not necessarily authenticated. An anonymous session would need no Microsoft account; a signed-in one needs an XSTS token from Microsoft (internet, forbidden).
- Series X status: no report of it working. Homey says Microsoft changed remote shutdown on Series and requires sign-in, via Xbox Live [documented, README prose]; Home Assistant/StefanScanteie/Gladys also use cloud for off [documented]. A 2018 maintainer statement (power-off needs discovery, certificate, auth token, encrypted command) predates Series: https://github.com/Schamper/xbox-remote-power/issues/34 [Xbox One era]. xbox-smartglass-core-node reports off working in 2018-19 [verified on Xbox One only]: https://github.com/unknownskl/xbox-smartglass-core-node/issues/4.
- Console settings: as 2.1, plus the console must expose AllowAnonymousUsers if no sign-in is used.
- DriverWorks: see section 4; needs pure-Lua P-256 ECDH (no API), AES-128-CBC (availability on 3.4.3 unknown, removed from C4:Encrypt in OS 4.0.0), SHA-512 (unknown), HMAC-SHA256 (exists), DER parsing. Effort large (hundreds of lines, security-sensitive); risk high that the work is wasted. Do not start until a Python test shows anonymous off works on this console.

### 2.3 Xbox Web API / Xbox Live cloud (context only, not recommended)
- How: HTTPS POST to https://xccs.xboxlive.com/commands, header `x-xbl-contract-version: 4`, body type Power, command WakeUp / TurnOff / Reboot, `linkedXboxId` = Live ID, `Authorization: XBL3.0 x={userhash};{xsts}` [documented]: python-xbox https://github.com/tr4nt0r/python-xbox (`src/pythonxbox/api/provider/smartglass/__init__.py`), OpenXbox/xbox-webapi-python, Home Assistant manifest `iot_class: cloud_polling` https://raw.githubusercontent.com/home-assistant/core/dev/homeassistant/components/xbox/manifest.json and docs https://www.home-assistant.io/integrations/xbox/.
- Cloud, needs Microsoft account (18+), OAuth/Azure app registration in some integrations (uc-intg-xbox: https://github.com/mase1981/uc-intg-xbox). ON and OFF. Series X listed [documented]. Needs Sleep for wake. Violates the owner's no-internet rule; also a Control4 3.4.3 TLS/OAuth burden. Not pursued.
- Official Xbox app wake path (local or cloud): no primary source found [assumed unknown]. Voice assistants (Alexa/Google): cloud command, last hop undocumented.

### 2.4 HDMI-CEC via the Denon
- How: the Denon (or the console, if CEC is on) relays power. Not researched by any agent in this pass; Xbox CEC behaviour on Series is [assumed]. Owner stance: no CEC in his other projects (and the Hue project's #531 rule); not a fit for "IP control". Listed only as a baseline; no sources.

### 2.5 IR (baseline)
- The Series X has an IR receiver; c4forums users report the stock IR Xbox driver works on Series S/X [documented, forum snippets, 403 on fetch]: https://www.c4forums.com/forums/topic/50526-xbox-series-sx-ir-integration/ (~Mar 2026), https://www.c4forums.com/forums/topic/43159-xbox-x-power-on-issue/ (~2023, on-then-off glitch, IR placement). Reliable for on and off but the owner asked for IP. Noted as baseline only.

### 2.6 Other
- Wake-on-LAN magic packet (MAC): no source shows the Xbox honors it [assumed, absence of evidence]; Homey and others call the Live-ID packet "wake-on-LAN" loosely. One PR claims standby listens only for WoL then retracts "only" (https://github.com/GuruProduction/GURUbyUnusLumen/pull/212, low authority). Microsoft GDK dev-kit docs list WoL on UDP 7/9 but that is for dev kits, not retail (https://learn.microsoft.com/gaming/gdk/_content/gc/getstarted/config-dev-kit-software/configure-dev-network). `C4:SendWOL(mac, port)` exists, so it is a cheap test.
- DIAL / mDNS / UPnP / DLNA: no source describes any on the console; one forum workaround uses UPnP/SSDP presence for state [documented, HA community thread https://community.home-assistant.io/t/xbox-integration-xbox-on-off-issue/284486].
- Smart plug: Chowmain senses console power by plug current draw and the Control4 project does the room scene [documented, snippet-only: https://www.c4forums.com/forums/topic/21466-chowmain-no-control-video-game-pack/]. A plug can cut power (unsafe for the console, not recommended for off) and gives a power-state sense but not control from Sleep.
- Remote Play: streaming protocol, undocumented, not a power API.

## 3. Prior art

| Project | Platform | Method | Local/cloud | On/Off | Series X status | Last activity | Link |
|---|---|---|---|---|---|---|---|
| OpenXbox xbox-smartglass-core-python | Python lib | SmartGlass UDP 5050, power_on plaintext, power_off encrypted | Local | Both | Xbox One era only; no Series reports | Archived 2021-10-20 | https://github.com/OpenXbox/xbox-smartglass-core-python |
| Home Assistant core `xbox` | Home Assistant | xccs remote management | Cloud | Both | Listed Series S/X; needs Sleep | Active (dev branch) | https://www.home-assistant.io/integrations/xbox/ |
| StefanScanteie/xbox-tv-homeassistant | Home Assistant custom | Local UDP wake; cloud off | Wake local, off cloud | Both | Targets Series; no tester evidence | 2026 spec dated 2026-09-17 | https://github.com/StefanScanteie/xbox-tv-homeassistant |
| kaohlive/com.xbox.smartglass | Homey | UDP wake with cloud fallback; off local on One, cloud on Series | Mixed | Both | Series off via sign-in | Undated README | https://github.com/kaohlive/com.xbox.smartglass |
| Gladys Assistant Xbox | Gladys | Local packet or cloud on; off cloud only | Mixed | Both | Series listed; polls 60 s | Current docs | https://gladysassistant.com/docs/integrations/external/xbox/ |
| grzegorz914/homebridge-xbox-tv | Homebridge | Local API for state; Web API for power | Mixed | Both | Issue #180 (Series X, 2023): on works, off not | Active | https://github.com/grzegorz914/homebridge-xbox-tv |
| unknownskl/homebridge-smartglass | Homebridge | Xbox API login, Instant-On | Cloud-assisted | Both | Not verified for Series | Old | https://github.com/unknownskl/homebridge-smartglass |
| Schamper/xbox-remote-power | Node/CLI | Live ID packet, optionally WAN port forward | Local | On | Xbox One only | Old | https://github.com/Schamper/xbox-remote-power |
| Kyngo gist | Node script | UDP packet every 100 ms | Local | On | Xbox One X, sleeping (2021-01) | 2021 | https://gist.github.com/Kyngo/a5d4aa7867f647b67b93cc9e50f3341b |
| Unfolded Circle uc-intg-xbox | UC Remote | xccs | Cloud | Both | Listed | Recent | https://github.com/mase1981/uc-intg-xbox |
| The Driver Cave Xbox | Control4 | "Local network control"; on via Microsoft account | Off local (claimed), on cloud | Both | Listed Series X|S, no test stated | Undated, `xbox-ip-v17.c4z` | https://thedrivercave.com/xbox-control4-driver/ |
| RTI "Xbox One Power" | RTI | UDP on, power sense | Local | On | Xbox One, 2015; Series unlisted (snippet) | 2015 | https://driverstore.rticontrol.com/driver/mydevice-xbox-one-power |
| Control4 stock Xbox driver | Control4 | IR | Local | Both | Works on S/X per forum users | 2026 reports | c4forums links in 2.5 |

No Crestron, Savant, URC, ELAN or Josh.ai Xbox power driver found; no openHAB, Hubitat, Domoticz or Node-RED binding found (Hubitat has a Xbox One UDP-packet thread, https://community.hubitat.com/t/switching-on-an-xbox/38095, 2020) [absence of evidence only]. Many AV-forum sources were snippet-only (403/402).

## 4. DriverWorks feasibility

SDK paths under `~/c4-tools/reference/`; web claims unverified on a controller.

- UDP send: `C4:CreateNetworkConnection(binding, ip, "UDP")`, `C4:NetPortOptions`, `C4:NetConnect`, `C4:SendToNetwork(binding, 5050, data)` (`docs-driverworks-api/source/includes/32_serial_network_device/_1-CreateNetworkConnection.md`, `_25-NetPortOptions.md`, `_20-SendToNetwork.md`; data may contain NULs). Fundamentals `docs-driverworks-fundamentals/source/includes/11_connections/_7-USERDATAGRAMPROTOCOL.md` says NetConnect is not needed; the Hue repo's `src/hue_bridge/bridge/discovery.lua` header shows hardware evidence on OS 3.4.2/3.4.3 that a UDP binding needs NetConnect [documented]. Do not create the connection in OnDriverInit.
- UDP receive: `ReceivedFromNetwork(binding, port, data)` has no sender address before OS 4.0.0 (`_15-ReceivedFromNetwork.md`). Alternative: `C4:CreateServer(port, "", true)` with `OnServerDataIn(handle, data, address, port, id)` (`33_server_sockets/_2-CreateServer.md`, `_5-OnServerDataIn.md`) gives sender; the AWOL driver (`~/projects/c4-awolvision-driver/src/awol_projector/driver.lua` ~623-637, ~1019) uses it, hardware-verified per its notes [documented].
- Source port: `MIRROR_UDP_PORT` makes source port = destination port (`_25`); whether the console needs replies on 5050 and whether 5050 is free on the controller is untested [assumed].
- Broadcast: `C4:SendBroadcast(payload, destPort, [sourcePort])` from 2.10.0, sourcePort only from 4.0.0 (`_18-SendBroadcast.md`); multicast 239.255.255.250 untested in a driver (Hue used 224.0.0.251:5353 on a UDP binding, worked). Unicast to the console IP is enough for ON.
- WoL: `C4:SendWOL(mac, port)` (`_22-SendWOL.md`).
- Crypto: `C4:Encrypt/Decrypt` (`6_encryption/_2-Encrypt.md`, `_4-Decrypt.md`); low-level AES/Blowfish removed from OS 4.0.0; AES-128-CBC availability on 3.4.3 unknown until `C4:GetSupportedCiphers()` (`_7`) is run. `C4:Hash` (`_9-Hash.md`, SHA256 shown; SHA-512 unconfirmed, `C4:GetSupportedDigests()` `_8`), `C4:HMAC` (`_10-HMAC.md`), `C4:Base64Encode/Decode`. `bit` library is LuaJIT BitOp on OS 3, single-byte caution (`17_handling_binary_data/_1-OS3BINARYDATA.md`, `_2-USINGBITLIBRARY.md`); LuaJIT selectable per driver (`7_driverworks_and_luajit/_1-OS3LUAJIT.md`).
- No ECDH, no EC key agreement; only `C4:GenerateCSR_ECC` (`_5-GenerateCSR_ECC.md`), which is not key agreement. Pure-Lua P-256 would be needed [grep of SDK and drivers-common-public found nothing, per researcher]. Randomness: `C4:UUID("RANDOM")` or `math.random` (weak).
- Certificate: no API exposes a peer cert (Hue notes); the SmartGlass cert arrives in the 0xDD01 payload and needs a hand-written DER parser, or the owner types the Live ID in.
- Verdict: ON feasible, small, no crypto. Discovery feasible. OFF (local) not feasible with documented APIs alone and may be unsupported by the console.

## 5. Corner cases to decide before building

Each needs an automatic / offered / forbidden-without-a-click decision in the driver contract.

- Energy-saving mode: no wake possible [documented]. Driver must say so (property text) rather than retry forever; never change the console's setting.
- Sleep falling back to shutdown after the active-hours window [documented: Microsoft news 2023-01-11, 2023-02-15; whether a "never shut down" setting exists is unverified]: https://news.xbox.com/en-us/2023/01/11/xbox-carbon-aware-console-sustainability/ . A wake that fails at night is not a driver fault.
- Default power mode: sources conflict on the 2022 energy-saving default (NRDC via Trusted Reviews says Instant-On shipped on; Microsoft says Insiders' Series consoles were switched to Shutdown). Do not assume the default; read the console.
- Firmware updates changing behaviour: SmartGlass on Series is undocumented by Microsoft (only the 360 and One SmartGlass apps were retired, no statement on UDP 5050); re-test after each console OS update.
- IP change / DHCP: unicast would miss; use broadcast plus unicast, or rediscover via 0xDD00; recommend a DHCP reservation and never an auto-rewrite of a saved address without a click.
- Live ID: from discovery cert CN or typed in; changes after factory reset or console replacement; store it, offer a change, never overwrite it silently. Discovery needs the console awake (does it answer when asleep: unknown).
- Wake lands while already on: power-on packet has no reply; harmless but state sensing is needed to avoid a toggle assumption (the stock IR driver's on-then-off glitch is the cautionary case).
- Power-off during a game or update: PowerOff may interrupt a save or update; forbidden without a click; an update download in Sleep may keep the console busy.
- Asleep vs off detection: no local power-state event; projects poll (HA 10 s cloud, Gladys 60 s) or use ping/UPnP. Whether a Sleep console answers 0xDD00 or ping is unverified; polling cadence must state its reason.
- Network standby settings reset: a firmware or settings reset may revert to energy saving; surface as a diagnostic.
- Off then drop-off: homebridge-xbox-tv README reportedly says the console can leave the network after Power OFF and fail to wake [unverified].
- Multiple consoles: key everything by Live ID, one binding/port per driver instance; 0xDD02 broadcast with the wrong ID wakes only the matching console.
- Console behind a different VLAN: broadcast fails; unicast needed (Homey's cloud fallback exists for that reason).

## 6. Recommendation and hardware test plan

Recommendation: do not build off-over-IP yet. Build discovery and power-on only if the tests below pass; keep IR or the existing no-control driver for off, and report cloud as context only. Local OFF only if the Python anonymous test succeeds (then consider pure-Lua P-256, large); otherwise leave off to the owner's baseline.

Tests, each under a minute, read-only first, console on 192.0.2.50 with Live ID FD00112233445566. Settings (Sleep power mode, remote features, "Allow connections from any device") are changed by the owner; record the state in each result.
1. VM Python (OpenXbox discover, unicast and broadcast, console awake): does it answer 0xDD00? Record flags (AllowAnonymousUsers), name, certificate CN. Read-only.
2. Same discovery with the console in Sleep: does it answer? (settles asleep detection).
3. 0xDD02 with header version 0, unicast, console in Sleep, 5 tries at 100 ms; note whether it wakes. Then version 2; then broadcast and multicast.
4. MAC magic packet on UDP 9 and 7 in Sleep (WoL question).
5. On the controller dev loop: log `C4:GetSupportedCiphers()` and `C4:GetSupportedDigests()`; send the 0xDD02 packet from a UDP binding (and test source port 5050 via MIRROR_UDP_PORT) to confirm the Lua path matches the Python capture.
6. Only with the owner's go-ahead (changes console state): OpenXbox anonymous `power_off`; note result. Then repeat with the console on after Sleep to see if it stays reachable.
7. Optional: inspect or capture the Driver Cave `xbox-ip-v17.c4z` 7-day trial to learn how its power-off works on Series.

Record each result with "verified on the house Series X on <date>" or "assumed".

## 7. Open questions

1. Does a Series X in Sleep wake from a unicast 0xDD02, and with which header version (0 or 2)?
2. Does a MAC magic packet wake it (UDP 7/9)?
3. Does the console set AllowAnonymousUsers, and does it accept an anonymous encrypted PowerOff?
4. How does the Driver Cave driver power off a Series X locally, and what does it send?
5. Does Sleep drop to full shutdown after active hours, and is there a never-shut-down option? (Microsoft's support.xbox.com is JS-rendered; nobody read it.)
6. Does the console drop off the network after a local power-off?
7. Is the official Xbox app's wake local or cloud?
8. On OS 3.4.3, are AES-128-CBC and SHA-512 listed, and can a UDP binding send from source port 5050?
9. Which console OS version does the owner's console run; has any 2024-2026 update changed the above?
10. Was the 2022 energy-saving default real (conflicting NRDC vs Microsoft sources)?
11. Power-on header version evidence: no source says which a Series accepts.
