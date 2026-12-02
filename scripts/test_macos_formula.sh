#!/bin/bash
# Exercise this checkout's tap against its pinned public release archives.
set -euo pipefail
brew tap fantuz/entropy-service "file://${GITHUB_WORKSPACE:?missing CI checkout}"
test "$(git -C "$(brew --repository fantuz/entropy-service)" rev-parse HEAD)" = "${GITHUB_SHA:?missing CI commit}"
brew install --formula fantuz/entropy-service/entropy-service
# brew --prefix returns the opt symlink. Track the installed payload across
# both the GTK probe and actual commands, including any unexpected __pycache__.
prefix=$(brew --prefix fantuz/entropy-service/entropy-service)
python3 scripts/macos_installed_tree.py "$prefix/libexec" brew test fantuz/entropy-service/entropy-service
