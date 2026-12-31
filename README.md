<h1 align="center">Entropy Service</h1>

<p align="center">
  <b>Self-hosted random data for development, testing and teaching.</b><br>
  A Go server and client that expand a hardware or operating-system seed through a DRBG,<br>
  deliver the bytes over HTTP and WebSocket, and let you look at them.
</p>

<p align="center">
  <a href="#get-it">Download</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/README.md">Guides</a> ·
  <a href="docs/api.md">API</a> ·
  <a href="docs/releases/">Release notes</a> ·
  <a href="https://fantuz.github.io/entropy-service/">Website</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  <a href="https://fantuz.github.io/entropy-service/"><img src="https://img.shields.io/badge/Try_it-in_your_browser-2457C5?style=for-the-badge" alt="Try the Randomness lab in your browser"></a>
  <a href="#get-it"><img src="https://img.shields.io/badge/Download-Linux_%C2%B7_Windows_%C2%B7_macOS-2e7d32?style=for-the-badge&amp;logo=github" alt="Download for Linux, Windows or macOS"></a>
  <a href="docs/README.md"><img src="https://img.shields.io/badge/Read-the_guides-3F4551?style=for-the-badge" alt="Read the guides"></a>
</p>

<!-- project-badges:start -->
<!-- Published release availability is shown by the version badge.
     Tag publication and manual recovery have separate trusted workflows. -->
