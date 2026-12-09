# Control4 AV guidelines: the checklist for a media source that switches rooms

Rule (`CLAUDE.md`, "Control4 AV guidelines"): the driver behaves the way
Control4's own AV devices and rooms do, and follows Control4's published
guidance for function and UI. This file is the checklist that rule points
to. Every row paraphrases one expectation, cites where it comes from, applies
it to this driver as it runs on the house (build 59), and gives a status.

This driver is a `media_player` **source** that does more than a plain one:
it reads the console's real power state from the console itself, turns its
room on to the Xbox when the console is woken by hand and off when it
sleeps, can wake and sleep the console through Xbox Live when a room picks
it or turns off, and sends navigation and media commands to the console over
a local SmartGlass session ([`power-design.md`](power-design.md), sections 11
to 13f). So the rows that matter most are those about a driver that selects
sources and turns rooms off (3.2) and the navigation surface; volume (3.3)
does not apply, since the Xbox has no volume to send.

Ported 2026-12-09, with the scaffold (#1), from the Apple TV companion's
checklist (corytron/c4-appletv-companion@4f065da `docs/c4-av-guidelines.md`,
rows G1 to G71, which in turn follows the AWOL projector and Hue projects'
checklists). The row ids are ATV's, so a row means the same thing in every
project; the rows that cannot apply say why. Unlike ATV's, this checklist was
filled in after the driver ran on the house, so every row carries its final
status: **Met**, **Departed** (with a numbered departure in section 3, D1 to
D7), **Not applicable** (with the reason) or **Open** (a gap that is known
and not yet fixed).

Everything here is in our own words. Only the names of commands,
notifications, capabilities, properties, variables and XML elements are
taken from the sources as they are spelled there.

## 1. Sources and short names

The local copies under `~/c4-tools/reference/` are Snap One's DriverWorks
SDK reference. They are for reading only and never copied into this
repository.

| Short name | Path or URL |
|---|---|
| PP | `~/c4-tools/reference/docs-driverworks-proxyprotocol/source/includes/`; sub-folders **BP** `116_proxy_and_protocol_best_practices/`, **RXC** `19_receiver_capabilities/`, **RXN** `20_receiver_protocol_notifications/`, **RXP** `21_receiver_proxy_commands/`, **AVC** `8_audio_video_switch_proxy_commands/`, **AMP** `4.5_amplifier_proxy_capabilities/`, **DVD** `16_dvd_player_proxy_commands/` |
| FUND | `~/c4-tools/reference/docs-driverworks-fundamentals/source/includes/` |
| API | `~/c4-tools/reference/docs-driverworks-api/source/includes/` |
| XML | `~/c4-tools/reference/docs-driverworks-xml/source/includes/` |
| COMMON | `~/c4-tools/drivers-common-public/` (Snap One's helper library; read for patterns only, never vendored) |
| C4-ROOM | <https://docs.control4.com/help/c4/software/cpro/dealer-composer-help/content/composerpro_userguide/room_connection_types.htm> |
| C4-SEARCH | <https://docs.control4.com/help/c4/software/cpro/dealer-composer-help/content/composerpro_userguide/using_the_search_tab.htm> |
| CERT | "Connects with Control4 Certified Overview" (Snap One, 2020), <https://github.com/snap-one/docs-driverworks/tree/master/driver_certification> |
| EC4, ECX | This project's edge-case notes: [`edge-cases-control4.md`](edge-cases-control4.md) and [`edge-cases-xbox.md`](edge-cases-xbox.md) |
| PD | [`power-design.md`](power-design.md), the feature contract and test log |

Markers: **REPORTED** is taken from Snap One's sample or library code, a
community driver or a sibling project, not from Control4's documentation;
**OWNER** is a rule of the owner's, recorded beside Control4's guidance where
the two meet.

## 2. The checklist

Columns: **Id** (never reused or renumbered); **Requirement** (our words);
**Source**; **This driver** (how it applies); **Status**.


### 2.1 Proxy contract

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G1 | Declare at most one proxy, and keep that choice (one or none) for the life of the driver: Director creates a proxy and its bindings only when a device is added, so adding, removing or changing one in an update corrupts the projects that hold it. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md`; XML `15_common_xml/_31-proxies.md`, `_32-proxy.md` | One `media_player` proxy (binding 5001), unchanged since the first install on the house. | Met |
| G2 | Take proxy commands in `ReceivedFromProxy` on the proxy binding, and programming commands and Composer actions in `ExecuteCommand` (actions arrive as `LUA_ACTION`). | API `25_proxy/_5-ReceivedFromProxy.md`; API `5_director_command/_1-ExecuteCommand.md` | `ReceivedFromProxy` takes ON, OFF and the remote's keys; `ExecuteCommand` takes the five actions (`LUA_ACTION`). | Met |
| G3 | For each proxy command it receives, send the documented notification for what happened, from the device's own answer; Director ignores a notification for which no command was sent. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md` | The driver sends no proxy notifications at all: it has no volume, level or media state to report. The console's state is on Power State, the variables POWER_STATE and AWAKE and the events (G44). | Departed: a simple source with nothing to report back |
| G4 | Send notifications with `C4:SendToProxy` on the proxy binding; a notification without parameters still passes an empty table. | API `25_proxy/_6-SendToProxy.md` | No notification is sent (G3). | Not applicable, because no notification is sent |
| G5 | Accept any command name, including names the proxy pages leave out, and log an unknown one at debug level instead of failing. | PP RXP and AVC (the command lists differ between proxies) | A proxy command the driver does not carry out is logged at debug level (`proxy command X not used`); `START_`/`STOP_` forms of a key are taken as the key. | Met |

### 2.2 Room logic: a driver that turns rooms on and off

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G6 | Source selection and pathing belong to Control4's own UI and algorithms; a driver selecting sources by itself is discouraged. A driver that does so anyway lets the dealer set it up on its Properties page, naming the room, and the behaviour can be switched off: never forced. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md` | The driver acts on its own room only (`C4:RoomGetId`), switched by **Room Follows Console**, **Switch From Another Source** and **Room Off Delay (s)**. It is **On by default** (owner, 2026-12-08: the most important use) and there is no room picker. | Departed: default On, own room only (owner's choice, D1) |
| G7 | A change made outside Control4 does not move the room: Director ignores AV notifications it did not ask for and never runs its pathing backwards. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md` | A hand wake is not a proxy notification: the room follows by room commands only, under G6's switch. Verified on the house 2026-12-09 12:45:59 ([`power-design.md`](power-design.md), 13f). | Met |
| G8 | Read a room through documented calls: a listener on the room's variable 1000 (`CURRENT_SELECTED_DEVICE`); its first callback is a reading, not a change; the value is read again just before acting. | API `36_variable/_10-RegisterVariableListener.md`, `_9-OnWatchedVariableChanged.md`, `_12-ListofRoomVariables.md`, `_5-GetDeviceVariable.md` | A listener on the own room's variables 1000, 1010, 1026, 1027, 1030; the first reading after a start is a baseline; the value is read again before acting ([`power-design.md`](power-design.md), section 12). | Met |
| G9 | Act on a room only with commands Control4's own code sends, and verify each by watching variable 1000 afterwards: `SELECT_VIDEO_DEVICE` (Snap One's minidriver sample) and `ROOM_OFF` (Snap One's helper library) are not in the API reference; `C4:SendToDevice` returns nothing and confirms nothing. | API `32_serial_network_device/_19-SendToDevice.md`; FUND `21_universal_minidrivers/_1-OVERVIEW.md`; COMMON `global/msp.lua` (REPORTED) | `SELECT_VIDEO_DEVICE {deviceid}` and `ROOM_OFF` to the own room, one command per change, verified on variable 1000; at most 6 automatic room commands in 2 minutes. Verified on the house. | Met, with D2 (commands outside the API reference) |
| G10 | Control4's own precedent for a driver changing a room's source is narrow and property-gated: its minidriver switcher acts only in rooms already on a related source. | FUND `21_universal_minidrivers/_1-OVERVIEW.md` | A hand wake switches a room that is on another source to the Xbox when **Switch From Another Source** = Yes (the default, owner's choice); No leaves the room. | Departed: switches from another source by default (owner's choice, D1) |
| G11 | Turn a room off only where this source is still the room's source: Snap One's media library sends `ROOM_OFF` only to rooms whose current service is its own. | COMMON `global/msp.lua` (REPORTED); EC4 §2.4 | A sleep turns the room off only while the Xbox is still its source, after Room Off Delay (default 2 s). | Met |
| G12 | Whatever the driver does to a room by itself, a dealer can also do in programming, so that automation can stay off and the dealer keeps control: the driver's events, variables and conditionals carry what the room logic uses. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md` (the dealer's own programming as the alternative); FUND `10_conditionals/_1-OVERVIEW.md` | Events Xbox Woke, Xbox Slept, Turned Room On, Turned Room Off and the variables POWER_STATE and AWAKE carry what the room logic uses; Room Follows Console Off leaves the room to programming. | Met |
| G13 | Do not fight the other drivers in the path: pathing sends the source's own driver its commands, and a driver that repeats a selection repeats them. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md`; EC4 cases C1 to C6 | Never repeat a selection; no room-on within 20 s of a person's Room Off or of the room leaving the Xbox; a wake within 20 s of the room selecting the Xbox is Control4's own and selects nothing ([`power-design.md`](power-design.md), section 12). No other driver is in the path. | Met |
| G14 | Each driver in the path handles its own proxy's commands and notifications; another driver does not speak for it. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md`; DVD `_27-OFF.md`, `_28-ON.md` (what `ON` and `OFF` mean for a source proxy) | This driver is the source's own driver: it answers the proxy's ON (wake through Xbox Live) and OFF (sleep, only when no other room has the Xbox selected). It speaks for no other device. | Met |
| G15 | Linked rooms and media scenes change what a room's variables say and what Room Off does. | API `36_variable/_12-ListofRoomVariables.md` (the room variables); EC4 §1.2 | The room's link and media-scene variables are read and never decisive; the driver acts anyway ([`edge-cases-control4.md`](edge-cases-control4.md)). Covered by specs; not separately tried on hardware. | Met (specs only) |
| G16 | The dealer chooses the rooms: no documented call lists the rooms in which a device is a source, and the driver's room picker is a device selector of rooms. | EC4 §1.4; FUND `15_composerpro_interface_into_the_sdk/_3.1-DEVICESELECTOR.md`; XML `20_properties/_55-multiselect.md` | No picker: the driver watches the room it is installed in (D1). A console shared by two rooms has one driver device per room only if the dealer adds one. | Departed: own room only (D1) |

### 2.3 Volume

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G17 | A room's volume goes to the device the dealer set as its volume end point (video and audio volume are set per room, not per source). | C4-ROOM (as read by EC4 and AWOL) | The Xbox has no volume of its own to send: the room's volume end point is the receiver or display the dealer binds through the HDMI Audio Out connection. The driver handles no volume command. | Departed: no volume (D3) |
| G18 | Volume and mute commands come as steps (`PULSE_VOL_UP`, `PULSE_VOL_DOWN`), ramps (`START_VOL_UP` … `STOP_VOL_UP` and the down pair), a level (`SET_VOLUME_LEVEL`) and mute (`MUTE_ON`, `MUTE_OFF`, `MUTE_TOGGLE`); handle what the capabilities claim (G19) and log the rest. | PP RXP `_36-PULSEVOLDOWN.md`, `_37-PULSEVOLUP.md`, `_63-STARTVOLDOWN.md`, `_64-STARTVOLUP.md`, `_77-STOPVOLDOWN.md`, `_78-STOPVOLUP.md`, `_49-SETVOLUMELEVEL.md`, `_12-MUTEOFF.md` to `_14-MUTETOGGLE.md`; AVC `_36-PULSEVOLDOWN.md`, `_37-PULSEVOLUP.md`, `_53-SETVOLUMELEVEL.md`, `_14-MUTEOFF.md` to `_16-MUTETOGGLE.md` | No volume command is handled; a volume or mute command from a Navigator is logged and ignored (G5). | Not applicable, because the driver has no volume |
| G19 | Capabilities say which volume controls exist (`has_up_down_volume_control`, `has_discrete_volume_control`, `has_discrete_mute_control`, `has_toggle_mute_control`); claim only what works. | PP RXC `_19-HASUPDOWNVOLUMECONTROL.md`, `_13-HASDISCRETEVOLUMECONTROL.md`, `_11-HASDISCRETEMUTECONTROL.md`, `_15-HASTOGGLEMUTECONTROL.md`; AMP (the same flags) | The capabilities declare no volume control (`driver.xml`). | Not applicable, because the driver has no volume |
| G20 | Send `VOLUME_LEVEL_CHANGED` and `MUTE_CHANGED` only from what the device reported. | PP RXN `_10-VOLUMELEVELCHANGED.md`, `_6-MUTECHANGED.md`; PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md` | Neither notification is sent. | Not applicable, because the driver has no volume |
| G21 | `throttled_vol_ms_rate` sets how often the OS 3 Navigator's volume slider sends while dragged (750 ms by default; under 200 ms is not recommended): set it to what the device can absorb. | PP BP `_4-OS3NAVIGATORUIANDVOLUMECONTROL.md` | No volume slider belongs to this driver. | Not applicable, because the driver has no volume |
| G22 | A ramp started by `START_VOL_*` stops at its `STOP_VOL_*`, and never runs on if the stop is lost. | PP RXP `_63`, `_64`, `_77`, `_78` (the start and stop pairs) | No ramp is started. | Not applicable, because the driver has no volume |
| G23 | Volume for a room whose source is not this driver's goes where it went before the driver was installed. | C4-ROOM; PD | Volume for every source goes where Control4 sends it: the driver takes none of it. | Met |
| G24 | Nothing relies on HDMI-CEC; Control4 is the source of truth. | OWNER | Nothing relies on HDMI-CEC: the console's state comes from SmartGlass discovery and its keys over a SmartGlass session; the console's own HDMI-CEC settings are the owner's. | Met |

### 2.4 Connections and the network

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G25 | Binding ids stay in their documented ranges and types (control, proxy, audio and video, network, room). | FUND `11_connections/_1-OVERVIEW.md`; XML `15_common_xml/_34-connections.md` | Proxy 5001 (type 2), HDMI Out 2000 (video, type 5) and HDMI Audio Out 4000 (audio, type 6), all in their documented ranges. | Met |
| G26 | A room connection uses id 7000 and the classes of what it carries (`VIDEO_SELECTION`, `AUDIO_SELECTION`, `AUDIO_VOLUME`); Composer's automatic room binding expects that id. | PP BP `_2-AUTOBINDINGSANDTVDRIVERS.md`; XML `15_common_xml/_34-connections.md` | No room connection (7000): there is no volume route (D3). | Not applicable, because the driver has no volume |
| G27 | Network I/O through documented calls: a TCP client object for a long-lived connection, a dynamic network binding for UDP; a device on a static binding is addressed by the dealer on Composer's Network tab. | API `14_lua_tcp_client/_1-Overview.md`; API `32_serial_network_device/_1-CreateNetworkConnection.md`, `_25-NetPortOptions.md`, `_23-NetConnect.md`, `_20-SendToNetwork.md`; C4-NETTAB (as read by AWOL) | A UDP dynamic binding (6001) to the console's port 5050 at the **IP Address** property for discovery and the SmartGlass session; Xbox Live over `C4:url`. The address is typed by the dealer, as the console must have a fixed address. | Met |
| G28 | Suppress connection events, so that Director does not fire device online and offline events that make rooms clear their media cache. | API `7_event/_8-SupressingSystemEvents.md`; API `32_serial_network_device/_23-NetConnect.md` | The UDP binding's connection events are not suppressed in the code; no room media list has been seen to flicker on the house. | Open |
| G29 | Report a network binding's state with `C4:SetBindingStatus`, or Composer's network tools show it offline. | API `32_serial_network_device/_17-SetBindingStatus.md` | `C4:SetBindingStatus` is not called for the UDP binding. | Open |
| G30 | Connections may only be added in an update, never removed, retyped or redefined. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md` | The frame (proxy, connections, capabilities, event ids and names, variable order) is frozen by the device on the house; `tests/spec/driver_spec.lua` and the release checklist section 0 hold it ([`release-checklist.md`](release-checklist.md)). | Met |

### 2.5 Composer surface

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G31 | Fill the driver's header (`<name>`, `<manufacturer>`, `<model>`, `<creator>`, `<created>`, `<modified>`, `<version>`); Composer's Search tab shows manufacturer and model, and dealers filter by them. | XML `15_common_xml/_20-manufacturer.md`, `_20.1-name.md`, `_20.2-model.md`, `_15-creator.md`, `_21.1-created.md`, `_24-modified.md`, `_25-version.md`; C4-SEARCH (as read by AWOL) | "Series X Media Source (community)", manufacturer "Microsoft", model "Xbox Series X (simple source)", creator `c4-xbox-driver`; the copyright line says it is not affiliated with Microsoft or Snap One. | Met |
| G32 | `composer_categories`, `controlmethod` IP and the `control` type match what the driver is. | XML `15_common_xml/_100-composercatagories.md`, `_29-controlmethod.md`, `_28-control.md` | Audio/Video; `control` `lua_gen`, control method `other`. | Met |
| G33 | Information rows are read-only; editable rows carry a tooltip. | XML `20_properties/_10-property.md`, `_25-readonly.md`, `_30-tooltip.md`; FUND `15_composerpro_interface_into_the_sdk/_1-PROPERTIES.md` | Status rows are read-only (Driver Version, Console Name, Power State, Last Command, Consoles In Account, the four Sign-in rows, Last Room Action, Remote Status); the editable rows are Client ID, Live ID, IP Address, Room Follows Console, Switch From Another Source, Room Off Delay, Remote, Remote Idle Close and Debug Mode. | Met |
| G34 | `Driver Version` shows the build; on a controller too old for the driver, the driver says so there. | XML `20_properties/_10-property.md`; COMMON `global/msp.lua` (pattern only) | `Driver Version` shows the build, or `<build>-dev` for a dev build. | Met |
| G35 | A logging switch; Director's log for what must keep its order. | FUND `15_composerpro_interface_into_the_sdk/_1-PROPERTIES.md`; API `13_log/_1-Debuglog.md`, `_2-Errorlog.md` | `Debug Mode` Off/On. | Met |
| G36 | Status texts say what is wrong and what to do, short enough for Composer's column. | XML `20_properties/_25-readonly.md`; FUND `15_composerpro_interface_into_the_sdk/_1-PROPERTIES.md` | Last Command and the Sign-in Status say what failed in plain words (sign-in needed, Remote features off, cloud unreachable, console not in this account); Remote Status says Connecting, Connected, Idle, Closed: reason, Unavailable: reason or Off; Last Room Action says what was done and why. | Met |
| G37 | A password property shows asterisks but is not protected: anyone who can print the driver's properties can read it. Keep secrets out of properties; persist them as driver data. | FUND `15_composerpro_interface_into_the_sdk/_1-PROPERTIES.md`; FUND `24_persisting_driver_data/_1-PERSISTINGDRIVERDATA.md`; API `26.5_persistence/_4-PersistSetValue.md` | Tokens are persisted encrypted as driver data (`PersistSetValue ... true`), never in a property or a log line; the sign-in code and URL are shown only while a sign-in is pending (they are one-time, not a key). | Met |
| G38 | Property mechanics: the driver's own `C4:UpdateProperty` does not call `OnPropertyChanged`; a row can be hidden with `C4:SetPropertyAttribs`. | API `24_properties/_3-OnPropertyChanged.md`, `_4-SetPropertyAttribs.md`, `_5-UpdateProperty.md` | Properties the driver updates itself do not loop; Sign-in Code and URL are hidden with `C4:SetPropertyAttribs` when no sign-in is pending. | Met |
| G39 | Actions are for installation and set-up, not daily use; if any has a `sort_order`, all do, each unique. | FUND `15_composerpro_interface_into_the_sdk/_6-ACTIONS.md`; XML `30_actions/_45-sortorder.md` | Five actions: Start Xbox Live Sign-in, Sign Out, Power On Console, Power Off Console, Read Console State; none is for daily use that a room's source button does not already do. | Met |
| G40 | The Documentation tab ships in the package under `www/` and is named by `<documentation>`; Control4's update guidance suggests a changelog in it. | XML `15_common_xml/_70-documentation.md`; FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md` | `www/documentation.html`, generated by `tools/build.sh` from [`driver-manual.md`](driver-manual.md), with the changelog at its end ([`changelog-design.md`](changelog-design.md)). | Met |
| G41 | `print` goes to the Lua tab, not always in order, and only while that tab is open; Director's log keeps order. | API `9_helper/_14-print.md`; FUND `15_composerpro_interface_into_the_sdk/_7-LUA.md` | Generic. | Met |
| G42 | Icons: a small and a large icon shipped in the package; without them the proxy's or a default icon shows. | FUND `19_driver_icon_management/_1-DRIVERICONMANAGEMENT.md` | Own low-poly icons for the Composer list and the Navigator's Watch list (70 to 1024 px), never Microsoft's logo or product art. | Met |
| G43 | Device pickers in properties name another device or rooms, single or multiple. | FUND `15_composerpro_interface_into_the_sdk/_3.1-DEVICESELECTOR.md`; XML `20_properties/_55-multiselect.md` | No device pickers: the driver has no property naming another device. | Not applicable, because the driver has no device picker |

### 2.6 Programming surface

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G44 | Events have fixed ids, a description holding `NAME`, a `sort_order`, and fire with `C4:FireEvent` or `C4:FireEventByID`, never in `OnDriverInit`. | XML `40_events_xml/_1-INTRODUCTION.md`, `_15-id.md`, `_25-description.md`; FUND `12.5_Events/_10-SORTINGEVENTSINCOMPOSERPRO.md`; API `7_event/_3-FireEvent.md`, `_4-FireEventByID.md` | Events 1 to 4 with fixed ids, `NAME` in the description and a `sort_order`; fired with `C4:FireEvent`, not in init. | Met |
| G45 | Variables are added in `OnDriverInit`, always in the same order; BOOL values are "1" and "0"; `C4:SetVariable` only after init. | API `36_variable/_1-AddVariable.md`, `_7-SetVariable.md`; FUND `28_api_specific_info/_2-DRIVERINIT.md` | POWER_STATE and AWAKE added in `OnDriverInit`, always in that order. | Met |
| G46 | Conditionals answer in `TestCondition`; types include ROOM; dynamic conditionals need OS 4.1. | FUND `10_conditionals/_1-OVERVIEW.md`, `_4-USINGTHETESTCONDITIONFUNCTION.md`, `_9-XMLINAROOMTYPECONDITIONAL.md` | No conditionals are declared: dealers use the variables and events. (A "console is awake" conditional would be a later addition.) | Departed: none declared (D4) |
| G47 | Commands keep stable names and parameters, with `NAME` and parameter placeholders in their descriptions. | FUND `9_commands/_1-COMMANDS.md` | No programming commands are declared; the five actions are Composer's. | Departed: actions only (D4) |
| G48 | Programming texts read as a sentence after "When" or "If", in Control4's words. | XML `40_events_xml/_25-description.md`; FUND `10_conditionals/_1-OVERVIEW.md` | Events read "When Xbox Woke..." style: "Xbox Woke", "Xbox Slept", "Turned Room On", "Turned Room Off". | Met |
| G49 | Events fire for real changes only: never for a first reading after a start, an update or a reconnect. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md` (changes made outside Control4 are the driver's to report on its own surfaces); EC4 case L2 | The first reading after a start, an update or a reconnect is a baseline: no event, no room action. A sleep needs two silent checks, a wake one answer ([`power-design.md`](power-design.md), section 12). | Met |

### 2.7 Behaviour

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G50 | Detect a dead link with a light heartbeat; after missed answers treat the device as unreachable and reconnect; a command sent meanwhile fails unless the driver keeps it. | FUND `23_command_handling_and_dropped_connections/_1-COMMANDHANDLINGANDDROPPEDCONNECTIONS.md` | Discovery every 1 s while asleep (a wake seen in about 1 to 3 s) and every 4 s while awake; a remote session has a 3 s heartbeat only while open. | Met, with D5 (probing a sleeping console) |
| G51 | Be polite to the device: one request in flight, poll no more than needed, no fast repeating timers (Director skips timers when it falls behind). | FUND `23_command_handling_and_dropped_connections/_1-COMMANDHANDLINGANDDROPPEDCONNECTIONS.md`; API `34_timer/_1-SetTimer.md` | One discovery probe set at a time (3 probes 0.5 s apart); no session is opened without a key; cloud reads only after a command, at start and on request. | Met |
| G52 | Never block Director: network I/O through callbacks, waits through timers, never a loop that spins. | API `14_lua_tcp_client/_1-Overview.md`; API `34_timer/_1-SetTimer.md` | Network I/O through callbacks and timers; the crypto is lua-openssl (native). No spinning loops. | Met |
| G53 | Initialise in two steps: `OnDriverInit` only for what the safe-usage table allows, the rest in `OnDriverLateInit`, by init type. | FUND `28_api_specific_info/_2-DRIVERINIT.md`; API `22_miscellaneous/_25.2-SafeUsageTable.md` | Variables in `OnDriverInit`; the UDP binding, room listeners, timers and the monitor in `OnDriverLateInit`. | Met |
| G54 | After a start or an update, learn the device's state and do not act on it. | PP BP `_1-AVPATHINGUNSOLICITEDNOTIFICATIONSANDCONTROL4UI.md` (commands come from Control4's UI); FUND `24_persisting_driver_data/_1-PERSISTINGDRIVERDATA.md` (runtime state is not kept) | A start, an update or a reconnect takes a reading and never acts on it; overnight update wakes do not answer discovery, so the room never turns on at night ([`power-design.md`](power-design.md), section 13e). | Met |
| G55 | Clean up in `OnDriverDestroyed`: cancel timers, close connections. | API `22_miscellaneous/_24-OnDriverDestroyed.md`; FUND `28_api_specific_info/_3-DRIVERINIANDDESTRUCT.md` | There is no `OnDriverDestroyed` in the driver: an update or reload drops the SmartGlass session without a Disconnect and the console times it out. It has not been measured whether a reconnect straight after an update is delayed. Worth adding (it would close the session and the UDP binding). | Open (not met) |
| G56 | Persist settings, not runtime state; do not write persisted values for nothing. | FUND `24_persisting_driver_data/_1-PERSISTINGDRIVERDATA.md`; API `26.5_persistence/_4-PersistSetValue.md` | Tokens and the console's identity are persisted; the last power state never is. | Met |
| G57 | While the device is unreachable, say so (status, a variable, an event) and drop what can no longer be done, with a reason. | FUND `23_command_handling_and_dropped_connections/_1-COMMANDHANDLINGANDDROPPEDCONNECTIONS.md` | Asleep, Unknown (no answer yet or another console answered) and the cloud-side failures are told apart on Power State, Last Command and Remote Status. | Met |
| G58 | Follow the device when its address changes, or say plainly that it does not. | API `32_serial_network_device/_16-SetBindingAddress.md`, `_28-OnNetworkBindingChanged.md` (for a static binding) | The driver finds the console (SSDP, then a unicast SmartGlass discovery naming its Live ID) and writes **IP Address** when it answers elsewhere with the same Live ID; a sleep is believed only after a broadcast check finds it silent everywhere ([`discovery-design.md`](discovery-design.md)). A different console at the address reads Unknown and starts a search. | Met (#17) |
| G59 | Use the controller's documented crypto calls where they exist, check them at run time, and say plainly when none is available. | API `6_encryption/_9-Hash.md`, `_10-HMAC.md`, `_8-GetSupportedDigests.md` | lua-openssl (`require 'openssl'`, controller OS 3.4.1 or later on the house) for ECDH P-256, AES-128-CBC and HMAC-SHA256; no fallback in plain Lua. The minimum OS in `driver.xml` is 3.3.0, so on 3.3.x to 3.4.0 the remote and sign-in cannot work. | Departed: no fallback (D7) |

### 2.8 Updating a released driver

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G60 | Never remove, renumber, rename or retype events, commands or variables; adding is safe; variables keep their creation order. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md`; API `36_variable/_1-AddVariable.md` | Events and variables frozen with the frame (G30); nothing removed since build 1 on the house. | Met |
| G61 | Properties may be added and removed between versions; retype one with care. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md` | Properties were added over the builds; none retyped. | Met |
| G62 | Keep the Lua engine (the `jit` attribute) the same in every update. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md`; FUND `7_driverworks_and_luajit/_1-OS3LUAJIT.md`; XML `15_common_xml/_71-script.md` | DriverWorks with the default engine, unchanged. | Met |
| G63 | Raise `<version>` and the modified date with every build, and keep a changelog in the documentation. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md`; XML `15_common_xml/_24-modified.md`, `_25-version.md` | `<version>` is the commit count; the changelog is at the end of the Documentation tab. | Met |
| G64 | Declare a minimum OS; check the OS at run time too; know which features are newer than the minimum. | FUND `14_updating_released_drivers/_1-UPDATINGRELEASEDDRIVERS.md`; API `9_helper/_9.5-getroomid.md` (an example of a 4.1 call) | `minimum_os_version` 3.3.0; lua-openssl from 3.4.1 is the real floor for the remote and sign-in (D7). | Departed: stated floor below the real one (D7) |
| G65 | New hardware or a new control protocol gets a new driver with its own name and file name, not an update. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md` | Another console or protocol would be a new driver. | Met |
| G66 | Update in place: every binding, property and programming line is kept; deleting and re-adding loses them. | FUND `14_updating_released_drivers/_2-DRIVERUPDATECONSIDERATIONS.md` | Every install on the house is an update in place; the manual and the Composer checklist say never to re-add ([`composer-checklist.md`](composer-checklist.md), step 2). | Met |
| G67 | `<replaces>` makes Director remove the named driver from the project without warning. | XML `15_common_xml/_33.5-replaces.md` | Never declared. | Met |
| G68 | Automatic driver updates work only for drivers in Control4's online database. | FUND `14_updating_released_drivers/_1-UPDATINGRELEASEDDRIVERS.md` | The driver ships as GitHub releases installed by hand. | Not applicable, because the driver is not in Control4's online database |

### 2.9 What Control4 certifies

| Id | Requirement | Source | This driver | Status |
|---|---|---|---|---|
| G69 | Certified IP drivers implement SDDP, Snap One's discovery protocol, which the device itself speaks. | CERT | The Xbox speaks SmartGlass, not SDDP. | Not applicable, because the Xbox does not speak SDDP |
| G70 | Certification needs an agreement, hardware samples and a driver submitted to Snap One. | CERT | A personal, open-source driver for a device whose maker takes no part. | Not applicable, because the driver is not submitted for certification |
| G71 | Never claim certification, the "Connects with Control4" mark or any affiliation, with Control4 or with Microsoft. | CERT; C4-SEARCH | The manual, the copyright line and NOTICE say the driver is independent and not affiliated with Microsoft, Snap One or Control4. | Met |

**Totals (71 rows):**

| Status | Rows |
|---|---|
| Met | 48 |
| Departed | 9 (G3, G6, G10, G16, G17, G46, G47, G59, G64) |
| Open | 3 (G28, G29, G55) |
| Not applicable | 11 (G4, G18, G19, G20, G21, G22, G26, G43, G68, G69, G70) |

## 3. Departures

Each is a place where this driver does something other than what Control4's
guidance expects, with the reason. Numbers are never reused.

- **D1. Room automation is on by default and switches from another source**
  (G6, G10, G16). The owner's most important use is "press the Xbox button
  and the room comes on to the Xbox" (2026-12-08), so Room Follows Console
  and Switch From Another Source default to On. Both can be switched off,
  and nothing acts outside the room the driver is installed in.
- **D2. Room commands outside the API reference** (G9). `SELECT_VIDEO_DEVICE`
  and `ROOM_OFF` are Snap One's own practice (minidriver sample and helper
  library), verified on the house; the alternative inside the documentation
  is the events and variables a dealer programs against (G12), which stay
  available.
- **D3. No volume** (G17 to G22, G26). The Xbox has no volume control of its
  own to send through; the room's volume end point is the receiver or
  display the dealer binds.
- **D4. No conditionals and no programming commands** (G46, G47). Events,
  variables and actions cover the dealer's programming today; a "console is
  awake" conditional is a possible later addition (an addition is allowed in
  an update, G60).
