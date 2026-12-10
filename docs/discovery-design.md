# Finding the console and following its address (#17)

Status: design, 2026-12-09. Contract for `xbox/finder.lua` and the changes to
`monitor.lua` and `driver.lua`. Tags as in [`power-design.md`](power-design.md):
**[verified]** on the owner's Series X, **[documented]** from a named source,
**[assumed]** not seen yet. Placeholders as in
[`scaffold-design.md`](scaffold-design.md) §3.

## 1. Why

Few owners reserve an address for their Xbox: it gets one from DHCP and may get
another after a long sleep, a router restart or a lease change. Until 1.0 beta 2
the dealer typed **IP Address** and **Live ID** and the driver never changed
them (edge case A9, power-design §5 case 8: "Forbidden: auto-rewriting the
saved address"). The owner reversed that on 2026-12-09: the driver finds the
console by itself and follows it when its address changes. The dealer types
nothing; with several consoles on the network they choose one by its Live ID.

## 2. What the console offers (all on the LAN, nothing from the cloud)

| Signal | What it gives | Evidence |
|---|---|---|
| SmartGlass discovery, unicast (0xDD00 → 0xDD01, UDP 5050) | Awake: an answer at once, its certificate CN the Live ID, plus the console's name. Asleep: silence. | [verified] PD §10-§11, the driver's presence checks since build 5 |
| The same discovery sent to `255.255.255.255:5050` | Every awake console answers, to the sender's port, with its Live ID and name; **the answer carries no address**. | [verified] from the VM 2026-12-09 (`tools/discover.py`); the reference library discovers this way (`xbox/sg/protocol.py` `_discover`, broadcast and `239.255.255.250`) |
| SSDP `M-SEARCH`, `ST: urn:dial-multiscreen-org:service:dial:1`, to `239.255.255.250:1900` | Awake: one answer within about 0.4 s, `SERVER: Microsoft-Windows/10.0 UPnP/1.0 UPnP-Device-Host/1.0`, `LOCATION: http://<its address>:2869/...`, the LOCATION host equal to the sender. Asleep: silence (no SSDP all night, PD §13e). | [verified] from the VM 2026-12-09 (`local/ssdp_probe.py`): the only DIAL answer on this LAN was the console's; PD §13 (alive/byebye bursts) |
| `ssdp:alive` / `ssdp:byebye` NOTIFY bursts on wake and sleep | A push signal, multicast to `239.255.255.250:1900`. | [verified] PD §13; **not used**: receiving it needs a socket bound to port 1900 in the multicast group, which `NetConnect` is not documented to give (`MULTICAST` exists, its behaviour is undocumented, Hue research) |

On OS 3.x `ReceivedFromNetwork` does not say who sent a datagram [documented:
SDK 32_serial_network_device; the `from` argument is new in OS 4.0]. So the
address can only come from the SSDP answer's `LOCATION` (or from a unicast
reply on a connection made to that address), never from a broadcast reply.

What the controller does with these is **[assumed]** until the first dev build
(section 6): the Hue driver's multicast query from a driver binding got its
unicast answers on the house (Hue #334, dev build 447, mDNS), which is the same
mechanism SSDP's M-SEARCH uses (answers to the query's source port).

## 3. Pieces

### 3.1 `xbox/finder.lua` (new)

Two searches, each one at a time, each ending in one `done` from a timer:

- **`finder:where(done)`**: one SmartGlass discovery to `255.255.255.255:5050` on
  binding **6003**, then BROADCAST_WAIT (1 s) of answers. `done(list)`, list =
  `{ { live_id, name } }`, every awake console that answered, deduplicated by
  Live ID. Cheap (one 16-byte datagram that only consoles answer), so it can run
  often.
