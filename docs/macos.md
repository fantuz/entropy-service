# macOS CLI and desktop interface

Both utilities support Intel (`darwin_amd64`) and Apple Silicon
(`darwin_arm64`) starting with **v2.6.0**. Native CI tests macOS 15 on both
architectures. The Apple Silicon Finder package also runs through a macOS 26
compatibility check. Choose a download or installation method below.

| What you want | Installation |
| --- | --- |
| Both command-line utilities with no Homebrew dependency | Download the Darwin TAR.GZ for your CPU. [CLI installation](#cli-installation) |
| GUI windows launched from Finder | Download the Darwin GUI ZIP for your CPU and install the GTK runtime. [Finder apps](#finder-apps) |
| CLI and GUI commands managed by Homebrew | Install the project formula. [Homebrew installation](#homebrew-installation) |

The Finder ZIPs are available from v2.10.0. Use the
[Terminal launcher instructions](#homebrew-gui) for earlier versions.

## Verify a macOS release

Starting with **v2.15.1**, stable releases require Developer ID signatures
and Apple notarization for both Finder apps and both standalone command-line
tools. The release workflow submits all four together for each CPU. Apple
must return `Accepted` for both submissions. Each Finder app also carries
its own notarization ticket. The standalone executables have no stapled ticket.

Choose the archive for your Mac and download `checksums.txt` from the
**same release**. Compare the SHA-256 of the downloaded archive with the
entry for its exact filename. If you also download the matching `_gui.json`
receipt, check its SHA-256 before using it. In a schema 3 receipt, `sha256`
covers the final Finder ZIP and `portable_sha256` covers the signed TAR.GZ.
`original_portable_sha256` identifies the build input before release signing.
The receipt also records the source revision, executable hashes and Apple's
submission result.

Releases through v2.15.0 predate this signing process. Their Finder apps
and the Finder apps in ordinary pull request and main-branch builds use
ad hoc signatures. These detect changes to a sealed bundle but do not
identify a publisher or provide an Apple notarization ticket.

## CLI installation

Download the appropriate `entropy-service_<version>_darwin_<architecture>.tar.gz`
from [Releases](https://github.com/fantuz/entropy-service/releases/latest).
It contains both `entropy-server` and `entropy-client`. In your download
directory, calculate the archive checksum with

```sh
shasum -a 256 entropy-service_*_darwin_*.tar.gz
```

Extract the verified archive into a directory you own. The CLI binaries
need neither Go nor Homebrew. For a stable release from v2.15.1 onward,
run these checks from the extracted directory before first use.

```sh
for tool in ./entropy-server ./entropy-client; do
  codesign --verify --strict --verbose=2 "$tool" || break
  codesign --display --verbose=4 "$tool"
  shasum -a 256 "$tool"
done
```

Check for a `Developer ID Application` authority and a timestamp on both
tools. Each standalone CLI also serves as its Finder app's helper. Compare
the SHA-256 of each tool with the matching `helper` entry under
`executables.server` or `executables.client` in the schema 3 receipt.
If a checksum or signature fails, stop and obtain a fresh copy from the
release page.

For a local demonstration, run the server in one Terminal:

```sh
./entropy-server -enable-https=false -http=127.0.0.1:8080
```

Then run the client in another:

```sh
./entropy-client -mode=push -wsurl=ws://127.0.0.1:8080/stream -waterfall
```

Open `http://127.0.0.1:8080/` for the web interface. Normal CLI defaults retain
HTTPS enabled; see [certificate provisioning](tls-certificates.md) and
[client trust](client-tls.md) before using remote TLS endpoints.

The server defaults to `-device=macos-csprng`, using Go's native macOS
`crypto/rand` source. Apple Silicon defaults to ChaCha20, Intel to AES-256-CTR;
explicit software-backend overrides work on both. Experimental direct RDRAND is
available only on Intel CPUs that advertise the instruction, never on Apple
Silicon. OS RNG calls are synchronous: cancellation/deadlines are checked before
and after bounded reads, not by abandoning a goroutine or interrupting an OS call.

File, raw-stdout and network exports, adaptive terminal sizing, fullscreen
waterfall and JSONL reports are supported. Linux random-device injection
(`-writeout`/device destinations), native Quantis/ChaosKey adapters and systemd/
Windows Service management are unavailable on macOS. Unsupported hardware
requests fail explicitly; they do not silently substitute an OS source.

## Finder apps

In the release's **Assets**, choose `entropy-service_<version>_darwin_arm64_gui.zip`
for Apple Silicon or `entropy-service_<version>_darwin_amd64_gui.zip` for Intel.
**About This Mac** shows the chip or processor. Download `checksums.txt` from
the same release and run `shasum -a 256` on the ZIP. Compare the result with
the entry for that exact filename before opening it. The matching
[`_gui.json` receipt](#verify-a-macos-release) lists the launcher and
bundled CLI hashes for both apps on this CPU. [Release downloads](https://github.com/fantuz/entropy-service/releases)

1. Install the desktop runtime with `brew install gtk4 pygobject3`. [Install Homebrew](https://brew.sh/)
2. Double-click the ZIP in Finder and drag **Entropy Server.app** and **Entropy Client.app** into **Applications**. Each app carries its matching CLI and can be moved independently. [Check both apps](#check-the-installed-apps) before opening them.
3. Open **Entropy Server** to monitor a running server or click **Start** to launch one. Open **Entropy Client** and click **Start** to begin acquisition. For a local HTTPS server, select **Set up a self-signed certificate** in the server window and store the certificate and key in a private directory you own. [Desktop HTTPS setup](desktop-gui.md#set-up-local-https)

Finder can launch the app from a different working directory than Terminal.
Use absolute paths for TLS keys, certificates, LAB registries and exports,
and keep those files outside the app bundle. If the launcher starts inside the
bundle, it switches to your home directory so a relative export cannot modify
the installed app. When launched from another working directory in Terminal,
relative paths use that directory.

### Check the installed apps

Verify the integrity of both installed apps in Terminal.

```sh
codesign --verify --deep --strict --verbose=2 "/Applications/Entropy Server.app"
codesign --verify --deep --strict --verbose=2 "/Applications/Entropy Client.app"
```

For stable releases from v2.15.1 onward, check the signing identity and
Gatekeeper assessment of each app.

```sh
for app in "/Applications/Entropy Server.app" "/Applications/Entropy Client.app"; do
  codesign --display --verbose=4 "$app"
  spctl --assess --type execute --verbose=4 "$app" || break
done
```

If you have Apple's developer tools installed, you can also check both
attached tickets.

```sh
xcrun stapler validate "/Applications/Entropy Server.app"
xcrun stapler validate "/Applications/Entropy Client.app"
```

If verification reports `a sealed resource is missing or invalid`, run
`codesign --verify --deep --strict --verbose=4` on the affected app to see
which resource failed. Replace that app with a fresh copy extracted from the
checksum-verified ZIP. Re-signing a damaged copy would seal its modified
contents. Keep logs, certificates and Python cache files outside the app.

To compare an individual signed executable with the release record, run
these commands for the installed server app. The client paths use
`Entropy Client.app` and `entropy-client`.

```sh
app="/Applications/Entropy Server.app"
for exe in "$app/Contents/MacOS/entropy-gui" "$app/Contents/Helpers/entropy-server"; do
  codesign -d --verbose=4 "$exe" 2>&1 | grep '^CDHash='
  shasum -a 256 "$exe"
done
```

The Finder launcher targets macOS 12.0, the deployment target declared by
the v2.9.5 CLI binaries on both architectures. Native CI runs on macOS 15
(Intel and Apple Silicon) and macOS 26 (Apple Silicon). Installing GTK on
older macOS versions also depends on Homebrew package availability.

If Gatekeeper blocks a current release, keep it enabled. Recheck the version,
download source, checksum and signature. If a fresh download still fails,
report the version, CPU and failing check. Avoid sharing personal file paths.
[Apple’s guide to opening downloaded apps](https://support.apple.com/en-us/102445)

## Homebrew installation

Install from the project's Homebrew tap with

```sh
brew tap fantuz/entropy-service https://github.com/fantuz/entropy-service.git
brew install fantuz/entropy-service/entropy-service
entropy-server-gui
entropy-client-gui
```

Homebrew installs both CLI commands (`entropy-server`, `entropy-client`)
and two Terminal launchers with their GTK dependencies. The formula uses
the TAR.GZ for your CPU and checks its SHA-256. It does not install the
Finder apps. The formula can still point to an older version after a release.
Use `brew info fantuz/entropy-service/entropy-service` to check the version
before relying on the [release signing policy](#verify-a-macos-release). Run
`brew test fantuz/entropy-service/entropy-service` to check the installed
CLI commands and desktop launcher files. From Terminal in your Mac desktop
session, run `entropy-server-gui --help` and `entropy-client-gui --help` to
check that each launcher can load GTK. To pick up a later formula version, use `brew update` followed by
`brew upgrade entropy-service`.

Current Homebrew no longer publishes Intel macOS bottles for GTK and
PyGObject, so an Intel `brew install` may attempt a large unsupported source
build. The downloadable Intel CLI archive has no Homebrew dependency. Project
CI qualifies the Intel GUI against the last checksum-verified Sonoma bottle
graph from an immutable homebrew-core revision; this tests the application but
does not imply that current Homebrew supports Intel. Apple Silicon CI continues
to use the current Homebrew dependency graph.

## Homebrew GUI

The GUI uses the same GTK 4 interface and Go utilities as Linux/Windows. It can
start/stop its owned server/client, monitor live server health, edit startup
options and display the client waterfall/fullscreen view. Install the
dependencies with Homebrew.

```sh
brew install gtk4 pygobject3
```

From v2.9.3, both Mac TAR.GZ archives include the Homebrew launcher. From
the extracted directory, run either command.

```sh
./entropy-gui-macos --view server
./entropy-gui-macos --view client
```

For a source checkout or a portable release through v2.9.2, use the matching
source tree containing `tools/desktop-gui`, then launch from its root. Pass
the absolute path to each CLI binary if it is installed elsewhere:

```sh
tools/desktop-gui/entropy-gui-macos --view server \
  --server-binary /absolute/path/entropy-server -- \
  -enable-https=false -http=127.0.0.1:8080

tools/desktop-gui/entropy-gui-macos --view client \
  --client-binary /absolute/path/entropy-client -- \
  -mode=push -wsurl=ws://127.0.0.1:8080/stream
```

For a private HTTPS health endpoint, pass `--health-ca /absolute/path/public-ca.pem`
before `--` (and select its `--health-url`). The Go CLI uses macOS Keychain trust;
Homebrew Python uses its OpenSSL trust configuration, which can differ. Supply
only the public CA/certificate, never the server's private key.

Click **Start** in each view. The launcher selects a Homebrew Python that can
import GTK/PyGObject/Cairo; it does not replace the system Python or change the
user's global environment. Install dependencies using Homebrew's supported
macOS versions. Stop closes only GUI-owned child processes; connecting to a
separately launched server remains read-only.

To build instead of downloading CLI archives:

```sh
brew install go
make build
```

The default GUI binary paths then resolve to `bin/entropy-server` and
`bin/entropy-client`. Ordinary unit tests are GTK-independent; native CI also
exercises real GTK windows, client acquisition, server health, options,
fullscreen, resizing and joined process shutdown on both Mac architectures.

Native fullscreen completion/failure checks run in separate application processes
to match AppKit’s process-wide application lifecycle. Qualification also closes
a running fullscreen client and checks that its owned process is reaped.

Finder qualification and CodeQL Swift autobuild use the same dependency-free
package to check window ownership and geometry. From the repository root on
macOS, build the test helper with `swift build --package-path scripts/macos-window-probe`.
Changes to the probe also run the standard Swift CodeQL queries on macOS.
The **Swift CodeQL** workflow checks that the database contains the helper's
source and retains its SARIF report for seven days. GitHub's default CodeQL
setup manages the repository's code-scanning alerts.
