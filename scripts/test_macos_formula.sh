#!/bin/bash
# Exercise this checkout's tap against its pinned public release archives.
set -euo pipefail
brew tap fantuz/entropy-service "file://${GITHUB_WORKSPACE:?missing CI checkout}"
test "$(git -C "$(brew --repository fantuz/entropy-service)" rev-parse HEAD)" = "${GITHUB_SHA:?missing CI commit}"
brew install --formula fantuz/entropy-service/entropy-service
prefix=$(brew --prefix fantuz/entropy-service/entropy-service)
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

# The cask installs the notarized Finder apps of the same release and needs no
# GTK package. Check the installed bundles the way the Mac guide describes.
brew install --cask fantuz/entropy-service/entropy-service
version=$(brew info --json=v2 --cask fantuz/entropy-service/entropy-service | jq -er '.casks[0].version')
test "$version" = "$(brew info --json=v2 --formula fantuz/entropy-service/entropy-service | jq -er '.formulae[0].versions.stable')"
for role in Server Client; do
    app="/Applications/Entropy $role.app"
    test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")" = "$version"
    /usr/bin/codesign --verify --deep --strict --verbose=4 "$app"
    /usr/bin/xcrun stapler validate "$app"
    helper="$app/Contents/Helpers/entropy-$(tr '[:upper:]' '[:lower:]' <<<"$role")"
    test "$("$helper" -describe-json | jq -er .role)" = "$(tr '[:upper:]' '[:lower:]' <<<"$role")"
done
brew uninstall --cask fantuz/entropy-service/entropy-service
test ! -e "/Applications/Entropy Server.app" && test ! -e "/Applications/Entropy Client.app"
