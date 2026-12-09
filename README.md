# Control4 driver for Xbox Series X

**Series X Media Source (community)** is a Control4 DriverWorks driver that makes an Xbox Series X
an ordinary media source in a Control4 room, and controls it over the home network.

An independent personal project for one Control4 home, offered as is. It is not affiliated with,
endorsed by or supported by Microsoft or Snap One (Control4); see [NOTICE](NOTICE).

## What it does

- **Awake or asleep, locally.** The driver asks the console itself (SmartGlass discovery on UDP
  5050) whether it is awake. No cloud is needed for the console's state.
- **The room follows the console.** Wake the Xbox with its own button or controller and the room
  turns on to it; put it to sleep and the room turns off (Room Follows Console, Room Off Delay).
- **Remote control from Control4.** Navigator and remote buttons go to the console over a local,
  anonymous SmartGlass session: the D-pad, Select (A), Cancel (B), Menu (Xbox button), Info (the
  three-line menu), Eject (View), the colour buttons (B, A, Y, X by colour) and the transport
  buttons (play, pause, stop, skip, scan, record) as media commands to the app in front. The
  session opens on the first key and closes after Remote Idle Close seconds without one.
- **Power on and off through Xbox Live** (optional): sign in once with a device code to let
  Control4 wake the console and put it to sleep.

## Install

Build the `.c4z` with `tools/build.sh` (needs Control4's driver packager) and add it in Composer
Pro. Set **IP Address** and **Live ID** (the console's ID, shown by `tools/discover.py`). After
any change to buttons, use File > Refresh Navigators.

## Development

- Lua specs: `busted tests/spec` (Lua 5.1).
- Fake console: `tools/fake_xbox/` (Python, against the reference library), with integration
  tests that run the driver's own Lua over UDP.
- Design notes and the hardware record: [`docs/power-design.md`](docs/power-design.md),
  [`docs/remote-plan.md`](docs/remote-plan.md), [`docs/remote-contract.md`](docs/remote-contract.md).

## License

Apache License 2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE).
