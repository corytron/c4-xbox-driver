<!-- Keep it short. The checklist is the one in CONTRIBUTING.md.
     Ported from corytron/c4-appletv-companion@4f065da .github/PULL_REQUEST_TEMPLATE.md. -->

## What

<!-- The change in a sentence or two. -->

Closes #<!-- the issue this pull request fixes; open one first for anything bigger than a typo -->

## Why

<!-- The problem it solves or the behaviour it changes. If the driver would act on its
     own over the life of the system (turning a room on or off, waking or sleeping the
     console, calling Xbox Live, opening a session to the console), name the contract
     under docs/ that decided it. -->

## How it was tested

- [ ] `tools/check.sh` passes: every check CI runs (lint, specs, Lua limits, shell,
      Python, XML, PowerShell, workflows, secrets, the house's desired state, the
      changelog, the links and the Documentation tab; CI runs the same script with
      `--strict`; `fake`, the fake console's tests, runs when `local/sgvenv` exists)
- [ ] A change of behaviour comes with a spec
- [ ] `tools/build.sh` builds every `.c4z` package (one per `src/*/driver.xml`; today
      `xbox_series_x.c4z`)
- [ ] On hardware: <!-- Control4 OS version, Composer Pro version, console model and OS
      version, how it is connected (Ethernet or Wi-Fi, the TV or receiver it feeds),
      what you clicked or pressed and what you saw; or "not run on a controller", which
      is fine if said -->

## Checklist

- [ ] **Capabilities.** This PR does not change a `driver.xml` `<capabilities>` block.
      If it does, say so prominently above: installing it makes Composer ask "Restart
      Director?" and every user must reboot their controller from System Manager before
      the new build loads.
- [ ] **No private data.** No real LAN address, MAC address, console Live ID or UUID,
      Xbox Live token, sign-in code, Azure client id, Microsoft account or gamertag,
      room or Composer project name, key, certificate or screenshot of a real project;
      the placeholders of `docs/scaffold-design.md`, section 3.
- [ ] **No third-party text.** Nothing from Snap One's SDK repositories or documentation,
      and no xbox-smartglass-core source copied; a fact about SmartGlass or Xbox Live
      names its source (a reference-library file and function, or a capture from a
      console, reduced to placeholders).
- [ ] **Manual.** `docs/driver-manual.md` (the source of the Documentation tab) is
      updated if behaviour, a property text, an action, a button, a status line or a
      setting the driver needs on the console changed.
- [ ] **Changelog.** A change to what the driver does or what its documentation says
      has a line under `## Unreleased` in `CHANGELOG.md`, written for the people who
      install and use the driver, with the issue number (`docs/changelog-design.md`).
- [ ] **Status.** `docs/status.md` is updated if what runs or what is open changed.
- [ ] **Documents.** For a new document: decided whether visitors of the project page
      would find it useful, and if so the README links it (a design note goes in
      `docs/README.md`).
