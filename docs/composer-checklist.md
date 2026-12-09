# Composer checklist

What only Composer, a Navigator, a Control4 remote or the console itself
can show, as steps for the owner and the Windows session
([`composer-remote.md`](composer-remote.md)); each step is also a brief for
that session. A **Done** line under a step says when it was checked on the
house and what it showed, in the words of that day; **Open** means it has
not been checked yet. Step numbers never change once written, because
issues and Discussions cite them. What runs on the house and what is open
overall is [`status.md`](status.md); the engineering record behind each
result is [`power-design.md`](power-design.md).

Ported 2026-12-09 with the scaffold (#1) from the Apple TV companion's
checklist (corytron/c4-appletv-companion@4f065da
`docs/composer-checklist.md`). Unlike that one, this driver already runs on
the house (build 59), so the steps below are written against what it does and
what [`power-design.md`](power-design.md), sections 11 to 13f, recorded as
verified on 2026-12-08 and 2026-12-09. A step with no **Done** line is a step
the regression pass repeats after a change.

## Before you start

- **Release builds.** A release reaches the house from GitHub
  ([`release-checklist.md`](release-checklist.md#deploy-to-the-house)):
  `tools/deploy.py start` writes the brief, and the Windows session
  downloads the package of the release from its GitHub URL (checksum
  checked) and installs it (step 1). A development build goes on the house
  only when the developer asks for a test (its `Driver Version` ends in
  `-dev`), and a release replaces it afterwards.
- **Capability changes need a reboot.** If an install makes Composer ask
  "Restart Director?", answer Yes, but it does not restart Director: the
  device keeps its old capabilities until you reboot the controller from
  System Manager (Tools > System Manager; it runs elevated, so only you can
  operate it). Then choose File > Refresh Navigators. Builds that change
  only Lua or connections take effect at once. Composer has no "Restart
  Director" command of its own.
- **Refresh Navigators after any button-related change.** A change to
  `driver.xml` capabilities or to what the remote shows (the Menu, Cancel,
  Info and Eject row, the transport grid, the colour row) is seen on a
  Navigator or the iPhone app only after File > Refresh Navigators, and the
  iPhone app may need to be closed and opened again. The driver never
  declares `<transports>`: it blanks the iPhone remote
  ([`power-design.md`](power-design.md), section 13f).
- **Logs.** A device's Lua output is in its **Lua** tab in Composer. When a
  step asks for it, set that device's `Debug Mode` to On first and back to
  Off afterwards. A release build ships nothing to the VM; a development
  build ships its log to the dev server ([`dev-loop.md`](dev-loop.md)).
- **The console and the room are the house's.** A step that wakes the
  console or puts it to sleep, turns the room on or off, or sends keys to
  the screen runs only when you have said the room is free, one step at a
  time, and ends with the console and the room as they were found. Nothing
  holds a remote session to the console overnight for a test.
- **Console settings.** Power mode **Sleep** (not Energy saving) and
  Remote features on; with Energy saving the console never answers the
  driver, so the room cannot follow it
  ([`edge-cases-xbox.md`](edge-cases-xbox.md)).
- A quoted property or result text is the exact text to expect; `<...>`
  stands for a value that varies. Where a step does not quote, paste what
  you see.

The house on 2026-12-09 ([`status.md`](status.md)): this driver's device
(placeholder device id 9010, its `media_player` proxy 9011) in the console's
room ("Room A"), build 59.

## A. Install and update

1. Driver > "Add or Update Driver or Agent...", select `xbox_series_x.c4z`
   of the release, Open. Expect "Update Succeeded: Drivers or agents were
   successfully updated: xbox_series_x.c4z" (the text Composer Pro 3.4.2
   shows for the owner's other drivers), and within a minute every device
   of this driver showing the new `Driver Version`. A right-click "Update
   Driver" is only for reloading the same version ("Versions are equal. Do
   you want to overwrite...?").
   - **Done 2026-12-09:** build 59 installed over the device in place.
2. The update is **in place**. Never delete and re-add the device: a
   re-added device has a new device id, an empty store (no Xbox Live
   sign-in, no IP Address or Live ID), and its connections and every
   programming line that names it are gone. Expect the device's properties
   to read as before the update (IP Address, Live ID, Room Follows Console,
   Remote, Remote Idle Close, `Debug Mode` unchanged) and the update to
   switch nothing: no room turned on or off, the console neither woken nor
   put to sleep, no key sent.
   - **If Composer asked "Restart Director?"**: reboot the controller as
     described under "Before you start", wait until Composer has Director
     again, choose File > Refresh Navigators, then check this step again.
   - **Open** (repeated at each update).
3. After any button-related change (capabilities, the remote's rows),
   File > Refresh Navigators, then look at a Navigator and the iPhone remote
   (step 20).
   - **Done 2026-12-09:** the Refresh after builds 52-59 brought the Menu,
     Cancel, Info and Eject row, the transport grid and the colour row.

## B. Adding the driver (a new console)

The device already on the house is never re-added; these steps are for a
second console or a tester.

4. Add the driver (Items search: "Series X Media Source (community)",
   manufacturer "Microsoft") to the room the console feeds, and bind its
   proxy (binding 5001) as that room's media source.
   - **Open.**
5. With the console awake, expect **Live ID** and **IP Address** to fill
   by themselves within a few seconds (Console Search names the console).
   On a network without broadcast or multicast, set **IP Address** to the
   console's address (placeholder `10.0.2.160`) and **Live ID** to the
   console's Live ID (on the console, Settings > System > Console info,
   the line "XBOX network device ID"; or `tools/discover.py`; placeholder
   `FD00112233445566`). Expect **Power State** to read On or Asleep within
   a few seconds, and Console Name to stay empty until the cloud sign-in is
   done.
   - **Done 2026-12-08/09:** Power State followed the console (verified,
     power-design section 11 and 12).
6. A wrong Live ID: expect Power State **Unknown** (a different console
   answered) and no room action; correcting it fixes it within seconds.
   - **Open.**

## C. Following the console and the room

7. **Power State** reads **On** while the console is awake and **Asleep**
   while it sleeps; a wake with the console's own controller shows On within
   about 1 to 3 seconds, a sleep shows Asleep after two silent checks.
   - **Done 2026-12-08/09** (power-design sections 11, 12, 13e).
8. **Room Follows Console** On: a hand wake turns the room (the console's
   own room) on with the Xbox as its source; **Last Room Action** says what
   was done; the events **Xbox Woke** and **Turned Room On** fire once.
   - **Done 2026-12-09 12:45:59** (power-design section 13f).
9. **Switch From Another Source** Yes: a hand wake with the room on another
   source switches to the Xbox; No leaves the room alone.
   - **Open** (Yes verified; No has a spec only).
10. A hand sleep (power menu): after **Room Off Delay (s)** the room turns
    off, only while the Xbox is still its source; events **Xbox Slept** and
    **Turned Room Off** fire once.
    - **Done 2026-12-08/09.**
11. Room Follows Console Off: the room does nothing at a wake or a sleep;
    Power State still follows.
    - **Open.**
12. Programming on the events fires once per change and never for the first
    reading after a start or an update.
    - **Open.**
13. The asleep console never turns the room on at night (overnight update
    wakes do not answer discovery).
    - **Done 2026-12-08 21:16 to 2026-12-09 09:56** (power-design
      section 13e).

## D. The remote

14. **Remote** On, **Remote Idle Close (s)** 60: a first key from a
    Navigator opens the session (**Remote Status** "Connecting", then
    "Connected"), and the key lands after the 1 s settle; later keys land at
    once.
    - **Done 2026-12-09** (13d, 13f).
15. A burst of five Rights moves exactly five; the D-pad, Select (A) and
    Cancel (B) act once per press.
    - **Done 2026-12-09** (13f).
16. With the keys left alone for the idle time, Remote Status shows
    "Idle" (observed 60 s after the last key, 21:09:09), and the next key
    opens the session again. When the console sleeps the session closes at
    once ("Closed: <reason>").
    - **Done 2026-12-09** (13f).
17. **Remote** Off: Remote Status reads "Off", no key reaches the console
    and no session opens.
    - **Open.**
18. The Navigator's top row: **Menu** = Xbox button, **Cancel** = B,
    **Info** = the three-line menu, **Eject** = View (the two squares); the
    colour row red B, green A, yellow Y, blue X.
    - **Done 2026-12-09** (13f; the owner's mapping).
19. The transport buttons (Play, Pause, Stop, scan, skip, record) act on the
    app in front (checked with Plex, 13:00-13:12). Skip forward and back were
    not pressed separately.
    - **Done 2026-12-09** except skip (owner waived).
20. The iPhone Control4 app's media-player remote shows the button bar and
    the top row after File > Refresh Navigators; there is no Guide button
    and the labels are fixed (known limits).
    - **Done 2026-12-09.**

## E. Xbox Live sign-in (power on and off from Control4)

Optional; needed for **Power On Console**, **Power Off Console** and a room
that picks the Xbox while it sleeps.

21. Set **Client ID** to the owner's Azure app id (placeholder
    `00000000-0000-0000-0000-000000000000`), run **Start Xbox Live
    Sign-in**: **Sign-in Status** "Waiting for code", **Sign-in Code** and
    **Sign-in URL** show; enter the code at the URL on a phone; within a
    minute the status reads "Signed in as `<gamertag>`" and **Sign-in
    Expires** (the date the sign-in lapses without use; the driver renews
    it weekly), **Console Name** and **Consoles In Account** fill. Never paste
    the code into an issue.
    - **Open on the house** (the cloud sign-in has not been done there;
      tested from the VM on 2026-12-08, power-design section 8, tests 4, 5,
      7a, 7b).
22. **Power On Console** from the Actions tab with the console asleep wakes
    it; **Power Off Console** puts it to sleep (whatever other rooms
    are doing); a Room Off does the same only when no other room has the
    Xbox selected; **Last Command** says what
    was sent and whether it landed; **Read Console State** refreshes the
    cloud's view (which lags a TurnOff by about 2 minutes).
    - **Open on the house.**
23. **Sign Out** deletes the stored token (Sign-in Status "Not signed in");
    an update in place and a Director restart keep a sign-in.
    - **Open on the house.**

## F. Debug and limits

24. **Debug Mode** On shows the discovery probes and remote steps in the Lua
    tab, with no token, code or Live ID in any line; Off at the end.
    - **Open** (repeated after any logging change).
25. Known and accepted: the proxy's POWER_STATE variable stays 0 while the
    console is awake (nothing visible depends on it); no Guide button on the
    iPhone remote.

## What to paste back

For each step: the property texts as shown, what the Navigator, the remote,
the console and the room did, the times where asked, and the Lua output of
the device a step names (its Lua tab in Composer). When something differs
from the expectation, the exact wording matters: it tells us which code path
ran. Replace addresses, MAC addresses, Live IDs, Control4 device ids and
room names with the placeholders of
[`scaffold-design.md`](scaffold-design.md), section 3; never paste a sign-in
code or a token.
