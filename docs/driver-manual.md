# Series X Media Source (community)

Shows an Xbox Series X as a media source in your Control4 room, reads from the console itself whether it is awake or asleep, turns the room on and off with it, and lets the Navigator and the Control4 remote steer the Xbox. Optionally it wakes the console and puts it to sleep through your Microsoft account. This is an independent, community-written driver: it is not made, endorsed or sponsored by Microsoft, Snap One or Control4. Xbox and Xbox Series X are trademarks of Microsoft.

> **Before you start.** Keep a Composer backup before you install or update. Update the driver in place (Driver > Add or Update Driver or Agent); never delete the device and add it again, because that loses its settings, its Xbox Live sign-in and every connection and programming line that names it. The driver needs Control4 OS 3.4.1 or later.

[TOC]

## What it does

- **Follows the console.** It asks the console on the home network, once a second while the console sleeps and every few seconds while it is awake, and shows Power State: On, Asleep or Unknown. No internet is needed for this.
- **The room follows the console.** Press the Xbox button on the controller and the room turns on to the Xbox within a few seconds. When the console goes to sleep (power menu, or its own timer), a room still on the Xbox turns off.
- **A remote for the Navigator.** The D-pad, Select, Cancel, Menu, Info, Eject, the colour buttons and the transport buttons work from any Navigator, the Control4 remote and the iPhone app, over the home network, with no sign-in.
- **Power from Control4 (optional).** After a one-time Xbox Live sign-in, a room that picks the Xbox wakes it, and Room Off puts it to sleep when no other room is using it.
- **Honest status.** Every text in Composer says what happened, including why something was not done.

## What you need

- An Xbox Series X on the same network as the controller. No fixed address is needed: the driver finds the console and follows it when the router gives it a new address.
- On the console, **Settings > General > Power options > Power mode: Sleep** (not Energy saving). In Energy saving the console does not listen on the network at all, so the room cannot follow it and nothing can wake it.
- On the console, **Settings > Devices & connections > Remote features: Enable remote features**.
- Only for power on and off from Control4: internet access, the Microsoft account that owns the console, and your own Azure app registration. Registering is free, but most Hotmail and Outlook.com accounts first need a free Azure account, whose signup asks for a credit card to verify you (it is not charged). See Xbox Live sign-in.

## Setup

1. Add the driver to the room the Xbox feeds (Items > Search: Series X Media Source). Connect its **HDMI Out** and **HDMI Audio Out** connections to the receiver or display input the Xbox is plugged into, and bind its Xbox Series X media connection as the room's media source.
2. Turn the console on. Within a few seconds the driver finds it and fills **Live ID** and **IP Address** itself; **Console Search** says what it found. While the console sleeps the driver searches again every minute.
3. If the house has more than one Xbox, add one driver device per console. A device never takes a console another device already has. If several free consoles answer, Console Search lists them and fills nothing: type this room's console's **Live ID** (16 characters) into **Live ID**. On the console it is **Settings > System > Console info**, the line **XBOX network device ID** (starting with F; not the Console ID or the Global device ID on the same screen). The driver then finds that console's address.
4. **Power State** shows On (console awake) or Asleep. If it stays Unknown, see Troubleshooting.
5. Choose File > Refresh Navigators so that Navigators show the console and its remote.
6. Optional: set up Xbox Live sign-in for power control (below).

## Properties

