#!/bin/bash
# Exercise this checkout's tap against its pinned public release archives.
set -euo pipefail
brew tap fantuz/entropy-service "file://${GITHUB_WORKSPACE:?missing CI checkout}"
test "$(git -C "$(brew --repository fantuz/entropy-service)" rev-parse HEAD)" = "${GITHUB_SHA:?missing CI commit}"
brew install --formula fantuz/entropy-service/entropy-service
prefix=$(brew --prefix fantuz/entropy-service/entropy-service)
# Homebrew reads a formula of a third-party tap only while it is trusted, which
# installing it by full name makes it. Read the pinned version now.
formula_version=$(brew info --json=v2 --formula fantuz/entropy-service/entropy-service |
    jq -er '.formulae[0].versions.stable')

# The formula installs the two command-line tools and nothing else: no
# Homebrew dependency, no GTK launcher and no Python module.
brew test fantuz/entropy-service/entropy-service
test -z "$(brew deps --formula fantuz/entropy-service/entropy-service)"
for role in server client; do
    test "$("$prefix/bin/entropy-$role" -describe-json | jq -er .role)" = "$role"
    test ! -e "$prefix/bin/entropy-$role-gui"
done
test ! -e "$prefix/libexec"

# The cask installs the notarized Finder apps of the same release. Check the
# installed bundles the way the Mac guide describes.
brew install --cask fantuz/entropy-service/entropy-service
brew info --json=v2 --cask fantuz/entropy-service/entropy-service |
    jq -e '.casks[0].depends_on.macos == {">=": ["15"]}' >/dev/null
version=$(brew info --json=v2 --cask fantuz/entropy-service/entropy-service | jq -er '.casks[0].version')
test "$version" = "$formula_version"
for role in Server Client; do
    app="/Applications/Entropy $role.app"
    test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")" = "$version"
    test "$(/usr/libexec/PlistBuddy -c 'Print :LSMinimumSystemVersion' "$app/Contents/Info.plist")" = 15.0
    /usr/bin/codesign --verify --deep --strict --verbose=4 "$app"
    /usr/bin/xcrun stapler validate "$app"
    # Two executables and the notices: no GTK file inside the apps.
    test ! -e "$app/Contents/Resources/entropy_gui" && test ! -e "$app/Contents/Resources/entropy-gui-macos"
    helper="$app/Contents/Helpers/entropy-$(tr '[:upper:]' '[:lower:]' <<<"$role")"
    test "$("$helper" -describe-json | jq -er .role)" = "$(tr '[:upper:]' '[:lower:]' <<<"$role")"
done
brew uninstall --cask fantuz/entropy-service/entropy-service
test ! -e "/Applications/Entropy Server.app" && test ! -e "/Applications/Entropy Client.app"