- **D5. Probing a sleeping console** (G50). The asleep console never
  answers, so its state cannot be pushed: discovery is polled (1 s asleep,
  4 s awake), a sleep needs two silent checks, and nothing else is sent to a
  sleeping console ([`power-design.md`](power-design.md), sections 11 and 12).
- **D6. (Withdrawn, #17.)** The address was typed and not followed; the
  driver now finds and follows the console (G58 met).
- **D7. lua-openssl is the only crypto, and the stated minimum OS is lower
  than the real one** (G59, G64). The SmartGlass session needs ECDH P-256,
  AES-CBC and HMAC-SHA256; lua-openssl provides them from controller OS
  3.4.1. `driver.xml` keeps 3.3.0, which is what the first builds declared
  and cannot be raised for a device already installed without a decision;
  the manual says 3.4.1.

## 4. How to use this checklist

- Every feature contract under `docs/` has a section headed "Control4
  guidelines" listing the row ids it touches and saying for each how it is
  met, left unchanged or departed from.
- A departure is allowed only where the console, its protocol or Control4's
  documented API cannot do what Control4 expects, or where the owner decided
  it (the row says which). It is written down in section 3 with its reason.
- Every brief for work on the driver's Control4 surface names the rows that
  apply and tells its agent to read this file and the sources in section 1.
- A pull request that changes a row's status updates the row in the same
  pull request. Hardware findings are recorded with their date
  ([`status.md`](status.md) or the issue).
- Ids are never reused or renumbered; a new row takes the next free number.
  A row that stops applying stays, marked Not applicable with the reason.
  When Snap One updates the proxy documents or the room guidance, re-read
  them and add rows for new guidance.
