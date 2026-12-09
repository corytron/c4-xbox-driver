# SmartGlass gamepad wire format, acks, disconnect: cross-implementation comparison

Research only, 2026-12-08. Tags: [documented: ref] source/doc, [reported: url], [unknown].
Refs (shallow clones, master as of today):
- DOC = https://github.com/OpenXbox/smartglass-documentation/blob/master/docs  (repo is `smartglass-documentation`)
- PY  = installed xbox/sg 1.3 (local/sgvenv/.../xbox/sg); upstream https://github.com/OpenXbox/xbox-smartglass-core-python
- NODE = https://github.com/OpenXbox/xbox-smartglass-core-node/blob/c0512ac/src
- CS = https://github.com/OpenXbox/xbox-smartglass-csharp/blob/ad4d813/SmartGlass
No Go/Rust/Java/Kotlin implementation with input found. MS has no public SmartGlass docs found.

## 1. Gamepad (0xF0A, SystemInput channel)
- Layout: uint64 timestamp, uint16 buttons, 6x float32 (LT, RT, LX, LY, RX, RY), all big-endian. "Requests Ack: NO", Response none. [documented: DOC/message.md#L588-L614]
- Timestamp unit/clock: "Timestamp", no unit given. [documented: DOC/message.md#L604-L606]. Real values by client:
  - PY: `int(time.time())` = Unix SECONDS (not ms). [documented: PY manager.py:165]
  - NODE: `new Date().getTime()` (epoch ms) but written via `Buffer.from('000'+ms,'hex')`, i.e. the decimal digits reinterpreted as hex (garbage value, 8 bytes). [documented: NODE/channels/systeminput.js#L41-L44, #L53-L56]. Console still accepts it in the field (users report it works on One), so the console likely ignores the value.
  - CS: GamepadState.Timestamp is a plain `long` field, never set by the CLI "press" command -> 0. [documented: CS/GamepadState.cs#L14, CS.Cli/Session/PressCommand.cs#L15-L33, CS/Messaging/Session/Messages/GamepadMessage.cs#L18]
  - So 0, epoch-seconds and garbage-ms are all in use; no implementation uses QPC/100ns. Console-relative clock: [unknown].
- Need_ack: PY header default need_ack=False (factory._message_header) [documented: PY factory.py:11-36]; CS GamepadMessage does not set RequestAcknowledge (default false); NODE sets none. No implementation sets need_ack=1 on Gamepad; ours is the odd one out. Whether the console treats need_ack gamepads differently: [unknown].
- Preconditions: CS opens ALL five service channels (Input, Media, Text, Broadcast, InputTVRemote) right after LocalJoin, then starts the 3 s heartbeat; node/py open what they need. [documented: CS/SmartGlassClient.cs#L154-L176]. Title/focus requirement: [unknown].
- Press/release: NODE 100 ms hold then buttons=0 [documented: NODE/channels/systeminput.js#L52-L71]; CS CLI 100 ms then Clear [documented: CS.Cli/Session/PressCommand.cs#L24-L33].

## 2. Acks and low watermark
- Console sends its Acks on channel 0x1000000000000000; client sends Acks on Core channel 0. [documented: DOC/channels.md#L66-L69]. So our behaviour matches the docs; PY does it too (`ServiceChannel.Core`) [documented: PY protocol.py:254-261, ack() at :593-618].
- Low watermark: DOC "Last received/processed sequence number" [documented: DOC/message.md Acknowledgement]. PY sets it to the last received seq (assigned AFTER scheduling the ack task, :263) [documented]. CS uses `_serverSequenceNumber` [documented: CS/Messaging/Session/SessionMessageTransport.cs#L191]. Wrong-watermark effects: [unknown].
- Heartbeat: empty Ack with need_ack=1 every 3 s from both PY (protocol.py:51) and CS (SessionMessageTransport.cs#L67, #L80-L95); console acks it. Our session must keep heartbeating or console times out.

## 3. Disconnect (0x2A)
- Core channel, no ack, uint32 reason + uint32 error; reasons 0 Unspecified,1 Error,2 PowerOff,3 Maintenance,4 AppClose,5 SignOut,6 Reboot,7 Disabled,8 LowPower. [documented: DOC/message.md Disconnect]
- NODE: reason 4, error 0, then closes socket, no wait. [documented: NODE/smartglass.js ~L267-L281]. CS: Reason 0 on Dispose, best effort. [documented: CS/Messaging/Session/SessionMessageTransport.cs#L296-L304]. PY: Console.disconnect() only stops the protocol; it sends no Disconnect. [documented: PY console.py:433-447,_reset_state]
- What the console does after (session teardown delay): [unknown]. No source documents a lockout or 1-4 min buffering.

## 4. Delayed / buffered input reports
- None found. gh search of the three OpenXbox repos: core-python #55 "Analog input nothing happen!" (no reply), csharp #109 "Xbox series cannot be used" (no resolution), core-python #7 "Lost socket after disconnect/reconnect". [reported: https://github.com/OpenXbox/xbox-smartglass-core-python/issues/55, https://github.com/OpenXbox/xbox-smartglass-csharp/issues/109, https://github.com/OpenXbox/xbox-smartglass-core-python/issues/7]. Web search: nothing on SmartGlass input applied-on-disconnect.

## 5. Differences in connect sequence
- LocalJoin client info: PY WindowsStore, 1080x1920, DPI 96, caps All, ClientVersion 39, OS 6.2, name "SmartGlass-PC" [documented: PY constants.py:26-39]; CS WindowsStore, 1280x720, 96, SupportsAll, ClientVersion 44, OS 6.2, "SmartGlass" [documented: CS/Messaging/Session/Messages/LocalJoinMessage.cs#L9-L19]. LocalJoin need_ack=1 in both. Which fields the Series X needs: [unknown]; ClientVersion 39 vs 44 and portrait 1080x1920 are the candidates.
- StartChannel: title_id 0, activity_id 0 for system channels (PY default activity_id=0; CS `titleId=0`) [documented: DOC/channels.md StartChannelRequest "Activity Id is always 0"; PY protocol.py:567-589; CS/SmartGlassClient.cs#L203-L216]. CS requests the 5 channels in order Input, Media, Text, Broadcast, TVRemote with a 5 s timeout per channel.
- CS wraps the connect handshake in a throwaway transport and creates a second one for the session, never sending Disconnect for the first. [documented: CS/SmartGlassClient.cs#L70-L97]

## Candidate experiments (cheapest first)
1. Send Gamepad with need_ack=0 (all other clients) and timestamp 0 or ms.
2. Open all five channels (CS) or at least SystemMedia/TVRemote as well; keep 3 s heartbeats alive during the test.
3. Try LocalJoin with CS fields (ClientVersion 44, 1280x720, name "SmartGlass").
4. Send Disconnect reason 0 or 4 and wait ~2 s before closing, to see if teardown is immediate.
