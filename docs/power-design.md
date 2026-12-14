# Xbox power: feature contract

Status: contract, written before any code (2026-12-04). Inputs: the research findings (auth, command, driverworks, corners) and the adversarial verifier; where they differ, the verifier wins. Related: `docs/research/ip-power.md`, `docs/research/power-off-paths.md`.

Placeholders used throughout: console `192.0.2.50`, Live ID `FD00112233445566`, client id `00000000-0000-0000-0000-000000000000`. No LAN or account data belongs in this file.

Tags: **verified** = quoted from primary source code or a Microsoft page that was read; **documented** = stated by a README, changelog, issue or SDK page; **assumed** = inference, no source. The verifier re-read the python-xbox files and Home Assistant's `xbox` integration; everything else keeps its original tag and counts as unverified until the hardware plan (section 6) settles it.

## Request signing: the plain answer

**Unknown, leaning no.** python-xbox and Home Assistant send the user-token, XSTS and `xccs` requests unsigned (no `Signature`, no ProofKey, no device token) [verified in the library code: python-xbox `authentication/manager.py`, `api/client.py`]. Nobody has quoted a live response showing that the service still accepts them, and the verifier could not confirm whether the underlying `SignedSession` signs anything on this path [verified gap]. The signed flows (OpenXbox `xal.py`, prismarine-auth) belong to the legacy Xbox-app client ids and Minecraft, which this design does not use [verified].

If the first hardware probe (section 6, steps 4 and 5) shows signing is required (P-256 ECDSA over method, path, body and `Authorization`), feasibility changes: Director has lua-openssl `pkey` since OS 3.4.1 [documented: SDK `13.5_openssl/_2-EXAMPLES.md`, `3_whats_new/_9-WhatsNewin341.md`], untested on 3.4.3, and the flow would also need a device token and a title token. In that case stop and bring it back to the owner before writing code.

## 1. Decision and scope

- **Owner decision, 2026-12-04:** power OFF goes from the driver directly to Microsoft's Xbox Live cloud, the same channel the official Xbox phone app uses, with no middle man (no Home Assistant, no relay, no bridge service on the VM).
- **Power ON stays local:** one SmartGlass UDP Power On Request (0xDD02) to port 5050 carrying the Live ID, sent while the console is in Sleep (Instant-on) mode [documented: `ip-power.md`]. The cloud `WakeUp` command is a fallback, used only if the hardware test shows local wake fails on this console (test 2), and only when the owner turns it on.
- **Deliberate exception:** this driver relies on the internet for power OFF. That is the one place the owner's no-internet-reliance rule is set aside, for this driver only. Everything else stays local: discovery, status and power ON.
- **Out of scope:** the local SmartGlass encrypted session as a way to power off (ruled out by the owner), IR, CEC, any second hidden off path, input switching, app launch, reboot.
- **No hidden second path:** if cloud off fails, the driver says so. It does not fall back to anything else.
- **Risk, stated plainly:** `xccs.xboxlive.com` is undocumented and reverse-engineered. Microsoft publishes no contract for it, and XboxReplay describes the process as "technically reserved for approved Microsoft partners" [documented, tone only]. It can change without notice. The service constants live in one module.

## 2. Sign-in

### 2.1 What the owner registers (once, in Azure)

