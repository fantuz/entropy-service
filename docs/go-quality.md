# Go conventions, modules and test coverage

The project follows many Go conventions and has automated checks for
formatting, vet, static analysis, race detection and dependency
vulnerabilities. Go has no formal coding-guideline compliance certificate;
a green build is evidence about the checks and paths exercised. This review
uses [Go Code Review Comments](https://go.dev/wiki/CodeReviewComments),
[Effective Go](https://go.dev/doc/effective_go) and
[Go module maintenance guidance](https://go.dev/doc/modules/managing-dependencies)
as references.

## What is already in good shape

- `cmd/entropy-server` and `cmd/entropy-client` are separate commands in one
  module. Their `internal` packages limit accidental external coupling.
- gofmt-compatible formatting and the configured golangci-lint rules run
  in CI. Optional style rules disabled in `.golangci.yml` are documented;
  enabling every opinionated linter is not a compliance requirement.
- DRBG tests include fixed seed/reseed outputs, the NIST AES-CTR vector,
  read continuity, key lifecycle, exhaustion and concurrent reseeding.
- HTTP/WS tests exercise validation, byte limits, admission budgets,
  shutdown, cancellation, private generators and resource release.
- Client tests distinguish received and analysed bytes and exercise timed
  reports, interrupted runs, writer errors and stream-buffer ownership.

New Go code should use conventional initialisms such as `HTTP`, `URL` and
`ID`, document exported declarations, keep error strings concise and use
`%w` when preserving an underlying error matters. Return errors from helpers
rather than calling `log.Fatal` or `os.Exit`; commands decide how to report
fatal startup errors. Use explicit contexts, bounded allocations/queues,
and clear `Close`/`Release` ownership. Avoid copying values containing locks.
Some existing identifiers and commented prototypes still need cleanup;
rename or remove them in focused changes after checking callers and wire
formats. Formatting alone does not establish correct behavior.

## Module and toolchain policy

There is **one root `go.mod` and `go.sum`**. Both binaries are released
together and share the same dependency graph; no nested module, workspace
file or split module path is needed.

`go 1.26.12` declares the minimum supported Go toolchain, including the
project's security-patch baseline. Go's toolchain selection may download a
suitable version when `GOTOOLCHAIN=auto`; installations that disable that
behavior must provide a sufficiently recent Go themselves. An extra
`toolchain` directive pointing to the same version adds no useful policy
here. CI and release builds read the version from `go.mod`. Update the
minimum deliberately and keep installation/contributor documentation in sync.

The Go 1.26.12 minimum includes standard-library fixes for
[GO-2026-7051](https://pkg.go.dev/vuln/GO-2026-7051),
[GO-2026-7049](https://pkg.go.dev/vuln/GO-2026-7049),
[GO-2026-7039](https://pkg.go.dev/vuln/GO-2026-7039) and
[GO-2026-7037](https://pkg.go.dev/vuln/GO-2026-7037), affecting HTTP authority
handling, HTTPS proxies, multipart headers and media-type parsing. It retains
the earlier [GO-2026-6859](https://pkg.go.dev/vuln/GO-2026-6859) fix. Vulnerability
scans use advisory data available at scan time, so a green PR scan does not
guarantee that the same toolchain will pass a later release scan. Keep the
release gate enabled. Once a toolchain/dependency fix is merged, create a new
release tag containing that commit: retrying an old tag still validates its old
`go.mod`.

The December 2026 security update moves `golang.org/x/crypto` to **v0.60.0**,
`golang.org/x/net` to **v0.64.0** and `golang.org/x/sys` to **v0.50.0**. The
`x/net` update contains the module-side fixes corresponding to the HTTP
advisories above. Other direct dependencies remain at their current versions.
The deterministic DRBG fixtures must continue to pass after the update; no
construction, seed/reseed formula or API change is intended.

The v2.15.1 release uses `golang.org/x/crypto` **v0.62.0**, `golang.org/x/net`
**v0.65.0** and `golang.org/x/sys` **v0.51.0**. To reproduce this update, run

```sh
go get golang.org/x/crypto@v0.62.0 golang.org/x/net@v0.65.0 golang.org/x/sys@v0.51.0
go mod tidy
go mod tidy -diff
go mod verify
go test ./...
make test-race
go run golang.org/x/vuln/cmd/govulncheck@v1.9.0 ./...
```

`tidy -diff` checks consistency without silently changing files.
`go mod verify` checks downloaded module-cache contents against their
recorded hashes; it does not assess source-code security. Commit `go.mod`
and `go.sum` together. Keep deliberate pseudo-versions when an upstream has
no appropriate tagged replacement; an old timestamp alone does not prove
a dependency is broken. Review the module graph and advisories rather than
running an unbounded `go get -u ./...`. Unused transitive-module advisories
can remain even when govulncheck reports no affected reachable calls.

## Coverage you can reproduce

```sh
make coverage
go tool cover -func=coverage/coverage.out
# Open coverage/coverage.html in a browser for annotated source.
make test-race
go test -tags=purego ./cmd/entropy-server/internal/drbg ./cmd/entropy-server/internal/rdrand
```

`make coverage` runs `go test -coverpkg=./... -covermode=atomic` so tests in
command packages also count when they exercise internal helpers. The
per-test-binary percentages printed by that command share the broad
instrumented denominator; use the combined profile/summary for the overall
result. Do not average those printed percentages. An ordinary
`go test -cover ./...` report instead measures each package using its own
test binary and can miss indirect coverage from another package's tests.

### Reading `[no test files]`

Ordinary `go test ./...` output reports test execution, not a coverage
percentage. `[no test files]` means that package has no tests of its own;
integration tests in a caller can still exercise it. Use the combined CI
`go-coverage` artifact to locate unexecuted functions. Running from the
repository root includes both commands and shared packages; running from
`cmd/entropy-client` or `cmd/entropy-server` covers only that subtree.

These packages have appeared under this label in earlier runs.

| Package | Interpretation and useful follow-up |
| --- | --- |
| Client `internal/metrics` | HTTP and WebSocket integration tests verify actual byte/message accounting, including rejected bodies/messages and control traffic, through its public counter accessors. |
| Server `internal/metrics` | A package test distinguishes generated bytes from HTTP and WebSocket payload totals. Handler and lifecycle tests check the public counters. The unused internal buffer and test counters were removed after v2.14.0. |
| Former client `internal/pipe` / `internal/protocol` | Removed in the [November 13 maintenance refresh](maintenance-review-2026-11-13.md): the stdout helper and response structure had no callers. Active exports remain in `internal/output`. |

The unused client `metrics.CountWrite` pass-through was also removed. Removing
unused statements changes the coverage denominator; it is maintenance, not
new evidence about active paths.

### v2.14.0 coverage

The [build at `537a3f4`](https://github.com/fantuz/entropy-service/actions/runs/49433636230)
(GitHub run timestamp `2026-12-15T00:55:57Z`)
reported **87.1%** combined Go statement coverage (5,796 of 6,652).
The `go-coverage` profile counts each source block once, combining observations
from all test binaries. Counts can vary slightly across runs.

| Package | Covered statements | Scope to review |
| --- | ---: | --- |
| Server DRBG | 310 / 329 | Failure paths, state transitions and renewal |
| Server USB transport | 169 / 231 | Device opens and driver-specific paths require separate evidence |
| Server metrics | 13 / 19 | The six uncovered statements belonged to inactive counters in v2.14.0 |
| Client statistics | 90 / 144 | The client uses the streaming tester. The older batch runner has no production caller. |

These totals exclude JavaScript and Python. See the [extended checks](endurance-tests.md)
for separate UI measurements and the [hardware matrix](hardware-qualification.md)
for the distinction between fixtures and physical results.

### Historical snapshot, 2026-11-13

The successful [main build](https://github.com/fantuz/entropy-service/actions/runs/43300419200)
at `dcc01a8` reports **82.8%** combined coverage: 4,360 of 5,267 Go statements.
The [coverage review](coverage-review-2026-11-13.md) includes package counts,
specific gaps, evidence from other CI jobs, and prioritized follow-up. It uses
that exact-main artifact; the historical tables below are not current totals.

### Historical measurements

The baseline on `main` commit `4c94a08`, measured on 2026-11-08 with
Go 1.26.10, Linux amd64 and `GOMAXPROCS=4`, was:

| Area | Combined statement coverage |
| --- | ---: |
| Whole Go module | 69.0% |
| Server command | 70.7% |
| Client command | 61.8% |
| Server configuration | 91.8% |
| Client configuration | 32.5% |
| Server DRBG | 95.4% |
| TLS configuration / tuned listener | 0% / 0% |

At that change, the same combined measurement reached **72.0%**.
TLS configuration was 100% exercised, the listener 83.3%, and the random
image / heatmap / QR handlers are 100% / 100% / 83.3%. The remaining QR
encoder-error path and low-level socket-control failures are not forced
solely to increase that percentage.

These are dated measurements, not maintained targets. Timing/error paths
can cause small differences between runs. Statement coverage is not branch
coverage, does not measure JavaScript, and cannot prove cryptographic
correctness or the absence of races outside the exercised cases. The
pure-Go tests check portable fallback code on the host architecture; they
do not replace execution on ARM hardware.

### Follow-up coverage, 2026-11-10

The UI/coverage follow-up, measured with Go 1.26.10 on Linux amd64 against
the client-waterfall baseline (`c72da4b`), exercises 2,533 of the same 3,072
instrumented statements, up from 2,362. Both measurements use the combined
`make coverage` profile, including indirect calls from command tests.

| Area | Before | After |
| --- | ---: | ---: |
| Whole Go module | 76.9% | 82.5% |
| Client command | 71.4% | 86.9% |
| Client diagnostics | 60.2% | 87.5% |
| Server command | 76.8% | 79.7% |

The added tests check verified TLS 1.3 and HTTP startup, functional responses,
shutdown and occupied/invalid listen addresses; actual periodic activity
counter collection; preflight over both transports; optional monitor panels
using the selected analysis prefix; bounded diagnostic history, sparkline
levels, histogram boundaries and transition probabilities. Unused helpers
and forced low-level failures were not added merely to raise the percentage.

Go coverage does not include browser JavaScript. `node scripts/test-theme.mjs`
separately checks preference detection, persistence, blocked storage,
cross-tab events and shared page/help contracts. The real Chromium suite
`python3 scripts/test_theme_browser.py` exercises 48 page/theme/viewport
combinations plus navigation persistence, cached-page help reset and frozen
plot repainting. See [the browser guide](browser-ui.md#shared-light-and-dark-appearance)
for commands and prerequisites.

The quality update addresses these concrete gaps:

- TLS certificate loading returns wrapped errors to the caller. HTTPS
  configuration is validated before opening an entropy device or reading
  seed material. Tests cover missing/malformed/mismatched certificate/key
  pairs, a verified TLS 1.3 connection and rejection of TLS 1.2. TLS policy
  remains TLS 1.3, without client-certificate authentication or HTTP/2 ALPN.
- Tuned-listener tests transfer data over loopback with default/explicit
  send-buffer settings and check occupied/invalid bind-address errors.
- Image, heatmap and QR tests decode successful PNGs, check dimensions and
  opacity, and verify admission release after success and generator failure.
- Both build and release validation now race-test **all Go packages**, run
  explicit vet and pure-Go fallback checks, and generate coverage reports.

Successful GitHub build and release-validation jobs include a total in
their job summary plus a **`go-coverage` artifact**, retained for 14 days,
with the profile, per-function summary and annotated HTML. The reports need
no third-party coverage account or token. No arbitrary minimum percentage
is imposed: review which meaningful paths a change exercises.

## Failure-path and fuzz validation

Client arguments now use an isolated `flag.FlagSet`. Repeated parses retain
independent defaults, help is explicit, and unexpected positional arguments
(including `-headless false`) are rejected before output destinations open.
Use `-headless=false` for an explicit boolean value.

`python3 scripts/test_startup_failures.py` tests the actual executables after
`make build`: help/argument failures, occupied HTTP/HTTPS ports, missing and
mismatched certificates, unreadable keys for unprivileged users, TLS failure
before entropy access, verified HTTPS/HTTP sampling and SIGTERM cleanup.
Temporary identities are generated at runtime and never committed. These
checks complement handler tests and the actual systemd package lifecycle test.

`bash scripts/test-fuzz.sh` runs six native Go fuzz targets with at most two
workers each. CLI arguments, WebSocket frames, generation queries and upload
analysis use `FUZZTIME` (default ten seconds each). Quantis USB descriptors and
shared USB profiles use `USB_FUZZTIME` (default 500,000 executions each), avoiding
the descriptor target's duration-coordinator race. Both overrides accept Go's
duration/count syntax.
Inputs are capped to keep allocations, network fixtures and work bounded.
Upload assertions compare full-body SHA-256 and independently counted prefix
histograms; frame assertions reject text and incorrect fixed lengths.
For a short local run, use `FUZZTIME=2s USB_FUZZTIME=1000x bash scripts/test-fuzz.sh`.
Build and release validation run the complete fixed-budget checks in CI.
Fuzz discoveries that fail are written to Go's `testdata/fuzz` corpus; retain
and review them with the fix, rather than merely reducing the fuzz budget.

## Remaining test and maintenance priorities

| Priority | Follow-up | Why |
| --- | --- | --- |
| Medium | Extend the bounded fuzz corpus when failures are found, including additional media/source-registration parsers. | Six native targets cover CLI/frame/query/upload/USB descriptor/profile inputs; preserve discovered failures as regressions. |
| Medium | Exercise real network interruptions and reconnection on mobile devices. | Browser CI covers responsive layouts in Chromium and Firefox. Device and network behavior can differ. |
| Deployment | Test real QRNG startup/failure, blocking driver reads and supported non-amd64 systems. | OS-backed local tests and cross-compilation do not validate physical hardware or driver behavior. |
| Maintenance | Remove unused prototypes/helpers and stale comments in small reviewed changes; prefer initialisms in new code. | Tests of unused code can inflate coverage while leaving shipped behavior untouched. |

Global counters/state mean many existing tests must remain serial unless
they first gain isolated dependencies. Do not add `t.Parallel` mechanically.
Use temporary files, controlled local servers and bounded waits; ordinary
tests should not require a physical QRNG or external services.

## What the README badges mean

The README groups its badges in one table, between the `project-badges`
markers: **Checks**, **Release**, **Runs on**, **Packages**, **Interfaces**,
**Built with**, **Licence and security** and **Activity**. The three large
buttons above the table are links only, to the website, the downloads and the
guides.

| Badge | Source and scope |
| --- | --- |
| Build | Build workflow status for `main`; follow the link for the exact commit and checks. Every PR receives a build gate; regular README/docs Markdown-only PRs use documentation validation. Main and tagged releases run full validation. |
| Go version | Minimum Go version declared by the default branch's root `go.mod`. |
| CodeQL | GitHub's default CodeQL workflow on `main`; a successful analysis is not a certificate that the project has no vulnerabilities. |
| Release and recovery workflows / view runs | Neutral links to tag-publication and manual-recovery histories. They make no pass/fail assertion. |
| Last commit | Most recent commit on `main`, not the date of the latest published binary. |
| Latest release / released / downloads | GitHub release metadata, the date of the latest stable release and asset-download counts, excluding Git clones and other distribution channels. |
| License / golangci-lint | License metadata and the fact that lint is configured; build details show the actual lint result. |
| Swift CodeQL | Swift analysis of the native macOS tools on `main`. It runs when those files change, so the result can be older than the latest commit. |
| Quantis PCI driver | Kernel builds and simulated device tests of the Linux driver. It says nothing about a physical card; see the [hardware matrix](hardware-qualification.md). |
| Container maintenance | Weekly rescan of the published `latest` and `edge` images. |
| Endurance and fault tests | Latest standalone run on `main`, started by hand. Runs inside other workflows are not counted. |
| Containers / Homebrew / API / metrics / DRBG / benchmarks | Neutral links to the matching guide. They make no pass/fail assertion, and the DRBG badge names the selectable stream backends, not a certification. |
| Website | Whether the project website answers. |
| Platforms / Mac apps / Windows x64 / Swift | Neutral links to the platform guides and to the Swift package of the Mac apps. "Notarized" describes how releases are published from v2.15.1; it is not a live check of the latest download. |
| Stars / forks / open issues / pull requests / commit activity | GitHub community activity. Counts are not measures of correctness, security or adoption; open issues exclude pull requests. |
| Discussions / Dependabot | Links to the discussions and to the weekly dependency update configuration. |

Badges may be cached by GitHub/Shields. Open the linked workflow, module or
release for the underlying result; no badge asserts general Go compliance
or physical-entropy quality.

### Release availability and workflow history

The **release version** badge reads GitHub's latest published stable release
metadata and links to that release. Use it to find the available binaries.
The **release workflow / view runs** badge links to tag-publication history.
The adjacent **recovery workflow / view runs** badge links to manual recovery
history on the default branch.

A tag-triggered run can fail during publication even after validation succeeds;
a later repository-dispatch recovery can publish those validated artifacts.
The two histories deliberately remain separate, and neither describes the
current published release reliably.

Keep publication metadata and workflow history separate rather than switching
event/branch filters to obtain a green release-workflow badge. A published
version indicates availability, not that every workflow or security check on
current `main` passes; the other status badges retain their documented scopes.

[Contributing](../CONTRIBUTING.md) · [Technical reference](README.md)
