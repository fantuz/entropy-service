# Getting started

The [main README](../README.md#quick-start) has the two-minute quick start. This
page keeps the longer notes that used to follow it there: what each download
contains, platform notes, what the client options show, WebSocket examples with
curl, hardware sources and TLS, and the Linux packages.

| Section | Contents |
| --- | --- |
| [What the downloads contain](#what-the-downloads-contain) | Archives, the Mac apps by version, platforms, languages and client exports |
| [Build and first run](#build-and-first-run) | Platform notes, the browser start page, containers, client commands and the desktop GUI |
| [WebSocket examples with curl](#websocket-examples-with-curl) | Pipe a stream into `rngtest`, or capture raw frames |
| [Hardware and TLS](#hardware-and-tls) | Require a hardware source, generate or provide certificates, cookies |
| [Install Linux packages](#install-linux-packages) | DEB and RPM, the opt-in service and upgrades |

## What the downloads contain

Each native archive contains both `entropy-server` and `entropy-client`.
From v2.9.3, it also contains the [desktop GUI launcher](desktop-gui.md#portable-archives). On Windows, the separate [bundled GUI installer](windows-gui-installer.md#install-and-use) includes its own Python/GTK runtime; the portable ZIP does not.
[Linux DEB / RPM packages](https://github.com/fantuz/entropy-service/releases/latest) · [SHA-256 checksums](https://github.com/fantuz/entropy-service/releases/latest/download/checksums.txt) · [Windows installation choices](windows.md#choose-a-windows-download) · [macOS Finder apps, Homebrew and CLI setup](macos.md).

**On macOS**, the Intel and Apple Silicon TAR.GZ archives hold the command-line
tools. For **Entropy Server.app** and **Entropy Client.app**, choose the
[disk image or Finder ZIP](macos.md#finder-apps) for your Mac.
From [v2.16.1](releases/v2.16.1.md#downloads), both apps run a
[native local monitor](macos.md#native-local-monitor) on macOS 15 or
later without Homebrew, GTK, Python or Go. From
[v2.17.0](releases/v2.17.0.md#downloads) the native windows also offer
[every command-line option](macos.md#native-options),
[server activity, a waterfall and HTTPS setup](macos.md#server-activity-waterfall-and-guided-https).
From [v2.18.0](releases/v2.18.0.md#downloads) the apps are Swift only
and need macOS 15 or later. v2.17.0 is the last release with
[GTK mode](macos.md#gtk-mode-through-v2170) for macOS 12–14.
Starting with v2.15.1, stable releases require Developer ID signing and
Apple notarization for both command-line tools and both Finder apps.
See [how to verify a macOS release](macos.md#verify-a-macos-release).

**From photons to bytes** describes the project's hardware-origin story: an ID Quantique Quantis PCI card inspired the first demonstration. The same architecture can also be seeded from the operating system CSPRNG. DRBG output is generated from seed material, **not a claim that each output byte is an independent hardware-entropy measurement**.

- **Integrate:** request binary samples over HTTP or maintain a WebSocket stream for development and test applications.
- **Experiment:** inspect byte statistics, live stream previews, words, images, colours, QR codes, and synthesized sounds.
- **Operate:** monitor readiness, reseeding, traffic and resource admission through JSON and Prometheus metrics.

The CLI and GTK desktop interfaces support **Linux, Windows x64 and macOS
Intel/Apple Silicon**. Client capability discovery checks server limits before
acquisition; the performance view separates requested, effective and received
rates. Optional [adaptive HTTP pull](client-capabilities-performance.md)
adjusts scheduling without changing sample size or statistical thresholds.
The web interface offers [14 UI languages](web-interface-languages.md),
including regional Portuguese, Japanese and Arabic, and three graph palettes.
Windows setup can install only the web translations you select; random-word
dictionaries remain fully available.
[LAB platform support](lab-platforms.md) distinguishes shared browser/network
tools from browser permissions, FFmpeg and OS-specific devices.

`entropy-server` serves the APIs and embedded browser pages. `entropy-client` consumes binary HTTP/WebSocket APIs and provides terminal monitoring with bounded analysis.

The client's opt-in [`-writeout`](client-writeout.md) mixes received bytes
into Linux's random pool without entropy credit. It is normally unnecessary;
it does not establish stronger randomness or replace OS boot seeding.
For practical capture and remote consumers, [raw exports](client-output.md)
support private files and exact byte limits on all three desktop platforms.
Linux and macOS support stdout and SSH pipes. Linux also supports selected devices.

## Build and first run

Use **Go 1.26.12 or newer**, Git and Make. Linux is the primary deployment target.
Hardware sources need appropriate OS support, binding and permissions; PCI
kernel drivers and native USB transports have different requirements.

An optional [Windows x64 port](windows.md) builds both executables from the
same source tree, using the native OS RNG, standard sockets, adaptive VT-console
visualizations and file exports. Monochrome is the Windows default; colors are
opt-in on a compatible console. Linux remains the primary
deployment target.

An experimental [Quantis PCI Windows adapter](quantis.md) also supports
explicit hardware selection with an installed legacy driver. No driver is bundled;
physical-card validation remains outstanding.

Use [`entropy-server hardware list` and `hardware probe`](hardware-probe.md)
to inspect known devices and test an explicit source without starting the server.
The [hardware qualification matrix](hardware-qualification.md) separates
builds, simulated I/O and physical records, with a template for reproducible results.

Experimental [Quantis USB seeding](quantis-usb.md) uses native WinUSB on
Windows x64 and usbfs on released Linux targets, without CGO or a vendor DLL.
Experimental [ChaosKey cooked seeding](chaoskey.md) reuses those native I/O
mechanics with its own hardware-noise TRNG identity/protocol checks; raw/flash
endpoints are excluded from seeding. A separate
[`hardware capture` command](chaoskey.md#diagnostic-capture-cooked-by-default-raw-on-demand)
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

Prefer containers? The [GHCR container guide](containers.md) covers offline OCI downloads and separate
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
See [client metrics and trust](client-capabilities-performance.md#optional-server-prometheus-observation).

The monitor retains the raw Shannon estimate in bits/byte and shows one
**Shannon assessment**, using your threshold for `OK`/`WARN`. It is not a
weighted score or a cryptographic certification. See [timed client experiments
and JSONL reports](client-experiments.md) for interpretation, comparisons
and longer runs. Report files must be new; choose a different name for each run.

The optional [client waterfall](configuration.md#terminal-waterfall-and-colors)
maps bytes to hues, RGB triplets or grayscale, with bounded history and
terminal sizing. Linux and macOS read the terminal dimensions on redraw and
detect color depth with `-color=auto`. Windows uses the visible VT console
viewport and defaults to monochrome. Automatic color leaves redirected
stdout unstyled.

Large interactive terminals use the [adaptive full layout](client-terminal.md)
with adjacent panels and wider histories. `-layout=compact` keeps stacked
output; `-layout=full -waterfall` requests the larger dashboard explicitly.

An optional [GTK desktop GUI](desktop-gui.md) for Linux, Windows and macOS
edits common startup options, starts and stops its own server/client processes,
and displays live server health or a client waterfall with fullscreen mode.
Both windows offer a System, Light or Dark [appearance](desktop-gui.md#appearance).
Open the server GUI without startup arguments to monitor a running local
instance on the default ports. Use **Connect** for a custom URL or **Start**
to launch a server with the settings in **Options**. [Live server health](desktop-gui.md#live-server-health)
On Linux the server GUI starts with `/dev/urandom` as its seed source.
Use **Options** to select a hardware device or set up HTTPS for a first
local run. [Desktop HTTPS setup](desktop-gui.md#set-up-local-https)
Linux DEB and RPM packages from v2.9.3 provide `entropy-server-gui` and
`entropy-client-gui`. See the [Linux GUI setup](desktop-gui.md#linux-setup)
for dependencies and the source launcher for older releases. Portable archives
use the host's GTK runtime for this interface. On macOS, use the [Finder apps](macos.md#finder-apps)
for the native windows; the [Homebrew formula](macos.md#homebrew-installation) installs the command-line tools.
The [Windows GUI installer](windows-gui-installer.md) bundles its private runtime.
Repository installer builds also offer an explicit, default-off Windows server
service through administrative all-users setup; desktop-only setup remains per-user.
See the [terminal captures](screenshots.md#server-gallery-and-terminal-client) and the
[running server and client screenshots](screenshots.md#desktop-guis).

## WebSocket examples with curl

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

## Hardware and TLS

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
See [hardware driver compatibility and source layers](hardware-drivers.md)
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

See [certificate generation, startup provisioning and migration](tls-certificates.md) and [SECURITY.md](../SECURITY.md). Missing or invalid TLS files fail startup; certificates are never silently generated or replaced.

The [Certificate tools page](certificate-bootstrap-design.md) at `/api-certificates.html` creates self-signed P-256 server certificates for local services, LAB peers and TLS client tests. It combines server bytes with independent browser randomness, keeps private keys in the browser and offers separate PEM downloads. Use trusted HTTPS or localhost; self-signed output requires explicit client trust and is never installed automatically.

Use `https://` and `wss://` for remote consumers. Configure authentication and access controls at the deployment boundary: the service has no built-in client authentication. The WebSocket upgrader uses Gorilla's default same-host browser origin policy; requests without an `Origin` header may still be admitted. Origin validation is not authentication. HTTP/2 is not enabled in the current listener setup.

To remember byte/word preferences and word language in a browser or a client's cookie jar, add
`-cookie=true` and use the HTTPS API URLs. Preference cookies are always
`Secure`, `HttpOnly` and `SameSite=Lax`; cookies remain disabled by default.
See [cookie policy and a curl example](configuration.md#preference-cookies).

## Install Linux packages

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
will not grant access. See [packaged service and migration instructions](packaged-service.md).
The package does not change device ownership, create Unix users or modify
udev rules. Browser assets are embedded in the binary.
