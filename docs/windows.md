# Optional Windows x64 port

Linux remains the primary deployment target. Windows builds use the same server,
client, DRBGs, HTTP/WebSocket protocols, analysis, reports and embedded browser
pages. Small platform adapters select OS operations at compilation; there is no
separate application tree or copied Windows implementation.

Client transport aliases (`http`/`pull`, `websocket`/`push`/`stream`) and
six-decimal plain-text Shannon diagnostics are shared with Linux. The native
and packaged Windows smoke tests exercise every alias. Native VT-console sizing,
monochrome waterfalls and opt-in colors share the Linux renderer.

Windows targets x64 console applications and a native
[Windows Service](windows-service.md) on modern Windows. Windows ARM64 releases await native validation. Linux
release targets and socket/device implementations remain unchanged.

## Choose a Windows download

Use the [latest stable release's Downloads table](https://github.com/fantuz/entropy-service/releases/latest) and verify the chosen file against its `checksums.txt`.

| What you want | Download |
| --- | --- |
| Desktop GUI with no separate runtime installation | `entropy-service_<version>_windows_amd64_gui_setup.exe` bundles both utilities and Python/GTK. See the [installer guide](windows-gui-installer.md). |
| Portable commands without setup or Python | `entropy-service_<version>_windows_amd64.zip` contains both executables. Extract it and run them directly. |
| Desktop GUI from the portable ZIP | Use the same ZIP. It contains the launcher and modules from v2.9.3 onward, but not the Python/GTK runtime. |

To run the GUI from the ZIP, install the [MSYS2 UCRT64 Python/GTK dependencies](desktop-gui.md#install-the-desktop-dependencies).
From the extracted directory in the UCRT64 terminal, run either command.

```sh
python ./entropy-gui --view server
python ./entropy-gui --view client
```

The [GTK desktop GUI](desktop-gui.md#windows-setup) has an
Options editor, Start/Stop for its own local processes, independent live server
health and a client waterfall/fullscreen view. The guide covers complete source
downloads and using released executables without installing Go.

The [v2.13.0 source ZIP](https://github.com/fantuz/entropy-service/archive/refs/tags/v2.13.0.zip)
contains the GUI with Options and local-server controls. The matching
[v2.13.0 Windows portable ZIP](https://github.com/fantuz/entropy-service/releases/download/v2.13.0/entropy-service_2.13.0_windows_amd64.zip)
contains both CLI executables and the GUI launcher. For portable releases through
v2.9.2, the Python GUI was a separate source download. Native Windows GUI/process
checks run separately from CLI checks.

No configuration file is needed for the GUI. A healthy remote server can be
**READY** while local startup inspection reports `WinError 2` because its
executable is missing. See [binary-path troubleshooting](desktop-gui.md#troubleshooting-startup-inspection)
for `--server-binary` and `--client-binary` examples.

## Build or install

Extract a Windows release ZIP into a directory you control. It contains both
executables, license and wordlist notices. Normal loopback use needs no QRNG
driver or administrator privilege. To build from source, install the Go version
required by `go.mod`, then run from the repository in PowerShell or CMD:

```powershell
go build -o bin/entropy-server.exe ./cmd/entropy-server
go build -o bin/entropy-client.exe ./cmd/entropy-client
```

Make and a C compiler are not required.

For local driver/device diagnostics, use `entropy-server.exe hardware list -json`
or `hardware probe -device=quantis-pci:0 -json`. The [hardware probe guide](hardware-probe.md)
explains OS controls, strict selection, status fields and hardware-test limits.

For persistent operation, use the [Windows Service guide](windows-service.md).
Service installation is explicit and requires an elevated terminal; the portable
console/GUI workflows continue to run without administrator privileges.

## Local demonstration

Start an HTTP-only loopback demonstration without TLS certificate provisioning:

```powershell
.\bin\entropy-server.exe -http=127.0.0.1:8080 -enable-https=false
```

Open <http://127.0.0.1:8080/>. The seed defaults to `-device=windows-csprng`:
Go's `crypto/rand` uses the native Windows OS CSPRNG (`ProcessPrng` in the current
toolchain). This is an OS seed source, not a physical QRNG measurement. The shared
DRBG backends and reseed policy continue to generate and govern served output.

Press Ctrl+C for normal shutdown and its traffic summary. Closing the console or
forcibly terminating a process may prevent a complete drain/report. Binding beyond
loopback can require a Windows Firewall rule; the application does not create
rules or elevate privileges automatically.

In a second terminal:

```powershell
.\bin\entropy-client.exe -mode=websocket -slice=65536 -refresh=100ms -duration=30s -layout=compact
.\bin\entropy-client.exe -headless -slice=65536 -refresh=100ms -duration=30s -output=sample.bin -output-bytes=1048576 -report=run.jsonl
```

`-output-bytes` stops after that many accepted bytes, possibly before `-duration`.
Inspect the JSONL termination reason/count to distinguish a complete capture from
an interrupted or failed one. Existing output/report files are never replaced.

## Explicit capability limits

| Feature | Windows behaviour |
| --- | --- |
| OS seeding | `windows-csprng`, through `crypto/rand`. |
| Hardware seeding | Experimental `quantis-pci:N` for legacy PCI (`179a:0001`) with its installed driver, `quantis-usb:N` for the [referenced USB model](quantis-usb.md), or `chaoskey-usb:N` for [ChaosKey cooked output](chaoskey.md). USB requires the documented WinUSB binding. Explicit hardware selection never falls back. Other raw device paths are rejected. |
| Processor randomness | Optional `-cpu-mix` / `-rdrand-mix` retains shared support checks and retry limits. It supplements the selected seed source. |
| Socket tuning | Go/Windows defaults; custom Linux tuning is disabled and reported at startup. |
| Browser visualizations | Shared pages, including browser waterfalls and layout controls. |
| Terminal output | Native viewport detection and redraw on VT-capable consoles; stacked text on legacy/unknown hosts and redirects. One spare right column avoids classic-console wrapping. |
| Terminal full/waterfall layouts | Shared `auto`/`compact`/`full`/`waterfall` layouts and bounds. Unknown hosts fall back to stacked monochrome history. |
| Terminal colours | Windows `auto` is monochrome; explicit `always`, `256` and `truecolor` work on a detected VT console. Redirected output stays unstyled. |
| Raw binary export | Private `-output=FILE` with byte-limit accounting. `-output=-` is rejected with a file-export alternative. |
| JSONL | Private `-report=FILE`, or text stdout with `-report=- -headless`. |
| Linux device output | `-writeout` and `-output-device` are rejected. |
| LAB sources | HTTP/WS peers, page fetches, TCP/UDP and browser camera/microphone remain shared. Direct devices and Unix socket registrations are rejected; use a network adapter. |
| RTSP/ONVIF | Requires compatible `ffmpeg.exe` on PATH; Windows CI does not certify physical camera/decoder integration. |

Windows uses its own console adapter; other unsupported terminals retain unknown
sizing/scrolling text. Device/raw-stdout adapters return explicit errors. They
do **not** disable normal stdout, stderr, JSONL or file
exports. JSONL stdout pipes use cancellable writes; an unread or broken pipe is a report
error and can leave an incomplete last record. Healthy consumers receive the
normal summary. See [report lifecycle](client-experiments.md).

Windows capability validation rejects explicit unsupported options
before beginning an experiment, even with `-headless`.

### Waterfall and optional colors

Windows Terminal with PowerShell 7 is recommended. PowerShell selects the shell;
the host determines cursor and color support. Start with the monochrome default:

```powershell
.\bin\entropy-client.exe -mode=push -layout=waterfall -color=never
.\bin\entropy-client.exe -mode=push -layout=waterfall -waterfall-mode=rgb -color=truecolor
```

The second command opts into 24-bit colors on a compatible VT host. No plug-in or
shell-profile change is required. Console output mode is enabled for this session
and the added flags are restored on normal exit or console interruption; input
mode/code page are unchanged. `TERM=dumb` disables interactive positioning.
Files, pipes and unsupported hosts keep readable monochrome output. Resizing
uses the visible viewport, not scrollback. See the
[terminal guide](https://github.com/fantuz/entropy-service/blob/main/docs/client-terminal.md)
for bounds, performance measurements and redraw trade-offs.

OS randomness is read synchronously in bounded chunks. Deadlines/closure are
checked before/after calls; the shared seed reader checks its context between
chunks and rejects late output. An OS call already in progress cannot be
interrupted through Go's reader interface. No background read is abandoned to
simulate cancellation. In-progress regular file writes/syncs likewise have no
hard cancellation deadline.

The experimental PCI adapter instead submits overlapped status/read operations,
wakes on deadline changes or closure, requests cancellation with `CancelIoEx`,
and waits for completion before reusing its buffers. Compatibility depends on
the installed legacy kernel driver supporting those operations. There is no
synchronous fallback or detached timeout worker. Native CI tests these Windows
I/O mechanics with named pipes, not a physical Quantis card; see [hardware
prerequisites and limits](quantis.md).

## Experimental ChaosKey

`-device=chaoskey-usb:0` uses the hardware-noise TRNG's cooked endpoint through
WinUSB. It requires an operator-provisioned binding and registered device
interface; it never installs a driver or silently substitutes OS randomness.
See [ChaosKey setup and limits](https://github.com/fantuz/entropy-service/blob/main/docs/chaoskey.md).
It is not a Windows CNG provider and has not been qualified with physical hardware.

For a bounded diagnostic recording, `hardware capture -device=chaoskey-usb:0 -out=cooked.bin`
defaults to cooked `0x85`; add `-mode=raw` for raw `0x86`. Capture uses the private-file ACL policy
below, never overwrites an existing file and never changes server seed selection.
See the [capture instructions](chaoskey.md#diagnostic-capture-cooked-by-default-raw-on-demand)
for byte/time limits, metadata and raw sample interpretation.

## Files, logs and TLS

Windows private files receive a protected DACL granting full access only to the
current account **at creation, before writing data**. They do not inherit a broad
parent ACL. Creation verifies the policy and fails on unsupported filesystems;
Unix `0600` is not treated as a Windows privacy guarantee. Use an ACL-capable
filesystem such as NTFS and an operator-controlled directory. This policy does
not protect parent directories or defeat privileged administrators/host compromise.

The helper is shared by raw captures, JSONL and generated TLS files. Linux keeps
exclusive `0600` creation and existing permission semantics.

Normal text can be redirected in CMD or PowerShell:

```powershell
.\bin\entropy-server.exe -http=127.0.0.1:8080 -enable-https=false 2> server.log
.\bin\entropy-client.exe -duration=30s > monitor.txt 2> client-errors.log
```

Shell-created logs use the shell's file/access policy. For application-created
private structured records, use `-report=run.jsonl`. A log is not raw entropy.
Direct `-output=sample.bin` avoids binary-redirection differences between
PowerShell versions; no Windows raw-stdout adapter is enabled here.

HTTPS is enabled by default. First-run startup fails if its certificate or key
is missing; the error includes a PowerShell provisioning example and this guide.
Certificates are created explicitly, never automatically by the server. For
initial testing, use `-enable-https=false -http=127.0.0.1:8080` and open
<http://127.0.0.1:8080/>. For HTTPS, generate or provision a unique identity in your
controlled directory:

```powershell
.\bin\entropy-server.exe generate-cert -hosts=localhost,127.0.0.1
.\bin\entropy-server.exe generate-cert -hosts=localhost,127.0.0.1 -if-missing
.\bin\entropy-server.exe -http=127.0.0.1:8080 -https=127.0.0.1:8443
```

Certificate reuse checks the key's protected owner-only ACL on Windows, not Unix
mode bits. It refuses broad/inherited/foreign-owner ACLs without modifying them;
the narrow reuse policy requires one explicit owner grant. Provisioned files can
also be loaded normally with `-cert-file`/`-key-file`, with ACLs managed by the
operator. Self-signed certificates require explicit client trust. Trust the
**public certificate** according to your Windows account policy, or use a trusted
CA; never distribute the key or disable TLS verification. See [client TLS
trust](client-tls.md).

## Validation

Linux CI/regression and packaging remain in place. A reusable Windows job runs
all Go tests, vet/lint, builds both executables and runs
`python scripts/test_windows.py` for real HTTP/HTTPS/WS exchanges, file/JSONL
captures, certificate reuse, platform errors, plain stdout, live console waterfalls
and restoration after duration/console shutdown.
Release publication waits for Linux/browser validation and native Windows checks.

CI also uploads the GoReleaser-created Windows ZIP as the seven-day
`windows-x64-release-zip` artifact. A separate Windows job verifies its contents,
x64 PE headers, notices and CRC, then executes those extracted binaries using the
same CLI smoke tests. Publishing waits for that packaged-binary check too. These
jobs have explicit time limits and read-only checkout credentials; no code is
published by a PR run.

The release workflow enforces these dependencies before publishing. To enforce
them before merging, make the Linux build, native Windows and packaged Windows
checks required in repository rules/branch protection. Workflow YAML creates
checks but does not configure repository merge requirements.

## Linux runtime cost

Windows-specific Go files are excluded from Linux compilation. `runtime.GOOS` is
a compile-time constant, not an OS-detection syscall. The client capability entry
point has an explicit non-Windows guard: Go 1.26.11 reduces its Linux body to
`return nil`, so the Windows policy dispatch is not executed. Server selection
and startup reporting likewise have constant platform decisions.

DRBG generation, HTTP/WS payload processing, Linux socket tuning and Linux device
I/O retain their existing implementations. There is no added per-byte, per-frame
or per-request platform dispatch. The Linux private-file creation wrapper is
inlined to the existing exclusive `os.OpenFile(..., 0600)` call. Extra private-key
inspection applies to certificate reuse/provisioning rather than served traffic.

Consequently, no steady-state Linux performance regression is expected from the
platform adapters. This is not a claim of bit-identical complete executables or
an exact zero-percent timing difference on every host. Go tests establish
correctness; meaningful throughput comparisons also need controlled CPU load,
the same Go version, backend, payload sizes and sufficient repeated measurements.
Additional Windows build/package jobs cost CI time, not Linux serving time.

The broader [v2.0.3 Linux performance assessment](https://github.com/fantuz/entropy-service/blob/main/docs/linux-performance-v2.0.3.md)
compares the released code with the last pre-port revision, including transfer,
CPU, allocation and footprint evidence. The current renderer optimization is
measured separately in the terminal guide.

A focused comparison on 2026-11-11 used Go 1.26.11, Linux amd64,
`CGO_ENABLED=0`, `GOMAXPROCS=1`, `GOGC=100`, six alternating baseline/port samples
and 300 ms per benchmark. Baseline: `64a8d61`. Positive time changes mean slower.

| Case | Baseline median | Port median | Time change | Allocations per operation |
| --- | ---: | ---: | ---: | ---: |
| HTTP generation, ChaCha20, 64 KiB | 160.36 µs | 160.85 µs | +0.30% | 44 → 44 |
| HTTP generation, ChaCha20, 2 MiB | 4.340 ms | 4.351 ms | +0.26% | 44 → 44 |
| HTTP generation, AES-256-CTR, 64 KiB | 38.85 µs | 37.61 µs | −3.21% | 45 → 45 |
| HTTP generation, AES-256-CTR, 2 MiB | 435.34 µs | 448.68 µs | +3.06% | 45 → 45 |
| Client analysis, 1 MiB prefix | 3.422 ms | 3.412 ms | −0.29% | 1 → 1 |

Allocated bytes were unchanged too. The HTTP benchmark exercises generation and
handlers with a discard writer; it does not measure network/TLS throughput.
Samples on this shared VM varied, including much noisier initial measurements,
so these small median differences are not proof of a speedup or a precise
regression bound. Instruction comparisons of the diagnostics routine, DRBG read,
Linux listener and benchmark HTTP handler found the same instruction sequences
after normalizing address relocations. They do not prove whole executables are
identical or replace a dedicated production-host benchmark.

To reproduce the selected benchmark cases in each revision, keep those settings
fixed and alternate runs between checkouts:

```sh
go test -run '^$' -bench '^BenchmarkHTTPGeneration$/(ChaCha20|AES-256-CTR)$/random$/(65536|2097152)$' -benchmem -benchtime=300ms -count=1 -cpu=1 ./cmd/entropy-server
go test -run '^$' -bench '^BenchmarkClientAnalysis16MiB$/Default1MiBPrefix$' -benchmem -benchtime=300ms -count=1 -cpu=1 ./cmd/entropy-client
```

Pinned dictionaries are marked `-text` in `.gitattributes` so Windows Git checkout
cannot convert their LF bytes to CRLF and break their SHA-256 integrity checks.

Existing suffixes select Linux device/PTY tests. POSIX shell camera fixtures and
mode-bit cases are explicitly skipped on Windows; native ACL tests cover its file
policy. Missing symlink privilege skips only the relevant symlink test. Hardware
QRNG, Windows ARM64, RTSP devices and every desktop terminal's rendering quality
are not established by cross-compilation. Native console sizing/resize/palette
tests and actual executable console checks cover the implemented Windows adapter.

Shared seed-lifecycle tests retain real OS pipes on Linux. Windows anonymous pipes
lack read deadlines, so those tests use a buffered loopback TCP pair on Windows.
The native RNG adapter has separate tests for its actual deadline/close semantics.
