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
| Native window, with **Options** (v2.17.0) | macOS 15 | 46 editable, 1 set by the window | 20 editable, 19 listed with a reason (`-report-waterfall` follows **Show waterfall**) |

The 19 client options that cannot be changed are the four the window sets
itself (`-headless`, `-report`, `-report-waterfall`, `-describe-json`), the
13 that only shape terminal output, and the two Linux-only export options.

## Where Homebrew is still needed

| Use | Homebrew |
| --- | --- |
| Command-line tools from the TAR.GZ | No |
| Native windows on macOS 15 or later, including all options | No |
| Installing the apps with `brew install --cask` | Only Homebrew itself, no GTK |
| Finder apps on macOS 12–14 | v2.17.0 and earlier only: `gtk4`, `pygobject3`. From v2.18.0 the apps need macOS 15 and do not open there. |
| Server activity, waterfall, guided HTTPS on macOS 15 or later (v2.17.0) | No |
| The formula's Terminal launchers | `gtk4`, `pygobject3` |

## Roadmap: Homebrew removal follows the native release

Removing the remaining Homebrew dependencies is the **last** stage, and it
follows the native release: nobody loses a feature before its native
replacement is in a published release.

**Decision, 27 December 2026 (project owner).** The Mac interface is Swift
only from the version after v2.17.0. That version retires GTK on macOS and
the Finder apps on macOS 12–14. v2.17.0 is therefore the last release with
GTK mode on the Mac, and its notes say so. Linux and Windows keep the GTK
interface. That version is v2.18.0.

| Stage | Content | Homebrew afterwards | Gate to the next stage |
| --- | --- | --- | --- |
| 1. Options and cask (done in v2.17.0) | Every option in the native windows; a cask for the notarized apps; formula current. | Unchanged: GTK mode and older systems still need `gtk4` and `pygobject3`. | Merged, and included in a stable release. |
| 2. Native parity (done in v2.17.0) | Waterfall and histogram, server activity, certificate setup sheet. | Unchanged. GTK mode remains available with `--gtk`. | Each feature has tests that run without Homebrew, and a manual pass on a Mac covers layout, keyboard access and VoiceOver. |
| 3. Native release (v2.17.0) | A stable release whose notes state that the Finder apps need no Homebrew on macOS 15 and later, that macOS 12–14 still use GTK, and that this is the last release with GTK on the Mac. | Still installed where present; no longer needed by the apps on macOS 15 and later. | v2.17.0 is published, notarized and verified from its downloads, and the formula and cask point at it. |
| 4. Swift only on the Mac (v2.18.0) | The apps no longer contain or select GTK and declare macOS 15 as their minimum; `--gtk` is removed; the formula drops `gtk4`, `pygobject3` and its GTK launchers; CI drops the Homebrew GTK setup and the Intel bottle pin; the Mac guide loses the GTK sections. | None for the apps or the formula. Homebrew remains only an optional installer through the cask. | — |

Where this stands: v2.17.0 carries stages 1 and 2 and is the stage 3
release. It met its gate on 27 December 2026:

- The release workflow published v2.17.0 from the reviewed commit after
  Apple accepted the app and disk-image submissions for both CPUs, both
  architectures passed native validation of the signed files, and the Apple
  Silicon package opened on macOS 26.
- The curated download links match the published files, and the checksums
  pinned in the formula and cask match the digests GitHub reports for them.
- The formula and cask point at v2.17.0. On an Intel Mac, CI installed the
  formula from the published archive and the cask from the published disk
  image, and checked the installed apps' signatures and tickets (#227). The
  published Apple Silicon files were checked before publication only.

Stage 4 is under way, in the order the rules below give:

| Step | State |
| --- | --- |
| 1. The fallback and `--gtk` | Done on `main`: the apps are Swift only, hold no Python or GTK file, refuse `--gtk` and declare macOS 15. |
| 2. The formula and cask | Prepared on `main`, effective with the next release: the tap is live for users and still points at v2.17.0, so its recipes keep GTK until then. `update_homebrew_formula.py` writes the GTK-free formula and the macOS 15 cask the first time it pins a release after v2.17.0, and CI installs that formula in a preview tap on a Mac today. |
| 3. CI and the Darwin archive | Half done on `main`: Darwin archives hold no GTK file, the Mac GTK launcher and its tests are gone from the source tree, and CI no longer runs the GTK interface on a Mac. CI still installs GTK for one purpose, the pinned v2.17.0 formula; that setup and the Intel bottle pin go when the tap moves to the next release. |
| 4. The guide | Open. |

VoiceOver and keyboard focus in the native windows have still not been
exercised by any test or recorded manual pass. The project owner chose to
start stage 4 without it. It stays open as a check to make on a Mac before
the next version is tagged, because GTK is no longer there to fall back on.

Rules for the last stage:

- No change in stage 4 is merged before the stage 3 gate is met. A pull
  request for stage 4 names v2.17.0 as the release that met it.
- The removal lands in steps that can each be reverted: the fallback and
  `--gtk` first, then the formula, then CI, then the guide.
- macOS 12–14 keep the command-line tools. The Finder apps stop opening
  there because their declared minimum becomes macOS 15; the release notes of
  that version repeat this, and v2.17.0 remains available for those systems.
- The client's terminal display options stay in the command-line tool. They
  were the last thing only GTK mode offered in a window on the Mac.
- Linux and Windows keep the GTK interface. This roadmap is about macOS only.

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
3. **The window keeps its statistics channel.** `-headless -report=-` is
   fixed and `-output=-` is refused. Sample bytes reach the window only when
   the user turns on **Show waterfall**: 256 bytes per sample, at most 96
   rows, in memory only, dropped when the session ends, and refused by the
   report parser when they were not asked for.
4. **Health stays local.** The server window reads `/live` and `/ready` from
   the `-http` address through loopback, without redirects, cookies,
   credentials or a proxy, exactly as before.
5. **Secrets are not persisted.** Endpoint URLs with credentials or a query
   string are used for the session only. Paths are stored; file contents are
   never read by the app.

## Remaining steps to a fully native app

These are stages 2 to 4 of the roadmap above, in the order they should land.

| Step | Removes | Notes |
| --- | --- | --- |
| Waterfall and histogram in the client window | GTK for the waterfall | Done in v2.17.0 as an explicit opt-in; see decision 3. |
| Server activity in the server window | GTK for server figures | Done in v2.17.0. Reads `/metrics` only from the loopback listener the window monitors, without redirects, cookies, credentials or a proxy. |
| Certificate setup sheet | GTK for guided HTTPS | Done in v2.17.0. Runs `entropy-server generate-cert -if-missing` into a folder the user chooses and turns on a loopback HTTPS listener. |
| Native windows on macOS 13 and 14 | GTK on those versions | Blocked: GitHub retired its hosted macOS 13 and 14 runners, so neither can be tested and neither is claimed. The code needs only the availability gate lowered; it must first be exercised on a real Mac of that version. |
| Retire the GTK fallback on macOS | The Homebrew dependency of the apps and of the formula | Stage 4. Only after the native release has shipped and met its gate. |
| One universal app and disk image | Two downloads per release | Build both slices and join them before signing. |
| App icon, menu-bar status, start at login | Nothing | Presentation and convenience. |
| App Sandbox | Nothing | The server needs incoming connections, the client outgoing ones, and both need user-selected files. The bundled helper must inherit the sandbox. |

Each step should keep the tests that run without Homebrew
(`scripts/test_native_monitor.py`) as its gate, and state in the Mac guide
which macOS versions were actually exercised.
