# Changelog

Every release of the Series X Media Source driver for Control4
(`xbox_series_x.c4z`), newest first, with what changed since the release
before it, written for the people who install and use it. A version X.Y is
the GitHub release tagged `vX.Y` and has its own name, which every build of
it keeps; the release notes say what the name means. A version can be
published as several builds: the build number is the commit count of the
released commit and the Driver Version that Composer shows for the device,
and a newer build of a version replaces the files of its release. Unreleased
collects what the next release changes. Prereleases for testers
(X.Y-beta.N), development builds and builds installed only for tests are not
listed; what a prerelease brought is in the release that follows it.

## Unreleased

## 1.3 "Vault-Tec Lantern", build 97 (2026-12-14)

### Added

- Two events for programming, **Xbox Did Not Wake** and **Xbox Did Not
  Sleep**, fire when the driver asked the console to wake or sleep and it
  did not (for a notification).

### Changed

- A room that selected the Xbox is no longer left on with no picture when
  the wake fails: with Room Follows Console On, the driver turns the room
  back off after Room Off Delay, unless the console was woken meanwhile or
  the room changed. Turning the room off and on again simply tries again.
  If the driver cannot see the console on the network at that moment, it
  leaves the room on rather than risk turning it off under someone using it.

### Fixed

- When Xbox Live cannot pass a wake to the console ("ErrorCallingWNS"), the
  driver tries again twice and then says so in plain words, with what to do:
  wake it with the controller. It used to give up at once with the raw code.
- Selecting the Xbox again a few seconds after Room Off could be ignored, and
  the console then went to sleep with the room on (since 1.1).
- A person putting the Xbox to sleep shortly after the driver woke it, right
  after the driver had put it to sleep, could be taken for the driver's own
  sleep, so the room stayed on.
- The same happened when Xbox Live refused the driver's sleep and the person
  then put the Xbox to sleep themselves.

## 1.2 "Stimpak", build 88 (2026-12-09)

### Changed

- The driver declares controller OS 3.4.1 as its minimum, the version its
  remote and sign-in need (it declared 3.3.0, where they could not work).

### Fixed

- Updating or removing the driver now closes an open remote session
  properly, instead of leaving the console to time it out, and stops the
  driver's network searches.
- The driver reports its connection to the console as online or offline
  to Director.

## 1.1 "RadAway", build 84 (2026-12-09)

### Fixed

- After an update, **Remote Status** could still read Connected from before
  it with no session open; it now reads Idle at every start.

## 1.1 "RadAway", build 82 (2026-12-09)

### Changed

- Picking the Xbox in a room sends one WakeUp to Xbox Live, not two (the
  room asks once for picture and once for sound).
- **Last Room Action** after a Room Off now says "Control4 put the Xbox to
  sleep: the room was turned off" instead of "the room is not on the Xbox",
  and a console sleeping with its room already off says so.

### Fixed

- Every room line was written twice in the Lua output.
- The driver no longer searches the network for the console at each start
  when Live ID and IP Address are already set.

## 1.0 "Pip-Boy", build 79 (2026-12-09)

### Added
- An Xbox Series X as a media source in its Control4 room: one device,
  **Series X Media Source (community)**, with an HDMI output for picture and
  sound, its own icon on Navigators, and a Documentation tab with the
  owner's manual and this list of releases.
- Awake or asleep from the console itself: the driver asks the console at
  its **IP Address** over the local network (SmartGlass discovery,
  UDP port 5050), every second while it is asleep and every 4 seconds while
  it is awake, and shows **Power State** On, Asleep or Unknown. No cloud and
  no sign-in are needed for it. A wake is seen within about 1 to 3 seconds;
  a sleep needs two silent checks in a row, so a lost answer never reads as
  asleep.
