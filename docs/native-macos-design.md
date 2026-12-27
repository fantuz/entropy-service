# Native macOS apps: design and remaining work

This note records where the two Finder apps stand, what the native Swift
windows cover and what still needs GTK and Homebrew. It is a plan, not a
release statement; [the Mac guide](macos.md) describes shipped behaviour.

## Where each interface stands

Counts are for the tools on `main` after v2.16.1: 47 server and 39 client
command-line options, counted from the help text of a Linux build. The window
reads the list from the Mac tool itself, so its own count is authoritative.

| Interface | Needs | Server options | Client options |
| --- | --- | --- | --- |
| Command line | Nothing beyond the TAR.GZ | 47 | 39 |
| GTK editor | Homebrew `gtk4` and `pygobject3` | 33 | 18 |
| Native window, v2.16.1 | macOS 15 | 2 | 2 |
| Native window, with **Options** | macOS 15 | 46 editable, 1 set by the window | 20 editable, 19 listed with a reason |

The 19 client options that cannot be changed are the four the window sets
itself (`-headless`, `-report`, `-report-waterfall`, `-describe-json`), the
13 that only shape terminal output, and the two Linux-only export options.

## Where Homebrew is still needed

| Use | Homebrew |
| --- | --- |
| Command-line tools from the TAR.GZ | No |
| Native windows on macOS 15 or later, including all options | No |
| Installing the apps with `brew install --cask` | Only Homebrew itself, no GTK |
| Finder apps on macOS 12–14 | `gtk4`, `pygobject3` |
| Waterfall display, metrics dashboard, guided certificate setup | `gtk4`, `pygobject3` |
| The formula's Terminal launchers | `gtk4`, `pygobject3` |

## Decisions in the options step

1. **One source of truth.** The window reads the option list from
   `entropy-<role> -h` in its own bundle and validates changes with
   `-describe-json`, which opens no file, device or listener. The app keeps no
   second catalogue of flags, ranges or defaults. Its small tables only group
   options, name fixed choices and say why an option is not editable; a test
   fails when a table names an option the tool no longer has.
2. **The local profile stays the default.** With nothing changed, the helper
   receives exactly the v2.16.1 arguments: loopback only, the macOS source, no
   HTTPS, no LAB routes, stop on reseed failure. Widening is always an explicit
   change that the window marks.
3. **The window keeps its statistics channel.** `-headless -report=-` and no
   waterfall prefixes are fixed, and `-output=-` is refused. Only aggregate
   statistics reach the window.
4. **Health stays local.** The server window reads `/live` and `/ready` from
   the `-http` address through loopback, without redirects, cookies,
   credentials or a proxy, exactly as before.
5. **Secrets are not persisted.** Endpoint URLs with credentials or a query
   string are used for the session only. Paths are stored; file contents are
   never read by the app.

## Remaining steps to a fully native app

| Step | Removes | Notes |
| --- | --- | --- |
| Waterfall and histogram in the client window | GTK for the waterfall | Needs `-report-waterfall`, which discloses up to 256 raw bytes per sample to the window. Make it an explicit opt-in and keep the prefixes out of logs and saved state. |
| Metrics dashboard in the server window | GTK for server plots | Read `/metrics` only from the exact loopback origin the window started, as the GTK server view does. |
| Certificate setup sheet | GTK for guided HTTPS | Run `entropy-server generate-cert` into a user-chosen private folder and fill `-cert-file` and `-key-file`. |
| Native windows on macOS 13 and 14 | GTK on those versions | The code needs one fallback for `ContentUnavailableView`. Claiming support needs a tested runner for each version. |
| Retire the GTK fallback on macOS | The Homebrew dependency of the apps | Only after the steps above; macOS 12 would then lose the Finder apps and keep the command-line tools. |
| One universal app and disk image | Two downloads per release | Build both slices and join them before signing. |
| App icon, menu-bar status, start at login | Nothing | Presentation and convenience. |
| App Sandbox | Nothing | The server needs incoming connections, the client outgoing ones, and both need user-selected files. The bundled helper must inherit the sandbox. |

Each step should keep the tests that run without Homebrew
(`scripts/test_native_monitor.py`) as its gate, and state in the Mac guide
which macOS versions were actually exercised.