| Property | What it is |
| --- | --- |
| Driver Version | The build number; a development build ends in -dev. Read-only. |
| Client ID | The Application (client) ID of your own Azure app, needed only for Xbox Live sign-in. |
| Live ID | The console's 16-character Live ID. Filled by the driver when exactly one console answers its search; you can type it. The driver ignores any console that answers with another one and never changes a Live ID once set. |
| IP Address | The console's address. Filled and kept up to date by the driver: when the console turns up at another address with the same Live ID, the driver moves to it. You can type it. |
| Console Search | What the last search for the console found, with its time. Read-only. |
| Console Name | The console's name from your Microsoft account, once signed in. Read-only. |
| Power State | On, Asleep or Unknown, read from the console itself. Read-only. |
| Last Command | What the last power command did, including failures: sign-in needed, Remote features off, cloud unreachable. Read-only. |
| Consoles In Account | The Live IDs of the consoles on the signed-in account, to help you find yours. Read-only. |
| Sign-in Status | Not signed in, Waiting for code, Signed in as a gamertag, or Sign-in needed with the reason. Read-only. |
| Sign-in Code | The code to enter at the sign-in page; shown only while a sign-in is waiting. Read-only. |
| Sign-in URL | The page to open on a phone or computer; shown only while a sign-in is waiting. Read-only. |
| Sign-in Expires | The date the sign-in would lapse if unused. The driver renews it weekly. Read-only. |
| Room Follows Console | On (default): the room turns on when the console wakes and off when it sleeps. Off: the room is left alone. |
| Switch From Another Source | Yes (default): a console wake turns the room on to the Xbox even if the room is on another source. No: only a room that is off is turned on. |
| Room Off Delay (s) | Seconds to wait after the console sleeps before the room turns off (0 to 300, default 2). |
| Last Room Action | What the driver last did to the room, and why it did nothing if it did nothing. Read-only. |
| Remote | On (default): Navigator and remote keys are sent to the console. Off: none are. |
| Remote Idle Close (s) | Seconds without a key after which the driver closes its connection to the console (10 to 600, default 60). The next key opens it again. |
| Remote Status | Off, Connecting, Connected, Idle, Closed with a reason, or Unavailable with a reason. Read-only. |
| Debug Mode | Off (default) or On. On writes the driver's steps to the Lua tab; turn it off again afterwards. |
| Dev Server | For developers only. Leave empty. |

## Actions

| Action | What it does |
| --- | --- |
| Start Xbox Live Sign-in | Starts the one-time sign-in; Sign-in Code and Sign-in URL appear. |
| Sign Out | Deletes the stored sign-in from the controller. Power on and off stop working until you sign in again. |
| Power On Console | Wakes the console (needs the sign-in). The room turns on to the Xbox as it would for a hand wake. |
| Power Off Console | Puts the console to sleep (needs the sign-in), whatever the other rooms are doing. |
| Read Console State | Asks Xbox Live for the console's state and refreshes Console Name and Consoles In Account. |

## Events for programming

| Event | When it fires |
| --- | --- |
| Xbox Woke | The driver sees the console wake up on the network. |
| Xbox Slept | The driver sees the console go to sleep. |
| Turned Room On | The driver turned the room on to the Xbox. |
| Turned Room Off | The driver turned the room off after the console slept. |
| Xbox Did Not Wake | The driver asked the console to wake (a room selected it, or Power On) and it did not; Last Command says why. Use it for a notification. |
| Xbox Did Not Sleep | The driver asked the console to sleep (the room was turned off, or Power Off) and it did not; Last Command says why. |

The driver also keeps two variables, POWER_STATE and AWAKE, that programming can read. Events never fire for the first reading after the driver starts or is updated.

## The Navigator buttons

The Navigator and the iPhone app's media-player remote send these to the console:

| Button | What the Xbox does |
| --- | --- |
| Up, Down, Left, Right | D-pad |
| Select | A |
| Cancel | B |
| Menu | The Xbox button (opens the guide) |
| Info | The three-line menu button |
| Eject | The View button (two squares) |
| Red, Green, Yellow, Blue | B, A, Y, X |
| Play, Pause, Stop, Scan, Skip, Record | Sent to the app that is in front (a video or music app), as media commands |

The first key after a quiet spell opens the connection to the console and is sent about a second later; the next keys go at once. After Remote Idle Close seconds without a key the connection closes, so the console can still go to sleep by itself. Skip forward and back use the same path as Play, Pause and Scan but have not been separately pressed on real hardware.

