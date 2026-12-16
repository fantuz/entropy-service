# Repeatable endurance and fault tests

This opt-in suite runs production generation handlers, shared budgets, managed
shutdown, seed input and the reseed worker against local fixtures. Ordinary
`go test ./...` skips it unless `ENTROPY_ENDURANCE_DURATION` is set. It adds no
production flags, fault endpoints, remote traffic, device reads or dependencies.
Its seed material is fixed and public.

## Run locally

Use the Go version in `go.mod` and Python 3.11 or newer. From the repository root:

```sh
# Short focused check; race instrumentation needs a supported C toolchain.
python3 scripts/run_endurance.py --duration=5s --workers=2 --race --artifacts=endurance-artifacts-short

# Longer run without instrumentation overhead.
python3 scripts/run_endurance.py --duration=10m --workers=4 --artifacts=endurance-artifacts-10m

# Equivalent short Make target, without race instrumentation.
make endurance ENDURANCE_DURATION=10s ENDURANCE_WORKERS=4 ENDURANCE_DIR=endurance-artifacts-make
```

In PowerShell use `python` and omit `--race` unless the Windows Go race toolchain
is configured. Make is optional. Windows CI runs natively without race detection.

`--duration` accepts a number with `s`, `m` or `h`, from 1 second to 24 hours.
It applies to **each of three scenarios**: mixed traffic under ChaCha20, mixed
traffic under AES-256-CTR, and source-read cycles. A `10m` run needs about
**30 minutes**, plus compilation/cleanup. Every scenario completes at least two
cycles; very short runs can exceed the target. `--workers` accepts 1..16 concurrent
mixed HTTP/WS workers per backend; source ownership remains serial.

Every run requires a **new artifact directory** and never replaces old reports.
Root directories beginning with `endurance-artifacts` are ignored by Git; manage
custom locations yourself. The runner compiles just the server test binary and
runs it directly with a timeout of three scenario durations plus two minutes and
a short outer watchdog. It starts no installed services. Interrupted/timed-out
test binaries are terminated and the run fails.

For direct debugging, set `ENTROPY_ENDURANCE_DURATION=5s` and
`ENTROPY_ENDURANCE_WORKERS=2`, then run:

```sh
go test -race -count=1 -timeout=2m ./cmd/entropy-server -run '^TestEndurance' -v
```

Increase `-timeout` for longer runs. Coverage from a narrow selection is not
comparable to the whole-module report.

## Scenarios and assertions

| Scenario | Work and fault | Required behavior |
| --- | --- | --- |
| Mixed traffic, both production backends | Concurrent 64 KiB HTTP responses and binary WS frames over HTTP and verified fixture TLS; three-frame connections create churn | Complete responses/frames and no unexpected transport errors |
| Failure/recovery during traffic | Inject failed-seed events while consumers run; observe an active WS and new HTTP/WS probes; then reseed successfully | Ready 503, live 200, new generation/upgrade refusal with retry hint, active WS close 1013, then ready 200 and healthy traffic |
| Slow consumers/admission pressure | Hold the actual WS limit with unread bodies and attempt one more upgrade | Extra connection gets 503; shutdown joins handlers and returns reservations/child instances to baseline |
| Deterministic blocked writer | Production binary WS handler sends 1 MiB through unbuffered `net.Pipe`; client reads its header only | Shutdown interrupts the in-flight write and releases its reservation, independently of OS TCP buffer sizing |
| Repeated source cycles | Linux OS pipe / Windows loopback TCP: partial read times out, next full read uses the same handle, cancellation interrupts a pending reseed worker | Partial seed cleared/rejected; failed generation gate; successful reseed restores it; cancelled worker joins without a spurious failure; deadlines reset for the next cycle |

Mixed traffic injects root failure/recovery directly to control timing. Source
cycles separately drive real `seedInput` reads and a blocked `reseedLoop`; they
do not simulate an actual USB/PCI driver or establish device-disconnect/reopen
behavior. Existing unit tests cover stale-age expiry and individual routes;
this harness adds repetition and interaction.

