# macOS CLI and desktop interface

Both utilities support Intel (`darwin_amd64`) and Apple Silicon
(`darwin_arm64`) starting with **v2.6.0**. Native CI tests macOS 15 on both
architectures. Before a release, the Apple Silicon Finder package also runs
on macOS 26. Choose a download or installation method below.

| What you want | Installation |
| --- | --- |
| Both command-line utilities with no Homebrew dependency | Download the Darwin TAR.GZ for your CPU. [CLI installation](#cli-installation) |
| Local monitoring on macOS 15 or later without Homebrew | Install the [Finder apps](#finder-apps) from the DMG or ZIP for your Mac, starting with v2.16.1. |
| Remote endpoints, TLS and every other command-line option on macOS 15 or later without Homebrew | Use [Options](#native-options) in the Finder apps, from v2.17.0. |
| Server activity, the waterfall and guided HTTPS on macOS 15 or later without Homebrew | Built into the Finder apps from v2.17.0. [Details](#server-activity-waterfall-and-guided-https) |
| Finder apps on macOS 12–14 | Keep v2.17.0 and install the Homebrew dependencies for its [GTK mode](#gtk-mode-through-v2170). Later versions of the apps need macOS 15. |
| Finder apps managed by Homebrew, with no GTK dependency | Install the project cask. [Homebrew cask](#homebrew-cask) |
| CLI and GUI commands managed by Homebrew | Install the project formula. [Homebrew installation](#homebrew-installation) |

The Finder ZIPs are available from v2.10.0. Use the
[Terminal launcher instructions](#homebrew-gui) for earlier versions.

## Verify a macOS release

Starting with **v2.15.1**, stable releases require Developer ID signatures
and Apple notarization for both Finder apps and both standalone command-line
tools. The release workflow submits all four together for each CPU. Apple
must return `Accepted` for both submissions. Each Finder app also carries
its own notarization ticket. The standalone executables have no stapled ticket.

Starting with **v2.16.1**, each disk image is also signed and submitted
separately to Apple. Each DMG carries its own notarization ticket.

Download `checksums.txt` from the **same release** as the file you chose.
In Terminal, type `shasum -a 256` followed by a space, drag the downloaded
file into the window and press Return. Compare the result with the entry
for that exact filename. If the hashes differ, stop and download a fresh copy.

The optional `_gui.json` receipt for your CPU records the source revision,
executable hashes and Apple's results. Check its SHA-256 before using it.
In schemas 3 and 4, `sha256` covers the Finder ZIP, `portable_sha256` covers
the signed TAR.GZ and `original_portable_sha256` identifies the build
input before release signing. Schema 4 adds `disk_image` with the final DMG
digest, Apple's separate submission ID and the ticket status.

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

Check for a `Developer ID Application` authority, `TeamIdentifier=Z5RR42UDV5`
and a timestamp on both tools. A different team identifier means the file was
not signed by this project; see [Apple signing and notarization](apple-signing.md#evidence-that-is-kept). Each standalone CLI also serves as its Finder app's helper. Compare
the SHA-256 of each tool with the matching `helper` entry under
`executables.server` or `executables.client` in the receipt.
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

Open **Apple menu → About This Mac** and check the chip or processor.
In the [latest release](https://github.com/fantuz/entropy-service/releases/latest),
choose **one** of the following files. The DMG and ZIP for the same CPU
contain identical copies of **Entropy Server.app** and **Entropy Client.app**.

| About This Mac | [Disk image](#install-from-a-disk-image) filename ending | [Finder ZIP](#install-from-the-zip) filename ending |
| --- | --- | --- |
| Intel processor | `_darwin_amd64_gui.dmg` | `_darwin_amd64_gui.zip` |
| Apple M-series chip | `_darwin_arm64_gui.dmg` | `_darwin_arm64_gui.zip` |

[v2.17.0](releases/v2.17.0.md#downloads) makes the apps fully native on
macOS 15 and later: every option, server activity, a waterfall and HTTPS
setup. [v2.16.1](releases/v2.16.1.md#downloads) is the first published release
with the native monitor and disk images. v2.16.0 was tagged but never
published. The v2.15.1 Finder download is ZIP only and uses a schema 3 receipt.

[Verify the download](#verify-a-macos-release) before opening it. If you
are upgrading, quit both apps before replacing your installed copies.
After v2.17.0 the apps need macOS 15 or later and nothing else. On macOS
12–14, keep v2.17.0 and install its [GTK dependencies](#gtk-mode-through-v2170)
before first launch, or use the [command-line tools](#cli-installation).

### Install from a disk image

1. Double-click the DMG and drag the apps onto the **Applications** shortcut.
2. Eject the disk image in Finder.
3. [Check the installed apps](#check-the-installed-apps), then open them from **Applications**.

### Install from the ZIP

1. Double-click the ZIP in Finder and drag the extracted apps into **Applications**.
2. [Check the installed apps](#check-the-installed-apps), then open them from **Applications**.

### Native local monitor

Starting with v2.16.1, the two Finder apps open native SwiftUI windows on
macOS 15 and later. They include the command-line tools and use system
frameworks. You can leave Homebrew, Python, Go and GTK uninstalled.

1. Open **Entropy Server**. Leave port 8080 selected or choose a free port. Click **Start server** (⌘R). The local server binds only to `127.0.0.1` and serves HTTP and WebSocket on the same port. It uses the macOS system source and stops generation if reseeding fails. Experimental Lab inputs are disabled.
2. Wait for **Ready**. Open **Entropy Client**, enter the same port and click **Start client** (⌘R). Watch the received byte count and average throughput since startup. The chart retains up to 60 readings. The window displays aggregate statistics only. Shannon values describe the sample distribution and cannot establish source quality.
3. **Open web interface** (⌘L) opens the loopback address in your default browser. **Stop client** or **Stop server** (⌘.) ends that window's helper. Closing the window also stops its helper. Stop before changing the port or refresh interval.

If a local HTTP server is already running, choose **Connect** (⌘K) in the
server app. It reads `/live` and `/ready` on the selected port. **Disconnect**
leaves that process running. If another program occupies the port, choose
a different free port in both apps. Use only a local service you trust.
For remote endpoints or a separate HTTPS listener, use **Options**.

### Native options

From v2.17.0, **Options…** (⌘,) in each native window lists
every option of the bundled `entropy-server` or `entropy-client`. The list is
read from the tool's own help text, so it always matches the tool inside the
app, including options added later. No Homebrew package is involved.

- Unchanged options keep the local profile described above. A changed option
  is marked **Changed** and can be reset on its own or with **Reset All**.
- Search by name or description. Switches, fixed choices and file pickers are
  offered where the option has them; other values are typed as on the command
  line, for example `:8443` or `250ms`.
- **Start** first asks the tool to check the changed options. A refused value
  is shown as **Invalid options** with the tool's own message, and nothing is
  started.
- **Copy Command** copies the equivalent Terminal command.
- The port, interval and changed options are remembered per app. An endpoint
  URL that contains credentials or a query string is used for the session but
  never saved.

A few options are listed but cannot be changed, each with its reason. The
client always runs with `-headless -report=-`, because the window reads the
statistics from the tool. `-report-waterfall` is set only by **Show
waterfall**, described below. Terminal display options have no effect in a
window.
`-output=-` is refused because standard output carries the statistics; choose
a file instead.

The server window checks `/live` and `/ready` on the `-http` address, so that
address needs a fixed port. With `-http=:8080` or `0.0.0.0:8080` the server
accepts network clients and the window still checks it through `127.0.0.1`.
The service has no authentication: before you widen a listener, read the
[network boundaries](security-boundaries.md#6-network-api-and-privacy-boundaries).
For HTTPS, use **Set Up HTTPS…** below, or set `-enable-https`, `-https`,
`-cert-file` and `-key-file` with absolute paths to your own identity; see
[TLS certificates](tls-certificates.md).

The client window shows the same six readings and chart for a remote
`-wsurl` or, with `-mode=pull`, a remote `-url`. **Open web interface** then
opens that server's origin without the path, query or any credentials.

### Server activity, waterfall and guided HTTPS

From v2.17.0 the native windows also cover what used to need GTK mode.

**Server activity.** While the server window monitors a server, it reads that
server's `/metrics` from the same loopback listener and shows totals for
generated bytes, reseeds, HTTP requests and WebSocket payloads, connected
WebSocket clients, refused requests, whether HTTPS is on, and a chart of the
generation rate. With a separate `-private-http` listener it reads the
metrics there. A listener that does not offer metrics simply leaves the panel
out. These are counts; the window shows no request or client detail.

**Waterfall.** Turn on **Show waterfall** in the client window before you
start. The client then includes the first 256 bytes of each sample in its
report, and the window draws them as rows of grey shades with a histogram of
byte values. The switch is off by default. The bytes go only from the bundled
client to this window on your Mac, stay in memory, cover at most the newest
96 samples and are dropped when the client stops. A picture of the bytes
cannot establish source quality, and anyone who can see the window can see
those bytes: leave it off when the stream is meant to stay secret.

**Set Up HTTPS…** in the server options asks for a private folder, the names
the certificate should cover and how long it is valid. The bundled tool then
creates `entropy-server-cert.pem` and an owner-only `entropy-server-key.pem`
there, and the window turns on HTTPS at `127.0.0.1:8443` unless you already
chose an `-https` address. Existing files are never overwritten; a valid pair
for the same names is reused. The certificate is self-signed, so browsers and
clients must be told to trust it. Use a certificate from a certificate
authority for anything public.

### GTK mode through v2.17.0

After v2.17.0 the Finder apps are native only. They need macOS 15 or later,
take no command-line options and contain two executables and the licence
notices: no Python, no GTK and no script. `--gtk` and the other GUI options
are refused with exit status 64, and no window opens. On macOS 12–14 Finder
declines to open the apps; the command-line tools from the TAR.GZ keep running
there. The client's terminal-style display options remain in Terminal with
`entropy-client`.

v2.17.0 is the last release whose apps include GTK mode. In v2.17.0 and
earlier the apps select GTK automatically on macOS 12–14, and on request on
macOS 15 and later. It needs [Homebrew](https://brew.sh/) and
`brew install gtk4 pygobject3`. Finder releases through v2.15.1 use GTK on
every supported Mac. With one of those releases installed, quit the native
windows first and run

```sh
open -a "Entropy Server" --args --gtk
open -a "Entropy Client" --args --gtk
```

GitHub no longer offers hosted runners for macOS 13 or 14, so the native
windows cannot be tested there and are not claimed. See the
[roadmap](native-macos-design.md#roadmap-homebrew-removal-follows-the-native-release).

In those releases Finder can launch GTK mode from a different working
directory than Terminal. Use absolute paths for TLS keys, certificates, LAB
registries and exports, and keep those files outside the app bundle.
[Desktop HTTPS setup](desktop-gui.md#set-up-local-https)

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
which resource failed. Replace that app with a fresh copy from the
checksum-verified DMG or ZIP. Re-signing a damaged copy would seal its modified
contents. Keep logs and certificates outside the app.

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

After v2.17.0 the Finder launcher targets macOS 15.0, the oldest version
with a hosted test runner, and each receipt records `"minimum_macos": "15.0"`.
The command-line tools inside the apps keep the macOS 12.0 target of the
published CLI binaries. Through v2.17.0 the launcher targets macOS 12.0.
Native CI runs on macOS 15 (Intel and Apple Silicon). Release validation adds
macOS 26 (Apple Silicon).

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
Finder apps; the [cask](#homebrew-cask) does. The formula and the cask can
still point to an older version after a release.
Use `brew info fantuz/entropy-service/entropy-service` to check the version
before relying on the [release signing policy](#verify-a-macos-release). Run
`brew test fantuz/entropy-service/entropy-service` to check the installed
CLI commands and desktop launcher files. From Terminal in your Mac desktop
session, run `entropy-server-gui --help` and `entropy-client-gui --help` to
check that each launcher can load GTK. To pick up a later formula version, use `brew update` followed by
`brew upgrade entropy-service`.

The formula for v2.17.0 is the last with GTK. When the tap moves to a later
release, the formula installs `entropy-server` and `entropy-client` only: it
has no Homebrew dependency, and `entropy-server-gui` and `entropy-client-gui`
are gone. Use the [cask](#homebrew-cask) for the windows. `brew upgrade`
removes the two launchers; it leaves `gtk4` and `pygobject3` installed, and
`brew autoremove` removes them if nothing else needs them.

Current Homebrew no longer publishes Intel macOS bottles for GTK and
PyGObject, so an Intel `brew install` may attempt a large unsupported source
build. The downloadable Intel CLI archive has no Homebrew dependency. Project
CI qualifies the Intel GUI against the last checksum-verified Sonoma bottle
graph from an immutable homebrew-core revision. Fresh Intel runners fetch
only that revision into the Homebrew tap and verify the commit and bottle
checksums before installation. This tests the application on Intel. Current
Homebrew support for Intel is limited. Apple Silicon CI continues to use the
current Homebrew dependency graph.

### Homebrew cask

From v2.16.1 the same tap also offers a cask for the two Finder apps. It
installs the signed, notarized disk image for your CPU into `/Applications`
and depends on no other Homebrew package.

```sh
brew tap fantuz/entropy-service https://github.com/fantuz/entropy-service.git
brew install --cask fantuz/entropy-service/entropy-service
open -a "Entropy Server"
```

The formula and the cask share one name, so pass `--cask` for the apps and
`--formula` for the command-line tools. They install different files and can
be installed together. The cask does not add `entropy-server` or
`entropy-client` to your `PATH`; use the formula or the
[TAR.GZ](#cli-installation) for that. The native windows need macOS 15 or
later. The v2.17.0 apps that the cask installs today still need
`brew install gtk4 pygobject3` on macOS 12–14 and for
[GTK mode](#gtk-mode-through-v2170). When the tap moves to a later release,
the cask itself requires macOS 15 and Homebrew declines to install it on
older systems.

Homebrew checks the disk image against the SHA-256 pinned in the cask. To
confirm the installed apps yourself, use the commands in
[Verify a macOS release](#verify-a-macos-release). Remove the apps with
`brew uninstall --cask fantuz/entropy-service/entropy-service`.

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

Finder qualification and the Swift CodeQL job use the same dependency-free
package to check window ownership and geometry. From the repository root on
macOS, build the test helper with `swift build --package-path scripts/macos-window-probe`.
The **Swift CodeQL** workflow compiles the probe and the native app, checks
that the database contains both sets of Swift sources and retains its SARIF
report for seven days. GitHub's default CodeQL
setup manages the repository's code-scanning alerts.