## Room follow

- **A hand wake.** You press the Xbox button on the controller. The driver sees the console answer, fires Xbox Woke, and turns the room on to the Xbox (switching from another source when Switch From Another Source is Yes). Last Room Action says what it did.
- **A sleep.** The console goes to sleep. After two silent checks the driver fires Xbox Slept, waits Room Off Delay, and turns the room off, but only if the room is still on the Xbox.
- **What it will not do.** It does not turn a room on within 20 seconds after a person turned it off, or for a wake that Control4 itself asked for, and it makes at most 6 automatic room commands in 2 minutes. After a restart or an update it only takes a first reading and never acts on it. The console's overnight update wakes are silent on the network, so the room does not come on at night.
- **Which room.** The driver acts on the room it is installed in.
- **Turning it off.** Set Room Follows Console to Off; the events and the Power State remain for your own programming.

## Xbox Live sign-in (power on and off)

Waking the console and putting it to sleep from Control4 go through Microsoft's Xbox Live service, the same route the Xbox phone app uses, so they need the internet and a one-time sign-in. Everything else, the console's state and the remote, stays on your home network and works without it.

### Step 1: your own Azure app (once per installation)

Xbox Live only lets an app sign in that is registered with Microsoft, and every installation registers its own: this driver ships no shared one, and a Client ID must not be copied from another installation or another project. Registering costs nothing, but it needs a Microsoft directory ("tenant") to register the app in.

**Most Hotmail, Outlook.com and Live accounts do not have one.** Signing in to the Azure portal with such an account and opening App registrations usually ends in a message that the account has no access or that registrations outside a directory are no longer supported. The way through is a **free Azure account**: sign up at azure.microsoft.com/free with the same Microsoft account. **Azure asks for a credit card during that signup** to verify who you are; the free account does not charge it, and nothing in these steps creates anything that costs money. A work or school account whose organisation already uses Microsoft 365 or Azure may already have a directory, but its administrator may not allow app registrations, and the app would belong to the organisation: a personal account is the better choice.

Then, in the Azure portal (portal.azure.com):

1. Open **Microsoft Entra ID**, then **App registrations**, then **New registration**.
2. **Name:** anything you will recognise later, for example "Control4 Xbox".
3. **Supported account types:** **Personal Microsoft accounts only**.
4. **Redirect URI:** leave it empty. Click **Register**.
5. On the app's **Overview** page, copy **Application (client) ID**. Not the Directory (tenant) ID or the Object ID shown next to it: all three look alike (36 characters with dashes).
6. Open **Authentication**, set **Allow public client flows** to **Yes**, and click **Save**. Without this, the sign-in fails with an AADSTS7000218 error.
7. Add no API permissions and no secret: the driver needs neither.

The Client ID is not a password, but it is yours: do not post it, and do not use it on another installation.

### Step 2: sign in on the controller