Cancellation, drain and state transitions have a three-second assertion budget.
Post-GC retained-heap/goroutine checks allow **64 MiB and 16 goroutines** above
the initial baseline for runtime/TLS/pool/scheduler variation. Zero reservations
and zero extra DRBG instances remain mandatory. These tolerances are test
allowances, not production limits or proof that smaller leaks cannot exist.

## Saved evidence

- `report.json`: schema version, source SHA/dirty state, Go/OS/architecture/CGO,
  commands, race setting, test-binary hash, workload, exit/stop reason and results.
- `build.log` and `endurance.log`: compilation and test output, including failures;
  local fixture diagnostics contain no generated samples.
- Compiled test binary for local reproduction; CI uploads only JSON/logs.

Results record cycles, HTTP bytes/responses, WS frames/connections, expected
503/1013/truncated responses, unexpected errors, worst successful HTTP response
time, cancellation/shutdown maxima and final budgets/children. Resource samples
contain Go heap and goroutines; Linux also reads RSS from `/proc/self/statm`.
Unavailable RSS is `null`, including Windows. RSS is observed without a gate:
Go can retain resident arenas after objects are freed. Heap is not RSS.

At most 256 resource samples and eight error details are retained per scenario;
logs grow with the finite duration. Sampling and race instrumentation affect
performance: these are not throughput benchmarks or p99 estimates. The runner
requires exit code zero and all three distinct nonfailed records with progress.
Missing/skipped/duplicate records, failed assertions, build errors and watchdog
interruptions fail. Inspect environment metadata before publishing artifacts.
A short CI pass does not establish 24-hour stability or physical entropy quality.

## GitHub CI and longer runs

The reusable `Endurance and fault tests` workflow runs **5 seconds per scenario**
on Linux with race detection and native Windows without it. Both the normal
build and release workflows call it on their exact checked-out commit. The
release publishing job requires both endurance jobs to pass alongside full
regression, lint, browser and packaged Windows checks. A tag is therefore tested
again rather than relying on results from an earlier PR or branch. This does
not publish anything during ordinary PR validation. JSON/log artifacts,
including failures, are retained for 14 days.

Build/release CI runs the generation-query fuzz target for **500,000 executions**
with `GENERATION_FUZZTIME=500000x`. This avoids a Go 1.26 coordinator race that
can report its own duration expiry as `context deadline exceeded` before child
cancellation propagates. Input assertions and the other target budgets remain.
Locally that target follows `FUZZTIME` unless `GENERATION_FUZZTIME` is set;
the endurance runner has its own duration and watchdog controls.

After merge to the default branch, use GitHub Actions → **Endurance and fault
tests** → **Run workflow** for 1m/10m/30m/1h per scenario and 2/4/8 workers.
The maximum uses roughly three hours of each runner's 240-minute budget.
Manual runs have independent concurrency groups so later pushes do not cancel
an ongoing longer experiment. Automatic PR runs supersede older runs of that PR.
These runs use fixtures. Record physical throughput/disconnect/cancellation
separately in [hardware qualification records](hardware-qualification.md).

Compare resource trends and post-GC drift on the same host/configuration;
retain failed evidence. Extend duration/load deliberately after a short pass.
Diagnose failures instead of broadening tolerances without measurements.

## v2.14.0 fault and recovery baseline