- **`finder:locate(want, done)`**: one SSDP DIAL `M-SEARCH` (MX 1) on binding
  **6002** to `239.255.255.250:1900`, SSDP_WAIT (2 s) of answers, the address
  from each `LOCATION` (IPv4 only, and the same address the driver could type:
  RFC 1918 or link-local ranges, never a loopback, multicast or broadcast one),
  at most MAX_CANDIDATES (16). Then a unicast discovery to each candidate on
  binding 6003 re-pointed at it (two probes 0.5 s apart), `want`'s address first
  when `want` is a Live ID that an earlier answer tied to one. `done(list)`, list
  = `{ { ip, live_id, name } }`, only addresses whose own answer named a Live ID.
  An address that answered SSDP but not SmartGlass (a TV, a streaming stick) is
  remembered as "not a console" for NOT_CONSOLE_TTL (10 minutes) and skipped.

Both reuse `presence.lua`'s request and its parse of the reply (a new
`Presence.identity(data)` returning `live_id, name`). Bindings 6002 and 6003 are
dynamic network connections like 6001: not in `driver.xml`, created on first use.

### 3.2 What the driver decides (`driver.lua`, `finder` wiring)

| Live ID property | IP Address property | Search result | Action |
|---|---|---|---|
| empty | any | one console | Fill **Live ID** and **IP Address** with it. |
| empty | any | several | Fill nothing; **Console Search** lists them (name and Live ID) and asks for the Live ID of the one in this room. |
| empty | any | none | Search again every IDLE_SEARCH (60 s) until one answers (the console may be asleep at install). |
| set | answers as that Live ID | not searched | Nothing (today's behaviour). |
| set | silent, or answers as another Live ID, or empty | that Live ID at an address | Write the new address into **IP Address** (the change goes through `OnPropertyChanged` like a typed one), log it at info, show it in **Console Search**. |
| set | silent | that Live ID awake, no address yet | Run `locate` (below). |
| set | any | only other Live IDs | Never adopt another console; keep the stored address. |

**Console Search** is a new read-only property: one line with the time, what was
searched and what came of it ("12:04 found XBOX at 10.0.2.161 (was
10.0.2.160)", "2 consoles: XBOX FD00112233445566, Den FD00112233445567: type
the Live ID of this room's console", "no console answered; it may be asleep").

A typed **IP Address** still counts: it is used until it stops answering as the
Live ID; a typed **Live ID** is never changed by the driver.

### 3.3 Following a move without a false sleep (`monitor.lua`)

The danger: a console that changes address while awake looks, at its old
address, exactly like one that went to sleep, and a believed sleep turns the
room off mid-game (room.lua). So a sleep is confirmed by the broadcast before it
is believed:

1. The monitor sees SLEEP_CONFIRM silent checks in a row at the stored address
   (today: believe the sleep).
2. New: before reporting "asleep", it asks `finder:where`. If the stored Live ID
   answers the broadcast, the console is awake elsewhere: the sleep is **not**
   reported, `locate` runs, and the new address is adopted (3.2). Otherwise the
   sleep is reported as today. Cost: about BROADCAST_WAIT (1 s) added to every
   sleep the driver reports; Room Off Delay (2 s by default) follows it.
3. While asleep, every MOVED_CHECK (15 s) the monitor also asks `where`: a
   console that moved while asleep and was then woken by hand answers it, and
   `locate` then finds its address. The adoption keeps the monitor's state
   ("asleep") and the next check at the new address reads "awake", which is a
   wake like any other: the room turns on (room.lua's guards apply). A wake after
   a move is therefore seen within about MOVED_CHECK + 3 s instead of 1.5 s; a
   wake at the same address is unchanged.
4. A "mismatch" (another Live ID at the stored address: the lease went to another
   console) and "lost" with an empty address run `where` then `locate` at once.

The broadcast is sent only while the console is believed asleep or unknown (one
datagram every 15 s), and once per sleep confirmation. No search runs while the
console answers at its address.

## 4. Edge cases

Added to [`edge-cases-xbox.md`](edge-cases-xbox.md) as A11 to A17 and to
[`edge-cases-control4.md`](edge-cases-control4.md) section 3:

| # | Case | Handling |
|---|---|---|
| A11 | Moved while asleep, woken by hand | Found by the 15 s broadcast, then `locate`; the room turns on up to about 18 s late, once. |
| A12 | Moved while awake (lease change, router restart) | The sleep confirmation's broadcast hears it awake: no false sleep, no room off; the address is adopted. |
| A13 | Old address taken by another console | "mismatch" at the stored address: search at once; never adopt the other Live ID. |
| A14 | Old address taken by another device | Silent at 5050: reads as asleep until the console wakes and is found (A11). |
| A15 | Two consoles in the house | Each driver device keeps its own Live ID; with Live ID empty and two answering, nothing is filled and Console Search asks. |
| A16 | Console in Energy saving | Silent to everything, as today; found when it is on. |
| A17 | Spoofed discovery answers | An answer can only move the address to one where a unicast discovery names the stored Live ID; the session key is still taken only from a reply naming it (driver.lua). A LAN attacker can already do more by answering unicast. |
| C-net1 | Multicast or broadcast not passed (VLANs, Wi-Fi isolation, IGMP snooping) | The searches find nothing; a typed IP Address keeps working as today; Console Search says no console answered. |
| C-net2 | OS 3.x gives no sender address | Addresses come from SSDP LOCATION only (section 2). |
| C-net3 | Controller with two interfaces | **[assumed]** the multicast goes out of the default one; noted for the hardware check. |

## 5. Not done, on purpose

- No sweep of the /24 (the Vizio driver's click-only TCP sweep): SSDP already
  answers within 0.4 s on this LAN, and a sweep cannot find an asleep console
  either.
- No use of `ssdp:alive` NOTIFYs (section 2).
- No cloud lookup of the address: the cloud list carries no address.

## 6. Hardware checks (one dev build, one ask at a time)

1. **P1, broadcast:** Console Search after a `where` names the console
   (the controller sends to `255.255.255.255` and receives the answer on 6003).
2. **P2, SSDP:** Live ID and IP Address emptied in Composer, then the driver
   fills both within a few seconds with the console awake.
3. **P3, move:** IP Address set by hand to an unused placeholder address with the
   console awake: within about 5 s the driver writes the real address back, the
   room is not turned off, Power State stays On.
4. **P4, regression:** a hand sleep turns the room off (about 1 s later than
   before), a hand wake turns it on, the remote still works.

**Results, house, 2026-12-09 (dev builds 77 and 79):** all four pass.
P1/P2: with Live ID and IP Address cleared and the console asleep, Console
Search said no console answered; woken, the console answered the next SSDP
round and both were filled (equal to the typed values) 1 s later; the
controller's multicast query and unicast checks work on OS 3.4. P3: IP
Address set to an unused address with the console awake: written back 11 s
later, no sleep reported, Power State stayed On. P4: room on to the Xbox; a
hand sleep turned the room off 2 s after it was seen; a hand wake turned it
on in the same second. The LIVE_ID variable reads back through
`GetDeviceVariables` (keyed by id, `name` per entry).

**Simulation (10^7 trials, parity with the driver's Lua):** no wrong
console; a move followed in 11.5 s median, 22 s p99; 5 false room offs, all
in trials with 10% datagram loss, where three broadcasts and their replies
were all lost after a lookup missed (about loss^3 per confirmation). Before
this change every move while awake turned the room off.

A real DHCP move is not forced on the house; P3 is the same path (the stored
address silent while the console answers elsewhere).

## 7. Constants

BROADCAST_WAIT 1 s, SSDP_WAIT 2 s, MX 1, MAX_CANDIDATES 16, NOT_CONSOLE_TTL 600 s,
IDLE_SEARCH 60 s, MOVED_CHECK 15 s. Bindings: 6001 (console, as today), 6002
(SSDP), 6003 (discovery to the broadcast address and to candidates).
