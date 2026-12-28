# entropy-service

<!-- project-badges:start -->
<p align="center">
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/build.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/build.yml/badge.svg?branch=main" alt="Tests and packages" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/github-code-scanning/codeql?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/github-code-scanning/codeql/badge.svg?branch=main" alt="CodeQL" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/releases/latest"><img src="https://img.shields.io/github/v/release/fantuz/entropy-service?label=release" alt="Latest stable release" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/releases"><img src="https://img.shields.io/github/downloads/fantuz/entropy-service/total?label=downloads" alt="Downloads" height="20"></a>
  <br>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/swift-codeql.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/swift-codeql.yml/badge.svg?branch=main" alt="Swift CodeQL analysis on main" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/quantis-driver.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/quantis-driver.yml/badge.svg?branch=main" alt="Quantis PCI driver: kernel builds and simulated device tests, no physical card" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/container-maintenance.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/container-maintenance.yml/badge.svg?branch=main" alt="Weekly scan of the published container images" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/endurance.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/endurance.yml/badge.svg?branch=main" alt="Endurance and fault tests on main" height="20"></a>
  <br>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/fantuz/entropy-service" alt="MIT license" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/stargazers"><img src="https://img.shields.io/github/stars/fantuz/entropy-service?style=flat" alt="GitHub stars" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/issues"><img src="https://img.shields.io/github/issues/fantuz/entropy-service" alt="Open issues" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/commits/main"><img src="https://img.shields.io/github/last-commit/fantuz/entropy-service/main" alt="Last commit on main" height="20"></a>
  <br>
  <a href="docs/README.md"><img src="https://img.shields.io/badge/platforms-Linux%20%7C%20Windows%20%7C%20macOS-507269" alt="Platforms: Linux, Windows x64 and macOS" height="20"></a>
  <a href="go.mod"><img src="https://img.shields.io/github/go-mod/go-version/fantuz/entropy-service?logo=go" alt="Go version" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/releases/latest"><img src="https://img.shields.io/badge/Install-DEB%2FRPM%20%C2%B7%20amd64%2Farm64%2Farmv7-2e7d32" alt="Linux DEB and RPM packages for amd64, arm64 and ARMv7" height="20"></a>
  <br>
  <!-- Published release availability is shown by the version badge above.
       Tag publication and manual recovery have separate trusted workflows. -->
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/release.yml"><img src="https://img.shields.io/badge/release%20workflow-view%20runs-507269" alt="Release workflow run history: tag builds" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/release-recovery.yml"><img src="https://img.shields.io/badge/recovery%20workflow-view%20runs-507269" alt="Release recovery workflow run history" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/browser-ui.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/browser-ui.yml/badge.svg?branch=main" alt="Browser UI tests on main" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/actions/workflows/desktop-gui.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/desktop-gui.yml/badge.svg?branch=main" alt="Desktop GUI tests on main" height="20"></a>
  <a href="https://golangci-lint.run/"><img src="https://img.shields.io/badge/golangci--lint-enabled-brightgreen?logo=go" alt="golangci-lint" height="20"></a>
  <a href="SECURITY.md"><img src="https://img.shields.io/badge/security-private%20reporting-507269" alt="Security policy and private vulnerability reporting" height="20"></a>
  <br>
  <a href="docs/containers.md"><img src="https://img.shields.io/badge/containers-server_%2B_client_on_GHCR-286090?logo=docker&amp;logoColor=white" alt="Server and client container images on GitHub Container Registry" height="20"></a>
  <a href="docs/macos.md#homebrew-installation"><img src="https://img.shields.io/badge/Homebrew-formula-FBB040?logo=homebrew" alt="Install with Homebrew" height="20"></a>
  <a href="docs/api.md"><img src="https://img.shields.io/badge/API-HTTP_%2B_WebSocket-365aa2" alt="HTTP and WebSocket API" height="20"></a>
  <a href="docs/api.md#health-and-metrics"><img src="https://img.shields.io/badge/metrics-Prometheus-365aa2?logo=prometheus&amp;logoColor=white" alt="Prometheus metrics" height="20"></a>
  <a href="docs/drbg-construction.md"><img src="https://img.shields.io/badge/DRBG-AES--256--CTR_%7C_ChaCha20-365aa2" alt="Selectable DRBG stream backends: AES-256-CTR and ChaCha20" height="20"></a>
  <a href="docs/benchmarks.md"><img src="https://img.shields.io/badge/benchmarks-results-326b4c" alt="Benchmark results and methods" height="20"></a>
  <br>
  <a href="https://fantuz.github.io/entropy-service/"><img src="https://img.shields.io/website?url=https%3A%2F%2Ffantuz.github.io%2Fentropy-service%2F&amp;label=website&amp;logo=github&amp;logoColor=white" alt="Project website" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/forks"><img src="https://img.shields.io/github/forks/fantuz/entropy-service?style=flat" alt="Forks" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/graphs/commit-activity"><img src="https://img.shields.io/github/commit-activity/m/fantuz/entropy-service" alt="Commit activity" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/pulls"><img src="https://img.shields.io/github/issues-pr/fantuz/entropy-service" alt="Open pull requests" height="20"></a>
  <a href="https://github.com/fantuz/entropy-service/discussions"><img src="https://img.shields.io/badge/discussions-community-507269" alt="Community discussions" height="20"></a>
  <a href=".github/dependabot.yml"><img src="https://img.shields.io/badge/Dependabot-weekly-025E8C?logo=dependabot&amp;logoColor=white" alt="Weekly Dependabot updates" height="20"></a>
</p>
<!-- project-badges:end -->

**Self-hosted random data — configurable entropy sources, high-throughput delivery, and interactive exploration.**

Software Architecture, Build Pipelines and Security Audit by Massimiliano Fantuzzi. [MIT License](LICENSE).

Entropy Service is a Go server and command-line client for generating, distributing, and inspecting pseudorandom data from a cryptographic deterministic random bit generator (DRBG). It supports hardware or operating-system seed sources; ChaCha20 and AES-256-CTR backends; bounded HTTP and WebSocket delivery; and a browser-based showcase for experiments and diagnostics.