[Run 49723037332](https://github.com/fantuz/entropy-service/actions/runs/49723037332)
tested [`537a3f4`](https://github.com/fantuz/entropy-service/commit/537a3f471fcbff3ff3571c195b1164bf50b8e0e2)
with Go 1.26.12 on amd64. Each scenario ran for one minute, twelve times
the routine CI duration. Each mixed workload used four workers. Linux
used the race detector, Windows ran without it. These are fixture results.

| Runner | Scenario | Cycles | Successful HTTP | WS frames | Go heap start → end (MiB) | Max shutdown (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Ubuntu 24.04 | ChaCha20 | 462 | 8,144 | 23,389 | 3.00 → 3.52 | 2.702 |
| Ubuntu 24.04 | AES-256-CTR | 475 | 9,607 | 28,653 | 3.41 → 3.53 | 0.360 |
| Windows 2025 | ChaCha20 | 514 | 11,698 | 33,763 | 3.00 → 3.55 | 0.566 |
| Windows 2025 | AES-256-CTR | 519 | 12,085 | 34,879 | 3.43 → 3.55 | 0.344 |

All four mixed runs recovered from injected failures with zero unexpected
errors. Each ended with zero HTTP and WS admissions in use, zero reserved
bytes and zero active children. Expected 503 responses, 1013 closes and
interrupted responses occurred on both systems. Separate source tests ran
591 cycles on Linux and 586 on Windows. Maximum observed cancellation times
were 0.209 ms and 0.631 ms respectively.

Linux process RSS grew from 47.35 to 129.92 MiB across all three scenarios.
The final Go heap after the source test was 4.67 MiB on Linux and 4.39 MiB
on Windows. Windows RSS was unavailable. A longer run on comparable hosts
is needed to assess resident memory after warm-up. Instrumentation and
injected faults make these counts unsuitable for comparing platform speeds.

## Extended fuzzing and UI coverage

Run [UI coverage and extended fuzzing](../.github/workflows/extended-checks.yml)
from Actions on a chosen revision. Clear the fuzz checkbox for coverage alone.
PRs that change this workflow, its coverage tools or their Python requirements
also exercise the coverage job. The longer fuzz job runs only on manual dispatch.

The extended job reuses [the six production fuzz targets](../scripts/test-fuzz.sh)
with 2,000,000 executions each for client arguments, generation queries and
both USB targets, and two minutes each for entropy frames and upload analysis.
The job has a 45-minute limit. On failure, review its log and the
`go-fuzz-reproducers` artifact if Go saved an input. Replay the reported
`go test -run` command in the affected package and retain a minimal regression
input with the fix. A timed-out job leaves the campaign incomplete.

To reproduce the coverage job on Linux, use Node 24, Python 3.12 in a virtual
environment and the Go version from `go.mod`. From the repository root run

```sh
python3 -m pip install -r scripts/coverage-requirements.txt
make build-server
python3 scripts/ui_coverage.py
```

The server binary generates temporary certificates for the desktop TLS tests.
The `ui-coverage` artifact retains `coverage/ui/summary.md`, `web.lcov` and
`desktop.json` for 30 days. Compare the file lists and runtime versions before
interpreting changes. These measurements are separate from Go statement coverage.

| Local Linux x86-64 baseline | Scope | Result |
| --- | --- | --- |
| Node 24.22.1, 24 suites | 25 of 32 JavaScript files in `cmd/entropy-server/web` | 3,310 of 3,774 measured lines (87.71%) |
| Python 3.12.14, coverage.py 7.18.0 | All 11 modules in `tools/desktop-gui/entropy_gui`, including unimported files | 1,476 of 3,124 statements (47.25%) |

The baseline used the web assets, GUI modules and unit suites from
[`0cb81d9`](https://github.com/fantuz/entropy-service/commit/0cb81d9e75da55f6c8ec79ca9b91ec7aeb36a8f8).
Node counts loaded files only. A coverage-only preload associates anonymous
VM scripts with their exact source files. The summary lists omitted assets,
including code tested only as snippets or with template substitutions.
Desktop and health discovery ran 121 tests with four platform skips.
The separate browser and native GTK smoke tests contribute no hits to these
reports, so the percentages describe different test scopes.

[GitHub Actions run 49723937948](https://github.com/fantuz/entropy-service/actions/runs/49723937948)
reproduced the 3,310 covered JS lines on Node 24.22.3. Python 3.12.16
covered 1,478 of 3,124 statements (47.31%). The Node suites omitted
`certificates.js`, `file-upload.js`, `i18n.js`, `lab-comparison.js`,
`randomness-lab.js`, `source-lab.js` and `stream-analysis.js` from the
line count. Browser regression results for these pages should be reviewed
alongside the coverage artifact.
