# Prereleases for testers

Status: contract, 2026-12-09, ported with the scaffold (#1) from the Apple TV
companion's prerelease contract (corytron/c4-appletv-companion@4f065da
`docs/prerelease-design.md`), which took it from the AWOL projector, Modern
Forms and Hue projects ([`scaffold-design.md`](scaffold-design.md)). The Release
workflow, [`tools/changelog.py`](../tools/changelog.py) and
[`tools/deploy.py`](../tools/deploy.py) implement it from the first commit;
no prerelease has been cut yet. A prerelease may come before the first
release, as `1.0-beta.N` (section 7). What a prerelease is for in this
project (a console or firmware the house does not have, a network the house does
not have, a dealer's room set-up, a tester's own console) is decided per feature;
the mechanics below do not depend on it.

## 1. Versions and tags

| Kind | Version | Tag | Tag moves? | On GitHub |
| --- | --- | --- | --- | --- |
| Stable | `X.Y` | `vX.Y` | yes, every build of X.Y moves it | a release, "Latest" |
| Prerelease | `X.Y-beta.N`, N = 1, 2, ... | `vX.Y-beta.N` | **never**: each beta gets a new tag | a prerelease, never "Latest" |

- One pattern everywhere: `^[0-9]+\.[0-9]+(-beta\.[1-9][0-9]*)?$` for
  versions, and the same with a leading `v` for tags. This covers the
  workflow, `tools/deploy.py`, `tools/changelog.py`, `deploy/house.yaml`
  and the drift issue's title.
- A prerelease takes the codename of its X.Y from
  [`.github/codenames.json`](../.github/codenames.json) and the blurb of its
  X.Y from [`.github/codename-notes.json`](../.github/codename-notes.json)
  (one of each per X.Y). Both files start as `{}`: the Release workflow's
  first job refuses a release or prerelease whose X.Y they do not name,
  before anything is built.
- Prereleases are built from `main`, by the same Release workflow
  ([`.github/workflows/release.yml`](../.github/workflows/release.yml)), with the same checks, attestations and
  assets as a stable release. `main` is the only source.
- GitHub's `releases/latest` and the README's download links skip
  prereleases, so they keep serving the stable release (before 1.0 they have
  none to serve).
- A dispatch whose prerelease tag already exists fails before building
  anything.
- `X.Y` is the version still to come: later than every version in
  [`CHANGELOG.md`](../CHANGELOG.md). It may be the first version:
  `1.0-beta.N` comes before any release, and its notes then name no stable
  release (section 7).

## 2. The packages: one list

The packages are named in one place: the directories `src/<name>/` that
hold a `driver.xml`, sorted by name. Today there is one,
`xbox_series_x`; a second driver would be a second such directory, and
nothing below would change.

- `tools/build.sh` builds exactly those.
- `build/manifest.json` lists them.
- The Release workflow's checks (the file listing, `SHA256SUMS.txt`, the
  provenance subjects, the comparison with the commit, the upload) take the
  list from the manifest, never a literal list. The manifest is itself
  checked against the `src/*/driver.xml` directories of the commit.
- CI's build job does the same.
- `deploy/house.yaml`'s `drivers:` must equal the release manifest's
  packages; `tools/deploy.py start` refuses otherwise.

## 3. Notes

- **Stable releases:** notes come from `## Unreleased`
  ([`changelog-design.md`](changelog-design.md)), and the desired-state pull
  request stamps the entry afterwards.
- **Prereleases:**
  - `tools/changelog.py notes --version X.Y-beta.N ...` fills a separate
    template, [`.github/prerelease-notes.md`](../.github/prerelease-notes.md), from the same `## Unreleased`
    entry. That entry is everything since the last stable release (before
    1.0, everything so far), which is what a tester should read.
  - The template says, in this order:
    - what the codename of its X.Y means (the blurb, its first paragraph);
    - that this is a prerelease for testing;
    - which stable release it follows, or, before the first release, that
      there is none;
    - how to install it: every package at once through Driver ▸ "Add or
      Update Driver or Agent…", updating in place, never deleting and
      re-adding the driver's device; before the first release also that
      the build already on the house is updated in place (section 7);
    - how to go back: install the latest stable release's files the same
      way, or, before the first release, the way back of section 7;
    - how to report: the "Beta feedback" issue form, or the person who sent
      the link;
    - the verify-a-download block;
    - the license lines.
  - There is no `{history}` (betas are not in `CHANGELOG.md`).
  - The alternatives are whole-line blocks
    ([`changelog-design.md`](changelog-design.md), section 4): `<!-- if
    stable -->` … `<!-- end if -->` is kept while `CHANGELOG.md` lists a
    release, `<!-- if no stable -->` … `<!-- end if -->` only while it
    lists none, and the marker lines never reach the notes. `{stable}` and
    `{stable_version}` have a value only while a release is listed, so they
    stand only inside `if stable` blocks: `tools/changelog.py notes`
    refuses them anywhere else for a prerelease before the first release.
  - An empty `## Unreleased` fails the run, as for a stable release.
