# Contributing to Entropy Service

Start with the [engineering agreement](docs/development-practices.md) for seed
lifecycle, failure policy and bounded byte delivery. Coding agents also read
[AGENTS.md](AGENTS.md).

Thanks for considering improvements. Contributions in Go, browser UX, documentation, reproducible benchmarks and tests are welcome. Please keep changes focused and preserve the distinction between demonstrated behavior and unverified cryptographic claims.

## Environment

- Go **1.26.12** or newer, Git, and a supported C toolchain for race testing.
- `golangci-lint` **2.12.2** to match current GitHub Actions configuration, where available.
- GoReleaser for local release snapshots, only when packaging changes are involved.
- The server supports local development with `-device=/dev/urandom`; no QRNG card is necessary to run ordinary tests.

## Build and test

```sh
make build
go test ./...
make test-race
make coverage
go test -tags=purego ./cmd/entropy-server/internal/drbg ./cmd/entropy-server/internal/rdrand
go vet ./...
golangci-lint run --timeout=3m0s
go mod tidy -diff
go mod verify
go run golang.org/x/vuln/cmd/govulncheck@v1.9.0 ./...
```

The race detector requires a supported platform and a working C compiler with
cgo enabled. `make test-race` runs all Go packages, including client lifecycle
and reporting tests. `make coverage` writes `coverage/coverage.out`,
`coverage/summary.txt` and `coverage/coverage.html`; inspect affected error
paths as well as the overall percentage. Browser resources are embedded at
build time; rebuild and restart the server after editing
`cmd/entropy-server/web/`.

## Go conventions and modules

Follow [Go Code Review Comments](https://go.dev/wiki/CodeReviewComments) and
the repository's formatter/linter configuration. Use `make fmt`; add comments
for exported declarations, preserve conventional initialisms (`HTTP`, `URL`,
`ID`), return errors from helpers, and leave process exit decisions at the
command boundary. Wrap errors with `%w` when callers need `errors.Is` or
`errors.As`. State ownership of buffers, goroutines and `Close`/`Release`
operations; pass contexts explicitly and make blocking work cancellable
where the underlying API permits it. Avoid unrelated renaming or formatting
churn and stale commented-out implementations.

Keep one root `go.mod` for both commands. `go 1.26.12` is the minimum supported
toolchain and security-patch baseline; it is not a request to create a module
for each executable. Commit dependency changes with `go.sum`, test explicit
version updates, and run `go mod tidy -diff`, `go mod verify` and
`govulncheck`. Do not edit checksums manually or add dependencies solely to
improve a badge. See [the Go quality review](docs/go-quality.md) for the
measured coverage, module policy and remaining work.

## Workflow

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md) in project discussions.
Use the [issue forms](.github/ISSUE_TEMPLATE/) for reproducible bugs, feature
requests or documentation issues when they fit; blank issues remain available.
Do not report security vulnerabilities through public forms.

1. Open a narrowly scoped issue describing the change, where useful.
2. Create a branch; keep production behavior changes separate from large formatting or documentation rewrites.
3. Add or update regression tests for new handlers, limits, cancellation behavior, WebSocket protocols, and browser assets.
4. Run the tests and linter above. Check `git diff --check` before committing.
5. Open a pull request using the [pull request template](.github/pull_request_template.md),
   explaining motivation, compatibility impact, validation performed, and any benchmark context.

Do not commit device secrets, production TLS keys, credentials, or user data. When submitting a security finding, follow [SECURITY.md](SECURITY.md) rather than posting the details publicly.

## Tagged release validation

See [CI execution and caching](docs/ci.md) for the documentation PR path,
parallel validation jobs, same-run Windows archive tests and cache retention.
The `build` PR gate and tagged `validate` gate reject failed, missing,
cancelled or unexpectedly skipped validations.

A `v*.*.*` tag triggers the release workflow against that **exact tagged
commit**. Both annotated and lightweight tags are supported. Before publishing,
CI checks the name against `VERSION` and verifies that the tag resolves to the
same commit as the checkout and the validated event SHA. Keep published tags
immutable.

Write curated notes in `docs/releases/vX.Y.Z.md`. Use inline Markdown links
relative to that directory for repository files. Publication and recovery
expand them to tagged GitHub URLs. Link each file, including `checksums.txt`,
with its exact `/releases/download/vX.Y.Z/filename` URL. Keep moving
`/releases/latest/download/` aliases in the README. The release page and its
checksum list must always refer to the same version.

Wrap prose and list items freely in the source. The release renderer joins
soft wraps so GitHub can fit the text to the reader's screen. Use a blank
line between paragraphs or a trailing backslash for an intentional break.
Keep each table row on a single line and put commands in fenced code blocks.

Put `## Downloads` immediately after the summary. Keep the complete table
and any accompanying container commands within the first 9,997 characters
after link expansion. The GitHub releases list can otherwise cut off a row
or command even when the individual tag page displays it correctly.

