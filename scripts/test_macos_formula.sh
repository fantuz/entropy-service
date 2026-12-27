#!/bin/bash
# Exercise this checkout's tap against its pinned public release archives.
set -euo pipefail
brew tap fantuz/entropy-service "file://${GITHUB_WORKSPACE:?missing CI checkout}"
test "$(git -C "$(brew --repository fantuz/entropy-service)" rev-parse HEAD)" = "${GITHUB_SHA:?missing CI commit}"
brew install --formula fantuz/entropy-service/entropy-service
prefix=$(brew --prefix fantuz/entropy-service/entropy-service)
# Read the pinned version while the formula is installed: Homebrew stops
# reading a formula of a third-party tap once it has been uninstalled.
formula_version=$(brew info --json=v2 --formula fantuz/entropy-service/entropy-service |
    jq -er '.formulae[0].versions.stable')

# Releases after v2.17.0 install the two command-line tools and nothing else.
check_native_formula() {
    local tap=$1 keg role
    keg=$(brew --prefix "$tap/entropy-service")
    brew test "$tap/entropy-service"
    test -z "$(brew deps --formula "$tap/entropy-service")"
    for role in server client; do
        test "$("$keg/bin/entropy-$role" -describe-json | jq -er .role)" = "$role"
        test ! -e "$keg/bin/entropy-$role-gui"
    done
    test ! -e "$keg/libexec"
}

if ! brew info --json=v2 --formula fantuz/entropy-service/entropy-service |
        jq -e '.formulae[0].dependencies | index("gtk4")' >/dev/null; then
    check_native_formula fantuz/entropy-service
else
# Track the installed tree across the sandboxed CLI tests and the real desktop
# probes, including any unexpected __pycache__ written by the release launcher.
python3 scripts/macos_installed_tree.py "$prefix/libexec" /bin/bash -eu -o pipefail -s -- "$prefix" "$(brew --prefix)" <<'CHECK'
prefix=$1
brew_prefix=$2
libexec=$(cd "$prefix/libexec" && pwd -P)
brew test fantuz/entropy-service/entropy-service

# This runs under the logged-in user. Importing Gtk can connect to WindowServer.
export PATH="$brew_prefix/bin:$PATH"
export COLUMNS=255
probe='import sys, gi
from pathlib import Path
gi.require_foreign("cairo", "Context")
sys.path.insert(0, sys.argv[1])
import entropy_gui.app
assert Path(entropy_gui.app.__file__).resolve() == Path(sys.argv[1]) / "entropy_gui/app.py"'
if ! "$libexec/entropy-gui-macos" --python-check -B -c "$probe" "$libexec"; then
    # The pinned v2.9.5 launcher suppresses native import errors while searching.
    # Reveal them on failure, including dyld messages and Python crash locations.
    for python in "$brew_prefix/bin/python3" "$brew_prefix"/opt/python@*/bin/python3.*; do
        [[ -x "$python" && "${python##*/}" =~ ^python3(\.[0-9]+)?$ ]] || continue
        printf 'GTK import diagnostics for %s\n' "$python" >&2
        "$python" -B -X faulthandler -c "$probe" "$libexec" || :
    done
    exit 1
fi
for role in server client; do
    help=$("$prefix/bin/entropy-$role-gui" --help)
    if ! grep -Fq -- "$libexec/entropy-$role" <<<"$help"; then
        printf 'Unexpected %s GUI help output:\n%s\n' "$role" "$help" >&2
        exit 1
    fi
done
CHECK

# Rehearse the recipes that the first release after v2.17.0 will get. They
# keep today's pins, so this proves on a Mac that the native formula installs
# and that the cask's macOS requirement is understood, before a release needs it.
preview=$(mktemp -d)
python3 scripts/update_homebrew_formula.py --native-preview "$preview"
git -C "$preview" init --quiet
git -C "$preview" add Formula Casks
git -C "$preview" -c user.name=CI -c user.email=ci@invalid commit --quiet -m 'Native preview'
brew uninstall --formula fantuz/entropy-service/entropy-service
brew tap fantuz/entropy-preview "file://$preview"
brew install --formula fantuz/entropy-preview/entropy-service
check_native_formula fantuz/entropy-preview
# Homebrew must read the cask and report a macOS 15 requirement for it. It
# reads a cask from a third-party tap only once that cask is trusted; installing
# by full name does that for the real tap, reading alone does not. A Homebrew
# without tap trust has no such command and needs none.
brew trust --cask fantuz/entropy-preview/entropy-service || true
brew info --json=v2 --cask fantuz/entropy-preview/entropy-service | jq -c '.casks[0].depends_on'
brew info --json=v2 --cask fantuz/entropy-preview/entropy-service |
    jq -e '.casks[0].depends_on.macos == {">=": ["15"]}' >/dev/null
brew uninstall --formula fantuz/entropy-preview/entropy-service
brew untap fantuz/entropy-preview
fi

# The cask installs the notarized Finder apps of the same release and needs no
# GTK package. Check the installed bundles the way the Mac guide describes.
brew install --cask fantuz/entropy-service/entropy-service
version=$(brew info --json=v2 --cask fantuz/entropy-service/entropy-service | jq -er '.casks[0].version')
test "$version" = "$formula_version"
for role in Server Client; do
    app="/Applications/Entropy $role.app"
    test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")" = "$version"
    /usr/bin/codesign --verify --deep --strict --verbose=4 "$app"
    /usr/bin/xcrun stapler validate "$app"
    helper="$app/Contents/Helpers/entropy-$(tr '[:upper:]' '[:lower:]' <<<"$role")"
    test "$("$helper" -describe-json | jq -er .role)" = "$(tr '[:upper:]' '[:lower:]' <<<"$role")"
    # Apps of the native-only releases declare macOS 15 and hold no GTK files.
    if [[ $(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$app/Contents/Info.plist") != 12.* ]]; then
        test "$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$app/Contents/Info.plist")" = 15.0
        test ! -e "$app/Contents/Resources/entropy_gui" && test ! -e "$app/Contents/Resources/entropy-gui-macos"
    fi
done
brew uninstall --cask fantuz/entropy-service/entropy-service
test ! -e "/Applications/Entropy Server.app" && test ! -e "/Applications/Entropy Client.app"
