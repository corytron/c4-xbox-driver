# Changelog

The contract for the project's one changelog: [`CHANGELOG.md`](../CHANGELOG.md)
lists every release, the Release workflow
([`release.yml`](../.github/workflows/release.yml)) writes each release's title and notes from it, and the driver package
carries the whole list at the bottom of its Documentation tab. The tool is
[`tools/changelog.py`](../tools/changelog.py); its unit tests are
`tools/tests/test_changelog.py`. Status: contract, 2026-12-09, ported with
the scaffold (#1) from the Apple TV companion's changelog contract
(corytron/c4-appletv-companion@4f065da `docs/changelog-design.md`, itself
from the AWOL projector and Hue projects; [`scaffold-design.md`](scaffold-design.md)).
On that day `CHANGELOG.md` lists no release and both codename files are `{}`.

## 1. The source: `CHANGELOG.md`

One file at the repository root, written by hand, newest first. Only
releases are listed: a release is a GitHub release that the Release workflow
cut from `main`. Prereleases, development builds and builds installed for
tests are never listed; the next release's entry carries what they changed.

```markdown
# Changelog

<free text: one paragraph saying what is listed and how versions and
build numbers relate; no headings>

## Unreleased

### Fixed
- One line per change, written for the people who install and use the
  driver. Issue numbers in brackets at the end: (#12).

## 1.0 "Name", build 42 (2026-12-20)

### Added
- ...
### Changed
- ...
### Fixed
- ...
### Security
- ...
### Known limits
- ...
```

Rules the checker enforces:

- The first `##` heading is exactly `## Unreleased`; it may be empty (no
  `###` sections and no bullets).
- Every other `##` heading matches
  `^## (\d+)\.(\d+) "([^"]+)", build (\d+) \((\d{4}-\d{2}-\d{2})\)$`:
  version, codename, build number, date.
- Released entries are ordered by build number, strictly decreasing; dates
  never increase going down; every entry carries the codename that
  `.github/codenames.json` gives its version X.Y (below).
- Inside an entry only `###` headings from this list, in this order, each
  at most once: `Added`, `Changed`, `Fixed`, `Security`, `Known limits`.
- Under a `###` heading only bullet lines (`- `) and their continuation
  lines (indented by two spaces). No nested lists, no tables, no HTML.
- Inline markup allowed in bullets: `` `code` ``, `**bold**`, and issue or
  pull request references `#123`. Links `[text](url)` render as their text.
- Every released entry has at least one bullet.

The introduction says what is listed and how versions and build numbers
relate, and nothing about codenames beyond the fact that each X.Y has one.

A line is written for owners and dealers: what the driver now does in a
room, with the console or in Composer, not how the code does it. Private
data never goes into a line (the placeholders of
[`scaffold-design.md`](scaffold-design.md), section 2): the changelog is
published three times, in the repository, in every release's notes and in
the Documentation tab.

### Codenames: `.github/codenames.json`

Each X.Y release has its own codename, kept by all its builds and betas. One
file names them, and the tool takes every codename from it:

```json
{
  "1.0": "Name",
  "1.1": "Other Name"
}
```

- One JSON object. Each key is a version X.Y without leading zeros, once. A
  prerelease X.Y-beta.N has no key of its own: every build of X.Y, its
  betas included, takes the name of X.Y.
- Each name is plain, ASCII letters and digits joined by single spaces or
  hyphens, and no two versions share one, whatever the letter case.
- `check` reports what breaks these rules, each as
  `.github/codenames.json: message`, and every released entry whose X.Y
  the file does not name or whose codename is not the file's, at the
  entry's line.
- A version the file does not name cannot be built as a release or a
  prerelease: the Release workflow's first job refuses it before anything
  is built, and `html`, `notes` and `stamp` refuse it too (section 2). The
  file starts as `{}`, so nothing is released before 1.0 has its name.
  Renaming an X.Y that has published builds also means correcting those
  releases' titles and notes and their Discussions announcements.

### Codename notes: `.github/codename-notes.json`

The notes of every release and prerelease open with a blurb as their first
sentence: what the codename means and, where it fits, how that ties to what
the release changes. One file holds the blurbs, and `notes` takes each from
it:

```json
{
  "1.0": "<one line: what the name means, and how it ties to what 1.0 brings>"
}
```

- One JSON object keyed like `.github/codenames.json`: each key a version
  X.Y without leading zeros, once, and exactly the versions that file
  names. Every X.Y with a codename has a blurb, and an X.Y without one has
  none. A prerelease X.Y-beta.N has no key of its own: every build of X.Y,
  its betas included, opens with the blurb of X.Y.
- Each blurb is one line of text that is not blank: no line break, since
  the notes open with it as one paragraph. It shows in the release's notes
  on GitHub only, never in a Documentation tab.
- A blurb says what the name means and how it ties to the release; nothing
  else. How names are chosen is the owner's rule and stays out of every
  public text, the blurbs included (`CLAUDE.md`).
- `check` reports what breaks these rules, each as
  `.github/codename-notes.json: message`, so CI's `changelog` check and
  every build fail on a version that has a codename but no blurb.
- The Release workflow's first job refuses a version whose X.Y has no
  blurb, before anything is built; `notes` refuses it too, and an empty
  one, before it prints any notes (section 2). `html` and `stamp` do not
  read the file.

## 2. The tool: `tools/changelog.py`

Python 3.12, standard library only.

```
changelog.py check  [--file CHANGELOG.md] [--codenames .github/codenames.json]
                    [--codename-notes .github/codename-notes.json]
changelog.py html   [--file F] [--codenames C]
                    [--release VERSION --build N --date YYYY-MM-DD]
                    [--dev-build N] [--codename NAME]
changelog.py notes  [--file F] [--codenames C] [--codename-notes B]
                    --version VERSION --build N --date YYYY-MM-DD
                    [--codename NAME] [--template .github/release-notes.md]
changelog.py stamp  [--file F] [--codenames C]
                    --version VERSION --build N --date YYYY-MM-DD
                    [--codename NAME]
```

`--codenames` names another codenames file than `.github/codenames.json`,
and `--codename-notes` (`check` and `notes` only) another codename notes
file than `.github/codename-notes.json` (the tests use their own). The
Release workflow passes neither: it reads the files of the commit it
builds.

- `check`: validates section 1, the codenames and codename notes files
  included; prints `CHANGELOG.md: ok (N releases)` or every problem (in
  `CHANGELOG.md` with its line number) and the number of each file's
  problems, and exits 1.
- `html`: prints an HTML fragment (no `<html>` or `<body>`) for the
  Documentation tab: `<h2 id="changelog">Changelog</h2>`, one sentence of
  introduction naming this driver, then per entry an `<h3>` with the heading
  text and per category a `<p><b>Fixed</b></p>` and a `<ul>` of `<li>`.
  Text is HTML-escaped; `` `code` `` becomes `<code>`, `**x**` becomes
  `<b>`, links become their text, `#123` stays text.
  - With `--release`: the `Unreleased` entry, if it has bullets, is
    rendered as that release (`1.0 "Name", build N (date)`). The codename
    is the one `.github/codenames.json` gives the version's X.Y, and a
    version the file does not name is refused. `--codename` (`html`,
    `notes` and `stamp` all accept it) only confirms that name: any other
    is refused, and it never names a version the file does not. If
    `Unreleased` is empty, it is left out.
  - With `--dev-build N`: a non-empty `Unreleased` renders as
    `Unreleased (development build N)`.
  - With neither: a non-empty `Unreleased` renders as `Unreleased`.
  - An empty `Unreleased` is never rendered.
- `notes`: prints the Markdown that the Release workflow publishes as the
  release's notes, from a template (section 4) with its placeholders
  filled. Every placeholder is filled in one pass, so a value that holds
  `{build}` keeps it as written. It refuses (exit 1, nothing printed on
  stdout) when `Unreleased` has no bullets (a release must say what it
  changes), when the version's X.Y has no codename, no blurb or an empty
  one, when the codename notes file fails `check`, and when the template
  lacks `{this_build}` or `{codename_note}` or names a placeholder it does
  not know.
- `stamp`: rewrites the file: the `Unreleased` heading becomes the
  released heading for `--version`, `--build` and `--date` (codename from
  `.github/codenames.json`), and a new empty `## Unreleased` is inserted
  above it. Refuses when `Unreleased` is empty or when the build already
  has an entry. Writes the file only after the result passes `check`.

Prereleases ([`prerelease-design.md`](prerelease-design.md)): `--version`
and `html --release` also take `X.Y-beta.N`, which is never an entry of
`CHANGELOG.md`. `html` shows a non-empty `Unreleased` entry as
`1.0 beta 1 "Name" (prerelease), build N (date)`, with the codename of its
X.Y, never as the release. `notes` fills `.github/prerelease-notes.md` (its
default for a prerelease) without `{history}`. `stamp` refuses a
prerelease, and `html` and `notes` refuse a prerelease of a version the file
lists already: a prerelease comes before its release.

**A prerelease before the first release** (carried over with the scaffold,
2026-12-04, from the AWOL project, which took it from the Modern Forms
project: the house and a tester may try 1.0 betas before 1.0): while
`CHANGELOG.md` lists no release, `X.Y-beta.N` is accepted like any other
prerelease. Its notes then have no release to follow, so `{stable}` and
`{stable_version}` have no value: the template's lines for that case are its
`<!-- if no stable -->` blocks (section 4), and a template that names
`{stable}` outside an `<!-- if stable -->` block is refused with a message
that says so, rather than published with a link to no release.

Exit codes: 0 done, 1 refused or invalid, 2 usage.

## 3. Where it shows

- **Composer:** the driver's `www/documentation.html` is generated by
  `tools/build.sh` from [`driver-manual.md`](driver-manual.md), which ends
  with one marker line `<!-- CHANGELOG -->` as the last section before the
  footer (the license and trademark line). [`tools/build.sh`](../tools/build.sh) replaces that marker in the
  **staged** copy with `changelog.py html`'s output: with `--release
  <version> --build <build> --date <today>` when the build is of a release
  or prerelease tag (the Release workflow names its tag in
  `C4_XBOX_RELEASE_TAG`, which `tools/build.sh` uses before `git describe`,
  since a commit can carry a prerelease tag and a release tag at once),
  with `--dev-build <build>` in a `--dev` build, and with neither otherwise.
  The manual's source keeps the marker. A build whose documentation lacks the
  marker, or whose changelog fails `check`, fails; the staged tab is checked
  again by `tools/check_doc_tabs.py` once the changelog is in it. The build
  number is `git rev-list --count HEAD`.
- **GitHub, per release:** the Release workflow's build job runs
  `changelog.py notes` and hands the notes to the publish job with the
  packages; the publish job sets them as the release's notes on every run
  (`gh release create --notes-file`, or `gh release edit --notes-file` when
  the release exists). The title is the notes' first heading without its
  `(build N)` for a release (`1.0 "Name"`), and the whole heading for a
  prerelease (`1.0 beta 1 "Name" (build N)`). The notes are never edited by
  hand. A run for an X.Y without a codename or a blurb fails in the
  workflow's first job, before anything is built; a run with an empty
  `Unreleased` fails in the build job's notes step, before anything is
  published.
- **GitHub, the running list:** `CHANGELOG.md` itself, linked from the
  README, from each release's notes and from the Discussions announcement.

## 4. The notes templates

[`.github/release-notes.md`](../.github/release-notes.md) and
[`.github/prerelease-notes.md`](../.github/prerelease-notes.md) hold the fixed
part of every release's notes (what you get, requirements, install, going
back, verify, licence), with placeholders:

| Template | Placeholders |
| --- | --- |
| release | `{version}` (1.0), `{codename}`, `{codename_note}` (the blurb of section 1), `{build}`, `{date}`, `{this_build}` (the `Unreleased` entry's sections as Markdown, under no heading of its own), `{history}` (every released entry of the same version, newest first, each as a `###` heading with its sections as bold category lines and bullets) |
| prerelease | `{version}` (1.0-beta.1), `{release}` (1.0), `{beta}` (1), `{codename}`, `{codename_note}` (the blurb of 1.0), `{build}`, `{date}`, `{this_build}`, and while `CHANGELOG.md` lists a release `{stable}` (the newest release's heading) and `{stable_version}` (its version) |

- The first line is the heading the Release workflow reads the title from:
  `## {version} "{codename}" (build {build})` for a release,
  `## {release} beta {beta} "{codename}" (build {build})` for a prerelease.
- `{codename_note}` is the first paragraph, on its own line right after the
  heading, so the notes open with what the codename means, before
  "Released {date}." or the prerelease's bold first line.
- `{this_build}` comes under a heading "New in build {build}", and
  `{history}` under "Earlier builds of {version}", followed by a link to
  `CHANGELOG.md`.
- Neither template names or counts the packages: a release carries one
  `.c4z` per `src/<name>/driver.xml`, so they say "every `.c4z` file of the
  release".
- The requirements a template states are the driver's: the console on the
  same network as the controller (found and followed by the driver; no
  fixed address), its power mode on Sleep rather than Energy saving
  ([`power-design.md`](power-design.md), section 13e), Xbox Live sign-in
  only when power on/off from Control4 is wanted, and the minimum controller
  OS of `driver.xml` (3.3.0; 3.4.1 on the house, for lua-openssl). Before the
  first release the coordinator reads them against the manual
  ([`release-checklist.md`](release-checklist.md), "How a release is cut",
  step 4).
- **Alternatives:** a line that is exactly `<!-- if stable -->` or
  `<!-- if no stable -->` opens a block that a line `<!-- end if -->`
  closes. An `if stable` block is kept while `CHANGELOG.md` lists a
  release, an `if no stable` block only while it lists none; the marker
  lines never reach the notes. Blocks do not nest, and a block that is never
  ended, or an end with no block, is refused with the template's line. Put
  blank lines outside the blocks. The prerelease template needs them for
  the sentence about the release it follows, the heading of its changes and
  its "going back" section:

  ```markdown
  <!-- if stable -->
  It follows the stable release [{stable}](https://github.com/corytron/c4-xbox-driver/releases/tag/v{stable_version}). The changes below are everything since then: they are what to try.
  <!-- end if -->
  <!-- if no stable -->
  It comes before the first release of this project: there is no stable release to compare it with or to go back to.
  <!-- end if -->
  ```

## 5. Process

- A pull request that changes what the driver does, or what its
  documentation says, adds a line under `## Unreleased` with the issue
  number (the pull request template asks).
- After a release, the desired-state pull request (`deploy/house.yaml`,
  [`cicd-gitops-design.md`](cicd-gitops-design.md), section 6) also runs
  `python3 tools/changelog.py stamp --version X.Y --build N --date
  YYYY-MM-DD`, so `CHANGELOG.md` names the build that was published. A
  prerelease is never stamped.
- `tools/check.sh` runs the check `changelog`
  (`python3 tools/changelog.py check --file CHANGELOG.md`), and CI's
  tooling job runs it on every pull request.
- Before the first build of a new X.Y, its first prerelease included, one
  pull request adds its codename to `.github/codenames.json` and its blurb
  to `.github/codename-notes.json`.
  [`release-checklist.md`](release-checklist.md) has the steps of a
  release.

## 6. How it is checked

- `tools/tests/test_changelog.py` runs every rule and command on small
  synthetic changelogs, codenames files, codename notes files and
  templates, never on the repository's `CHANGELOG.md`; a few tests read the
  repository's codename files and notes templates, to prove that they pass
  the rules, fill every placeholder, open with the blurb and give the
  Release workflow its title line. No test depends on what a blurb of the
  repository says.
- The `changelog` check of `tools/check.sh` runs `check` on the
  repository's file, and `tools/build.sh` runs it again before it renders.
- `tools/check_links.py` treats the manual's `<!-- CHANGELOG -->` line as
  the `<h2 id="changelog">` that replaces it.