1. Type that ID into **Client ID**.
2. Run **Start Xbox Live Sign-in**. **Sign-in Code** and **Sign-in URL** appear.
3. On a phone or computer open the URL, enter the code, and sign in with the Microsoft account that owns the console.
4. **Microsoft then shows "Allow this app to access your info?" (with your app's name from step 1). You must tap Accept. Until you do, nothing happens: Sign-in Status stays "Waiting for code" with no error, because Microsoft keeps answering "still waiting" until the page is accepted.** The last page says you are done and can close the window. The code works for 15 minutes, and each new Start Xbox Live Sign-in replaces it.
5. Within a few seconds of accepting, **Sign-in Status** reads Signed in as your gamertag, and **Console Name** fills in. Never post the code or any token on the internet.

The sign-in is stored encrypted on the controller and survives updates and restarts. Microsoft ends it after 90 days without use, so the driver renews it weekly. A password change at Microsoft can end it earlier: Sign-in Status then says Sign-in needed, and you run the action again.

## Troubleshooting

| What you see | What to check |
| --- | --- |
| Power State stays Unknown | Read **Console Search**. "No console answered" with the console on: the network does not pass broadcast or multicast between the controller and the console (separate VLANs, Wi-Fi client isolation); put them on the same network, or type IP Address (then reserve that address in your router). Unknown also means a different console answered at that address. |
| Power State says Asleep while the console is on | The console is in Energy saving, unplugged or off the network. Set the power mode to Sleep. |
| The room does not follow the console | Room Follows Console is On; the room the driver is in is the one you expect; Last Room Action says why it did nothing. A wake within 20 seconds of a person turning the room off is ignored on purpose. |
| Navigator buttons do nothing | Remote is On; Power State is On (nothing is sent to a sleeping console); Remote Status; the first key takes about a second. |
| The remote stopped after the console restarted | Press a key again; Remote Status shows Connecting, then Connected. |
| The iPhone remote shows no button bar after an update | File > Refresh Navigators, then close and reopen the Control4 app. |
| Azure says the account has no access, or that app registrations outside a directory are not supported | The Microsoft account has no directory yet: sign up for a free Azure account with it first (step 1). |
| Sign-in Status: Sign-in needed (… AADSTS700016 …) | The Client ID is not an app Microsoft knows: copy the Application (client) ID again from the app's Overview page, not the tenant or object ID. |
| Sign-in Status: Sign-in needed (… AADSTS7000218 …) | Allow public client flows is off: set it to Yes under the app's Authentication, Save, then start the sign-in again. |
| Sign-in Status: Sign-in needed (… AADSTS50020 … or "account does not exist") | The app accepts other account types than the one used, or the account is a work or school one: register the app with Personal Microsoft accounts only and sign in with the personal account that owns the console. |
| Sign-in Status stays "Waiting for code" after you entered the code | The "Allow this app to access your info?" page was not accepted (or was closed). Run Start Xbox Live Sign-in again, enter the new code, and tap Accept on that page. |
| Sign-in Status: Not signed in (the code expired) | The code was not entered within 15 minutes: run Start Xbox Live Sign-in again and use the new code. |
| Power On or Power Off does nothing | Sign-in Status; Last Command names the reason (sign-in needed, Remote features off, console not in this account, cloud unreachable). |
| Last Command: "Xbox Live could not reach the console" | Xbox Live accepted the command but could not pass it to the console, even after three tries; the cause is on the console's or Microsoft's side. With Room Follows Console On, the driver turns the room back off after Room Off Delay, so it is not left on with no picture; wake the console with the controller and select the Xbox again. |
| After a driver update a capability change is not seen | Reboot the controller from System Manager, then File > Refresh Navigators. |
| Something else | Set Debug Mode to On, repeat the problem, read the Lua tab, then set it back to Off. Remove addresses, Live IDs, codes and tokens before posting a log anywhere. |

## Limits

- Finding and following the console needs broadcast and multicast between the controller and the console (one network, no Wi-Fi client isolation). Without them, type IP Address and reserve that address in your router.
- A console that changes address while asleep is found again when it wakes; the room then follows it up to about 20 seconds late, once.
- Power mode must be Sleep for the console to be seen at all when it is off.
- Power on and off need the internet and the Xbox Live sign-in; Microsoft publishes no contract for that service and could change it.
- The iPhone media-player remote has no Guide button and its labels are fixed; Menu is the Xbox button.
- There is no volume: the room's volume goes to the receiver or display as before.
- Keys sent while the console is asleep are not sent; the Xbox must be awake.
- The driver follows one console per device, in one room.
- The driver does not play, browse or launch apps; the transport buttons act on the app already in front.

Not affiliated with, endorsed by or sponsored by Microsoft, Snap One or Control4. Xbox and Xbox Series X are trademarks of Microsoft. Licensed under the Apache License 2.0.

<!-- CHANGELOG -->
