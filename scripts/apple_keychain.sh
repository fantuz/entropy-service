#!/usr/bin/env bash
# Credentials exist only for this tag-only, reviewed step on a fresh hosted Mac.
set +x
set -euo pipefail
umask 077
# shellcheck source=scripts/apple_signing_lib.sh
. "$(dirname "$0")/apple_signing_lib.sh"
version=$(cat VERSION)
[[ $(uname -s) == Darwin && ${GITHUB_ACTIONS:-} == true &&
   ${GITHUB_REPOSITORY:-} == fantuz/entropy-service && ${GITHUB_EVENT_NAME:-} == push &&
   $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && ${GITHUB_REF:-} == "refs/tags/v$version" &&
   $(git rev-parse HEAD) == "$GITHUB_SHA" && $(git rev-parse "$GITHUB_REF^{commit}") == "$GITHUB_SHA" ]] || {
    echo 'A verified Entropy Service release tag is required.' >&2
    exit 1
}
[[ $MACOS_ARCH == amd64 || $MACOS_ARCH == arm64 ]] || exit 1
: "${APPLE_CERTIFICATE_P12:?}" "${APPLE_CERTIFICATE_PASSWORD:?}" "${APPLE_TEAM_ID:?}" "${APPLE_SIGN_ID:?}"
: "${APPLE_API_ISSUER:?}" "${APPLE_API_KEY_ID:?}" "${APPLE_API_KEY_P8:?}"
[[ $APPLE_SIGN_ID =~ ^[0-9A-Fa-f]{40}$ && $APPLE_TEAM_ID =~ ^[A-Z0-9]{10}$ ]] || exit 1

private=$(mktemp -d "$RUNNER_TEMP/entropy-signing.XXXXXXXX")
export APPLE_KEYCHAIN="$private/entropy.keychain-db"
cleanup() {
    # Give the user's keychain search list back before the keychain goes.
    keychain_search_list_restore "$private/search-list" >/dev/null 2>&1 || true
    security delete-keychain "$APPLE_KEYCHAIN" >/dev/null 2>&1 || true
    rm -f "$private/identity.p12" "$private/issuer.cer" "$private/notary.p8" "$private/search-list"
    rmdir "$private" || true
}
trap cleanup EXIT
# Check both encodings before a keychain exists or any host is contacted,
# then drop exported private values before invoking tools that don't need them.
decode_p12 "$APPLE_CERTIFICATE_P12" "$private/identity.p12"
p12_password=$APPLE_CERTIFICATE_PASSWORD
decode_p8 "$APPLE_API_KEY_P8" "$private/notary.p8"
unset APPLE_CERTIFICATE_P12 APPLE_CERTIFICATE_PASSWORD APPLE_API_KEY_P8

# Pin the public G2 intermediate. Never alter system trust settings.
curl --fail --silent --show-error --max-time 45 --retry 2 \
    https://www.apple.com/certificateauthority/DeveloperIDG2CA.cer -o "$private/issuer.cer"
(cd "$private" && echo 'f16cd3c54c7f83cea4bf1a3e6a0819c8aaa8e4a1528fd144715f350643d2df3a  issuer.cer' | shasum -a 256 -c -)
password=$(openssl rand -hex 32)
security create-keychain -p "$password" "$APPLE_KEYCHAIN"
security set-keychain-settings -lut 5400 "$APPLE_KEYCHAIN"
security unlock-keychain -p "$password" "$APPLE_KEYCHAIN"
security import "$private/issuer.cer" -k "$APPLE_KEYCHAIN"
security import "$private/identity.p12" -P "$p12_password" -k "$APPLE_KEYCHAIN" -T /usr/bin/codesign
unset p12_password
rm -f "$private/identity.p12"
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$password" "$APPLE_KEYCHAIN" >/dev/null
unset password
# codesign finds the pinned intermediate through the search list. Add the
# temporary keychain in front of the existing entries; cleanup restores them.
keychain_search_list_prepend "$APPLE_KEYCHAIN" "$private/search-list"
security find-identity -v -p codesigning "$APPLE_KEYCHAIN" |
    awk -v id="$APPLE_SIGN_ID" 'toupper($2) == toupper(id) && /"Developer ID Application: / { found=1 }
        END { exit !found }' || {
    echo 'No matching Developer ID Application signing identity in the temporary keychain.' >&2
    exit 1
}

xcrun notarytool store-credentials entropy-notary --keychain "$APPLE_KEYCHAIN" \
        --key "$private/notary.p8" --key-id "$APPLE_API_KEY_ID" --issuer "$APPLE_API_ISSUER"
rm -f "$private/notary.p8"
unset APPLE_API_ISSUER APPLE_API_KEY_ID

python3 scripts/notarize_macos.py \
    --archive "macos-downloads/entropy-service_${version}_darwin_${MACOS_ARCH}.tar.gz" \
    --apps unsigned-apps --output signed-apps --arch "$MACOS_ARCH" \
    --version "$version" --source-sha "$GITHUB_SHA"
