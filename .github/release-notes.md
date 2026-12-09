## {version} "{codename}" (build {build})

{codename_note}

Released {date}.

Install every `.c4z` file of the release through Driver ▸ "Add or Update Driver or Agent…" in Composer Pro, updating every Series X Media Source device in place; never delete and re-add one (that loses its Xbox Live sign-in, its settings and every connection and programming line that names it). Then run File ▸ Refresh Navigators, so that touch screens and the Control4 app pick up the remote's buttons. When the changes below say the driver's capabilities changed, reboot the controller from System Manager afterwards: on OS 3.x, Composer's "Restart Director?" does not load them.

### New in build {build}

{this_build}

### What you get

- **Series X Media Source (community)** driver: an Xbox Series X as a media source in its Control4 room. It reads whether the console is awake from the console itself over the local network (SmartGlass discovery), turns the room on to the Xbox when someone wakes it with its controller and off when it goes to sleep, sends the Navigator's buttons (D-pad, A, B, the Xbox button, the menu buttons, the colour buttons and the transport buttons) to the console over a local SmartGlass session, and, once signed in to Xbox Live, turns the console on and off from Control4. What it does in detail, its properties, its actions and what it needs set on the console are in the owner's manual on its Documentation tab.

The driver's Documentation tab ends with the full list of releases.

### Requirements

- A Control4 controller on OS 3.4.1 or newer (the driver's remote needs the controller's lua-openssl), managed with Composer Pro. Tested on OS 3.4.3 with Composer Pro 3.4.2 and an Xbox Series X; OS 4.x has not been tried.
- An Xbox Series X on the controller's network (found and followed automatically; no fixed address needed), with Remote features on and its power mode set to Sleep. Awake and asleep, room follow and the remote stay on the local network. Turning the console on and off from Control4 needs an Xbox Live sign-in with an Azure app registration of your own; the Documentation tab has the steps.

### Verify a download

```sh
sha256sum -c SHA256SUMS.txt
for f in *.c4z; do gh attestation verify "$f" --repo corytron/c4-xbox-driver --signer-workflow corytron/c4-xbox-driver/.github/workflows/release.yml; done
```

`gh` 2.102.0 or newer, in the folder that holds every file of the release. `manifest.json` names the build, the commit and each package's sha256.

### Earlier builds of {version}

{history}

Every release so far: [CHANGELOG.md](https://github.com/corytron/c4-xbox-driver/blob/main/CHANGELOG.md).

### License

Apache License 2.0 (LICENSE and NOTICE travel inside each `.c4z`). Xbox, Xbox Series X and Xbox Live are trademarks of the Microsoft group of companies; Control4, Composer and DriverWorks are trademarks of Snap One, LLC. This project is not affiliated with, endorsed by or supported by Microsoft or Snap One.
