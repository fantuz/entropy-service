# CI execution and caching

## Required PR checks

`build` and `browser-ui` start for every pull request. A missing workflow is
no longer the expected result of a documentation change. The Python planner
diffs the actual PR base against the checked-out merge commit with rename
detection disabled. Only regular, non-executable `README.md` and
`docs/**/*.md` files qualify for the documentation path. A deleted Go file
renamed to Markdown, embedded assets, `.gitignore`, workflow changes,
symlinks, missing history and unrecognized inputs select full validation.
Pushes to main, tag builds and manual runs always select full validation.

Documentation PRs validate release links, publication helpers, credential
policy, all workflow syntax and the CI regression tests. Existing native
Windows, archive, container, endurance and both browser check names still
complete with an explicit documentation result; they use Linux workers and
do not install Go or browsers. A documentation result does not assert that
application tests ran. New Linux suite/archive jobs are intentionally
skipped, and the `build` gate permits exactly those skips. On an active run
each required job must have its expected result. When GitHub cancels a
superseded PR run, the pending platform checks and aggregate gate can stop
with that run. The new revision runs its own checks.

## Dependency updates

[Dependabot](../.github/dependabot.yml) checks Docker, GitHub Actions, the
root Go module and pinned Python test tools weekly. The Go checks include
`go mod tidy -diff` and `go mod verify`. Review toolchain changes against
the [Go policy](go-quality.md#module-and-toolchain-policy).

Python tools have separate requirements files so each workflow installs
only what it uses. To verify discovery after a configuration change, inspect
the pip update logs in GitHub's dependency graph for `.github/ci-requirements.txt`,
`scripts/*-requirements.txt` and `drivers/quantis-pci/requirements.txt`.
The browser checks install the Playwright-matched browser revisions.
Changes to the VM launcher run the Quantis driver checks. Changes to the
screening dependency run a loopback WebSocket capture on the PR. The full
PractRand screen remains manual.

## Parallel validation and archive provenance

Code changes run independent Linux quality, bounded fuzz, all-package race
(including the opt-in experimental backend), terminal and package jobs.
The fuzz iteration budgets and terminal checks are unchanged. Compilation
is cached; tests run again, with `-count=1` on coverage, race, fallback,
installer-locale and native unit tests. Coverage profiles, logs and executables are artifacts,
never reusable test results.

The package producer builds the native CLI archives, DEBs and RPMs once in
GoReleaser release mode. A tag build uses the exact version in `VERSION`.
PR and main builds rehearse the same path with a local CI prerelease tag.
The producer stages the twelve canonical files, verifies their SHA-256 hashes,
six download aliases, source commit and version, then exercises the
publication configuration with uploads disabled. The systemd tests install
the staged amd64 DEB. Native Windows and macOS jobs consume the staged
archives from the same run and verify their checksums.

The macOS packaging path depends on the build. Ordinary PR and main builds
use ad hoc signatures for the Finder apps. Their schema 2 receipts exercise
the packaging checks without signing credentials. Stable releases starting
at v2.15.1 require Developer ID signing and notarization on **both** CPUs.

1. A reviewer approves the protected signing environment for the release
   tag. Dedicated macOS 15 jobs sign the two Finder apps, including their
   helpers, and the two standalone CLIs on Intel and Apple Silicon. These
   jobs do not execute programs from the packages.
2. Each job submits the four signed items together to Apple. Both submissions
   must be accepted, with a validated, stapled ticket on each app bundle.
   From v2.16.1 each CPU also requires a separate accepted submission
   and validated ticket for its disk image.
3. Each job regenerates the `_gui.json` receipt using schema 4 for releases
   with disk images and schema 3 for the earlier signed archives. It records
   the tagged source revision, original and final TAR.GZ digests, final ZIP
   digest, executable SHA-256 and code directory hashes, and notarization
   evidence. Separate native jobs test the final signed files. The Apple
   Silicon Finder ZIP also runs on macOS 26.

Publication verifies the signed archives and receipts against the staged
inputs. The published checksum manifest covers the final TAR.GZ files,
their stable aliases, both ZIPs and both receipts. Starting with v2.16.1,
it also covers both DMGs. See the
[macOS verification guide](macos.md#verify-a-macos-release). Recovery uses
the qualified files from the original run. Older tags keep their original
asset inventory and signing policy.

The native monitor tests run on both architectures before the
Homebrew setup step. A disposable test app starts the packaged helpers
with only system tools on PATH. Checks cover an unavailable listener,
recovery, read-only observation, client reports, restart and cleanup.
The relocated Finder tests run before Homebrew installs anything. They open
both native windows through Launch Services, require each app to hold only its
two executables and the notices, and require `--gtk` to be refused.
The test harness stays out of the signed binaries.

Starting with v2.16.1 each signing job also builds a compressed,
read-only DMG from the two stapled apps. It signs and submits the image
separately. The job records the final digest after stapling. Signing jobs
never mount the image. Jobs without credentials mount it read-only, compare
both apps to the ZIP, check signatures and tickets, run Gatekeeper assessment
and detach the volume. Pull requests rehearse the round trip with ad hoc
apps. Only protected releases require Apple acceptance. Both publication
and recovery require four distinct submissions, two per architecture.

The `apple-signing` environment requires a reviewer and an explicit release
tag allowlist. For the first signed release only `v2.15.1` is eligible. For
each later version, authorize its exact tag separately. Before approval,
compare the run's SHA with the reviewed merge on `main` and check the
signing workflow. Only the signing step receives the Developer ID identity
and App Store Connect team key. The temporary keychain is removed before
upload. A missing approval, timeout or rejected submission blocks release.
[Apple signing and notarization](apple-signing.md) describes the credentials,
their encoding, expiry and rotation.
Do not move a published tag or substitute an ordinary CI build.

After a stable release is public, refresh the Homebrew formula and cask in a
follow-up PR. For example, for tag `v2.16.1` run

```sh
python3 scripts/update_homebrew_formula.py v2.16.1 --write
git diff -- Formula/entropy-service.rb Casks/entropy-service.rb
python3 scripts/update_homebrew_formula.py v2.16.1
```

The first pin of a release after v2.17.0 also rewrites both recipes: the
formula loses `gtk4`, `pygobject3` and the two GTK launchers, and the cask
requires macOS 15. Later pins change only versions and checksums. Until then
`scripts/test_macos_formula.sh` installs that future formula from a preview
tap with today's pins, so the recipe is proven on a Mac before a release
depends on it. `python3 scripts/update_homebrew_formula.py --native-preview
DIRECTORY` writes the same preview.

The updater checks both Darwin archive digests and both disk-image digests
against the release API and the published checksum file. The cask needs a
release with disk images, v2.16.1 or later. The formula can continue installing the
previous stable release while the next tag is being built.

The Windows GUI installer has a separate build because its server supports
selective installation of web interface locales. One job builds the setup
executable and records its SHA-256. Two fresh Windows runners download that
same executable and verify the digest before running the per-user upgrade
tests and the machine-wide service tests in parallel. Both must pass the
installer gate. The corresponding runtime sources travel with the release
artifact, so neither test runner has to download the source ZIP.

Tagged publication waits for the Linux, browser, native, package, endurance,
installer and container checks. The publisher downloads the staged inputs,
verifies them and uploads the native packages, macOS Finder ZIPs and DMGs,
Windows installer, runtime sources, offline OCI archives and stable aliases
with a combined checksum file.
External actions in jobs with write access, including those used by local
composite actions, are pinned to full commit SHAs. The adjacent version
comments identify the upstream tags. Dependabot checks the workflows and
local composite action directories weekly.

Recovery downloads modern native packages from the original validated run.
For releases predating native staging, recovery follows the original tagged
source workflow. [Publication workflow](../.github/workflows/release.yml)

In the investigated main run `43984858294`, the Linux build took 384 seconds
and the Windows ZIP job took 77 seconds. The ZIP job started about 390 seconds
after the workflow event because it waited for the Linux build. These are
observations from that run, not a guarantee of new timings. Parallel jobs
can use more concurrent runner slots and initially populate cold caches;
runner availability, containers and browser suites can still determine
overall PR duration.

## Cache contents and retention

The local `setup-go-cache` action disables setup-go's combined cache and
keeps separate verified module downloads and compiled inputs. Module keys
include OS, architecture, exact Go version and `go.sum`. Build keys also
include the compiler workload and a hash of Go sources, assembly and embedded assets. A changed
source restores the previous matching workload as a starting point and
saves a fresh snapshot, instead of indefinitely hitting a stale immutable
cache. Race, fuzz, browser, package and ordinary builds do not overwrite one
another's snapshots. Go validates compiler inputs; module checksum checks
remain in the quality, native and package jobs.

Browser jobs install Playwright from `scripts/browser-requirements.txt`,
cache pip downloads and browser downloads by OS, architecture, engine and
the installed Playwright version. They still install OS dependencies and
run Playwright's revision-aware installer after cache restoration. Changing
the pinned version invalidates the browser cache. Firefox virtual audio,
all browser suites and failure artifacts remain enabled.

The hidden-tab check runs headed browsers under Xvfb. Chromium keeps its
two tabs open while Playwright disconnects to release focus emulation.
The test checks that active WebSockets drop from one to zero, activates the
original tab through the loopback DevTools endpoint and waits for one
connection before reattaching. Both Chromium and Firefox record native
visibility transitions and worker counts in the page. Firefox uses its
native BiDi channel throughout. The lifecycle artifact includes the observed
transitions for both compact views.

`Bound CI input caches` sweeps the repository every six hours, at minute 17 UTC.
Keeping cleanup on the default branch avoids requiring a public-repository
exception for `pull_request_target`. Each sweep checks the cache inventory and
current PR states before deleting up to 100 eligible entries, oldest first.
Later sweeps handle any backlog.

- Caches scoped to confirmed closed PR refs can be removed. Open and
  unknown-state PRs are retained.
- On the default branch, keep the two newest `go-build-v2` snapshots for
  each OS/architecture/workload/Go-version group. Leave other default-branch
  caches, module downloads and BuildKit caches alone.
- Other branch refs are retained. Listing/deletion permission errors, malformed
  responses and safety-bound violations remain failures.

For earlier cleanup, select **Run workflow** on the default branch and enter
the PR number under `closed_pr`. This queries only `refs/pull/N/merge` and
`refs/pull/N/head` and confirms the PR is closed. Leave `closed_pr` empty
for a repository sweep. Manual runs default to a preview. Clear `dry_run` to
apply the same deletion limit. This command previews the caches for PR 137.

```sh
gh workflow run cache-maintenance.yml --ref main -f closed_pr=137
```

GitHub cache pagination is not an atomic snapshot: concurrent saves and quota
or retention evictions can change counts or shift IDs between pages. A changed
count, repeated ID or incomplete pass restarts the whole inventory from page
one, up to three attempts with short bounded backoff. No deletion plan is made
from a partial attempt. If all three attempts observe churn, maintenance emits
a warning and a **deferred, zero deletions** step summary and exits successfully;
the next scheduled or manual run can try again. This is distinct from
completed cleanup and does not hide listing/authentication errors. A cache that
is already gone when its DELETE runs (HTTP 404) is counted separately and does
not fail the remaining cleanup. Other deletion errors still stop the job.

The cache-maintenance failure in run `44415201783` occurred after PR #113 closed:
the repository-wide cache count changed while it was paginating. Its guard
aborted before any DELETE, so the failure did not invalidate the merged build
or remove artifacts. The targeted inventory, bounded retries, explicit deferral
and concurrent-eviction tests address that failure mode. The failed
attempt remains in run history. Its second attempt succeeded with the corrected
default-branch script, removing 100 of the closed PR's 103 caches within the
configured deletion bound. The fix shipped in v2.7.0.

Manual maintenance and the script itself default to **dry run**; the CLI
requires `--apply` to delete. Maintenance reports numeric cache IDs and
does not print tokens or untrusted cache keys. Cache removal only affects
future download/compilation time; it never deletes artifacts or reports.
The maintenance policy applies to the default branch. GitHub's own
retention/quota policy also continues to apply. The investigated 960 entries
occupied about 7.3 GB; that observation does not establish the configured
repository quota.

## Local validation

In a disposable virtual environment:

```sh
python3 -m venv /tmp/entropy-ci-checks
/tmp/entropy-ci-checks/bin/pip install -r .github/ci-requirements.txt
/tmp/entropy-ci-checks/bin/python -m unittest discover -s scripts -p 'test_ci_*.py'
```

CI also runs checksum-pinned actionlint 1.7.12 across every workflow. The
tests exercise real git diffs (including renames and symlinks), aggregate
failures, release tag/source mismatches, pagination failures and bounded
cleanup with mocked GitHub responses. Workflow contracts protect the
publication DAG, artifact provenance and documentation check names.