| Setting | Value | Source |
|---|---|---|
| Account type | "Personal Microsoft accounts only" | [documented: HA docs https://www.home-assistant.io/integrations/xbox/; XboxReplay `docs/02-Custom_Azure_Application.md`] |
| Redirect URI | none needed for device code | [documented, community] |
| Platform type | public client: enable "Allow public client flows". Never "SPA": an SPA redirect caps refresh tokens at 24 hours | [documented: Microsoft Learn refresh-tokens; Homey changelog 1.3.0] |
| API permissions | none granted in the portal; `XboxLive.signin` travels in the `scope` parameter | [documented, community] |
| Client id | `00000000-0000-0000-0000-000000000000` placeholder; the real value goes into a driver property or constant, and a client id is not a secret | [assumed] |

Do not borrow another project's client id (prismarine uses one it took from a third party) [verified, Constants.js]. A freshly registered app doing device code against the Xbox Live relying party is **not shown anywhere** [verifier claim 5]: launcher projects report it works, and HA's manual registration is a confidential authorization-code client. Test 4 decides it.

### 2.2 The flow

**A. Device code** (Microsoft Learn https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code) [verified, generic]

```
POST https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode
Content-Type: application/x-www-form-urlencoded
client_id=<client id>&scope=XboxLive.signin%20offline_access
```
Response fields: `device_code`, `user_code`, `verification_uri`, `expires_in` (default 15 min), `interval`, `message`. `verification_uri_complete` is not supported. Use the `consumers` tenant: the Minecraft wiki says `common` or a tenant id gives errors [documented: https://minecraft.wiki/w/Microsoft_authentication].

**B. Poll**

```
POST https://login.microsoftonline.com/consumers/oauth2/v2.0/token
client_id=<client id>&grant_type=urn:ietf:params:oauth:grant-type:device_code&device_code=<device_code>
```
Wait at least `interval` between polls. `authorization_pending` means keep waiting; `authorization_declined`, `bad_verification_code` and `expired_token` end the attempt [verified, Microsoft Learn]. Success returns `access_token`, `refresh_token` (only with `offline_access`) and `expires_in` (the doc example is 3599). A personal account is asked to sign in again on the second device [documented].

**C. Xbox user token**

```
POST https://user.auth.xboxlive.com/user/authenticate
x-xbl-contract-version: 1
Content-Type: application/json
Accept: application/json
{"RelyingParty":"http://auth.xboxlive.com","TokenType":"JWT",
 "Properties":{"AuthMethod":"RPS","SiteName":"user.auth.xboxlive.com","RpsTicket":"d=<access_token>"}}
```
[verified: python-xbox `manager.py`; headers per Minecraft wiki, documented]. The `d=` prefix is required for Azure-registered apps [verified in code; documented by XboxReplay]. The response carries `IssueInstant`, `NotAfter`, `Token`, `DisplayClaims.xui[0].uhs` [documented: Minecraft wiki]. The prismarine library uses contract version 2 and signs; the python-xbox unsigned version 1 is the model here.

**D. XSTS token**

```
POST https://xsts.auth.xboxlive.com/xsts/authorize
x-xbl-contract-version: 1
{"RelyingParty":"http://xboxlive.com","TokenType":"JWT",
 "Properties":{"UserTokens":["<user token>"],"SandboxId":"RETAIL"}}
```
[verified for the shape; the verifier could not see `http://xboxlive.com` as the code default, so it is **documented** as the relying party `xccs` needs]. The body contains an array: build the JSON text by hand, because Director's `C4:JsonEncode` writes arrays as objects even with `encodeArrays=true` on OS 3.4.2 [documented: `API/12_json/_2-JsonEncode.md`; observed in the Hue repo `src/common/https.lua`].

**E. Authorization header for xccs:** `Authorization: XBL3.0 x=<uhs>;<xsts token>` [verified for the header: python-xbox `client.py`; the format string is in `models.py`, not re-read].

### 2.3 What the dealer sees in Composer

Minimal and read-only first:

| Item | Kind | Purpose |
|---|---|---|
| Sign-in Status | read-only STRING property | one of: Not signed in; Waiting for code; Signed in as `<gamertag>`; Sign-in needed (reason); Cloud unreachable |
| Sign-in Code, Sign-in URL | read-only STRING properties, shown only while a sign-in is pending (`C4:SetPropertyAttribs`) | the `user_code` and `verification_uri` the dealer types on a phone |
| Sign-in Expires | read-only STRING | the date the refresh token's window ends |
| Action: Start Xbox Live Sign-in | Lua action | starts A and B, then a timer polls |
| Action: Sign Out | Lua action | deletes the stored token (a click, never automatic) |

Properties updated with `C4:UpdateProperty` fire no `OnPropertyChanged` [documented: `API/24_properties/_5-UpdateProperty.md`]. No Navigator UI is needed [documented]. No secret ever goes in a property, action parameter or log.

### 2.4 Tokens, lifetimes, storage and refresh

| Token | Lifetime | Source / tag |
|---|---|---|
| MSA access token | about 1 hour (`expires_in` 3599 in the example) | verified (doc example), plausible |
| MSA refresh token | 90 days for non-SPA apps; replaced on every use, the old one is not revoked; revoked by password change or user/admin revoke | Microsoft Learn refresh-tokens [verified quote]; sliding-window behaviour **assumed**, unverified |
| Xbox user token | about 14 days | **unverified**, inferred from Minecraft wiki example timestamps |
| XSTS token | about 16 hours | **unverified**, inferred from the same examples |

Never hardcode the last two: read `NotAfter` from each response and compare it with `C4:GetTime`-based now.

- **Storage:** the refresh token (and `NotAfter` of the cached user and XSTS tokens, and the gamertag) go in `C4:PersistSetValue(name, value, true)` [documented: `API/26.5_persistence/_4-PersistSetValue.md`], read back with the same `encrypted=true`. Persisted data survives a driver update, Director restart and project save [documented: `FUND/24_persisting_driver_data/_1-PERSISTINGDRIVERDATA.md`]. Unknown: the encryption key source, and whether an encrypted value decrypts after a restore to another controller. No sibling driver has used `encrypted=true`, so test 6 round-trips it. The persist writer thread starts just before `OnDriverLateInit`, so a read right after a set may not see it yet: write only when the token changes.
- **Rotation rule:** on every refresh, store the new refresh token before using the new access token. Never delete the old one until the new one is stored.
- **Refresh schedule (lazy plus a keep-alive):**
  1. Before any cloud command: if the XSTS is within 5 minutes of `NotAfter`, rebuild it. If the user token is invalid, rebuild it from a fresh access token. If the access token is invalid, run the refresh grant. This mirrors python-xbox [verified].
  2. Keep-alive: one refresh-grant call every 7 days, so the 90-day window never runs out for a console that is turned off rarely [assumed; the reason is Microsoft's 90-day lifetime]. This is not polling of any device: it is one request a week, scheduled by deadline check (persist the due time, resume after a Director restart).
- **Sign-in lost:** on `invalid_grant`, retry once after a delay and keep the stored token (Homey 1.2.8: one transient `invalid_grant` forced a re-login when the token was wiped [documented]). If it fails twice: Sign-in Status shows "Sign-in needed" with the reason, all cloud calls stop, the local power-on keeps working, and the only way out is the Start Xbox Live Sign-in action. Never loop the token endpoint (Homey 0.7.8 [documented]). XSTS 401 `XErr` codes show as plain text: 2148916238 child account (the console owner must be an adult or in a Family), 2148916233 no Xbox account, 2148916227 banned, 2148916235 Xbox Live unavailable in the country; 2148916236/37 adult verification [documented: Minecraft wiki]. A 401 is never retried.
- **TLS:** the four hosts are `login.microsoftonline.com`, `user.auth.xboxlive.com`, `xsts.auth.xboxlive.com`, `xccs.xboxlive.com`. `C4:url` verifies peer and host against the system CA bundle by default [documented: `API/35_url/_12-SetOption.md`]; whether OS 3.4.3's bundle trusts Microsoft's chains is **unknown** (test 3). Never turn verification off. Fallback is a small `ssl_cacerts` file in the .c4z. The Minecraft wiki also says the client must support TLS renegotiation [documented]; not checked against the controller's stack.
- **HTTP client:** follow the Hue pattern in `src/common/https.lua`: `C4:url()` with `SetOptions`, `fail_on_error=false` (to read Microsoft's 4xx bodies), `OnDone` guarded by `pcall`, abort on any 3xx so `Authorization` is never sent onward, `pcall` around `C4:JsonDecode`, treat decoded `{}` as a possible `null`. Form bodies are a hand-built string plus a `Content-Type` header [documented: `API/35_url/_10-Post.md`].

## 3. Power commands

### 3.1 Power on (local, default)

- One UDP datagram, SmartGlass Power On Request 0xDD02, containing the Live ID, to `192.0.2.50:5050` (unicast) and to the broadcast address as a second send, so a moved console is still reached [documented: `ip-power.md`; Homey README for the broadcast reason].
- Send path: `C4:CreateNetworkConnection(binding, ip, "UDP")`, `C4:NetPortOptions(binding, 5050, "UDP", ...)`, `C4:NetConnect`, `C4:SendToNetwork(binding, 5050, data)`; none in `OnDriverInit`; NULs are allowed in the data [documented: SDK `32_serial_network_device`]. A UDP binding needs `NetConnect` per Hue hardware evidence on OS 3.4.2/3.4.3 [documented: `ip-power.md` line 74].
- The packet has no reply, so a duplicate is harmless: always allowed, never gated by state.
- Whether the console wants source port 5050 (`MIRROR_UDP_PORT`) is **assumed unneeded**; test 2 shows it.
- Works only from Sleep (Instant-on), not Energy-saving [documented: HA docs, Homey].
- **Fallback:** cloud `WakeUp` (below), opt-in, only if test 2 shows local wake fails. Homey falls back to cloud wake only when the local packet fails [documented: Homey changelog 1.2.0]. HA issue #103632/#87114 shows intermittent 404 on `WakeUp`, cause unknown [documented]; so the fallback is not the default.

### 3.2 Power off (cloud)

```
POST https://xccs.xboxlive.com/commands
Authorization: XBL3.0 x=<uhs>;<xsts>
x-xbl-contract-version: 4
skillplatform: RemoteManagement
Content-Type: application/json
{"destination":"Xbox","type":"Power","command":"TurnOff","sessionId":"<uuid, made once and stored>",
 "sourceId":"com.microsoft.smartglass","parameters":[{}],"linkedXboxId":"FD00112233445566"}
```
[verified in code: python-xbox `api/provider/smartglass/__init__.py`, re-fetched by the verifier]. This proves what the library sends, not what the live service accepts today. `WakeUp` is the same body with `"command":"WakeUp"`. `parameters` is an array: hand-build the JSON. Whether the server needs `sessionId` to stay stable is unknown; generate one and keep it.

`linkedXboxId` is the `id` from `GET https://xccs.xboxlive.com/lists/devices?queryCurrentDevice=false&includeStorageDevices=false` (same headers) [verified in code]. That it equals the SmartGlass Live ID in the UDP packet is **unverified** (test 3b compares them). Until then the driver stores one Live ID and, on first sign-in, shows the list's ids next to it; it never picks "the first console".

### 3.3 State read-back

- `GET /lists/devices` returns each console with `powerState` in `Unknown | On | Off | ConnectedStandby | SystemUpdate`, plus `remoteManagementEnabled` [verified as model names; the JSON key spelling is **assumed** camelCase until test 5]. List envelope has `result[]` and `status{errorCode,errorMessage}` [verified as names].
- Treat `Off` and `ConnectedStandby` as "asleep". A controller power-off on a live Series console shows as `ConnectedStandby`, not `Off` [documented: Indigo plugin PR #3, https://github.com/simons-plugins/indigo-xbox/pull/3].
- `Unknown` or a missing console is an error state, never "off".
- Optional stronger check: `GET /opStatus` with `x-xbl-contract-version: 3`, `x-xbl-opId`, `x-xbl-deviceId` returns `Paused | OffConsoleError | Pending | TimedOut | Error | Succeeded` [verified as code; no sample response seen]. Not used until test 5 shows its JSON.

### 3.4 What counts as landed

A command is **accepted** when the HTTP status is 2xx and the body has no `status.errorCode` other than `OK` (`ErrorCode`: `OK, CurrentConsoleNotFound, RemoteManagementDisabled, XboxDataNotFound, XboxNotPaired` [verified as names; what triggers each is assumed]). HA's `turn_off` ignores the response, so the success body is **unknown** [verified]. Accepted is not landed. **Landed** means the list's `powerState` has left `On` (to `ConnectedStandby` or `Off`). For power on, landed means `powerState` is `On`; with local wake the console may still read standby in the cloud for a while (HA syncs the list every 10 minutes [documented]), so a local wake is reported as "sent", then confirmed by a few short reads and then no more.

### 3.5 Timing and retries

- **Off:** after an accepted command, read the list at 5 s, 10 s and 20 s, then stop (cadence reason: no push event exists for cloud state, three reads bound the cost; owner's minimize-polling rule). If still `On` at 20 s: report "console did not power off".
- **Retries:** set-to-value commands (`TurnOff`, `WakeUp`) may be retried: on a transport error or 5xx, up to 3 tries over about a minute with growing gaps, honouring `Retry-After` on 429 [documented: Indigo handling]. A 401 refreshes the tokens once and retries once; a second 401 is "sign-in needed". Toggles are never retried and the driver sends none. A pending off expires after 60 seconds: a stale off is never executed hours later when the internet returns.
- **Rate:** one command per request, a minimum gap between commands; no polling of the list or `/consoles/{id}` outside the post-command reads above and one read at start-up and on request. Microsoft publishes no rate limit; the 404 reports are unexplained [verifier open question 6].

## 4. Control4 behaviour

- **Proxy:** the driver exposes a media_player proxy; ON and OFF arrive through `ReceivedFromProxy(idBinding, strCommand, tParams)` [documented: `API/25_proxy/_5-ReceivedFromProxy.md`]. **The local SDK has no media_player page**, so what the room sends and what the proxy expects back is not stated here; the AWOL driver's `dispatch` table keyed by command name (including `ON`) is the working pattern [verified in its source]. Before code, read Control4's media_player proxy documents outside the local mirror and the AWOL repo's research notes, and add the findings to this section.
- **ON:** send the local wake packet; report landed only when state confirms (3.4).
- **OFF:** read the cloud state first. If already `Off` or `ConnectedStandby`, do nothing and report success. If `SystemUpdate`, refuse and report why. Otherwise send `TurnOff` as in 3.2.
- **Multi-room sharing:** the console may be a source in more than one room. A room OFF never turns the console off while another room still has it selected as its source. The driver counts the rooms that currently select it (from the proxy's room and source notifications) and only sends `TurnOff` when that count reaches zero. Programming can still call an explicit "Power Off Console" action, which is the click-equivalent override.
- **Honest reporting:** a command reports what happened. "Sent" is not "landed": the driver never shows the console as off or on before the read-back says so, and never reports success for a command the cloud refused. The driver's status text names the failure in plain language: sign-in needed, remote features off, energy saving, cloud unreachable, account problem (XErr), console not in this account. This follows the owner's Control4 lighting/AV principle that a device behaves the way Control4's own do and tells the truth about its state; the lighting checklist is `docs/c4-lighting-guidelines.md` in the Hue repo, and the AV equivalent for media_player is an open item above.
- **Properties and actions (minimal):** Live ID (editable), Console Name (read-only, from the list), Power State (read-only), Sign-in Status, Sign-in Code, Sign-in URL, Sign-in Expires (section 2.3), Start Xbox Live Sign-in, Sign Out, and one explicit Power Off action. Any further property needs a stated reason.
- **Secrets:** never print the refresh token, XSTS token or the `XBL3.0` header in debug output.

## 5. Corner cases

Automatic = safe and undoable. Offered = shown in a property or action, applied on a click. Forbidden = never without a click.

| # | Case | What happens | Handling |
|---|---|---|---|
| 1 | Console in Energy-saving, not Sleep | Local wake is not heard [documented: HA, Homey]; HA #87114 reports 404s fixed by switching to Sleep | Automatic: one wake attempt, then status "did not answer, Energy saving?". Offered: tell the owner to set Sleep. Forbidden: retry loops |
| 2 | Remote features off on the console | List shows `remoteManagementEnabled` false; `RemoteManagementDisabled` error | Automatic: read it at start-up, show it, fail off with the reason. Forbidden: retrying against a console that says disabled |
| 3 | Console signed out, profile removed, or different account | Live ID may be missing from the list; `XboxNotPaired`, `CurrentConsoleNotFound` exist as names | Automatic: mark "console not in this account", stop sending. Offered: re-pick or re-sign-in. Forbidden: switching to another id, even if only one remains |
| 4 | Password change or security event | Refresh token revoked; expect `invalid_grant` [documented: Microsoft Learn] | Automatic: retry once, keep the token, then "Sign-in needed"; local wake keeps working. Offered: Start Xbox Live Sign-in. Forbidden: wiping the token or looping |
| 5 | Refresh token idle toward 90 days | Window runs out if unused [documented] | Automatic: weekly keep-alive refresh; Sign-in Expires shown |
| 6 | Internet or Xbox network down | Cloud calls fail; local wake unaffected | Automatic: bounded retry (3 over about a minute), status "cloud unreachable". Forbidden: queuing an off for later; pending off expires after 60 s |
| 7 | Console replaced or Live ID changed | Saved id not in the list; wake to the old id wakes nothing | Automatic: show saved id beside the list. Offered: pick a new console. Forbidden: silently overwriting the stored id |
| 8 | Console moved to a new IP | Unicast wake misses | Automatic: unicast plus broadcast. Offered: new address after rediscovery. Forbidden: auto-rewriting the saved address. The cloud path ignores the IP |
| 9 | Two consoles on one account | List returns both [documented: HA] | Automatic: match strictly on Live ID, one driver per console. Forbidden: "first in the list" |
| 10 | TurnOff while in a game or system update | `SystemUpdate` and `OffConsoleError` exist as names; behaviour undocumented | Automatic: refuse off during `SystemUpdate`. Offered: "off anyway" action. Forbidden: room-off during an update without a click. Mid-game behaviour to be learned in test 7 |
| 11 | Off when already off, on when already on | `ConnectedStandby` is the usual "off" | Automatic: skip off if already asleep; wake always allowed (a skip for an awake console was tried in #25 and dropped: it changed room.lua's timing) |
| 12 | Room OFF while another room uses the console | Shared source | Automatic: off only when no other room selects it. Offered: explicit Power Off action |
| 13 | Controller restored from backup, token carried to another controller | Persisted data restores; old refresh tokens are not revoked, two controllers can both work and each rotates the token it holds | Automatic: treat the restored token as untrusted until one refresh succeeds; store the gamertag so a restore is visible. Offered: sign in again. Forbidden: two controllers silently sharing one sign-in |
| 14 | Driver updated in place | Persisted data survives [documented] | Automatic: keep the token. Forbidden: token in a property or log |
| 15 | Microsoft changes xccs, contract versions or starts rejecting unsigned calls | Undocumented service; HA #87114 saw unexplained 404s | Automatic: constants in one module; unknown status and a truncated, secret-free body shown in status. Forbidden: any silent fallback path |
| 16 | Child account or XSTS block | 401 with `XErr` | Automatic: show the XErr text. Offered: instructions. Forbidden: retrying a 401 |
| 17 | Rate limiting or 429 | Unknown limits | Automatic: honour `Retry-After`, backoff, minimum gap between commands; no extra polling |
| 18 | Local wake lands but the cloud still says standby | Cloud state lags | Automatic: report "sent", confirm with a few short reads, then stop. Forbidden: sending off from a stale cloud state |
| 19 | Microsoft closes the Azure client's access or the registration is deleted | Sign-in fails with an AADSTS error | Automatic: status shows the error. Offered: re-register and paste a new client id. The retired Xbox client id `00000000402b5328` now returns AADSTS700016 [documented] |
| 20 | Xbox Live cannot pass the command to the console (`ErrorCallingWNS` in a 200 answer, #49) | Lasted minutes on the house while the LAN path was fine; cause unknown | Automatic: the normal retries, then a plain Last Command with the hint and the Xbox Did Not Wake / Did Not Sleep event. Forbidden: endless retries; the local 0xDD02 (does not wake this console) |

## 6. Hardware test plan

Each step is under a minute, one ask at a time, read-only first. Nothing here is run until the owner says go; the Python probe in step 4 needs the owner's approval, otherwise sign-in is tried straight in the driver.

1. **Discovery, read-only:** listen for or send the 0xDD00 discovery to `192.0.2.50:5050`; read the reply and the certificate CN (the Live ID). Compare with the stored Live ID.
2. **Local power-on from Sleep:** console in Sleep, send one 0xDD02 packet; watch the console wake. Repeat with broadcast. Also try Energy-saving to confirm the negative. If local wake fails, enable the cloud `WakeUp` fallback.
3. **TLS and storage on the controller (dev loop):**
   a. one `C4:url` GET with `ssl_verify_peer=true` to each of the four hosts; record the result per host.
   b. later, after step 5: compare the list `id` with the Live ID from step 1.
   c. `PersistSetValue(..., true)` round trip, then restart Director and read again.
4. **Device-code sign-in (VM, throwaway Python script, owner approval needed; else in the driver):** register the app, request a device code against `consumers` with `XboxLive.signin offline_access`, sign in on a phone, obtain the access token, post to `user.auth.xboxlive.com`, then `xsts.auth.xboxlive.com` with `http://xboxlive.com`. Record `NotAfter` of both tokens and whether the refresh token changes on use. Pass: both calls succeed with a fresh personal-account app.
5. **List devices:** `GET /lists/devices` with the XSTS; record the exact JSON (key spelling, `powerState`, `remoteManagementEnabled`, `id`) with the real values replaced by placeholders. If signing is demanded, this is where it shows.
6. **Token storage:** driver stores and rereads the refresh token encrypted, survives a Director restart.
7. **TurnOff:** with the console On and idle, send `TurnOff`; record the response JSON and the `powerState` over 5, 10, 20 s. Then once from `ConnectedStandby` (expected no-op), and later once mid-game, at a time the owner chooses.

## 7. Owner decisions (2026-12-04)

1. **Client id: a property.** Each install registers its own Azure app (public client, device code allowed) and types the client id into Composer; no client id is built into the driver.
2. **Account: the console owner's** Microsoft account, already signed in on the console with Remote features on.
3. **Room OFF:** power the console down only when no other room is known to have it selected; otherwise leave it on and say why.
4. **Console power mode: Sleep** (owner, 2026-12-04), so power-on over IP is possible; Energy-saving would leave the driver with power-off only.
5. **Signed requests:** if Microsoft requires request signing (P-256 ECDSA), stop and report; no P-256 in Lua without a new decision.

Defaults the coordinator set (the owner may override): the first sign-in probe runs inside the driver or from a small script of our own on the VM (no third-party library downloaded); the cloud `WakeUp` fallback stays off unless the local power-on test fails.

## 8. Test log

- **2026-12-04, test 1 (discovery), first try: no reply.** `tools/discover.py` sent the 16-byte 0xDD00 request to the broadcast and SSDP multicast addresses, then directly to every address of the VM's /24 on port 5050: no 0xDD01 from anywhere in 3-4 s. An SSDP search found the receiver, the controller and other devices, but nothing that names itself Xbox. The console's state at the time (on, Sleep or Energy-saving), its Remote features setting and its address were not known. Not yet a negative result: repeat with the console on, Remote features enabled, and its address known.
- **Explanation from the owner (2026-12-04):** the console was off and is believed to be set to Energy-saving. In that mode it does not listen on the network at all [documented: ip-power.md section 1], so no reply was expected. Power-on over IP, local or cloud, needs the console in Sleep. Test 1 is to be repeated with the console on, then in Sleep.
- **2026-12-04, test 2 (discovery while asleep, Sleep mode, Remote features on): no discovery reply, but the console is reachable.** A Microsoft-OUI device on the LAN, almost certainly the console, answered ARP and ping (3/3, about 5 ms) while asleep, and gave no 0xDD01 to 0xDD00 sent by broadcast, multicast or unicast, from an ephemeral or the 5050 source port, five tries each. So, on this console: a sleeping Series X does **not** answer SmartGlass discovery [verified on Series X, this house], and its Live ID cannot be learned while it sleeps. Ping tells asleep (answers ping) from unplugged or Energy-saving [to confirm in Energy-saving]. Next: discovery with the console awake (Live ID, flags), then the 0xDD02 wake from Sleep.
- **2026-12-04, test 1 repeated (console awake, Sleep mode, Remote features on, "any device"): discovery works.** The console answered the unicast 0xDD00 at once from source port 5050 with a 651-byte 0xDD01: header version 2, flags 0x6 (AllowAuthenticatedUsers + AllowAnonymousUsers), client type reported as XboxOne (1) on this Series X, last_error 0, a 587-byte DER certificate whose subject CN is the Live ID (16 hex characters, format like the placeholder FD00112233445566). The real values are in the gitignored `local/discovery.txt` only. So the driver can learn the Live ID by discovery while the console is awake [verified on Series X, this house].
- **2026-12-04, test 2b (local wake from Sleep): no wake.** With the console asleep (answering ping, silent to discovery), `tools/wake.py` sent the 25-byte 0xDD02 Power On Request with the Live ID from discovery: 5 x unicast at header version 0, 5 x unicast at version 2, then 5 x each version to unicast plus broadcast. Discovery stayed silent for 20 s after each burst, and the console kept answering ping as before The owner confirmed by eye that it stayed asleep throughout.. So the OpenXbox power-on packet does **not** wake this Series X [verified on Series X, this house, firmware as of 2026-12-04], unless the packet layout is wrong in a way the console's awake replies don't reveal. Per section 7, the cloud `WakeUp` fallback becomes the power-on path, which brings power-on under the same Microsoft sign-in as power-off.
- **2026-12-08, test 4 (device-code sign-in): pass.** A fresh Azure app (personal accounts only, public client flows on, no API permissions; client id kept in gitignored `local/client-id.txt`) got a device code from `consumers` with `XboxLive.signin offline_access`; the owner signed in on a phone. Token: `expires_in` 3599, refresh token present, granted scope `XboxLive.signin`. The unsigned user token (contract 1, `d=` ticket) returned 200 with NotAfter = issue + 4 days; XSTS for `http://xboxlive.com` returned 200 with NotAfter = issue + 16 hours, claims `agg gtg prv ugc uhs usr utr xid`. So no request signing is needed for sign-in [verified, this account]. Tool: `tools/signin.py`.
- **2026-12-08, test 5 (list devices): pass, after fixing the User-Agent.** First run: `GET /lists/devices` answered 403 with an HTML page from `Microsoft-Azure-Application-Gateway/v2` for contract versions 2, 1 and 4. The request carried the default `Python-urllib` User-Agent. With `User-Agent: c4-xbox-driver/1.0` it answered 200 at contract version 2. **The driver must send its own User-Agent on every xccs call** [verified, this house]. Shape (values replaced): `{"result":[{"id":"<16-hex>","name":"<console name>","locale":"en-US","powerState":"ConnectedStandby","consoleType":"XboxSeriesX","remoteManagementEnabled":"True","consoleStreamingEnabled":"True","wirelessWarning":"False","outOfHomeWarning":"False"}],"agentUserId":null,"status":{"errorCode":"OK","errorMessage":null}}`. Findings: keys are camelCase; the booleans are the **strings** `"True"`/`"False"`; the sleeping console reads `ConnectedStandby`; the list `id` **equals** the SmartGlass Live ID from discovery (test 3b settled) [verified]. No request signing anywhere in sign-in or the list. Also: refreshing with the refresh token returned a **new** refresh token (rotation), so the driver must store the latest one each time [verified].

## 9. Build 4 (2026-12-08): cloud power written, not yet installed

- **Code:** `src/xbox_series_x/xbox/auth.lua` (device-code sign-in, token chain, rotation, invalid_grant once-then-needed, weekly keep-alive), `xbox/power.lua` (WakeUp/TurnOff through xccs, gate read, retries, 60 s expiry, read-back at 5/10/20 s, room count), `xbox/http.lua` (C4:url with the driver's own User-Agent), `driver.lua` (wiring, properties, actions). Power-on is the cloud WakeUp: local wake failed (test 2b). Specs: `tests/spec` (23, busted).
- **Sim:** `~/projects/gpu-toolkit` `xboxsim` mirrors `auth.lua` and `power.lua` in C and replays the real Lua for parity (results there: `results/xboxsim.md`). It found four bugs, fixed in `73321d6` with a spec each: the expiry checked again at the POST; an ON cancels a TurnOff waiting to retry; a WakeUp waits until an accepted TurnOff has landed; a Room Off counts the rooms again at the POST. 10⁷ trials now break no invariant. **Every change to these modules updates xboxsim in the same piece of work.**
- **Open on hardware:** test 3 (C4:url TLS to the four hosts on OS 3.4.3), test 6 (encrypted persistence across a Director restart), the WakeUp and TurnOff themselves (test 7), and what the media_player proxy expects back from ON/OFF (section 4).

## 10. Test log, continued

- **2026-12-08, test 7a (cloud WakeUp from Sleep): pass.** With the bedroom off and the console asleep (`ConnectedStandby`), `tools/command.py WakeUp` sent one `POST /commands` (contract 4, the body of section 3.2, User-Agent `c4-xbox-driver/1.0`, tokens from test 4). Answer: HTTP 200 in 0.62 s, `{"result":null,"uiText":null,"destination":{"id":"<live id>","name":"<console name>","powerState":"ConnectedStandby","consoleType":"XboxSeriesX","osVersion":"10.0.26100.9662"},"userInfo":null,"opId":"<uuid>","status":{"errorCode":"OK","errorMessage":null}}`. The list read `ConnectedStandby` at +5 s and `On` at +10 s and +20 s; **the owner confirmed by eye that the console turned on** [verified on Series X, this house]. `destination.powerState` is the state before the command. The success body matches what `power.lua` accepts (`status.errorCode` OK), and its 5/10/20 s reads would have confirmed the wake at the second read.
- **2026-12-08, test 7b (cloud TurnOff from On, idle): the console sleeps; the cloud state lags by about 2 minutes.** `tools/command.py TurnOff`: HTTP 200 in 0.57 s, same body shape as 7a (`destination.powerState` "On", `status.errorCode` OK). **The owner confirmed by eye that the console went to sleep**, and three unicast 0xDD00 discovery probes to it got no reply (asleep, as test 2). But the list read `On` at +5, +10, +20 s, still `On` at about +85 s, and `ConnectedStandby` from about +115 s on [verified, this house]. So the cloud list is **not** a usable read-back for an off within a minute: build 4's 5/10/20 s reads would report "did not power off" every time. The WakeUp (7a) showed `On` by +10 s, so the lag is one-sided or variable. Owner direction (2026-12-08): rely on local signals for awake/asleep wherever possible, undocumented packets included. Local signal verified so far on this console: **awake answers a unicast SmartGlass 0xDD00 discovery at once; asleep is silent** (tests 1, 2, 7b).

## 11. Build 5 (2026-12-08): awake/asleep from the LAN, not the cloud

Owner direction (2026-12-08): rely on local signals for awake/asleep, undocumented or not; the cloud list lagged a TurnOff by about 2 minutes (test 7b).

- **Probes, 2026-12-08** (`tools/probe.py`, `tools/watch_signals.py`, console at a fixed address, VM on the same LAN):
  - **SmartGlass discovery (0xDD00 unicast to UDP 5050): the signal.** Awake: a 0xDD01 whose certificate CN is the Live ID, every time in 287 one-per-second probes (p50 3 ms, max 35 ms). Asleep: silent for the whole sleep. Starts answering about 1.2 s after a cloud WakeUp lands; stops about 2 s after a TurnOff lands [verified on Series X, this house].
  - **SSDP:** awake, the console answers M-SEARCH as a UPnP MediaRenderer and a DIAL server (port 2869, Windows upnphost). On wake it multicasts an `ssdp:alive` burst (rootdevice, DIAL, MediaRenderer and its services) at the same moment discovery starts answering, repeated three times about 3 s apart; on sleep it multicasts `ssdp:byebye` about 1.9 s after the TurnOff, three times. A possible push signal later; not used yet [verified].
  - **10-minute soak (WakeUp, one probe a second, TurnOff at ~600 s):** 599 answers to the ~600 probes sent while awake. The one miss was at 129 s, answered again 1 s later; the longest gap between answers was 1.0 s; latency p50 0.2 ms, p99 6 ms, max 23 ms. After the TurnOff: `ssdp:byebye` at 602.3 s, last discovery answer 603.1 s, silent from 604.1 s. The cloud list still said `On` at +5, +10 and +20 s. So one lost probe in ~600 on this LAN, never two in a row: 3 tries per check holds [verified].
  - **Not usable:** TCP 2869 and 10247 flap open and closed while the console is awake *and* asleep; ping and ARP come and go in connected standby [verified].
- **Code:** `xbox/presence.lua` (3 probes 0.5 s apart; awake / asleep / unknown with no UDP link / mismatch when another Live ID answers); `power.lua` uses it for the off gate (asleep: nothing sent, no list read), the watch after a command (checks at 2, 5, 10, 20, 30 s) and Power State (On / Asleep / Unknown). The list is still read for the console being in the account, Remote features on, SystemUpdate (refuse an off), and the name. `driver.lua`: an **IP Address** property and a UDP binding (6001) to the console's port 5050 (`C4:CreateNetworkConnection` + `NetConnect "UDP"`, the Snap One ssdp.lua pattern). Specs: 28.
- **Sim:** xboxsim mirrors presence and the new gate and watch; parity 5,000/5,000 including probe times; 10⁷ trials, no violation (gpu-toolkit `results/xboxsim.md`, "Build 5").
- **Still cloud-only:** sending WakeUp and TurnOff (the local 0xDD02 does not wake this console, test 2b; no unauthenticated local off is known), the sign-in, the account/Remote/SystemUpdate checks, and the name.
- **Open on hardware:** whether the controller receives the 0xDD01 answer on its UDP binding (the one thing the VM cannot show); whether loss on the controller's path is bursty enough to fool 3 probes.

## 12. Build 6 (2026-12-08): the room follows the console

Owner (2026-12-08), the most important use: pick up the controller and press the Xbox button, and the room comes on to the Xbox; the console sleeps by itself (power menu, idle timer), and the room turns off. Owner choices: a wake **switches from another source** too; a sleep turns a room off **only if the Xbox is still its source**.

- **Reuse, not rewrite:** `xbox/room.lua` is the Apple TV companion's room state machine (deployed as v1.1 build 87), copied at `4f065da` with only "Apple TV" changed to "Xbox". Its guards carry over: the first reading after a start is a baseline; no room-on within 20 s of a person's Room Off or of the room leaving the Xbox; a wake within 20 s of the room selecting the Xbox is Control4's own and selects nothing; one command per change, verified on variable 1000; at most 6 automatic room commands in 2 minutes. `SELECT_VIDEO_DEVICE {deviceid}` and `ROOM_OFF` are Snap One sample/library practice, verified on OS 3.4.3 by the Apple TV driver.
- **Wake On Room Select and Sleep At Room Off are off in room.lua:** `power.lua` already does Control4 → Xbox through the proxy's ON/OFF for every room, with its room count.
- **`xbox/monitor.lua`:** presence checks all the time, 1 s apart while asleep (a wake is seen in about 1 to 3 s: the console answers ~1.2 s after it wakes), 4 s apart while awake. One answer is believed (it cannot be false); a sleep needs two silent checks in a row (six lost probes), because a false sleep would turn a room off mid-game. It also takes `power.lua`'s checks (`presence.listener`).
- **Driver:** the own room (`C4:RoomGetId`) only; listeners on its variables 1000, 1010, 1026, 1027, 1030; properties Room Follows Console (On), Switch From Another Source (Yes), Room Off Delay (s) (2), Last Room Action; events Xbox Woke, Xbox Slept, Turned Room On, Turned Room Off; variables POWER_STATE, AWAKE. Specs: 36.
- **Open before installing:** does the console answer discovery during its overnight update wakes in Sleep mode? If it does, the room would come on at night. An overnight log (`local/night-probe.log`, `local/night-signals.log`, from 2026-12-08 17:56 for 16 h) answers it. The Power On Console action is not Control4's wake to room.lua, so it turns the room on to the Xbox too.

## 13. Media remote over the LAN (2026-12-08): works live without the SystemBroadcast channel

Owner direction: media controls (Navigator/remote keys to the Xbox) only over the local network, cloud at most a last resort, else abandon them. Research: `docs/research/remote-control.md` (cloud `Shell/InjectKey`, `Media`, `Audio`: not used), `docs/research/smartglass-session.md` (local SmartGlass session lifecycle across implementations).

- **Local SmartGlass connects, anonymously** [verified]: the discovery reply carries AllowAnonymousUsers; `tools/sg_probe.py` (OpenXbox xbox-smartglass-core 1.3, Python 3.9 venv in `local/sgvenv`, a probe only) connected in 0.04-0.07 s with no Xbox Live token, opened all five channels (SystemInput as channel 1), got ConsoleStatus (Dashboard in focus, Guide behind it), and heartbeats were acked in ~4 ms for minutes.
- **After a session ends without a Disconnect, the console ignores ConnectRequests for ~3-4 min** [verified]; the library's `Console.disconnect()` never sends the protocol Disconnect. Sending Disconnect (Unspecified) did not lift it at once; AppClose was not settled.
- **Input does not work usably** [verified]: 3 x DPadRight at 18:23:27 (seconds timestamps, 50 ms hold): the owner saw nothing at first, then 3 moves about 2 minutes later. After a full console restart, on the first fresh session, held open with heartbeats: Nexus (Xbox button) at 18:30:49 and B at 18:32:51 (millisecond timestamps, 100 ms hold): nothing on screen (owner) and no focus change in 120 s each (ConsoleStatus every 30 s). Csharp issue #109 ("Xbox series cannot be used") is unresolved [reported].
- **Input works when each press asks for an Ack** [verified 18:57:48]: `sg_probe.py ackpress` sends the gamepad message with `need_ack` set. The console answered Processed for DPadRight, Clear, DPadLeft and Clear, in 5-6 ms each, and the owner saw a fast move right then left. This was an anonymous, NotPaired session. So encryption, framing, the participant id and the channel are all correct, and no pairing is needed. Every earlier failure sent the gamepad message without `need_ack`, as the library and core-node do; those presses were ignored or applied about 2 min late. To-do: find why (the console's sequence/low-watermark handling of un-acked messages is the suspect), and keep `need_ack` on every input message in any driver implementation.
- **Correction (19:01-19:06):** a console "Processed" Ack does not mean the input was applied. 5 acked DPadRight at 19:01:49-53 showed nothing; the owner then saw 5 moves at once at about 19:05:46, when the next session's queue drained.
- **Lockout cause found** [verified by packet trace, `SG_TRACE=1`, `local/sg-trace1.log`]: the console's SmartGlass service handles sessions in order. While it stalled, the library resent the same ConnectRequest every 5 s (27 in 131 s). The console then answered all 27 at once (27 ConnectResponses, a seq=1 ConsoleStatus from each new session), so every retry opened a session and all but one were orphans. Root bug: xbox-smartglass-core 1.3 `protocol.connect()` loops `while tries < retries` and never increments `tries`. Acks come from a lower layer straight away, but input is applied only when the queue reaches that session, which explains the presses arriving 2 min late. Driver rule: one ConnectRequest per connect with a long wait, never a blind resend; always send Disconnect; keep one persistent session. `sg_probe.py` now does the first two.
- **Reconnect delay (superseded by the line above):** this connect took 45.8 s, the library retrying, even though the previous session had sent Disconnect (AppClose) about 2 min earlier.
- **Not decided (owner, 2026-12-08: "not ready to give up on local controls"):** untested so far: the pairing state of the anonymous session (an unpaired client may be allowed to connect and read status but not to inject input); a paired (authenticated) connect, where the Xbox Live token is only presented once in the ConnectRequest and every command stays on the LAN; the console's Xbox app preferences setting.

### 13b. Input replayed at session close (2026-12-08, 19:09-19:27), testing paused by owner

Console restarted at about 19:08; from then on every connect sent a single ConnectRequest (probe fix 8023813). Owner watched the screen. All presses below were Acked or sent cleanly. None showed on screen while its session was open. Each showed later as one burst, about 1-2 min after the session closed. Right, Left, Right in one burst shows as a single step right.

| Session | Variant | Press sent | Session closed | Seen on screen |
|---|---|---|---|---|
| 19:09 (first after restart, connect 0.04 s) | acked, ms timestamp, lib LocalJoin | R,L,R 19:09:03-05 | 19:09:07 | one step right about 19:11:15 |
| 19:17 (connect 169 s) | C# style: timestamp 0, no ack, LocalJoin v44 1280x720 | R,L,R 19:17:03-07 | 19:18:08 (held 60 s) | one step right about 19:19:10 |
| 19:21 (connect 141 s) | C# style, single press | R 19:21:03 | 19:22:07 (held 60 s) | step right about 19:23:09 |
| 19:25 (connect 127 s) | C# style, single press, immediate Disconnect | R 19:25:04 | 19:25:07 | not seen by 19:27 |

- Every connect after the first waited 127-180 s, even after a clean Disconnect (AppClose) with 2 s before the socket closed. Only the first connect after a restart was immediate.
- The research found no difference in timestamp, need_ack, ack channel or LocalJoin that explains this (`docs/research/smartglass-input-wire.md`). Changing all three together changed nothing.
- Next suspects, not yet tested: (1) open only the SystemInput channel; the library and C# also open SystemBroadcast (game streaming), SystemMedia, SystemText and TVRemote. Probe option `SG_CHANNELS=SystemInput`. (2) Whether the console's own setting ("Remote features" / "Xbox app connectivity") or a game-streaming state holds the session.
- A ConnectRequest from the stopped input-only test (about 19:25:10) may have opened one more session on the console with no Disconnect.
- **Reference capture (owner pointed at xbox-smartglass-core-python, 19:30):** the repo (archived June 2021; PyPI 1.3.0 equals its final code) ships `tests/data/sg_capture.pcap`, the official Android SmartGlass app connecting (LocalJoin ClientType Android, version 160916000), decryptable with the test shared secret (`tools/sg_pcapdec.py`). That app opens SystemInput, SystemMedia, SystemText and SystemInputTVRemote, and **never SystemBroadcast**; the library and C# open all five. Its gamepad test packet is timestamp 0 with need_ack 0. Its Acks carry low_watermark = acked seq - 1; ours carry the acked seq. Next test: the official channel set (`SG_CHANNELS=SystemInput,SystemMedia,SystemText,SystemInputTVRemote`).

### 13c. Root cause: the SystemBroadcast channel (2026-12-08, 19:33-19:35) [verified]

Owner watched the screen. Both sessions were anonymous (NotPaired) and opened only the official app's four channels (SystemInput, SystemMedia, SystemText, SystemInputTVRemote; `SG_CHANNELS`). Gamepad messages had timestamp 0 and need_ack 0, with LocalJoin v44.
- 19:33:43: connect in 0.03 s; a single Right **moved live**. Held 30 s, then Disconnect at about 19:34:17.
- 19:34:52: reconnect in **0.03 s** (no stall); Right, Left, Right at 19:34:54, :55 and :57 **moved live, as sent**.

Every earlier session also opened SystemBroadcast (game streaming), as xbox-smartglass-core 1.3 and xbox-smartglass-csharp both do. With it open, the console held all input until it tore the session down about 1-2 min after it closed, and it answered no new ConnectRequest until then. Without it, input is live and Disconnect is honoured at once.

Driver rules (local remote):
1. Open only SystemInput, SystemMedia, SystemText and SystemInputTVRemote; **never SystemBroadcast**.
2. Send one ConnectRequest per connect and wait; never resend it blindly. The library's retry loop never ends.
3. Send Disconnect (AppClose) when closing; keep one session with 3 s heartbeats while the remote is in use.
4. Gamepad: send the button state, then Clear about 100 ms later, with timestamp 0 and no need_ack (as the official capture). An anonymous session is enough; no token is needed.

Not yet isolated: whether the LocalJoin v44 fields matter. The working sessions used them, but the earlier failures with them all had SystemBroadcast open.


### 13d. First key after connecting needs about 1 s (2026-12-08, 20:51-20:54) [verified]

These were the driver's own Lua (`tools/sg_lua_remote.lua`: presence's discovery, `sg.lua`, `remote.lua`) against the real console, owner watching. Right and Left were sent in one session, the first key sent as soon as the session was ready:
- input channel open, no wait (twice): only Left moved;
- all four channels open, no wait: only Left;
- all four channels plus 0.3 s (twice): only Left;
- all four channels plus 1 s (twice): Right and Left both moved.

The console sends nothing between the channel responses and our first key (Python trace), so there is no message to wait for. `remote.lua` therefore waits for all four channels plus `SETTLE` = 1 s. Later keys in the same session go out at once. xbox-smartglass-core-python has no such wait either; its remote tools are driven by a person typing, so the first key always came seconds later. The fake console models this with `--input-warmup`, and xboxremote counts it as `too_soon`.

### 13e. Overnight: the asleep console never answers discovery (2026-12-08 21:16 to 2026-12-09 09:56) [verified]

`tools/probe.py --every 5` against the console from 21:16 (it went to sleep) until the log ended at 09:56: no discovery answer in about 8,000 probes, so any overnight update wakes in Sleep mode are silent on UDP 5050. Over the same night `watch_signals.py` saw no SSDP from the console, only TCP 2869/10247 flapping between open and filtered all night (not a wake sign). Room follow, which reads awake from discovery, would not have turned the room on at night. It is on again from build 54.

**Not every night (2026-12-12):** at about 05:00 the console answered discovery on its own and room follow turned the room on; it slept again by 05:01:51. One silent night did not cover every update wake. Open in #44, recorded by `tools/wake_watch.py`.

### 13f. Navigator buttons and media commands (2026-12-09, builds 51-59) [verified]

Owner watching, through the house controller (the Xbox's room, iPhone Control4 app):
- D-pad, Select (A), Back/Cancel (B), a burst of 5 Rights (exactly 5), idle close 60 s after the last key (21:09:09), room follow on a hand wake (12:45:59).
- `<transports>` (builds 52-55) blanked the iPhone remote: no button bar, the top row emptied, even after Refresh Navigators (the Vizio driver saw the same, its D17). Without it the media-player remote shows Menu, Cancel, Info, Eject, a transport grid and four colour buttons. Every button-related install now ends with Refresh Navigators.
- Top row per the owner: Menu = Xbox button (Nexus), Cancel = B, Info = three lines, Eject = two squares. On this console the library's GamePadButton `Menu` (4) acts as the two squares and `View` (8) as the three lines.
- Colour row: red B, green A, yellow Y, blue X (PROGRAM_A..D).
- Transport buttons: `MediaCommand` (0xf01, need_ack) on the SystemMedia channel, to the title in the console's `MediaState` or else the focused title from `ConsoleStatus`. With Plex playing, the console sent no MediaState unprompted on one connect and one after a command on another, so the focused title is the working source. Pause, Play, Stop, skip, scan all acted on Plex (13:00-13:12).
- Skip forward/back (NextTrack/PreviousTrack) were not pressed in the logged window; the owner waived that check (same path as the verified Play/Pause/Stop/scan/record).
- Open: the proxy's POWER_STATE variable stays 0 while the console is awake (nothing visible depends on it).
