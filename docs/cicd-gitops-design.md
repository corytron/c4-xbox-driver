# CI/CD and GitOps (contract)

How a change reaches `main`, how a release is cut and how the house is
brought to the release it should run. Status: contract, 2026-12-09, ported
with the scaffold (#1) from the Apple TV companion's CI/CD and GitOps
contract (corytron/c4-appletv-companion@4f065da `docs/cicd-gitops-design.md`),
which carries the Hue project's contract ([`scaffold-design.md`](scaffold-design.md)), in the
present tense: the tools and workflows of this repository follow it. The
scaffold contract names the pieces; this document says how they work
together. Where it and the code disagree, fix one of them in a pull request
that says which. The section numbers are cited by the workflows and tools,
so they stay.

## 1. What the words mean here

- **CI**: every pull request and every push to `main` runs the checks a
  developer runs on the VM, for every file type in the repository, and
  `main` takes no change those checks refuse.
- **CD**: a release is an immutable, attested set of files on the Releases
  page, cut by a workflow from `main`; nothing is built by hand for an
  install.
- **GitOps**: the state the house is meant to be in is a file in git,
  [`deploy/house.yaml`](../deploy/house.yaml) (the desired state); the state
  it is observed to be in is the GitHub Deployments of the environment
  `house` (the observed state); a workflow compares the two and keeps one
  issue open while they differ. The actuator is the Windows Composer session
  ([`composer-remote.md`](composer-remote.md)): the controller has no
  install API, so the Composer click is **never automatic**. An install is
  approval-gated (the owner's standing approval), recorded and reconciled,
  not autonomous.

## 2. Files and conventions

| Path | Role |
| --- | --- |
| `deploy/house.yaml` | the desired state (section 6) |
| [`tools/deploy.py`](../tools/deploy.py), its tests | validates the desired state, verifies a release, writes the install brief, records installs, reconciles (section 7) |
| [`tools/changelog.py`](../tools/changelog.py), its tests | the changelog's checks and renderings ([`changelog-design.md`](changelog-design.md)) |
| `tools/check.sh`, `tools/setup-checks.sh`, `tools/requirements-checks.txt` | every check, on the VM and in CI, and the pinned tools they need (section 3) |
| `tools/parallel.py`, `tools/lua_limits.py`, `tools/check_links.py`, `tools/check_doc_tabs.py` | what four of the checks run |
| [`tools/build.sh`](../tools/build.sh) | the package and `build/manifest.json` (section 5.2) |
| `tools/serve_install.py` | serves a dev or test build to the Windows session, and nothing else (section 7) |
| `.github/workflows/ci.yml` | the four required jobs (section 4) |
| [`.github/workflows/release.yml`](../.github/workflows/release.yml) | releases and prereleases (section 5) |
| `.github/workflows/code-scanning-triage.yml`, `tools/code_scanning_issue.py` | the supply-chain score and the code scanning issue (sections 4.5 and 4.6) |
| `.github/workflows/labels.yml`, `tools/labels_sync.py`, `.github/workflows/dependabot-auto-merge.yml`, `.github/dependabot.yml` | labels and pinned-dependency updates (section 8) |
| `ruff.toml`, `.gitleaks.toml`, `.github/actionlint.yaml` | Python lint settings, the private-data scan, linter settings |

Conventions: Python 3.12, standard library only (`tools/` has no
dependencies, except the fake console under `tools/fake_xbox/`, which needs
the reference library `xbox-smartglass-core` (a venv `local/sgvenv`; CI installs
it in the `fake` job only): ruff lints it like every other tool, and no
other check imports it;
`deploy/house.yaml` is the flat `key: value` subset of section 6, parsed
with a few lines, no YAML library), `ruff` clean under `ruff.toml` (line
length 120, rules E F W I B), unit tests with `unittest` under
`tools/tests/`; shell scripts bash with `set -euo pipefail` and shellcheck
clean; workflows actionlint and zizmor clean, every action pinned to a full
commit SHA with its version in a trailing comment, every job with
`timeout-minutes` and the least `permissions:` it needs (the workflow level
sets `permissions: {}` or `contents: read`, jobs add what they need). Dates
and build numbers in documents are absolute. Nothing names a package by
hand: the packages are the directories `src/<name>/` that hold a
`driver.xml` (one today, `xbox_series_x`), and every tool and workflow
takes the list from there or from the manifest.

## 3. One script runs the checks: `tools/check.sh`

`tools/check.sh [--strict] [--only <name>...]` runs, in this order, printing
one line per check (`ok <name>`, `FAIL <name>` followed by the output of the
failing command, or `skip <name> (<tool> not installed)`), and exits 1 if
any failed, 2 on a usage error; `--strict` turns every skip into a failure
(CI uses it, so nothing is silently skipped on the runner):

| Name | What it runs |
| --- | --- |
| `lua-lint` | `luacheck src tests tools`, as shards of files on every core (`tools/parallel.py luacheck`, which prints what one luacheck run prints) |
| `lua-test` | `busted tests`, one busted per spec file on every core (`tools/parallel.py busted`: the output of every file that failed or printed more than its progress line, then busted's total) |
| `lua-limits` | `python3 tools/lua_limits.py`: no function of a Lua file under `src/` has more than 180 locals or 50 upvalues (Lua 5.1 stops at 200 and 60) |
| `shell` | `shellcheck -S style` over `tools/*.sh` |
| `python-lint` | `ruff check tools` and `ruff format --check tools` (`tools/fake_xbox/` included) |
| `python-test` | `python3 -B -m unittest discover -s tools/tests`, one process per test module (`tools/parallel.py unittest`, then unittest's summary of the whole run; `-B`: no `__pycache__`, whose folded test vectors the secrets scan would flag) |
| `xml` | every `src/*/driver.xml` is well-formed (`xml.etree`; no xmllint, which needs apt) |
| `powershell` | PSScriptAnalyzer over `tools/composer`; skipped where there is no `pwsh` (the VM) |
| `workflows` | `actionlint`, then `zizmor --min-severity medium .github/workflows` |
| `secrets` | gitleaks with `.gitleaks.toml` over the tree and, at the same time, over the history: of every local ref on the VM (`--all`: branches, tags, stashes, remote-tracking refs, since a stale ref can hold history that a `--tags` or `--mirror` push would publish), of `HEAD` in GitHub Actions (the history a pull request publishes). It also fails when git tracks anything under `local/` ([`scaffold-design.md`](scaffold-design.md), section 3) |
| `house` | `python3 tools/deploy.py validate` (section 6, offline) |
| `changelog` | `python3 tools/changelog.py check --file CHANGELOG.md` ([`changelog-design.md`](changelog-design.md)) |
| `links` | `python3 tools/check_links.py`: every link of every tracked Markdown file and of the Documentation tab resolves, heading anchors included; `--unlinked` lists the documents `README.md` does not reach, for the decision on what the front page links (never a failure) |
| `doc-tabs` | `python3 tools/check_doc_tabs.py`, one process per file: nothing in a Documentation tab (`src/*/www/*.html`) runs or fetches from outside the package (no script, frame, object, embed, form, base or link element, no meta refresh, no event handler; only relative addresses inside `www/` for images and styles; links in-page, relative, `http`, `https` or `mailto`) |

The checks run at the same time, each one's output kept apart and reported
in the order of the table as soon as it and every check before it are done,
so the output and the exit status are those of a serial run; `secrets`
starts once `python-lint` is done, since ruff may write `.ruff_cache` while
gitleaks reads the tree. `JOBS` caps how many checks run at once and how
many processes each parallel tool starts (default `nproc`); `JOBS=1` runs
everything serially, for debugging.

There is no `e2e` check yet: the Hue project's end-to-end check drives its
driver's Lua against a fake device over real connections, and this project
gets one when it has an end-to-end harness of that kind. What it has
instead is the one extra job `fake` (`tools/fake_xbox/` pytest, a fake
console speaking SmartGlass against the reference library; it is skipped
by `check.sh` with a notice when `local/sgvenv` is absent, and is no
required CI job; [`scaffold-design.md`](scaffold-design.md), section 4).

`tools/setup-checks.sh` installs what the VM lacks into `~/.local/bin`
without `sudo`: `ruff`, `zizmor` and `shellcheck-py` from
`tools/requirements-checks.txt`, pinned by version and by the sha256 of
every file PyPI has for them (`python3 -m pip install --require-hashes
--no-deps --only-binary=:all: --user --break-system-packages`, so pip
refuses an unlisted hash, any dependency and any source build), and
`actionlint` and `gitleaks` as release binaries whose sha256 the script
carries and verifies; when a release URL fails, it fetches the same asset by
its pinned id from the REST API. It installs in three lanes at the same
time and prints each tool's version at the end. Without `python3 -m pip` it
fails with a clear line: the hash check is pip's. CI runs the same script.
The reference library for the fake console is not a check tool: it goes
into `local/sgvenv` by hand, and CI installs it (`xbox-smartglass-core==1.3.0`,
Python 3.9) in the `fake` job only.

## 4. CI: `.github/workflows/ci.yml`

Triggers: `pull_request`, `push` to `main`, `workflow_dispatch`, and a
weekly `schedule` (Monday 06:00 UTC) so that a broken tool install shows up
without a pull request. `concurrency` cancels superseded runs of the same
ref. Four jobs; **their `name:` strings are the required status checks on
`main`** and do not change without changing branch protection:

1. `Lint and test (Lua 5.1)`: Lua 5.1 and the pinned rocks (section 5.5),
   then `tools/check.sh --strict --only lua-lint lua-test lua-limits`.
2. `Build the .c4z packages` (`needs: test`): full-depth checkout (the build
   number is the commit count), the packager at its pinned commit,
   `tools/build.sh`, the packages checked against the manifest and the
   `src/*/driver.xml` directories of the commit, LICENSE and NOTICE in each;
   the packages and `build/manifest.json` uploaded as the artifact
   `xbox-drivers-build-<run>`.
3. `Tooling checks (shell, Python, XML, workflows)`:
   `tools/setup-checks.sh`, then `tools/check.sh --strict --only shell
   python-lint python-test xml powershell workflows house changelog links
   doc-tabs`. It needs `pwsh`, which GitHub's Ubuntu runners have.
4. `Secrets and private data`: full-depth checkout, `tools/setup-checks.sh`,
   `tools/check.sh --strict --only secrets`.

Jobs 3 and 4 do not depend on job 1. `permissions: contents: read`
everywhere; every job has a `timeout-minutes`.

### 4.5 Scorecard and CodeQL

`.github/workflows/scorecard.yml` scores the repository's supply-chain
practices (`ossf/scorecard-action`) on every push to `main`, on a branch
protection change and weekly, publishes the result (the README's badge) and
uploads its SARIF to code scanning. CodeQL's default setup (Python and
Actions) is enabled by the coordinator through the API after the first
merge, not by a workflow file.

### 4.6 The code scanning issue

CodeQL and Scorecard analyse every push to `main`.
`.github/workflows/code-scanning-triage.yml` (push to `main`, daily, on
request; `contents: read`, `security-events: read`, `vulnerability-alerts:
read`, `issues: write`; never cancelled) runs `tools/code_scanning_issue.py`,
which waits until every tool and category that analysed the previous commits
has analysed this one (a newer push ends the wait) and then keeps exactly
one open issue labelled `security`, "Code scanning: N open alert(s) on
main": created when alerts exist and none is open; title and table updated,
with one comment naming what is new and gone, when the set changes; closed
with a comment when none remain. It never dismisses an alert, never touches
a closed issue and never opens a second. Its job runs only in
`corytron/c4-xbox-driver` (a repository guard, as in
`dependabot-auto-merge.yml`; a wrong slug there would disable both without
an error). `GITHUB_TOKEN` cannot read secret scanning alerts: the issue says
so, and the coordinator checks them with `gh api`. A dismissal is the
coordinator's decision, with its reason (`CLAUDE.md`, code scanning).

## 5. Releases: `.github/workflows/release.yml`

### 5.1 Triggers and the rule

- A pushed tag `v*`, or `workflow_dispatch` with a version (`1.0`, or
  `1.0-beta.1` for a prerelease; `^[0-9]+\.[0-9]+(-beta\.[1-9][0-9]*)?$`).
  The dispatch path builds `main`'s head and, once the packages are built,
  checked and attested, tags it `v<version>` and pushes the tag in the same
  run (a tag pushed with the workflow's own token starts no second run). A
  run that fails before that leaves the tags where they were.
- A release is built only from `main`: a pushed tag must point at a commit
  on `main` (`git merge-base --is-ancestor`), and a dispatch from any other
  ref is refused, before anything is built.
- A release tag `vX.Y` moves with every new build of X.Y, whose files then
  replace the release's (`--clobber`); a prerelease tag never moves (section
  5.6).
- The version's X.Y must have a codename in `.github/codenames.json` and a
  blurb in `.github/codename-notes.json`, which both start as `{}`: the
  first job refuses a version without both, before anything is built, and
  the build job's `changelog.py` checks them again. `CHANGELOG.md` must list
  something under `## Unreleased`: the build job's notes step fails
  otherwise, before anything is published
  ([`changelog-design.md`](changelog-design.md), sections 1 and 3).

### 5.2 `build/manifest.json`

`tools/build.sh` writes it next to the packages, and `tools/deploy.py` reads
it from the release (schema 1):

```json
{
  "schema": 1,
  "tag": "v1.0",
  "version": "1.0",
  "build": 42,
  "commit": "<40-hex sha>",
  "built_at": "2026-12-20T03:12:45Z",
  "dev": false,
  "packages": {
    "xbox_series_x.c4z": {"sha256": "<64 hex>", "bytes": 123456}
  }
}
```

`tag` and `version` are null for a local build without a tag; `build` is
`git rev-list --count HEAD`, the `<version>` of every `driver.xml`; `dev` is
true for `tools/build.sh --dev`, which is never released or installed as the
production driver. The Release workflow names its tag in
`C4_XBOX_RELEASE_TAG`, which `tools/build.sh` writes into the manifest and
the changelog it renders (a commit may carry a prerelease tag and a release
tag at once, so `git describe` could pick either). `packages` names one
package per `src/<name>/driver.xml`, and the workflows check that list
against those directories of the commit (`git ls-tree`).

The Driver Version Composer shows is the build number for a release build
and `<N>-dev` for a dev build (`common/build_kind.lua`, which
`tools/build.sh` writes as `"release"` or `"dev"` and the driver reads
afresh at every load), so a dev build is never taken for the release with
the same number; a release build also never loads the dev loop and locks
Composer's Lua command window ([`dev-loop.md`](dev-loop.md#the-driver-hook)).
`tools/build.sh` packs only files git tracks, refuses symbolic links,
re-checks the staged Documentation tab with `tools/check_doc_tabs.py` once
the changelog is in it, reopens every package and compares it with its
stage, and builds the packages at the same time under `JOBS`, byte for byte
the packages a serial build makes.

The release carries every package of the manifest, `SHA256SUMS.txt`,
`manifest.json`, the provenance bundle `attestations.sigstore.json` (for
verifiers without `gh attestation`, and Scorecard's Signed-Releases check)
and its DSSE envelope as `xbox-drivers.intoto.jsonl` (one JSON line: the
in-toto statement with the SLSA provenance of the packages): five files
with one package. Its title and notes come from `CHANGELOG.md` on every run
([`changelog-design.md`](changelog-design.md), section 3).

### 5.3 Tag protection

The repository ruleset "Protect release tags" on `refs/tags/v*` blocks their
deletion, which the repository's administrators may bypass; creating and
moving `v*` tags needs write access and is not restricted further (the
dispatch path moves a release tag).

### 5.4 Four jobs

No third-party code runs where the write token or the signing identity is,
and no luarocks code touches the tree that is packaged (a rock is pinned by
name and version, not by content):

- **tag** (`Check the tag, its codename and that it is built from main`;
  `contents: read`): checkout and the checks of section 5.1 (the tag built
  from `main`, the codename and its blurb), with `git` and short
  `python3 -I` steps alone, before anything else runs. Its outputs `tag`
  and `prerelease` feed the build job.
- **test** (`Lint and test (Lua 5.1)`; `needs: tag`; `contents: read`): the
  pinned rocks and `tools/check.sh --strict --only lua-lint lua-test
  lua-limits`. It hands nothing on.
- **build** (`Build the packages`; `needs: [tag, test]`; `contents: read`,
  no `id-token`, no `GH_TOKEN`): a fresh full-depth checkout on a fresh
  runner where no rock is installed, the pinned packager, `tools/build.sh`
  with `C4_XBOX_RELEASE_TAG`, the package and manifest checks,
  `SHA256SUMS.txt`, the notes (`tools/changelog.py notes`), handed over as
  the workflow artifact `xbox-drivers-<tag>-build`.
- **publish** (`Attest the packages and publish the release`; `needs:
  build`; `contents: write`, `id-token: write`, `attestations: write`):
  only `actions/*` pinned by SHA, `git`, `gh` and short `python3 -I` steps
  of its own. It works the tag out again from the event (it takes nothing
  from the build job but the files), checks out this run's commit without
  credentials, downloads the artifact and checks it before signing: exactly
  one package per `src/*/driver.xml` directory of the commit,
  `SHA256SUMS.txt`, the manifest and the notes; `sha256sum --check --strict
  SHA256SUMS.txt`; a manifest naming this tag, version and commit, `dev:
  false`, with each package's sha256 and size. Then it **compares every
  packaged file with this run's commit**: every file of every package must
  be the file of the commit it was built from (the driver's directory at
  the top, `src/common/` as `common/`, LICENSE and NOTICE), and every such
  file must be there, except what a release leaves out (files named
  `devloop*`, `devkey*` or `devcmds*`, so every development-only module
  carries such a name) and what the build changes on purpose (`driver.xml`
  without its DEV-ONLY blocks and with the build number, compared as XML;
  the manual with its changelog); the only files the build generates are
  `common/build_version.lua` and `common/build_kind.lua`. No package may
  hold a link, a name twice, a DEV-ONLY marker, or anything that opens the
  Lua command window. For a prerelease it refuses, before anything is
  signed, a release of the tag that exists already and whose
  `manifest.json` names another commit. Then the attestation, the bundle and
  the in-toto file, the workflow artifact `xbox-drivers-<tag>` with every
  release file, the tag push (dispatch only), and the release with its
  files, title and notes. `GH_TOKEN` (`github.token`) is set only on the
  steps that push the tag or call `gh`.

What a compromised tool in the build job can still do: fail the build. It
cannot put a file into a release that the commit does not hold (the
comparison), push or move tags, replace a release's files, or sign
provenance for files of its choosing. A compromised rock can fail or
falsify the tests, nothing more. The packager itself (section 5.5) still
runs where the packages are built, and the comparison checks its output.

### 5.5 Pinned build inputs

Everything CI and the Release workflow run is pinned, so that a new upstream
version reaches a build only through a reviewed change:

- **Actions** by full commit SHA. Dependabot proposes new versions once a
  week, no sooner than seven days after their release (`cooldown:
  default-days: 7`; security updates are never delayed), and
  `dependabot-auto-merge.yml` merges the action pins once CI is green.
- **Snap One's packager** (`snap-one/drivers-driverpackager`) at the
  reviewed commit `16eef8beb70303606f066524cda516b2aa7ce38d`, fetched by
  SHA in `ci.yml` and `release.yml`, the commit of the VM's
  `~/c4-tools/drivers-driverpackager` (shared with the sibling projects). To
  move it: pull that copy, read `git log -p <pinned>..HEAD` there, and
  change the SHA in both workflows in one pull request.
- **luarocks**: every rock at an exact version, its dependencies included,
  each installed with `--deps-mode=none`, so luarocks fetches nothing the
  list does not name. The same list stands in both workflows; move a rock in
  both in one pull request, after reading its changes.
- **The Python check tools** by hash (section 3); Dependabot proposes their
  updates the same way, reviewed and never auto-merged.

The packager and the rocks are no Dependabot ecosystem, so nothing proposes
their updates: the weekly CI run keeps proving that the pinned set installs.
The reference library of the fake console is no build input at all: only
the `fake` job installs it, and no package carries anything of it.

### 5.6 Prereleases

The contract is [`prerelease-design.md`](prerelease-design.md). A
prerelease `X.Y-beta.N` is built from `main` by the same four jobs, with the
same checks, attestations and assets, and carries its X.Y's codename and
blurb. Its tag never moves: a dispatch for a prerelease tag that exists
fails before anything is built (`git ls-remote --exit-code`), the publish
job pushes the new tag without `--force` and leaves alone a tag that already
names this commit, and once its release exists a prerelease is continued
only by a run of the commit it was published from. Its notes come from
`.github/prerelease-notes.md` and the same `## Unreleased` entry, its title
is the notes' first heading as it is (`1.0 beta 1 "Name" (build 42)`), and
it is published with `--prerelease --latest=false`, so `releases/latest`
keeps serving the stable release. `CHANGELOG.md` is never stamped for a
prerelease. A prerelease may come before the first release (a 1.0 beta): its
notes then use the template's lines for no stable release
([`changelog-design.md`](changelog-design.md), section 4).

## 6. Desired state: `deploy/house.yaml`

Flat `key: value` lines, `#` comments, no nesting, no lists; a value may be
quoted (`"Off"` is `Off`), a trailing comment is dropped:

```yaml
environment: house
release: none            # no release is installed yet (the house runs a build made from the repository)
build: none
drivers: xbox_series_x
debug_mode: Off
```

`python3 tools/deploy.py validate` (exit 0 or 1; CI's `house` check) holds
the file to these rules:

- `environment` is `house`.
- `release` is a release tag `vX.Y` or a prerelease tag `vX.Y-beta.N`, or
  `none`, the start state: no release of this driver is meant to be
  installed yet. `build` is the release's build number, a positive integer,
  and `none` exactly when `release` is `none`.
- `drivers` names driver directories (`xbox_series_x`, not
  `xbox_series_x.c4z`), separated by spaces, each once. Offline only
  their form is checked, since the file may name an older release than the
  tree builds; `validate --online`, `drift` and `start` hold them to exactly
  the release manifest's packages.
- `debug_mode` is `Off`, or `On` with `debug_until: YYYY-MM-DD`, the last
  day of a debugging window at most 31 days ahead (owner, 2026-12-19: Debug
  Mode On on the house for 30 days, so rare events such as a box waking
  itself are caught in the Composer log). The package never ships with
  debugging on; the window is a setting on the installed devices. Once
  `debug_until` has passed, validation fails until the file says `Off`
  again, so the window cannot be forgotten. Debug output reaches only the
  Composer log on the Windows VM, and only while Composer is connected. It is the
  setting the Windows session reads back on every device after an install,
  with `Driver Version`; every `driver.xml` declares both (a unit test reads
  them there). A setting of this driver worth pinning becomes a key here the
  same way, once the driver has it, with its range read from `driver.xml`
  so that every value that validates can be set in Composer.
- `--online` also fetches the release's `manifest.json` and fails when its
  build or packages differ from the file's; with `release: none` there is
  nothing to fetch.

Changing the desired state is a pull request. The release exists first, so
the order is: merge the code, cut the release, a pull request that sets
`release`, `build` and `drivers` (and stamps `CHANGELOG.md` for a release),
merge, `deploy.py start`, the
Windows session installs, `deploy.py done`.

## 7. Observed state and the deploy tool: `tools/deploy.py`

Standard library only; GitHub through `gh` (`gh api`, `gh release
download`, `gh issue`, and for provenance `gh attestation verify`, which
needs gh 2.102.0 or newer: 2.51.0 to 2.101.0 match only the start of the
workflow path, GHSA-wjmr-j3rp-mh2g, and Ubuntu's own gh has no `gh
attestation`); the repository from `gh repo view` or `--repo`. Exit codes:
0 success or in sync, 1 error, 2 usage, 3 drift.

- `validate [--online]`: section 6.
- `start [--tag TAG] [--supersede] [--note TEXT]`: refuses while
  `deploy/house.yaml` says `release: none` (the desired state leads).
  Downloads `manifest.json` and `SHA256SUMS.txt` of the release (default:
  the file's `release`), then every package the manifest names, into a
  fresh `build/release/<tag>/`, after checking that the file's `drivers`
  are exactly those packages. It verifies every sha256 against both files;
  that the manifest names exactly this tag, says `dev: false`, and carries
  the file's `build` and the tag's commit; that the tag's commit is on
  `main` (GitHub's compare of the commit with `main` answers `identical` or
  `ahead`); and that every package carries a provenance attestation that
  verifies with `gh attestation verify <file> --repo
  corytron/c4-xbox-driver --signer-workflow
  corytron/c4-xbox-driver/.github/workflows/release.yml
  --source-digest <commit> --deny-self-hosted-runners --format json`, the
  certificate read back naming the Release workflow at `refs/heads/main`
  (a dispatch) or `refs/tags/<tag>` (a pushed tag) and the tag's commit.
  There is no option to accept a package without an attestation: every
  release of this project is cut by the workflow that attests it. It
  refuses a gh older than 2.102.0, and a deployment of `house` still
  `in_progress`, `pending` or `queued` unless `--supersede` marks it
  `inactive`. Then it creates the GitHub Deployment (`ref` the tag,
  environment `house`, `auto_merge: false`, `required_contexts: []`,
  `production_environment: true`, description `Build <N> (<tag>) to the
  house`, payload `tag`, `build`, `commit`, `packages` {name: sha256} and
  `note`), writes `build/release/<tag>/deployment.json` before anything
  else can fail, sets the status `in_progress` ("Packages verified; install
  through Composer pending"), and writes `build/release/<tag>/BRIEF.md` for
  the Windows session: the GitHub download URL and sha256 of every file,
  the PowerShell that fetches them into `C:\c4-xbox\drivers\<tag>\` and
  checks each with `Get-FileHash`, the Composer steps (Driver ▸ "Add or
  Update Driver or Agent…", every package at once, every device updated in
  place, never deleted and re-added), the owner's standing approval, the
  reboot from System Manager that a `<capabilities>` change needs, what to
  read back (every device's `Driver Version` and `Debug Mode`; a `Driver
  Version` ending in `-dev` is a development build, not the release; any
  dialog Composer showed; any `[ERROR]` line in a device's Lua tab) and the
  provenance (the command, the signer and the gh that checked it). The brief
  carries no LAN address, MAC address or console identifier. `--note` is quoted in the brief, for example "changes
  `<capabilities>`: the owner reboots the controller from System Manager
  after the install".
- `done [--devices N] [--note TEXT] [--deployment ID] [--tag TAG]`:
  re-reads the release's manifest and refuses when its build or packages
  changed since `start`, or when it does not name this tag with `dev:
  false`; sets the status `success` ("Driver Version N on N devices,
  settings as deploy/house.yaml") and runs the drift logic, which closes the
  deploy issue.
- `failed --note TEXT [--deployment ID] [--tag TAG]`: status `failure` with
  the note (what the session saw, which build the house still runs); the
  open deploy issue gets the note as a comment and stays open.
- `record [--tag TAG] --build N --at TIME --note TEXT [--no-manifest]
  [--commit SHA]`: a success deployment for an install made without `start`,
  `payload.recorded: true` and the install time in `payload.installed_at`.
  Without `--no-manifest` it wants the release's manifest with this tag,
  `dev: false` and build N: the release's own packages installed by hand.
  A build no release carries (a `--dev` build for the dev loop, a
  feature-branch build for a hardware test) takes `--no-manifest`, or
  `--build N-dev` as its devices show it, and `--commit SHA` names its
  commit: it is recorded as a development build (`payload.dev: true`, no
  package hash, whatever its number). Before the first release such an
  install takes `--commit SHA` without `--tag`; the deployment then names
  that commit, which GitHub must have.
- `status`: desired (the file) against observed (the newest deployment of
  `house` whose latest status is `success`, by `created_at`); exit 0 when
  tag and build agree, or when the file says `release: none` and nothing is
  recorded ("in sync: no release installed yet"), 3 on drift, 1 on error.
- `drift [--issue]`: `status` plus the online manifest check; `--issue`
  keeps the deploy issue (section 7.1). No workflow runs it any more (drift.yml was removed, #65); run it by hand.

`done` and `record` also exit 3 when drift remains after them.

**Out-of-band packages** reach the Windows VM through `python3 -I
tools/serve_install.py <packages>`, and only through it: it copies only the
named packages into a fresh temporary folder under a random path, serves
them on port 8102 of this VM's LAN address (GET and HEAD only, 404 to
everything else), prints each one's URL, sha256, `<version>` and whether it
is a dev build, with the PowerShell for the brief, stops once each has been
downloaded (or after 30 minutes) and deletes the folder. `build/` and
`build/release/` are never served whole: a dev package carries the dev key
([`dev-loop.md`](dev-loop.md#the-dev-key)).

**Private data never leaves the VM**: every `--note`, and every brief before
it is written, is refused when it holds an address in the house subnet, any
other IPv4 address that is neither a placeholder nor a textbook example, a
MAC address outside the documentation range, an e-mail address outside the
documentation domains, a password or token written after the word
that names it, an Xbox Live header or token (`XBL3.0 x=`, a refresh token, a
JWT), or a console Live ID (a 16-hex id beginning `F` in a Live ID context)
that is not the placeholder. The rules are those of `tools/gh-discussion.py` (a unit
test compares them); the placeholders are those of
[`scaffold-design.md`](scaffold-design.md), section 3. A refusal names the
kind of data and its line, never the data.

### 7.1 Drift logic

Desired: `release` and `build` of the file on `main`. Observed: the newest
`success` deployment's payload (`tag`, `build`, `dev`); none recorded is a
state of its own. A development build (`payload.dev: true`) is off the
release whatever its number, and the issue body calls it "a development
build". With `--issue` the tool keeps at most one open issue labelled
`deploy`, recognised by its title alone: `Deploy vX.Y (build N) to the
house` or `Deploy vX.Y-beta.N (build N) to the house`. Another issue that
merely carries the label is never edited or closed.

| Desired | Observed | Exit | The deploy issue |
| --- | --- | --- | --- |
| a release | the same tag and build, not a development build | 0 | every open one closed with "Build N (tag) recorded as deployed: <deployment>" |
| a release | none, another tag or build, or a development build | 3 | opened when none is open; when one with another title is open, retitled with one comment "desired state changed"; left alone when current. A second open one is reported, never touched |
| `none` | none | 0 ("no release installed yet") | none opened; an open one (from a desired release never installed) closed with "nothing to deploy" |
| `none` | an install | 3 | none opened: the issue names a release to install, and there is none. A warning says to set the desired state to the release the house runs |

The issue's body says what is desired and observed, links the release and
the environment, gives the commands (`python3 tools/deploy.py start`), and
reminds that the Composer click is the Windows session's and that a
`<capabilities>` change needs the controller rebooted from System Manager.
Closed issues are never reopened, edited or deleted. Adding the issue to
the project board needs a user token, so the coordinator does it (`gh
project item-add 5 --owner corytron --url <issue>`).

Retired (#65, 2026-12-08): `.github/workflows/drift.yml` is gone, so nothing opens the deploy issue on its own; `deploy.py drift --issue` does it on request, and `done` closes it.

## 8. Repository policy

Set by the coordinator through the API:

- Branch protection on `main`: the four job names of section 4 required,
  the branch up to date before merging (`strict`), conversations resolved,
  administrators included, no force pushes, no deletion. It is switched on
  once the scaffold's pull request has reported the four checks. Repository:
  merge commits and squash on, rebase off, auto-merge on, update branch on,
  head branches deleted on merge, wiki off, Discussions on. Actions: the
  default token read-only, and workflows cannot approve pull requests.
  Secret scanning with push protection, Dependabot security updates and
  private vulnerability reporting on; CodeQL's default setup on after the
  first merge; the tag ruleset of section 5.3. The repository went
  public on 2026-12-09, after its history was rewritten to remove private
  data and passed the `secrets` check ([`scaffold-design.md`](scaffold-design.md)).
- Labels: `.github/labels.json`, applied by `.github/workflows/labels.yml`
  (`tools/labels_sync.py [--repo o/n] [--check]`) on a push that changes it
  and on request: labels created and updated, **never deleted** (a deleted
  label loses its history on every issue; the tool prints the labels the
  repository has that the file lacks); `--check` only reports (exit 3 when
  out of sync). `ci`, `deploy` and `dependencies` are the process's labels;
  `deploy` is the drift issue's; `xbox-api` marks work on the Xbox protocols
  (SmartGlass, Xbox Live).
- `.github/dependabot.yml`: the pinned actions and the hash-pinned Python
  check tools (`/tools`), weekly, grouped, with a seven-day cooldown,
  labelled `dependencies`. `.github/workflows/dependabot-auto-merge.yml`
  enables auto-merge (`gh pr merge --auto --merge`) on Dependabot's
  `github-actions` updates only, so they merge once the required checks
  pass; nothing else is ever auto-merged. No workflow of this repository
  needs a secret.

## 9. Automation decisions

| Automation | Decision | Why |
| --- | --- | --- |
| CI checks on every pull request and push | automatic | read-only, reproducible |
| Merging a pull request | by the coordinator after green checks; auto-merge only for Dependabot's action pins | review stays human |
| Building and publishing a release | automatic on a tag push or a dispatch, from `main` only | a release is a decision, the build is not |
| Moving a release tag | an explicit dispatch or tag push, never on merge; prerelease tags never move | |
| Installing on the house | **never automatic**: `start` records the intent and prepares, the Windows session installs, `done` or `failed` records the result | no install API; a wrong install needs hands to undo |
| The deploy issue | automatic open, update and close of one issue; never reopened, deleted or edited once closed | a record, not an actor |
| Labels | automatic create and update; never delete | |
| Dependabot | automatic pull requests; auto-merge for action pins only | CI gates them; everything else is reviewed |
| Scorecard, CodeQL, the code scanning issue | automatic reports; an alert is never dismissed automatically | a dismissal is a decision with a reason |

Corner cases decided:

- A release tag moves while a deployment is `in_progress`: `start` of the
  new build refuses until `done`, `failed` or `--supersede`.
- The release's files are replaced after `start`: `done` re-reads the
  manifest and refuses a changed build or package.
- `deploy/house.yaml` names a build or drivers the release does not carry:
  `validate --online`, `drift` and `start` fail (CI's offline check cannot
  know).
- The Windows session cannot install: `failed`; the deploy issue stays
  open with the note.
- A GitHub error after the deployment is created: `deployment.json` is
  written first, and `done --deployment ID` or `failed --deployment ID`
  finishes it.
- A package without an attestation, one signed by another workflow or from
  another commit or ref, a tag whose commit is off `main`, or a gh too old
  to tell: `start` refuses before the deployment exists.
- `deploy.py` run from any branch or a dirty checkout: unaffected; it reads
  GitHub, not the tree (except `deploy/house.yaml`).
- `deploy/house.yaml` says `release: none`: `start` refuses; `done` and
  `failed` need `--tag` or `--deployment`; `record` records what was
  installed, which is then drift without an issue (section 7.1).
- A build installed before any release exists (the dev loop on the house):
  `record --no-manifest --commit SHA` without a tag; the house then shows
  as off its desired state until a release is installed.
- A dev build recorded with the release's build number: `status` and the
  drift run still report it, since `payload.dev` is true.
- `deploy/house.yaml` set back to `none` after an install: drift without an
  issue, reported by `status` and the drift run's log. Removing the driver
  from the house has no record in this tool; it is a Composer change for
  the Windows session, decided by the owner.

## 10. From `release: none` to the first release

The driver already runs on the house (build 59 since 2026-12-09, made from
the repository and installed over the device in place), so there is no first
install, only a first release.

1. The scaffold (#1) is merged; before the first build of 1.0, its codename
   and blurb go into `.github/codenames.json` and
   `.github/codename-notes.json` in one pull request.
2. Prereleases (`1.0-beta.N`) may go to the house and a tester first; each
   install on the house is a desired-state pull request and
   `start`/`done`, as for a release. Every install updates the existing
   device in place (never delete and re-add, which would lose the device's
   Xbox Live sign-in and its bindings); a `<capabilities>` change needs a
   controller reboot ([`composer-checklist.md`](composer-checklist.md)).
3. The Release workflow cuts `v1.0`
   ([`release-checklist.md`](release-checklist.md)).
4. A pull request sets `deploy/house.yaml` to `release: v1.0`, `build:` its
   build, `drivers:` its packages, and stamps `CHANGELOG.md`; on its merge it is ready to install.
5. `deploy.py start`, the brief to the Windows session, which installs and
   reads back; `deploy.py done --devices N` closes the issue, the
   environment page lists the deployment, and `deploy.py status` exits 0.
   [`status.md`](status.md) then says what runs on the house.