Explore four live server responses in the [browser gallery](docs/browser-ui.md#endpoint-gallery), or follow a byte stream across the [client terminal dashboard](docs/client-terminal.md#preview-and-validation). Screenshots of both, the desktop GUIs and the browser interface are under [Project background and screenshots](#project-background-and-screenshots).

<p align="center">
  <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_linux_amd64.tar.gz"><img src="https://img.shields.io/badge/Download%20for%20Linux-x86--64%20(amd64)%20TAR.GZ-2e7d32?style=for-the-badge&amp;logo=linux&amp;logoColor=white" alt="Download for Linux — x86-64 (amd64) (tar.gz)" height="28"></a>
</p>

<p align="center">
  <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_linux_arm64.tar.gz"><img src="https://img.shields.io/badge/Download%20for%20Linux-ARM64%20TAR.GZ-2e7d32?style=for-the-badge&amp;logo=linux&amp;logoColor=white" alt="Download for Linux — ARM64 (tar.gz)" height="28"></a>
</p>

<p align="center">
  <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_linux_armv7.tar.gz"><img src="https://img.shields.io/badge/Download%20for%20Linux-ARMv7%20TAR.GZ-2e7d32?style=for-the-badge&amp;logo=linux&amp;logoColor=white" alt="Download for Linux — ARMv7 (tar.gz)" height="28"></a>
</p>

<p align="center">
  <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_windows_amd64.zip"><img src="https://img.shields.io/badge/Download%20for%20Windows-64--bit%20portable%20ZIP-0078D4?style=for-the-badge" alt="Download for Windows — x86-64 (amd64) (zip)" height="28"></a>
</p>

<p align="center">
  <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_darwin_amd64.tar.gz"><img src="https://img.shields.io/badge/Download%20for%20macOS-Intel%20TAR.GZ-507269?style=for-the-badge&amp;logo=apple&amp;logoColor=white" alt="Download for macOS — Intel (amd64) (tar.gz)" height="28"></a>
</p>

<p align="center">
  <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_darwin_arm64.tar.gz"><img src="https://img.shields.io/badge/Download%20for%20macOS-Apple%20Silicon%20TAR.GZ-507269?style=for-the-badge&amp;logo=apple&amp;logoColor=white" alt="Download for macOS — Apple Silicon (arm64) (tar.gz)" height="28"></a>
</p>

Each native archive contains both `entropy-server` and `entropy-client`.
From v2.9.3, it also contains the [desktop GUI launcher](docs/desktop-gui.md#portable-archives). On Windows, the separate [bundled GUI installer](docs/windows-gui-installer.md#install-and-use) includes its own Python/GTK runtime; the portable ZIP does not.
[Linux DEB / RPM packages](https://github.com/fantuz/entropy-service/releases/latest) · [SHA-256 checksums](https://github.com/fantuz/entropy-service/releases/latest/download/checksums.txt) · [Windows installation choices](docs/windows.md#choose-a-windows-download) · [macOS Finder apps, Homebrew and CLI setup](docs/macos.md).
The buttons track the latest stable release automatically.

**On macOS**, the Intel and Apple Silicon buttons above download the command-line
tools. For **Entropy Server.app** and **Entropy Client.app**, choose the
[disk image or Finder ZIP](docs/macos.md#finder-apps) for your Mac.
From [v2.16.1](docs/releases/v2.16.1.md#downloads), both apps run a
[native local monitor](docs/macos.md#native-local-monitor) on macOS 15 or
later without Homebrew, GTK, Python or Go. From
[v2.17.0](docs/releases/v2.17.0.md#downloads) the native windows also offer
[every command-line option](docs/macos.md#native-options),
[server activity, a waterfall and HTTPS setup](docs/macos.md#server-activity-waterfall-and-guided-https).
From [v2.18.0](docs/releases/v2.18.0.md#downloads) the apps are Swift only
and need macOS 15 or later. v2.17.0 is the last release with
[GTK mode](docs/macos.md#gtk-mode-through-v2170) for macOS 12–14.
Starting with v2.15.1, stable releases require Developer ID signing and
Apple notarization for both command-line tools and both Finder apps.
See [how to verify a macOS release](docs/macos.md#verify-a-macos-release).

**From photons to bytes** describes the project's hardware-origin story: an ID Quantique Quantis PCI card inspired the first demonstration. The same architecture can also be seeded from the operating system CSPRNG. DRBG output is generated from seed material, **not a claim that each output byte is an independent hardware-entropy measurement**.

- **Integrate:** request binary samples over HTTP or maintain a WebSocket stream for development and test applications.
- **Experiment:** inspect byte statistics, live stream previews, words, images, colours, QR codes, and synthesized sounds.
- **Operate:** monitor readiness, reseeding, traffic and resource admission through JSON and Prometheus metrics.

The CLI and GTK desktop interfaces support **Linux, Windows x64 and macOS
Intel/Apple Silicon**. Client capability discovery checks server limits before
acquisition; the performance view separates requested, effective and received
rates. Optional [adaptive HTTP pull](docs/client-capabilities-performance.md)
adjusts scheduling without changing sample size or statistical thresholds.
The web interface offers [14 UI languages](docs/web-interface-languages.md),
including regional Portuguese, Japanese and Arabic, and three graph palettes.
Windows setup can install only the web translations you select; random-word
dictionaries remain fully available.
[LAB platform support](docs/lab-platforms.md) distinguishes shared browser/network
tools from browser permissions, FFmpeg and OS-specific devices.

`entropy-server` serves the APIs and embedded browser pages. `entropy-client` consumes binary HTTP/WebSocket APIs and provides terminal monitoring with bounded analysis.

The client's opt-in [`-writeout`](docs/client-writeout.md) mixes received bytes
into Linux's random pool without entropy credit. It is normally unnecessary;
it does not establish stronger randomness or replace OS boot seeding.
For practical capture and remote consumers, [raw exports](docs/client-output.md)
support private files and exact byte limits on all three desktop platforms.
Linux and macOS support stdout and SSH pipes. Linux also supports selected devices.

[Quick start](#quick-start) · [Screenshots](#project-background-and-screenshots) · [Use cases](#use-cases) · [Architecture](#architecture) · [Configuration](#configuration) · [API reference](#api-reference) · [Performance](#performance) · [Statistical tests](#statistical-tests) · [Development](#development) · [Security](SECURITY.md) · [Full reference](docs/README.md)

## Quick start

Use **Go 1.26.12 or newer**, Git and Make. Linux is the primary deployment target.
Hardware sources need appropriate OS support, binding and permissions; PCI
kernel drivers and native USB transports have different requirements.

An optional [Windows x64 port](docs/windows.md) builds both executables from the
same source tree, using the native OS RNG, standard sockets, adaptive VT-console
visualizations and file exports. Monochrome is the Windows default; colors are
opt-in on a compatible console. Linux remains the primary
deployment target.

An experimental [Quantis PCI Windows adapter](docs/quantis.md) also supports
explicit hardware selection with an installed legacy driver. No driver is bundled;
physical-card validation remains outstanding.

Use [`entropy-server hardware list` and `hardware probe`](docs/hardware-probe.md)
to inspect known devices and test an explicit source without starting the server.
The [hardware qualification matrix](docs/hardware-qualification.md) separates
builds, simulated I/O and physical records, with a template for reproducible results.

Experimental [Quantis USB seeding](docs/quantis-usb.md) uses native WinUSB on
Windows x64 and usbfs on released Linux targets, without CGO or a vendor DLL.
Experimental [ChaosKey cooked seeding](docs/chaoskey.md) reuses those native I/O
mechanics with its own hardware-noise TRNG identity/protocol checks; raw/flash
endpoints are excluded from seeding. A separate
[`hardware capture` command](docs/chaoskey.md#diagnostic-capture-cooked-by-default-raw-on-demand)
can save bounded cooked samples by default or raw `0x86` samples explicitly for diagnostics.

```sh
git clone https://github.com/fantuz/entropy-service.git
cd entropy-service
make build

# Local demonstration using the OS CSPRNG; no QRNG or TLS certificates needed.
./bin/entropy-server -device=/dev/urandom -enable-https=false \
  -http=127.0.0.1:8080 -private-http=127.0.0.1:6061
```

**Start in your browser:** open **http://127.0.0.1:8080/** (or your configured
public HTTP/HTTPS base URL). The embedded homepage presents interactive
demonstrations, HTTP APIs, WebSocket routes, health endpoints and optional
legacy shortcuts in a three-column layout. Prometheus metrics are on the
private loopback listener at **http://127.0.0.1:6061/metrics** by default. The
homepage hides internal JavaScript files from navigation without denying access
to those required assets.

Prefer containers? The [GHCR container guide](docs/containers.md) covers offline OCI downloads and separate
server and CLI client images, Docker/Compose examples, TLS, exports and the
amd64/arm64/ARMv7 build and publication workflow.

Pull the current stable server and client (Docker selects the CPU architecture):

```sh
docker pull ghcr.io/fantuz/entropy-service:latest
docker pull ghcr.io/fantuz/entropy-client:latest
```

Browse the [server container](https://github.com/fantuz/entropy-service/pkgs/container/entropy-service)
and [client container](https://github.com/fantuz/entropy-service/pkgs/container/entropy-client)
versions. Pin `:v2.15.0` or an image digest for controlled deployments. The `:edge`
tag follows validated development builds. The container guide includes the one-time
existing-release publication, readiness probes, SBOMs and maintenance policy.

In another terminal, from the repository directory:

```sh
curl --fail http://127.0.0.1:8080/ready
curl --fail http://127.0.0.1:6061/metrics
curl --fail 'http://127.0.0.1:8080/v1/data/random?bytes=4096' -o sample.bin
wc -c sample.bin

# Repeated HTTP requests, 64 KiB per response.
./bin/entropy-client -mode=pull -url=http://127.0.0.1:8080/v1/data/random -slice=65536 -refresh=100ms

# Optionally add the server's explicit private Prometheus endpoint; it is never guessed.
./bin/entropy-client -mode=pull -url=http://127.0.0.1:8080/v1/data/random \
  -metrics-url=http://127.0.0.1:6061/metrics -slice=65536 -refresh=100ms

# Alternatively, one WebSocket connection delivering 64 KiB per message.
./bin/entropy-client -mode=stream -wsurl=ws://127.0.0.1:8080/stream -slice=65536 -refresh=100ms

# Optional terminal waterfall of recent analysed sample prefixes.
./bin/entropy-client -mode=stream -waterfall -waterfall-mode=byte -color=auto

# A repeatable 60-second measurement with a custom Shannon threshold and JSONL.
./bin/entropy-client -mode=stream -slice=1048576 -refresh=50ms \
  -headless -duration=60s -shannon-threshold=7.99 -report=run-60s.jsonl
```

For a remote metrics route, use HTTPS plus a firewall, VPN or access-controlled
network path. `-metrics-ca-file=/path/to/public-ca.pem` adds a public CA
certificate or self-signed public certificate to the in-process system trust
pool for that HTTPS metrics endpoint only; it never disables certificate or
hostname verification.
The metrics poller does not support Basic/Bearer authorization, credentials
embedded in URLs or client-certificate authentication.
See [client metrics and trust](docs/client-capabilities-performance.md#optional-server-prometheus-observation).

The monitor retains the raw Shannon estimate in bits/byte and shows one
**Shannon assessment**, using your threshold for `OK`/`WARN`. It is not a
weighted score or a cryptographic certification. See [timed client experiments
and JSONL reports](docs/client-experiments.md) for interpretation, comparisons
and longer runs. Report files must be new; choose a different name for each run.

The optional [client waterfall](docs/configuration.md#terminal-waterfall-and-colors)
maps bytes to hues, RGB triplets or grayscale, with bounded history and
terminal sizing. Linux and macOS read the terminal dimensions on redraw and
detect color depth with `-color=auto`. Windows uses the visible VT console
viewport and defaults to monochrome. Automatic color leaves redirected
stdout unstyled.

Large interactive terminals use the [adaptive full layout](docs/client-terminal.md)
with adjacent panels and wider histories. `-layout=compact` keeps stacked
output; `-layout=full -waterfall` requests the larger dashboard explicitly.

An optional [GTK desktop GUI](docs/desktop-gui.md) for Linux, Windows and macOS
edits common startup options, starts and stops its own server/client processes,
and displays live server health or a client waterfall with fullscreen mode.
Both windows offer a System, Light or Dark [appearance](docs/desktop-gui.md#appearance).
Open the server GUI without startup arguments to monitor a running local
instance on the default ports. Use **Connect** for a custom URL or **Start**
to launch a server with the settings in **Options**. [Live server health](docs/desktop-gui.md#live-server-health)
On Linux the server GUI starts with `/dev/urandom` as its seed source.
Use **Options** to select a hardware device or set up HTTPS for a first
local run. [Desktop HTTPS setup](docs/desktop-gui.md#set-up-local-https)
Linux DEB and RPM packages from v2.9.3 provide `entropy-server-gui` and
`entropy-client-gui`. See the [Linux GUI setup](docs/desktop-gui.md#linux-setup)
for dependencies and the source launcher for older releases. Portable archives
use the host's GTK runtime for this interface. On macOS, use the [Finder apps](docs/macos.md#finder-apps)
for the native windows; the [Homebrew formula](docs/macos.md#homebrew-installation) installs the command-line tools.
The [Windows GUI installer](docs/windows-gui-installer.md) bundles its private runtime.
Repository installer builds also offer an explicit, default-off Windows server
service through administrative all-users setup; desktop-only setup remains per-user.
See the [terminal captures](#server-gallery-and-terminal-client) and the
[running server and client screenshots](#desktop-guis).

### WebSocket examples with curl

With a curl build that supports the `ws://` protocol, you can pipe **8 MiB
WebSocket payloads** directly into `rngtest`, without first writing a file:

```sh
# Requires curl with WS support, bc and rngtest (from rng-tools).
curl --no-buffer -N "ws://127.0.0.1:8080/stream?bytes=$(echo 1024*1024*8 | bc)&refresh=500" --output - | rngtest --pipe >/dev/null
```

`rngtest` prints its statistical results to stderr; the redirected stdout
contains only its passed-through blocks and is discarded. Stop the ongoing
stream with Ctrl+C. This is a **statistical screening test**, not proof of
unpredictability, validated entropy quality or cryptographic certification.
Check `curl --version` for WS in the supported protocols; WebSocket support
became non-experimental in curl 8.11.0 but can be disabled in a particular
build. For curl documentation, see
[WebSocket support](https://curl.se/docs/websocket.html).

To inspect a WebSocket handshake on builds without native WS support, curl
can instead request an HTTP/1.1 upgrade and capture the resulting **raw
WebSocket frames**:

```sh
curl --http1.1 --no-buffer --max-time 3 \
  -H 'Connection: Upgrade' \
  -H 'Upgrade: websocket' \
  -H 'Sec-WebSocket-Version: 13' \
  -H "Sec-WebSocket-Key: $(openssl rand -base64 16)" \
  'http://127.0.0.1:8080/stream?bytes=4096&refresh=500' \
  --output stream.ws --write-out 'HTTP status: %{http_code}\n'
```

A successful upgrade reports HTTP `101`. Since the stream is continuous,
the 3-second timeout deliberately terminates capture (curl exit code 28).
Unlike native `ws://` retrieval, `stream.ws` includes WebSocket **frame
headers** and is **not** directly suitable for piping to `rngtest`. Use
`entropy-client` or a WS-aware client for decoded message payloads. For remote
connections, prefer authenticated `wss://` behind an appropriate TLS boundary.

Stop a running client or server with Ctrl+C. The homepage links to the canonical [byte preview](http://127.0.0.1:8080/api-bytes.html?bytes=4096&refresh=1000), [colours](http://127.0.0.1:8080/api-colors.html), [words](http://127.0.0.1:8080/api-words.html?words=8&refresh=1000), [harmonic sound](http://127.0.0.1:8080/api-sound.html), [file analysis](http://127.0.0.1:8080/api-upload.html) and [live stream-analysis](http://127.0.0.1:8080/api-stream.html?bytes=4096&refresh=500) pages.

Build the **whole command packages**, not individual `.go` files: each binary now spans several source files. Without Make, use `go build -o ./bin/entropy-server ./cmd/entropy-server` and the corresponding `./cmd/entropy-client` command.

### Hardware and TLS

Require your hardware source explicitly when silent fallback would be inappropriate:

```sh
./bin/entropy-server -device=/dev/qrandom0 -require-device=true -enable-https=false -http=127.0.0.1:8080
```

An unavailable optional Linux device path can fall back to the OS CSPRNG;
`quantis-pci:N`, `quantis-usb:N` and `chaoskey-usb:N` selectors always require the requested
hardware. `/dev/qrandom0` reads through the Quantis driver, whereas
`/dev/urandom` is Linux's mixed CSPRNG. Installing a Quantis PCI driver alone
does not feed that OS pool. Direct hardware seeding also requires working
nonblocking reads and polling/deadlines; compiling a driver is only one check.
See [hardware driver compatibility and source layers](docs/hardware-drivers.md)
for official packages, a pinned modern-kernel source backup, validation steps
and the experimental cooked-only ChaosKey USB path.

For safekeeping, [download the pinned community legacy PCI driver sources](https://codeload.github.com/tcdent/quantis-pci/tar.gz/00fffc49306d748b34a95c14769b30908ef5985f).
This is a source archive to build for your kernel; the guide records its
compile-only Linux 6.12 check and the remaining direct-seeding requirements.

Accepting a device path does not establish the quality of its output; the
hardware, driver and source assessment remain part of your deployment.

The standalone binary enables HTTPS by default and expects deployment-specific `cert.pem` and `key.pem`. No TLS identity is bundled. The old public demonstration key has been removed and is rejected by the TLS loader; replace it if you used an earlier checkout. For local testing, generate a unique, short-lived identity first:

```sh
mkdir -m 700 ./tls
./bin/entropy-server generate-cert -cert-file=./tls/cert.pem -key-file=./tls/key.pem
./bin/entropy-server -device=/dev/urandom -http=127.0.0.1:8080 -https=127.0.0.1:8443 \
  -cert-file=./tls/cert.pem -key-file=./tls/key.pem
# In another terminal: trust this certificate explicitly for local testing.
curl --cacert ./tls/cert.pem https://localhost:8443/live
```

For public deployments, use your organization's CA/ACME certificate lifecycle. To serve HTTP on port 8080 and TLS 1.3 on port 8443 with an existing certificate chain and matching private key:

```sh
./bin/entropy-server -device=/dev/urandom -cert-file=/absolute/path/cert.pem -key-file=/absolute/path/key.pem
```

See [certificate generation, startup provisioning and migration](docs/tls-certificates.md) and [SECURITY.md](SECURITY.md). Missing or invalid TLS files fail startup; certificates are never silently generated or replaced.

The [Certificate tools page](docs/certificate-bootstrap-design.md) at `/api-certificates.html` creates self-signed P-256 server certificates for local services, LAB peers and TLS client tests. It combines server bytes with independent browser randomness, keeps private keys in the browser and offers separate PEM downloads. Use trusted HTTPS or localhost; self-signed output requires explicit client trust and is never installed automatically.

Use `https://` and `wss://` for remote consumers. Configure authentication and access controls at the deployment boundary: the service has no built-in client authentication. The WebSocket upgrader uses Gorilla's default same-host browser origin policy; requests without an `Origin` header may still be admitted. Origin validation is not authentication. HTTP/2 is not enabled in the current listener setup.

To remember byte/word preferences and word language in a browser or a client's cookie jar, add
`-cookie=true` and use the HTTPS API URLs. Preference cookies are always
`Secure`, `HttpOnly` and `SameSite=Lax`; cookies remain disabled by default.
See [cookie policy and a curl example](docs/configuration.md#preference-cookies).

### Install Linux packages

The [Releases](https://github.com/fantuz/entropy-service/releases) page provides archives and `.deb`/`.rpm` packages for Linux amd64, armv7 and arm64. Download the package matching your system, then install that file:

```sh
# Debian / Ubuntu; keep only the intended package in the current directory.
sudo apt install ./entropy-service_*.deb

# RPM-based systems.
sudo rpm -Uvh ./entropy-service_*.rpm

sudo systemctl status entropy-server
sudo journalctl -u entropy-server -f
```

Packages install both binaries in `/usr/bin` and an **opt-in**, loopback-only
systemd unit. Package installation no longer enables or starts the daemon.
The service uses a restricted, unprivileged systemd identity, explicitly
requires `/dev/urandom`, binds public HTTP to `127.0.0.1:8080` and private
operational HTTP to `127.0.0.1:6061`, keeps LAB routes disabled, and disables
HTTPS. Inspect before activation:

```sh
sudo systemctl cat entropy-server
sudo systemctl enable --now entropy-server
curl --fail http://127.0.0.1:8080/live
curl --fail http://127.0.0.1:6061/metrics
```

**Upgrades of existing installations** preserve current enablement and running
state. Review device access, drop-ins and externally reachable listeners before
an explicit restart. Hardware QRNGs require opt-in device/group permissions
and a systemd `DeviceAllow` override; changing the executable flags alone
will not grant access. See [packaged service and migration instructions](docs/packaged-service.md).
The package does not change device ownership, create Unix users or modify
udev rules. Browser assets are embedded in the binary.


## Use cases

| Scenario | How Entropy Service helps | Boundary to keep in mind |
| --- | --- | --- |
| **Develop and test random-data consumers** | Retrieve bounded binary samples through HTTP or binary WebSocket streams. | Remotely delivered bytes depend on the server, its configuration and transport. |
| **Measure streaming and concurrency** | Adjust payload sizes and intervals; compare DRBG backends and client reception rates. | Requested throughput is not a measured guarantee; benchmark each environment. |
| **Explore entropy-source integration** | Seed a shared root DRBG from a supported device or the OS CSPRNG. | DRBG output is expanded from seeds, not continuous fresh physical entropy. |
| **Teach and explore statistical properties** | Visualize histograms, bit balance, entropy estimates, mosaics and FFT previews. | Statistical diagnostics do not prove unpredictability or certify cryptography. |
| **Prototype operational integrations** | Use liveness, readiness, metrics and resource budgets to monitor the service. | Access controls and secret-management policy belong to the deployment. |
| **Create interactive demonstrations** | Generate words, colours, images, QR codes and short harmonic sound clips. | These are demonstrations, not certified security or key-management products. |

For a quick tour, start the server and **open its base URL in a browser**. The curated homepage lists supported HTTP APIs, live WebSocket demonstrations and operational endpoints without exposing internal JavaScript files in its navigation.

## Configuration

The server supports configurable seed sources, DRBG backends, timing and resource budgets. The client controls reception, analysis and terminal redraw rates separately. Server flags ending in `-ms` take integer milliseconds. The server's `-source-timeout` and client pacing flags accept Go durations such as `3s` and `50ms`.

Typical server options: `-device=/dev/urandom`, `-enable-https=false`,
`-http=127.0.0.1:8080` and `-private-http=127.0.0.1:6061`; select
`-drbg=chacha20` to override AES-256-CTR on non-ARM/non-RISC-V builds (ARM and
RISC-V default to ChaCha20). Use `-require-device=true` when physical-source
availability is mandatory.

Public HTTP and HTTPS share generation/UI routes and a total connection budget
of 512 by default. Private HTTP is a public-route superset that adds metrics and
enabled LAB routes, with its own default ceiling of 64; optional debug HTTP has
a ceiling of 8. `-trusted-hosts` admits exact deployment DNS aliases on every
listener in addition to literal IPs and localhost. LAB routes are opt-in with
`-enable-lab=true`. Setting `-private-http=` explicitly restores the legacy
combined mode, placing metrics and enabled LAB routes back on public HTTP/HTTPS.

**[Complete server and client flags, defaults, and examples](docs/configuration.md)**

For local research, an optional original Go implementation of the published
Barzakh-521 scalar construction is available with the
`experimental_barzakh` build tag and `-drbg=barzakh-521-experimental`.
It uses variable-time arithmetic and is unsuitable for secrets; see
[experimental build instructions, provenance and patent limitations](docs/experimental-barzakh.md).

For CPU experiments, native x64 builds also support
`-drbg=rdrand-experimental`: direct RDRAND output with bounded instruction
retries, no software fallback and a shared failure latch. External seeds do not
condition these bytes. See [CPU backend boundaries, examples and measured
performance](docs/experimental-rdrand.md). Existing defaults are unchanged.

## Architecture

```mermaid
flowchart TD
    S["Configured device or OS CSPRNG"] --> I["Startup reads and one reseed loop"]
    C["Optional CPU seed mixing"] -.-> I
    I --> P["Serving root DRBG"]
    P --> M["Serving health and private metrics"]
    P --> G["Private request or connection generators"]
    G --> B["HTTP and WebSocket consumers"]
```

In the default software mode, the service creates **one root DRBG**, seeded from a full 64-byte startup read and refreshed by one reseed loop. This root serves all generation endpoints and seeds their private generators. The former reference root, background producer, software ring buffer and experimental generator-pool path are no longer active.

Every generated HTTP response creates a private generator for that request: `/v1/data/random`, `/v1/data/test`, images, QR codes, sound and word outputs. Each entropy WebSocket creates its own generator lazily on the first output read, then refreshes it after a parent reseed or before exceeding the 256 GiB per-key output limit. Child seeds come from the serving DRBG; they are not additional hardware reads. No response body is a segment of the root's own stream.

This lets independent consumers use multiple CPU cores without holding one shared lock for their output. A private generator takes the root's mutex only to derive its 64-byte seed. For every 64 KiB it generates, it checks the root's serving decision (seed freshness, failure, shutdown) from a published snapshot, without a lock. A reseed or a failure update therefore waits for at most one seed derivation, never for a client's bulk read, and a read in progress stops at its next 64 KiB chunk when the root denies generation. Each individual generator serialises its own reads. AES acceleration, message size, encoding, TLS, network capacity and client work determine actual scaling.

Fresh entropy is read before taking the root generator's reseed lock. At the default settings, periodic reads nominally request `256 bytes / 15 s ≈ 17.1 bytes/s`, in addition to startup/validation reads. This is seed-source demand, not the service's output throughput or a claim about measured physical entropy.

### Security and source boundaries

The [internal architecture and assurance review](docs/architecture-review.md)
and [threat model](docs/security-boundaries.md) describe source failure,
reseed freshness, private generators, TLS, resource budgets and deployment
isolation. Independent review of the cryptographic construction remains open.


AES-256-CTR (default on non-ARM/non-RISC-V) and ChaCha20 (default on ARM/RISC-V) are selectable stream backends inside the project's own SHA-512-based seed/reseed construction. This is **not an implementation of NIST CTR_DRBG**, and the project makes no FIPS-validation or independent security-audit claim.

The suite can support laboratory work, application prototyping and integration experiments. It is not an HSM, key-management system, OpenSSL provider or certified entropy source. Remote randomness also introduces trust in the server and transport; keep private keys and sensitive seed material out of public diagnostic pages and logs.

Source failures are visible through readiness and reseed metrics. By default, `-on-reseed-failure=stop` pauses serving-root generation immediately on a recorded reseed failure or when the seed exceeds `-max-reseed-age`. New requests return 503 and existing streams stop; `/live` and diagnostics remain available. A successful reseed restores admission. Explicit `-on-reseed-failure=continue` retains the earlier behavior while readiness still degrades. See [policy, reasoning, client behavior and upgrade guidance](docs/reseed-failure-policy.md).

## API reference

The homepage at `/` is the interactive entry point. Common API routes include:

| Route | Purpose |
| --- | --- |
| `GET /v1/data/random?bytes=4096` | Bounded raw binary sample from a private request DRBG. |
| `WS /stream?bytes=4096&refresh=500` | Continuous raw binary frames. |
| `WS /bytes` / `WS /colors` / `WS /words` | Framed bytes, colour/hash, or word streams. |
| `POST /files` | JSON statistics about an uploaded binary file. |
| `GET /v1/capabilities` | Discover configured acquisition limits and supported transports. |
| `GET /ready` | Seed readiness; available on public and private listeners. |
| `GET /metrics` | Prometheus metrics; private HTTP only by default (`127.0.0.1:6061`). |

The stream and upload labs share analysis windows up to 1 MiB, FFTs up to 65,536 points, labelled plots, paused byte inspection, optional bit-position rates and a historical colour waterfall, with desktop/mobile layouts. The [file workspace](docs/browser-ui.md#shared-file-analysis-workspace) adds bounded local seeking/playback while preserving server upload analysis and full-file SHA-256. See [controls and mathematics](docs/browser-ui.md#stream-analysis-shared-window-and-controls). Normal shutdown prints a [served-traffic executive summary](docs/operations.md#shutdown-executive-summary).

Random-word endpoints offer 18 dictionary choices across 17 languages through `lang=CODE`, including Russian, Afrikaans, Turkish, Tamil, Nepali, Arabic and both Chinese scripts; English remains the default. The browser offers a language selector, remembered when `-cookie=true`. See [dictionary sources, selection space and examples](docs/word-languages.md).

Interactive demonstrations live at `/api-bytes.html`, `/api-stream.html`,
`/api-words.html`, `/api-colors.html`, `/api-sound.html`, `/api-upload.html`,
`/api-sources.html`, `/api-socket.html` and `/api-randomness.html` (English).
The [browser page reference](docs/api.md#browser-pages) also covers
`/api-gallery.html`, `/api-status.html` and `/api-certificates.html`.
Browser-only LAB tools remain available, but server-side
`/lab/*` catalog/bridge routes require `-enable-lab=true` and are private-only
by default.

**[Complete HTTP/WebSocket endpoint, parameter and format reference](docs/api.md)**

## Stability and resource limits

Binary HTTP/WebSocket samples are capped at **32 MiB** by default. HTTP and
WebSocket requests have independent concurrency/memory-admission budgets;
memory reservations are conservative estimates, **not guarantees about RSS**.
Separate total TCP ceilings apply before HTTP parsing: 512 shared by public
HTTP/HTTPS, 64 private and 8 debug by default. They are not per-IP quotas and do
not include the kernel accept backlog. Errors, source freshness, reseeding and
connection-budget pressure are observable through the service.

**[Detailed limits, rejection behavior, and operational notes](docs/operations.md)** · [Security model](SECURITY.md)

## Performance

The README records *author-reported* loopback HTTP results of **10,566 requests/s at 256 KiB** and **3,659 requests/s at 1 MiB** on an AMD Ryzen 5 3500U (short `wrk` runs). The corresponding original `wrk` transfer labels are `2.58GB` and `3.57GB` per second. These numbers describe local delivery of DRBG-generated output; they do **not** measure physical entropy production, a remote network link, or universal sustained throughput.

The repository also includes separate encoding benchmarks; their CPU and allocation figures are not whole-system throughput. The tested server revision, backend, seed source and Go runtime were not all recorded for the historical `wrk` results.

**[Full measurement tables, raw logs, commands and reproducibility checklist](docs/benchmarks.md)**

## Statistical tests

The project documents `rngtest` and Dieharder workflows for screening generated bytes. A favorable statistical-test result does **not** establish cryptographic unpredictability, prove entropy-source quality, or provide certification. Test the served DRBG output and the raw source independently when comparing them.

**[Commands, interpretation and limitations](docs/statistical-tests.md)**

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for the full contribution workflow, race-test prerequisites, benchmark evidence and pull-request guidance.

| Command | Action |
| --- | --- |
| `make build` | Build both command packages into `./bin`. |
| `make build-server` | Build the server. |
| `make build-client` | Build the client. |
| `make test` | Run `go test ./...`. |
| `make test-race` | Race-test all Go packages, including server and client. |
| `make coverage` | Run all Go tests with cross-package instrumentation; write a profile, summary and HTML report under `./coverage`. |
| `make lint` | Run golangci-lint. |
| `make fmt` | Run the configured golangci-lint formatters. |
| `make release-snapshot` | Build local GoReleaser snapshot artifacts in `./dist`. |
| `make clean` | Remove generated `./bin`, `./dist` and `./coverage` output. |

Formatting/linting require [golangci-lint](https://golangci-lint.run/); packaging requires [GoReleaser](https://goreleaser.com/install/). CI currently uses golangci-lint 2.12.2. For local release preparation, also run:

```sh
go test -race -count=1 ./...
```

Race tests require a supported platform and a C toolchain with cgo enabled. Packaged release binaries are built with `CGO_ENABLED=0`; that does not prevent testing the source with the race detector separately.

The tracked tests cover DRBG backends/reads, reseed failures, private streams, validation, budgets, shutdown/cancellation, sound, file analysis, logging and client timing/metrics. Passing statistical checks is not a substitute for cryptographic review.

Build CI collects Go statement coverage, race-tests **all Go packages**, checks
the pure-Go DRBG/CPU-random fallback, runs vet/lint, verifies module tidiness
and checksums, checks reachable vulnerabilities, tests browser scripts and
builds a GoReleaser snapshot. Successful build runs expose coverage in their
job summary and a downloadable `go-coverage` artifact retained for 14 days.
Every PR reports build and browser checks. PRs changing only regular
`README.md` or `docs/**/*.md` files use a documentation validation path;
all other changes run the complete suites. Fuzz, race, terminal and archive
jobs run independently so native Windows ZIP testing can start as soon as
the archive is ready. The release workflow runs the full checks against the
tagged commit before publishing. See [CI execution and caching](docs/ci.md).

See [Go conventions, module policy and coverage review](docs/go-quality.md)
for the measured baseline, remaining test gaps and badge meanings. Hardware
qualification and manual checks with actual devices, browsers and desktops remain
separate from statement coverage. Native Windows/macOS CLI and GTK tests, both
browser engines and [endurance/fault scenarios](docs/endurance-tests.md) run in CI;
the [hardware matrix](docs/hardware-qualification.md) records physical evidence.

The [experimental source/socket labs](docs/source-labs.md) add browser generators/media, RTSP/ONVIF cameras, optional previews, metering/comparisons, binary downloads and registered peer/self/device connections. An assisted configurator prepares source registries; web-page sources support bounded body prefixes and random URL pools.

## Further reading

[Technical reference](docs/README.md) · [Security policy](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Benchmarks and reproduction](docs/benchmarks.md)

## Roadmap

Release CI already validates package metadata, service startup, responsive
browser layouts and short Linux and Windows fault scenarios. The
[assurance review](docs/architecture-review.md) identifies the remaining work.

- Exercise physical mobile browsers, network interruptions and reconnects. Compare resource use across longer [endurance runs](docs/endurance-tests.md).
- Collect [hardware records](docs/hardware-qualification.md) for throughput, deadlines, cancellation and disconnects. Track [ARMEB/OpenWrt](https://github.com/fantuz/entropy-service/issues/165) separately. Assess source health and min-entropy independently of read success.
- Obtain an independent review of the [generator construction](docs/drbg-construction.md).
- Continue word-endpoint profiling and assess buffer reuse only where allocation measurements justify it. Word dictionaries are now embedded with pinned provenance; see [word languages](docs/word-languages.md).
- Extend deployment guidance for authentication, per-client quotas, browser origins and hardware permissions beyond the [packaged service's restricted defaults](docs/packaged-service.md).
- Evaluate integrations separately: FUSE/CUSE byte devices and an OpenSSL provider need distinct designs. FUSE alone does not implement `openssl rand -engine entropyctl`. HSM/blockchain integrations, GPU generation and production/demo build profiles are not implemented.

## Project background and screenshots

### Server gallery and terminal client

The server's [browser gallery](docs/browser-ui.md#endpoint-gallery) shows four
live responses on one page. In a wide terminal the client's
[adaptive full layout](docs/client-terminal.md) places sample statistics,
history graphs and the waterfall side by side.

| Server — HTTP endpoint gallery | Client — wide terminal dashboard |
| --- | --- |
| [![Live HTTP gallery showing an RGB mosaic, bit-count heatmap, QR code and eight words with their SHA-256 digest](docs/images/http-endpoint-gallery.webp)](docs/images/http-endpoint-gallery.webp) | [![Wide terminal dashboard with sample statistics, history graphs and a byte-hue waterfall showing a repeating test pattern](docs/images/client-fullscreen.png)](docs/images/client-fullscreen.png) |

The optional [client waterfall](docs/configuration.md#terminal-waterfall-and-colors)
in an 80-column, 32-row terminal:

![Entropy client with byte-hue waterfall](docs/images/client-waterfall.png)

### Desktop GUIs

The GTK interface supports Linux, Windows and macOS. These current Linux captures
show a GUI-launched server with live readiness, LAB and profiling controls, and
a client receiving HTTP samples with acquisition performance and a live waterfall.
The demonstration uses loopback networking and an operating-system seed source.

| Server — live health and startup controls | Client — live waterfall and acquisition performance |
| --- | --- |
| [![Entropy server GUI with live READY health, LAB controls and profiling startup option](docs/images/desktop-gui-server-controls.webp)](docs/images/desktop-gui-server-controls.webp) | [![Entropy client GUI with HTTP acquisition performance, Shannon assessment and byte-hue waterfall](docs/images/desktop-gui-client-performance.webp)](docs/images/desktop-gui-client-performance.webp) |

Select an image for the full-size view. The [desktop guide](docs/desktop-gui.md)
includes Linux and Windows launch instructions, the [macOS launcher](docs/macos.md), the Options editor and more
platform screenshots.

### Browser interface

In the [compact Randomness lab](https://fantuz.github.io/entropy-service/),
compare a repeating counter with Web Crypto. The counter has a flat histogram,
but the trace reveals the repetition. [Source Lab](docs/source-labs.md)
keeps separate histories for a camera and microphone.

| Counter and Web Crypto | Camera and microphone (synthetic Chromium inputs) |
| --- | --- |
| [![A flat counter histogram and repeating byte trace](docs/images/randomness-lab-counter.webp)](docs/images/randomness-lab-counter.webp) | [![Source Lab with separate Shannon histories for synthetic video and audio](docs/images/source-lab-media.webp)](docs/images/source-lab-media.webp) |

The same compact interface is available in light and dark. Use **Dark mode**
in the toolbar; the choice is remembered across pages. Plot labels follow the
theme while sample colors and statistics keep their meaning.

| Standard / light | Dark |
| --- | --- |
| ![Light interface](docs/images/interface-light.png) | ![Dark interface](docs/images/interface-dark.png) |

The browser LAB pages add interactive source comparisons and stream diagnostics:

| Source LAB — spectrum and sample history | Socket LAB — byte trace and histogram |
| --- | --- |
| [![Source LAB displaying the spectrum and RGB history of browser Web Crypto samples](docs/images/source-lab-live.webp)](docs/images/source-lab-live.webp) | [![Socket LAB displaying the byte trace and histogram of a live server WebSocket stream](docs/images/socket-lab-live.webp)](docs/images/socket-lab-live.webp) |

These captures use browser Web Crypto and server DRBG samples respectively.
Browser-only tools remain available without server LAB routes. Registered
server sources are opt-in with `-enable-lab=true` and, under the default split,
must use the private listener (normally
`http://127.0.0.1:6061/api-socket.html`). See the
[source and socket LAB guide](docs/source-labs.md) for source selection,
sampling controls and interpretation.

<details>
<summary>Earlier November 2026 interface</summary>

These screenshots show the earlier Matrix-inspired appearance; routes and
analysis controls remain available in the shared light/dark interface.

[![Homepage — curated API and demonstration navigation](docs/images/homepage-preview.webp)](docs/images/homepage.webp)

[![Stream analysis — histogram, bit balance, waveform and FFT](docs/images/stream-analysis-preview.webp)](docs/images/stream-analysis.webp)

</details>


The project began around a legacy Quantis PCI QRNG. Historical Linux output
supplied by the maintainer records `179a:0001`, `quantis_pci` driver **2.9**,
core version **`0x040a1201`** and **`/dev/qrandom0`**. EasyQuantis 20.2.3 also
recognized the card and reported approximately 4 Mbit/s with one module.
These are historical observations, rather than current-kernel qualification.

Massimiliano Fantuzzi's [18.x kernel patch notes](https://gist.github.com/fantuz/8deb4eeb6963645bfb9ccd2bbe9116a7)
and [20.x kernel patch notes](https://gist.github.com/fantuz/d45080e87e438ded307979b3402f9950)
record the Linux 5.x adaptation work. They need review before reuse on current
kernels, particularly MMIO caching, procfs handlers and readiness/deadline
support; see the [driver guide](docs/hardware-drivers.md). Hardware-driver
maintenance is separate from this Go suite, which can also use the OS CSPRNG.

<details>
<summary>Historical interface gallery (February–March 2026)</summary>

These historical screenshots illustrate removed page URLs and earlier layouts; follow the linked current `api-*.html` browser pages instead.

**Terminal client** — diagnostics in the terminal.

<img width="640" height="360" alt="Terminal entropy-client diagnostics" src="https://github.com/user-attachments/assets/72b2adf4-376c-405e-9460-13a34190ed9a" />

**Historical stream-analysis view** — pictured URL `/stream.html` (removed); current browser page: [`/api-stream.html`](cmd/entropy-server/web/api-stream.html) using WebSocket `/stream`.

<img width="640" height="360" alt="Historical stream-analysis interface" src="https://github.com/user-attachments/assets/de76d3b0-4916-4cdf-adb0-7ae5e08ce6ae" />

**Historical byte preview** — pictured URL `/bytes.html` (removed); current browser page: [`/api-bytes.html`](cmd/entropy-server/web/api-bytes.html), using WebSocket `/bytes`.

<img width="640" height="360" alt="Byte preview interface" src="https://github.com/user-attachments/assets/8d2d4846-5d3b-42e7-bad9-1081aa830177" />

**Historical words page** — pictured URL `/words.html` (now a compatibility redirect); current browser page: [`/api-words.html`](cmd/entropy-server/web/api-words.html), using WebSocket `/words`.

<img width="640" height="360" alt="Word generation interface" src="https://github.com/user-attachments/assets/b65895bc-2da6-4a3b-9d31-ec3431c08988" />

**Historical colour page** — pictured URL `/colors.html` (removed); current browser page: [`/api-colors.html`](cmd/entropy-server/web/api-colors.html), using WebSocket `/colors`.

<img width="640" height="360" alt="Colour display interface" src="https://github.com/user-attachments/assets/c305b5dc-314b-4cdf-b0c0-2cab6bb49e53" />

**Historical file-analysis page** — pictured URL `/upload.html` (removed); current browser page: [`/api-upload.html`](cmd/entropy-server/web/api-upload.html), using `POST /files`.

<img width="600" height="600" alt="File analysis interface" src="https://github.com/user-attachments/assets/3166ab74-4e09-400a-9325-92e10cbfc28e" />

**Metrics** — use `http://127.0.0.1:6061/metrics` for the default private
serving-root view.

<img width="647" height="755" alt="Historical metrics output" src="https://github.com/user-attachments/assets/cc4a0ba0-fec2-4d09-a6f9-1d08b581cc71" />

</details>

## License

[MIT](LICENSE) · Copyright © 2026 Massimiliano Fantuzzi HB9GUS.

Native macOS CLI support for Intel and Apple Silicon is available from
v2.6.0, and the native Finder apps from v2.16.1; see the [macOS guide](docs/macos.md).