- The driver finds the console itself, with no fixed address needed: with
  one Xbox on the network it fills **Live ID** and **IP Address**; with
  several it fills nothing and lists them in the read-only **Console
  Search** property; a device never takes a console another device of the
  driver already has (one device per console). It follows the console to a new address when the
  router hands one out, and a console that moved while on is not mistaken
  for one that went to sleep, so the room stays on (#17).
- The room follows the console: waking the Xbox with its controller or its
  power button turns its room on with the Xbox as the source, also from
  another source unless **Switch From Another Source** is No; when the Xbox
  goes to sleep while it is still the room's source, the room turns off
  after **Room Off Delay (s)** (2 seconds by default). **Room Follows
  Console** turns it on or off, and **Last Room Action** says what the
  driver did and why. The first reading after a start is never acted on, a
  person's Room Off is not undone for 20 seconds, and at most 6 automatic
  room changes happen in 2 minutes.
- A remote from Control4 over the local network: the Navigator's D-pad,
  Select (A), Cancel (B), Menu (the Xbox button), Info (the three-line menu
  button), Eject (the two-square View button), Page Up and Down (the
  bumpers) and the colour row (red B, green A, yellow Y, blue X) go to the
  console as controller buttons, and Play, Pause, Stop, skip, scan and
  record as media commands to the app that is playing or in front. The
  session to the console opens on the first button, needs no account and
  no pairing, and closes after **Remote Idle Close (s)** without a button
  (60 seconds by default) and when the console sleeps. **Remote** turns it
  on or off; **Remote Status** shows Connecting, Connected, Idle or why it
  closed.
- Turning the console on and off from Control4 through Xbox Live, after a
  one-time sign-in with your own Azure app's **Client ID** and **Start Xbox
  Live Sign-in** (a code to type on a phone or computer; **Sign-in Code**,
  **Sign-in URL**, **Sign-in Expires** and **Sign-in Status** show it).
  Selecting the Xbox in a room wakes it; Room Off puts it to sleep, unless
  another room still has it selected; an off is never sent to a console
  that is already asleep or in a system update. The sign-in is kept on the
  controller, renewed by itself, and ended with **Sign Out**.
- Actions **Power On Console**, **Power Off Console** and **Read Console
  State**; properties **Console Name**, **Consoles In Account** and **Last
  Command**; events **Xbox Woke**, **Xbox Slept**, **Turned Room On** and
  **Turned Room Off** for programming.

### Fixed

- **Start Xbox Live Sign-in** works: in 1.0 beta 1 it stopped at once with
  Sign-in Status "Sign-in needed (done handler: ... value expected)",
  because every Xbox Live answer without a Retry-After header was taken
  for an error.
- While a sign-in waits, **Sign-in Status** says to enter the code and
  then accept "Allow this app to access your info?": without that page the
  sign-in waits silently until the code expires. With Debug Mode on, the
  log shows each check with Microsoft.
- The manual and README say where the console shows its Live ID: Settings ›
  System › Console info, the line "XBOX network device ID". The earlier
  path (network settings) does not show it.
- The manual walks through registering your own Azure app for the Xbox
  Live sign-in, says that most Hotmail and Outlook.com accounts first need
  a free Azure account (whose signup asks for a credit card, not charged),
  says the "Allow this app to access your info?" page must be accepted
  (without it the sign-in waits silently), and lists the sign-in errors
  with what to do about each.

### Known limits
- Turning the console on and off needs the Xbox Live sign-in: the console
  in Sleep mode does not answer the local wake packet, and nothing local
  turns it off. Awake, asleep, room follow and the remote never need it.
- The console must be in Sleep power mode with Remote features on; in
  Energy-saving mode it cannot be woken from the network and reads as
  asleep.
- The media-player remote of the Control4 app has no Guide button, and its
  button labels are Control4's own (Menu, Info, Eject) rather than the
  Xbox's. After installing a new build, run File › Refresh Navigators.
- Skip forward and back go the same way as play, pause and scan but were not
  pressed separately on hardware.
- Tested on one Xbox Series X with Control4 OS 3.4.3; the remote and the
  sign-in need OS 3.4.1 or newer (the controller's lua-openssl). Other
  consoles and OS 4.x have not been tried.