| What | State |
| --- | --- |
| **Checks** | <a href="https://github.com/fantuz/entropy-service/actions/workflows/build.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/build.yml/badge.svg?branch=main" alt="Tests and packages" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/github-code-scanning/codeql?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/github-code-scanning/codeql/badge.svg?branch=main" alt="CodeQL" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/swift-codeql.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/swift-codeql.yml/badge.svg?branch=main" alt="Swift CodeQL analysis on main" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/browser-ui.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/browser-ui.yml/badge.svg?branch=main" alt="Browser UI tests on main" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/desktop-gui.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/desktop-gui.yml/badge.svg?branch=main" alt="Desktop GUI tests on main" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/endurance.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/endurance.yml/badge.svg?branch=main" alt="Endurance and fault tests on main" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/quantis-driver.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/quantis-driver.yml/badge.svg?branch=main" alt="Quantis PCI driver: kernel builds and simulated device tests, no physical card" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/container-maintenance.yml?query=branch%3Amain"><img src="https://github.com/fantuz/entropy-service/actions/workflows/container-maintenance.yml/badge.svg?branch=main" alt="Weekly scan of the published container images" height="20"></a> |
| **Release** | <a href="https://github.com/fantuz/entropy-service/releases/latest"><img src="https://img.shields.io/github/v/release/fantuz/entropy-service?label=release" alt="Latest stable release" height="20"></a> <a href="https://github.com/fantuz/entropy-service/releases/latest"><img src="https://img.shields.io/github/release-date/fantuz/entropy-service?label=released" alt="Date of the latest stable release" height="20"></a> <a href="https://github.com/fantuz/entropy-service/releases"><img src="https://img.shields.io/github/downloads/fantuz/entropy-service/total?label=downloads" alt="Downloads" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/release.yml"><img src="https://img.shields.io/badge/release%20workflow-view%20runs-507269" alt="Release workflow run history: tag builds" height="20"></a> <a href="https://github.com/fantuz/entropy-service/actions/workflows/release-recovery.yml"><img src="https://img.shields.io/badge/recovery%20workflow-view%20runs-507269" alt="Release recovery workflow run history" height="20"></a> |
| **Runs on** | <a href="docs/README.md"><img src="https://img.shields.io/badge/platforms-Linux%20%7C%20Windows%20%7C%20macOS-507269" alt="Platforms: Linux, Windows x64 and macOS" height="20"></a> <a href="docs/macos.md#finder-apps"><img src="https://img.shields.io/badge/Mac_apps-notarized_%C2%B7_macOS_15%2B-507269?logo=apple&amp;logoColor=white" alt="Native Mac apps: Developer ID signed and notarized, for macOS 15 or later" height="20"></a> <a href="docs/windows.md#choose-a-windows-download"><img src="https://img.shields.io/badge/Windows_x64-GUI_installer_%C2%B7_portable_ZIP-507269" alt="Windows x64: GUI installer and portable ZIP" height="20"></a> |
| **Packages** | <a href="https://github.com/fantuz/entropy-service/releases/latest"><img src="https://img.shields.io/badge/Install-DEB%2FRPM%20%C2%B7%20amd64%2Farm64%2Farmv7-2e7d32" alt="Linux DEB and RPM packages for amd64, arm64 and ARMv7" height="20"></a> <a href="docs/containers.md"><img src="https://img.shields.io/badge/containers-server_%2B_client_on_GHCR-286090?logo=docker&amp;logoColor=white" alt="Server and client container images on GitHub Container Registry" height="20"></a> <a href="docs/macos.md#homebrew-installation"><img src="https://img.shields.io/badge/Homebrew-formula-FBB040?logo=homebrew" alt="Install with Homebrew" height="20"></a> |
| **Interfaces** | <a href="docs/api.md"><img src="https://img.shields.io/badge/API-HTTP_%2B_WebSocket-365aa2" alt="HTTP and WebSocket API" height="20"></a> <a href="docs/api.md#health-and-metrics"><img src="https://img.shields.io/badge/metrics-Prometheus-365aa2?logo=prometheus&amp;logoColor=white" alt="Prometheus metrics" height="20"></a> <a href="docs/drbg-construction.md"><img src="https://img.shields.io/badge/DRBG-AES--256--CTR_%7C_ChaCha20-365aa2" alt="Selectable DRBG stream backends: AES-256-CTR and ChaCha20" height="20"></a> <a href="docs/benchmarks.md"><img src="https://img.shields.io/badge/benchmarks-results-326b4c" alt="Benchmark results and methods" height="20"></a> <a href="https://fantuz.github.io/entropy-service/"><img src="https://img.shields.io/website?url=https%3A%2F%2Ffantuz.github.io%2Fentropy-service%2F&amp;label=website&amp;logo=github&amp;logoColor=white" alt="Project website" height="20"></a> |
| **Built with** | <a href="go.mod"><img src="https://img.shields.io/github/go-mod/go-version/fantuz/entropy-service?logo=go" alt="Go version" height="20"></a> <a href="tools/Package.swift"><img src="https://img.shields.io/badge/Mac_apps-Swift-555555?logo=swift&amp;logoColor=white" alt="The Mac apps are written in Swift" height="20"></a> <a href="https://golangci-lint.run/"><img src="https://img.shields.io/badge/golangci--lint-enabled-brightgreen?logo=go" alt="golangci-lint" height="20"></a> <a href=".github/dependabot.yml"><img src="https://img.shields.io/badge/Dependabot-weekly-025E8C?logo=dependabot&amp;logoColor=white" alt="Weekly Dependabot updates" height="20"></a> |
| **Licence and security** | <a href="LICENSE"><img src="https://img.shields.io/github/license/fantuz/entropy-service" alt="MIT license" height="20"></a> <a href="SECURITY.md"><img src="https://img.shields.io/badge/security-private%20reporting-507269" alt="Security policy and private vulnerability reporting" height="20"></a> |
| **Activity** | <a href="https://github.com/fantuz/entropy-service/commits/main"><img src="https://img.shields.io/github/last-commit/fantuz/entropy-service/main" alt="Last commit on main" height="20"></a> <a href="https://github.com/fantuz/entropy-service/graphs/commit-activity"><img src="https://img.shields.io/github/commit-activity/m/fantuz/entropy-service" alt="Commit activity" height="20"></a> <a href="https://github.com/fantuz/entropy-service/stargazers"><img src="https://img.shields.io/github/stars/fantuz/entropy-service?style=flat" alt="GitHub stars" height="20"></a> <a href="https://github.com/fantuz/entropy-service/forks"><img src="https://img.shields.io/github/forks/fantuz/entropy-service?style=flat" alt="Forks" height="20"></a> <a href="https://github.com/fantuz/entropy-service/issues"><img src="https://img.shields.io/github/issues/fantuz/entropy-service" alt="Open issues" height="20"></a> <a href="https://github.com/fantuz/entropy-service/pulls"><img src="https://img.shields.io/github/issues-pr/fantuz/entropy-service" alt="Open pull requests" height="20"></a> <a href="https://github.com/fantuz/entropy-service/discussions"><img src="https://img.shields.io/badge/discussions-community-507269" alt="Community discussions" height="20"></a> |
<!-- project-badges:end -->

