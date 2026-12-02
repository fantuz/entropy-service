#!/bin/bash
# Exercise this checkout's tap against its pinned public release archives.
set -euo pipefail
brew tap fantuz/entropy-service "file://${GITHUB_WORKSPACE:?missing CI checkout}"
test "$(git -C "$(brew --repository fantuz/entropy-service)" rev-parse HEAD)" = "${GITHUB_SHA:?missing CI commit}"
brew install --formula fantuz/entropy-service/entropy-service
brew test fantuz/entropy-service/entropy-service