- `tools/changelog.py stamp` refuses a prerelease version: `CHANGELOG.md`
  lists stable releases only, and the stable X.Y entry later carries
  everything.
- The release title is `X.Y beta N "Codename" (build B)`.
- `gh release create --prerelease --latest=false` (a release that exists is
  edited with `--prerelease`).

## 4. The house

- `deploy/house.yaml` may name a prerelease tag. `tools/deploy.py` accepts
  it (validate, start, done, record, status).
- The drift issue's title becomes `Deploy vX.Y-beta.N (build B) to the
  house`. The title matcher accepts both forms and nothing else.
- The brief says "prerelease" and lists every package of the manifest.
- Going back to stable is an ordinary desired-state pull request. Before
  the first release the way back is section 7's: the build of the last
  verified commit, installed over the device in place.
- Before the first release the desired state is `release: none` (the house
  runs a build made from the repository, not a release); that is neither a
  release nor a prerelease, and with no Deployment it is no drift.

## 5. Feedback

- The issue form
  [`.github/ISSUE_TEMPLATE/beta-feedback.yml`](../.github/ISSUE_TEMPLATE/beta-feedback.yml),
  "Beta feedback". It asks for:
  - the prerelease version and the device's `Driver Version`;
  - the Control4 OS and Composer Pro versions, and any other
    driver for the same console, if any;
  - the console's model and system update, whether it is on Ethernet or
    Wi-Fi, its power mode (Sleep or Energy saving), and whether Xbox Live
    sign-in was done;
  - how the room is set up (what the console feeds, which device is the
    room's audio and volume end point), in the words of Composer's room
    connections;
  - what was done (the console's own controller, a Navigator, the iPhone
    remote, programming) and what the room and the driver did, with the
    driver's status texts (Power State, Remote Status);
  - the relevant Lua output, with addresses, Live IDs, Control4 device ids
    and room names replaced by placeholders.
- No form asks for an address, a MAC, a Live ID, a sign-in code
  or a token: the versions and models are enough, and the form's first lines
  name the placeholders ([`scaffold-design.md`](scaffold-design.md),
  section 3).
- A label `beta-feedback` in [`.github/labels.json`](../.github/labels.json).
- The owner may also paste feedback that came by other channels ("Reported
  another way").

## 6. Where it lives

| Part | Files |
| --- | --- |
| Versions, tags, the build, the checks, the publication | `.github/workflows/release.yml` (every job), `tools/build.sh` |
| The package list | `src/*/driver.xml`, `build/manifest.json`; checked in `.github/workflows/ci.yml` (build job) and `.github/workflows/release.yml` |
| Notes and title | `tools/changelog.py notes`, `.github/prerelease-notes.md`, `.github/release-notes.md`, `.github/codenames.json`, `.github/codename-notes.json` |
| The house | `deploy/house.yaml`, `tools/deploy.py` |
| Feedback | `.github/ISSUE_TEMPLATE/beta-feedback.yml`, `.github/labels.json` |
| The first install and going back | section 7 and [`power-design.md`](power-design.md) |
| The steps for the coordinator | [`release-checklist.md`](release-checklist.md#prerelease) |

## 7. A prerelease before the first release

Carried over with the scaffold (2026-12-04): allowed. A `1.0-beta.N` can put
the driver on the house, or in a tester's hands with a console, a
firmware or a network the house does not have, before 1.0 exists. What
differs from a later prerelease:

- **Codename:** the 1.0 name and its blurb must be in
  `.github/codenames.json` and `.github/codename-notes.json` first; the
  Release workflow refuses a 1.0 beta otherwise, as any version whose X.Y
  the files do not name.
- **Notes:** there is no stable release, so `{stable}` and
  `{stable_version}` have no value and the template's `if no stable` blocks
  take over (section 3): the notes say that the prerelease comes before the
  first release and that the project has no stable release yet, list the
  whole `Unreleased` entry (everything so far) under "What to try", and
  send the tester back to the build that was on the house.
- **Install:** the driver is already on the house (a build made from the
  repository, installed over the device in place), so the first prerelease
  is no new install either: it updates that device in place, never delete
  and re-add (a re-added device has a new id and loses its Xbox Live
  sign-in and its room bindings). A tester with another console adds the
  driver's device for it and sets IP Address and Live ID
  ([`driver-manual.md`](driver-manual.md)); the cloud sign-in is
  optional. Capability changes need a controller reboot
  ([`composer-checklist.md`](composer-checklist.md)).
- **Going back:** the build of the last verified commit (or the stable
  release, once there is one) installed over the device in place; the
  properties and the Xbox Live sign-in stay. A device a tester added for
  the test can be deleted, with its connections and programming. A
  sign-in the driver made stays with the Microsoft account until it is
  removed there, in the account's list of devices and apps
  ([`edge-cases-xbox.md`](edge-cases-xbox.md)).
- **Changelog:** the rules do not change. A prerelease is never stamped,
  the 1.0 entry carries everything when 1.0 is released, and until then the
  Documentation tab shows the `Unreleased` entry as `1.0 beta 1 "<codename>"
  (prerelease), build N (date)`.