<p align="center">
  <a href="https://fantuz.github.io/entropy-service/"><img src="docs/images/randomness-lab-counter.webp" width="900" alt="Randomness lab comparing a repeating counter with Web Crypto: a striped byte map, a sawtooth byte trace, a flat histogram and the Shannon, correlation, bit and distinct-byte figures for both sources"></a>
  <br>
  <sub><b>Randomness lab.</b> A repeating counter beside Web Crypto: the counter's histogram is flat, but its byte trace gives the repetition away. This page runs in the browser alone. <a href="https://fantuz.github.io/entropy-service/">Try it yourself</a></sub>
</p>

Entropy Service generates, distributes and inspects pseudorandom data from a cryptographic deterministic random bit generator (DRBG). `entropy-server` seeds one root generator from a device you name or from the operating system, serves bounded HTTP samples and WebSocket streams, and embeds the browser pages. `entropy-client` consumes those APIs and measures what arrives, in a terminal, in a desktop window or headless.

**From photons to bytes** is the project's origin: an ID Quantique Quantis PCI card inspired the first demonstration. The same architecture can be seeded from the operating system CSPRNG, so no special hardware is needed to run it.

## Highlights

- **Three ways to get bytes.** Bounded binary samples over HTTP, continuous binary frames over WebSocket, and browser pages that show words, images, colours, QR codes and sound made from the same generator. [API reference](docs/api.md)
- **A seed source you choose.** A device path, the operating system CSPRNG, or an explicit hardware selector for Quantis PCI, Quantis USB and ChaosKey. `-require-device=true` refuses to start on anything else. [Hardware probe](docs/hardware-probe.md) · [Qualification records](docs/hardware-qualification.md)
- **Two stream backends, one reseed loop.** AES-256-CTR or ChaCha20 inside the project's own SHA-512-based seed and reseed construction. A failed or overdue reseed stops generation by default. [DRBG construction](docs/drbg-construction.md) · [Reseed failure policy](docs/reseed-failure-policy.md)
- **A client that measures.** Pull or stream, a terminal dashboard with a byte waterfall, one Shannon assessment against your own threshold, JSONL reports and raw exports with exact byte limits. [Client terminal](docs/client-terminal.md) · [Client experiments](docs/client-experiments.md) · [Raw exports](docs/client-output.md)
- **Desktop windows.** A GTK interface on Linux and Windows, and native Swift apps for macOS 15 or later that are Developer ID signed and notarized. [Desktop GUI](docs/desktop-gui.md) · [macOS](docs/macos.md)
- **Browser labs.** Histograms, bit balance, FFT, a colour waterfall, file analysis, and Source and Socket LAB for cameras, microphones and peers, in 14 interface languages, light and dark. [Browser showcases](docs/browser-ui.md) · [Source and socket labs](docs/source-labs.md)
- **Made to be operated.** Liveness and readiness routes, Prometheus metrics on a private listener, connection ceilings and memory admission, and a 32 MiB cap on a sample. [Operations](docs/operations.md) · [Monitoring](docs/monitoring.md)
- **Packages for each platform.** DEB and RPM with an opt-in, loopback-only systemd unit, containers for amd64, arm64 and ARMv7, a Homebrew formula and cask, and a Windows GUI installer. [Get it](#get-it)

> [!IMPORTANT]
> DRBG output is expanded from seed material. It is **not a claim that each output byte is an independent hardware-entropy measurement**. The generator is the project's own construction, not an implementation of NIST CTR_DRBG, and the project makes no FIPS-validation or independent security-audit claim. Statistical tests screen the output; they do not prove unpredictability. [Security boundaries](docs/security-boundaries.md) · [Statistical tests](docs/statistical-tests.md)

## What you can do with it

<table>
  <tr>
    <td width="33%" valign="top"><p align="center"><a href="docs/browser-ui.md#endpoint-gallery"><b>See four live responses at once</b></a></p><a href="docs/browser-ui.md#endpoint-gallery"><img src="docs/images/http-endpoint-gallery.webp" width="100%" alt="Live HTTP gallery showing an RGB mosaic, bit-count heatmap, QR code and eight words with their SHA-256 digest"></a></td>
    <td width="33%" valign="top"><p align="center"><a href="docs/client-terminal.md"><b>Follow a stream in the terminal</b></a></p><a href="docs/client-terminal.md"><img src="docs/images/client-fullscreen.png" width="100%" alt="Wide terminal dashboard with sample statistics, history graphs and a byte-hue waterfall"></a></td>
    <td width="33%" valign="top"><p align="center"><a href="docs/desktop-gui.md"><b>Measure reception from a window</b></a></p><a href="docs/desktop-gui.md"><img src="docs/images/desktop-gui-client-performance.webp" width="100%" alt="Entropy client GUI with HTTP acquisition performance, Shannon assessment and byte-hue waterfall"></a></td>
  </tr>
  <tr>
    <td width="33%" valign="top"><p align="center"><a href="docs/desktop-gui.md#live-server-health"><b>Watch a server's health</b></a></p><a href="docs/desktop-gui.md#live-server-health"><img src="docs/images/desktop-gui-server-controls.webp" width="100%" alt="Entropy server GUI with live READY health, LAB controls and profiling startup option"></a></td>
    <td width="33%" valign="top"><p align="center"><a href="docs/source-labs.md"><b>Compare a camera with a microphone</b></a></p><a href="docs/source-labs.md"><img src="docs/images/source-lab-media.webp" width="100%" alt="Source Lab with separate Shannon histories for synthetic video and audio"></a></td>
    <td width="33%" valign="top"><p align="center"><a href="docs/source-labs.md"><b>Inspect a WebSocket stream</b></a></p><a href="docs/source-labs.md"><img src="docs/images/socket-lab-live.webp" width="100%" alt="Socket LAB displaying the byte trace and histogram of a live server WebSocket stream"></a></td>
  </tr>
</table>

<sub>Captured on Linux with loopback networking and an operating-system seed source; the camera and microphone are synthetic Chromium inputs. The Mac apps have no screenshot here yet. [All screenshots and the project's background](docs/screenshots.md)</sub>

## Get it

| I want to | Choose |
| --- | --- |
| Look around without installing anything | The [Randomness lab](https://fantuz.github.io/entropy-service/) in your browser. It compares browser-side sources and needs no server |
| Run the server and client on Linux | The TAR.GZ for <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_linux_amd64.tar.gz">x86-64</a>, <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_linux_arm64.tar.gz">ARM64</a> or <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_linux_armv7.tar.gz">ARMv7</a>. Each holds `entropy-server`, `entropy-client` and the [desktop GUI launcher](docs/desktop-gui.md#portable-archives) |
| Install a Linux package with a service | The `.deb` or `.rpm` for amd64, arm64 or armv7 from the [latest release](https://github.com/fantuz/entropy-service/releases/latest). The systemd unit is opt-in and loopback-only. [Packaged service](docs/packaged-service.md) |
| Run it in a container | `docker pull ghcr.io/fantuz/entropy-service:latest` for the server and `ghcr.io/fantuz/entropy-client:latest` for the client. [Containers](docs/containers.md) |
| Use the windows on a Mac | The disk image or Finder ZIP for your Mac, with `_gui.dmg` or `_gui.zip` in the name, or the [Homebrew cask](docs/macos.md#homebrew-cask). Needs macOS 15 or later. [Finder apps](docs/macos.md#finder-apps) |
| Use the command line on a Mac | The TAR.GZ for <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_darwin_arm64.tar.gz">Apple Silicon</a> or <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_darwin_amd64.tar.gz">Intel</a>, or the [Homebrew formula](docs/macos.md#homebrew-installation) |
| Run it on Windows x64 | The GUI installer ending in `_windows_amd64_gui_setup.exe`, which brings its own runtime, or the <a href="https://github.com/fantuz/entropy-service/releases/latest/download/entropy-service_windows_amd64.zip">portable ZIP</a> with both executables. [Choose a Windows download](docs/windows.md#choose-a-windows-download) |
| Build it from source | Go 1.26.12 or newer, Git and Make, then the [quick start](#quick-start) below |

All files are under **Assets** of the [latest release](https://github.com/fantuz/entropy-service/releases/latest), and the direct links above always follow it. Compare a download with [`checksums.txt`](https://github.com/fantuz/entropy-service/releases/latest/download/checksums.txt): this finds a damaged file, but it is not a signature. From v2.15.1 the Mac command-line tools and both Finder apps are Developer ID signed and notarized; see [how to verify a macOS release](docs/macos.md#verify-a-macos-release). The Windows installer is **unsigned**, so Windows may warn about an unknown publisher.

On a Mac, the apps are Swift only from [v2.18.0](docs/releases/v2.18.0.md#downloads) and need no Homebrew, GTK, Python or Go. v2.17.0 is the last release with [GTK mode](docs/macos.md#gtk-mode-through-v2170) for macOS 12–14.

## Quick start

Build both programs and start a local server seeded from the operating system. No hardware generator and no TLS certificate are needed for this.

```sh
git clone https://github.com/fantuz/entropy-service.git
cd entropy-service
make build

./bin/entropy-server -device=/dev/urandom -enable-https=false \
  -http=127.0.0.1:8080 -private-http=127.0.0.1:6061
```

Open **http://127.0.0.1:8080/** for the homepage with the demonstrations, APIs and health routes. Prometheus metrics are on the private loopback listener, **http://127.0.0.1:6061/metrics**.

In a second terminal, check the service and fetch a sample:

```sh
curl --fail http://127.0.0.1:8080/ready
curl --fail http://127.0.0.1:6061/metrics
curl --fail 'http://127.0.0.1:8080/v1/data/random?bytes=4096' -o sample.bin
wc -c sample.bin
```

Then let the client measure what it receives:

```sh
# Repeated HTTP requests, 64 KiB per response.
./bin/entropy-client -mode=pull -url=http://127.0.0.1:8080/v1/data/random -slice=65536 -refresh=100ms

# One WebSocket connection delivering 64 KiB per message, with a terminal waterfall.
./bin/entropy-client -mode=stream -wsurl=ws://127.0.0.1:8080/stream -slice=65536 -refresh=100ms -waterfall

# A repeatable 60-second measurement with your own Shannon threshold, written as JSONL.
./bin/entropy-client -mode=stream -slice=1048576 -refresh=50ms \
  -headless -duration=60s -shannon-threshold=7.99 -report=run-60s.jsonl
```

Or skip the build and use the containers. Docker selects the CPU architecture:

```sh
docker pull ghcr.io/fantuz/entropy-service:latest
docker pull ghcr.io/fantuz/entropy-client:latest
```

Stop a running client or server with Ctrl+C.

| Next step | Go to |
| --- | --- |
| Platform notes, the desktop GUI and what each client option shows | [Getting started](docs/getting-started.md) |
| Pipe a WebSocket stream into `rngtest` with curl | [WebSocket examples with curl](docs/getting-started.md#websocket-examples-with-curl) |
| Require a hardware source, or serve HTTPS with your own certificate | [Hardware and TLS](docs/getting-started.md#hardware-and-tls) |
| Install the DEB or RPM and enable the service | [Install Linux packages](docs/getting-started.md#install-linux-packages) |
| Run with Docker or Compose | [Containers and GHCR](docs/containers.md) |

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

## Platforms and seed sources

| Platform | What you get | Guide |
| --- | --- | --- |
| Linux amd64, arm64 and ARMv7 | The primary deployment target: server, client, GTK desktop GUI, DEB and RPM packages and containers | [Getting started](docs/getting-started.md), [Linux desktop GUI](docs/desktop-gui.md#linux-setup) |
| Windows x64 | Both executables from the same source tree, a GUI installer with its own runtime and an optional Windows service | [Windows port](docs/windows.md), [GUI installer](docs/windows-gui-installer.md), [Windows Service](docs/windows-service.md) |
| macOS, Intel and Apple Silicon | Command-line tools from v2.6.0 and native Finder apps from v2.16.1, Swift only and for macOS 15 or later from v2.18.0 | [macOS](docs/macos.md) |

| Seed source | How to select it | State |
| --- | --- | --- |
| Operating system CSPRNG | `-device=/dev/urandom` on Linux; the native OS generator on Windows | Works on every platform, and is what the packaged service uses |
| Quantis PCI | `/dev/qrandom0` through the Linux driver, or `quantis-pci:N` | Experimental. The Windows adapter needs an installed legacy driver, and physical-card validation remains outstanding. [Quantis PCI](docs/quantis.md) · [Drivers](docs/hardware-drivers.md) |
| Quantis USB | `quantis-usb:N` | Experimental. Native WinUSB on Windows x64 and usbfs on Linux, without CGO or a vendor DLL. [Quantis USB](docs/quantis-usb.md) |
| ChaosKey | `chaoskey-usb:N` | Experimental cooked seeding. Raw and flash endpoints are excluded from seeding. [ChaosKey](docs/chaoskey.md) |
| Processor RDSEED and RDRAND | `-cpu-mix` to supplement the selected source at startup and reseed, or `-drbg=rdrand-experimental` for direct output on native x64 builds | The direct backend is experimental. [Configuration](docs/configuration.md) · [Direct RDRAND](docs/experimental-rdrand.md) |

`entropy-server hardware list` and `hardware probe` inspect known devices and test an explicit source without starting the server. The [hardware qualification matrix](docs/hardware-qualification.md) keeps builds, simulated I/O and physical records apart. Accepting a device path does not establish the quality of its output.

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

## Security and release integrity

| You want to | Go to |
| --- | --- |
| Report a security hole, in private | [Security policy](SECURITY.md) |
| Check that a download is whole | [`checksums.txt`](https://github.com/fantuz/entropy-service/releases/latest/download/checksums.txt) of the release, and [Verify a macOS release](docs/macos.md#verify-a-macos-release) |
| Know what is signed | Mac tools and apps: [Developer ID and notarization](docs/apple-signing.md). The Windows installer is [**unsigned**](docs/windows-gui-installer.md). Container images carry [SBOMs](docs/containers.md#image-maintenance-and-sboms) |
| Understand what the service does and does not protect | [Security boundaries and threat model](docs/security-boundaries.md), [Architecture and assurance status](docs/architecture-review.md) |
| See how listeners, pages and browser policy are separated | [Endpoint and browser-policy audit](docs/endpoint-audit.md) |
| Serve HTTPS, or run the packaged service safely | [TLS certificates](docs/tls-certificates.md), [Packaged service](docs/packaged-service.md), [Process-memory hardening](docs/process-memory-hardening.md) |
| See which checks run, and what each badge means | [CI execution](docs/ci.md), [What the README badges mean](docs/go-quality.md#what-the-readme-badges-mean) |

The service has no built-in client authentication. Put authentication and access control at the deployment boundary, and use `https://` and `wss://` for remote consumers. Independent review of the cryptographic construction remains open.

## When something else fits better

| You want | Look at |
| --- | --- |
| A self-hosted service that hands DRBG output to test programs over HTTP and WebSocket, with tools to look at it | **Entropy Service** |
| Random bytes for your own program on the same machine | The operating system: [`/dev/urandom`](https://man7.org/linux/man-pages/man4/random.4.html) or your language's CSPRNG. No network service is needed, and a remote one adds trust in that server and in the transport |
| To feed a hardware generator into the Linux kernel pool | `rngd` from [rng-tools](https://github.com/nhorman/rng-tools). The client's [`-writeout`](docs/client-writeout.md) only mixes bytes in without entropy credit |
| Randomness that anyone can verify afterwards, for a draw or an audit | A public beacon: [drand](https://drand.love) or the [NIST Randomness Beacon](https://csrc.nist.gov/projects/interoperable-randomness-beacons) |
| Certified key generation and storage | A hardware security module or a validated cryptographic module. This project is neither |
| Only a statistical test battery | `rngtest`, [Dieharder](https://manpages.debian.org/testing/dieharder/dieharder.1.en.html), PractRand or the [NIST SP 800-22 suite](https://csrc.nist.gov/pubs/sp/800/22/r1/upd1/final). [Statistical tests](docs/statistical-tests.md) and [Randomness screening](docs/randomness-screening.md) show how to run them on this generator's output |

## Take part

| You want to | Go to |
| --- | --- |
| Ask a question, or show what you built | [Discussions](https://github.com/fantuz/entropy-service/discussions) |
| Report a fault, a documentation error or ask for a feature | [New issue](https://github.com/fantuz/entropy-service/issues/new/choose) |
| Say what your hardware generator did, good or bad | A record for the [hardware qualification matrix](docs/hardware-qualification.md): physical results are what the project lacks most |
| Report a security hole | [In private](SECURITY.md) |
| Propose a change | [Contributing](CONTRIBUTING.md), then the [engineering practices](docs/development-practices.md) |
| See what is planned | [Roadmap](#roadmap) and the [open issues](https://github.com/fantuz/entropy-service/issues) |

## Documentation

| Task | Start here |
| --- | --- |
| Run it for the first time | [Getting started](docs/getting-started.md), [Configuration](docs/configuration.md) |
| Call the service from your own code | [API reference](docs/api.md), [Client capability discovery](docs/client-capabilities-performance.md) |
| Use the client | [Client terminal](docs/client-terminal.md), [Experiments and JSONL reports](docs/client-experiments.md), [Raw exports](docs/client-output.md), [Recovery](docs/client-recovery.md), [TLS trust](docs/client-tls.md) |
| Use a desktop window | [Desktop GUI](docs/desktop-gui.md), [macOS](docs/macos.md), [Windows GUI installer](docs/windows-gui-installer.md) |
| Explore in the browser | [Browser showcases](docs/browser-ui.md), [Source and socket labs](docs/source-labs.md), [Visual diagnostics](docs/visual-diagnostics.md), [Interface languages](docs/web-interface-languages.md) |
| Deploy and operate | [Packaged service](docs/packaged-service.md), [Containers](docs/containers.md), [Operations](docs/operations.md), [Monitoring](docs/monitoring.md), [TLS certificates](docs/tls-certificates.md) |
| Connect a hardware generator | [Hardware probe](docs/hardware-probe.md), [Drivers and source layers](docs/hardware-drivers.md), [Command examples](docs/hardware-examples.md), [Qualification records](docs/hardware-qualification.md) |
| Understand the generator | [DRBG construction](docs/drbg-construction.md), [Root reseeding](docs/root-reseeding.md), [Reseed failure policy](docs/reseed-failure-policy.md), [Security boundaries](docs/security-boundaries.md) |
| Measure it | [Benchmarks](docs/benchmarks.md), [Statistical tests](docs/statistical-tests.md), [Randomness screening](docs/randomness-screening.md), [Endurance and fault tests](docs/endurance-tests.md) |
| Develop or release the project | [Contributing](CONTRIBUTING.md), [Engineering practices](docs/development-practices.md), [Go quality](docs/go-quality.md), [CI](docs/ci.md), [Apple signing](docs/apple-signing.md) |

**[All guides, one line each](docs/README.md)** · [Release notes](docs/releases/)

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

The project began around a legacy Quantis PCI quantum random number generator, and the first demonstration read that card. The Go suite grew from there into a server, a client and browser tools that work the same way with the operating system's generator. Hardware-driver maintenance is separate from this suite.

[Screenshots and project background](docs/screenshots.md) has the full gallery of the terminal client, the desktop windows and the browser pages, the historical observations of the card, and the earlier interfaces.

Software architecture, build pipelines and security audit by Massimiliano Fantuzzi.

## Licence

[MIT](LICENSE) · Copyright © 2026 Massimiliano Fantuzzi HB9GUS.
