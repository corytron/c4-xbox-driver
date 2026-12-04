# Power-off paths: pure-Lua P-256, or a LAN middle man

Follows [ip-power.md](ip-power.md). Written 2026-12-04 from read-only web research (no code was downloaded or run; a workflow that would have benchmarked third-party Lua was refused by the session's permission check). Tags: [documented] = a source says so; [assumed] = inference; nothing here is verified on the house console.

## Answer up front

- **The crux is not the crypto, it is the login.** A Series X|S silently ignores a SmartGlass PowerOff sent in an anonymous session; it only acts when the session is upgraded with an Xbox Live user hash and XSTS token [documented: kaohlive/com.xbox.smartglass changelog 0.7.5 and README]. Those tokens come from Microsoft's servers and must be refreshed there. So **every** local power-off path, in Lua or on a server, needs periodic internet access to Microsoft. That breaks the no-internet rule.
- **Pure-Lua P-256 ECDH:** none found, for any purpose. The closest is BernhardZat/pure-lua-5.1-crypto (MIT, pure Lua 5.1, X25519 + ChaCha20 + BLAKE2s, not constant-time), which shows that 255-bit curve maths on Lua 5.1 doubles is workable, but it is the wrong curve. P-256 would have to be written, for example by porting mpg/p256-m (a small C P-256 for 32-bit microcontrollers) [assumed effort: large].
- **LAN middle man:** feasible as software (OpenXbox xbox-smartglass-core-python and its REST server expose connect, power on and power off over HTTP [documented]). It removes the Lua crypto work, but it does not remove the Microsoft login: it would hold and refresh the tokens, so it relies on the internet as well. It also adds a server that must be up.
- **Recommendation:** build local **power-on** only (one UDP packet, no login), after the hardware test. For **off**, choose between: IR (local, proven, the console has an IR receiver), a middle man with a Microsoft login (internet reliance, the owner's call), or no off. Don't write P-256 in Lua: without a token it gains nothing on a Series console.

## A. Pure-Lua elliptic-curve code found

| Project | Licence | Dialect | Curve | ECDH | Notes |
| --- | --- | --- | --- | --- | --- |
| [BernhardZat/pure-lua-5.1-crypto](https://github.com/BernhardZat/pure-lua-5.1-crypto) | MIT | Lua 5.1 | X25519 only | yes | Also ChaCha20, BLAKE2s, HKDF, bit ops; README warns constant time is not guaranteed |
| [Nevermore EllipticCurveCryptography](https://quenty.github.io/NevermoreEngine/api/EllipticCurveCryptography) (Roblox) | not stated | Luau [assumed] | not stated | exchange() | Its docs guess it comes from a ComputerCraft forum post; curve unknown |
| ComputerCraft `ecc` module ([used in a gist](https://gist.github.com/MCJack123/7752c85918bcf23ada028abd615e8750)) | unknown | CC Lua | unknown | likely | Not read |

Searches for "lua p256 / secp256r1 / prime256v1 / ES256" returned only Rust, C, JS, Python and Solidity code. Useful references for a port: [mpg/p256-m](https://github.com/mpg/p256-m) (minimal C P-256 for 32-bit MCUs), [RustCrypto p256](https://github.com/RustCrypto/elliptic-curves/tree/master/p256), [atypiape/curve-p256](https://github.com/atypiape/curve-p256/) (JS, from noble-curves).

What a port would involve [assumed]: 256-bit field arithmetic in limbs of at most 24 bits on Lua 5.1 doubles (exact below 2^53), Jacobian coordinates, a Montgomery ladder, spread across timer ticks so the driver never blocks. The rest of the session crypto (SHA-512, AES-128-CBC, HMAC-SHA256) may come from `C4:Hash`/`C4:Encrypt`; check that with `C4:GetSupportedCiphers()` on the controller (SDK `6_encryption/`). Effort: days, plus test vectors. Benefit on a Series console: none without the Xbox Live token.

## B. A LAN middle man

- Software: OpenXbox [xbox-smartglass-core-python](https://xbox-smartglass-core-python.readthedocs.io/en/latest/source/xbox.sg.console.html) (`connect(userhash, xsts_token)`, raises if no auth is given and the console disallows anonymous connections; `power_off()`), and the REST server [xbox-smartglass-rest](https://pypi.org/project/xbox-smartglass-rest/0.9.7) (`/connect?anonymous=true`, an `/auth/oauth` login, and a `/device/<liveid>/poweroff` route used by [a Home Assistant add-on](https://github.com/hunterjm/hassio-addons/blob/master/xboxone/xboxone.py)) [documented]. The project's docs are from 2021; whether it installs on current Python is unchecked.
- Shape: the driver calls the server over HTTP on the LAN (`C4:urlPost`); the server keeps the SmartGlass session, the Live ID and the Microsoft tokens, and powers the console off. If the server is down, the driver still powers on by its own UDP packet and reports that off is unavailable.
- Internet: the PowerOff itself goes over the LAN, but the XSTS token behind it is issued and refreshed by Microsoft (a sign-in, then refreshes) [documented in outline; lifetimes unchecked]. With the internet down, off stops working once the token expires.
- The same Microsoft login also lets the cloud channel (the one the official app uses) do off directly [documented: Homey changelog 1.1.0], so a middle man with a login gains little over the cloud, apart from the command travelling locally.

## Next tests on the house console (each under a minute, read-only first)

1. Discovery from the VM: does the Series X answer, and does its reply's flags say anonymous connections are allowed?
2. Power-on packet from Sleep (the test that decides the driver's power-on).
3. Only with the owner's go-ahead: an anonymous session plus PowerOff, to confirm the "silently ignored" report on this console and firmware.

## Sources

[kaohlive/com.xbox.smartglass](https://github.com/kaohlive/com.xbox.smartglass) (README, `.homeychangelog.json`) · [xbox-smartglass-core-python docs](https://xbox-smartglass-core-python.readthedocs.io/en/latest/source/xbox.sg.console.html) · [power off script docs](https://xbox-smartglass-core-python.readthedocs.io/en/stable/source/xbox.sg.scripts.poweroff.html) · [xbox-smartglass-rest 0.9.7](https://pypi.org/project/xbox-smartglass-rest/0.9.7) · [Home Assistant community thread](https://community.home-assistant.io/t/xbox-one-smartglass-integration/52796?page=3) · [Gladys Xbox docs](https://gladysassistant.com/docs/integrations/external/xbox/) · [xbox-smartglass-node](https://github.com/unknownskl/xbox-smartglass-node)