For stable versions after v2.16.0, the renderer adds Apple Silicon and
Intel DMG links below the Downloads heading unless you already linked
those images yourself. Keep both Finder ZIPs and both TAR.GZ links.

Preview a release from its source checkout with
`python3 scripts/release_notes.py v2.15.0 --repository fantuz/entropy-service`.
The renderer checks local files and Markdown headings, including absolute
guide URLs at the same tag. The native publication step compares the linked
downloads with the verified files before invoking GoReleaser.

Documentation CI also checks every curated release against the published
asset names. To repeat that check with GitHub CLI, run the following from
the repository root.

```sh
inventory=$(mktemp)
gh api --paginate 'repos/fantuz/entropy-service/releases?per_page=100' \
  --jq '.[] | select(.draft == false) | {tag_name, assets: [.assets[] | select(.state == "uploaded" and .size > 0) | .name]}' \
  > "$inventory"
python3 scripts/release_notes.py --repository fantuz/entropy-service \
  --check-published "$inventory"
```

Only the version in `VERSION` may still be awaiting publication. This audit
checks guide contents only for that version because older tags can contain
files or headings that have since moved. Editing a source note does not
change an already published GitHub release body.

The `validate` job must finish successfully before the
token-bearing `release` job is eligible to publish any artifacts. Validation
includes module tidiness/checksum verification, Go coverage reports, all-package
race and vet checks, pure-Go DRBG/CPU-random fallback tests, browser
regression suites, `golangci-lint`, a reachable-vulnerability check, and a
GoReleaser snapshot build.
Failure in any required check prevents publication.

For a failed release workflow, **correct the source and create a new tag**.
Do not assume that a successful `main` workflow on another commit validates
the current tag. Ensure production keys, generated files and the tagged
source tree are reviewed before tagging.

## Performance claims

Keep benchmark commands, exact payloads, CPU, Go version, backend, seed source, concurrency, transport, TLS status, latency distribution and errors with the results. Prefer reproducible before/after comparisons on the same hardware. Clearly label **author-reported**, synthetic and isolated microbenchmark numbers, and distinguish payload throughput from hardware-entropy production. See [benchmark methodology](docs/benchmarks.md).

## Documentation and browser changes

Update the homepage and [API reference](docs/api.md) when adding or renaming endpoints. Preserve canonical `api-*.html` demonstration paths unless a compatibility change is intentional. Avoid showing internal workers and CSS as navigation items. Keep accessibility, bounded preview data, and the shared monospace theme in mind.

The project uses the [MIT License](LICENSE); contributions are submitted under that license.

### Shared analysis panels

Stream, upload and experimental source/socket controls use `cmd/entropy-server/web/analysis-workspace.js`. Edit the common card
markup in `cmd/entropy-server/webtemplates/analysis-panels.html`, then run
`node scripts/render-analysis-pages.mjs`. The generated HTML is committed;
`node scripts/render-analysis-pages.mjs --check` runs in CI. See
[the browser guide](docs/browser-ui.md#shared-file-analysis-workspace) for optional
real Chromium checks of both labs.

Appearance lives in `cmd/entropy-server/web/theme.css` and `theme.js`.
Use shared variables for UI and plot colors; keep sample RGB/grayscale values
independent of the theme. Lab help comes from `webtemplates/lab-help.html`
and the same render/check command. Run `node scripts/test-theme.mjs` and
`python3 scripts/test_theme_browser.py` after appearance or help changes;
the browser suite needs Python Playwright and the selected browser. Use
`--browser firefox` to check Firefox as well. The `browser-ui` workflow runs
both engines and uploads screenshots/results; releases wait for it too.

Experimental-source checks: `node scripts/test-lab-samples.mjs`, `node scripts/test-lab-audio.mjs` and
`node scripts/test-lab-registration.mjs`, plus
`python3 scripts/test_sources_browser.py --artifacts /tmp/entropy-source-lab`.
The latter uses fake media and local fixtures; it does not activate real devices.
It also accepts `--browser firefox`. To use Playwright's installed Chromium,
pass `--chromium ''` instead of the system executable. Install the pinned test
tools with `python3 -m pip install -r scripts/browser-requirements.txt`, then
`python3 -m playwright install chromium firefox`.
The optional `scripts/test_lab_cameras.py` uses FFmpeg and a supplied MediaMTX
binary for authenticated RTSP and mocked ONVIF/HTTP browser integration.
It also requires test-only Python packages `playwright` and `defusedxml`.

`scripts/lab_socket_fixture.py` provides local deterministic TCP/UDP producers
for the source-lab guide; the browser suite exercises short TCP reads, one-shot
UDP delivery after readiness, WebSocket schema errors, HTTP 201/redirects and
CORS/no-registry feedback.
