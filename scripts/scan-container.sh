#!/usr/bin/env bash
set -euo pipefail

image=$1
role=$2
output=$3
if [[ "$role" != server && "$role" != client ]]; then exit 2; fi
mkdir -p "$output"
image_id=$(docker image inspect "$image" --format '{{.Id}}')
trivy image --scanners vuln --format json --output "$output/$role.vulnerabilities.json" "$image"
trivy convert --format spdx-json --output "$output/$role.spdx.json" "$output/$role.vulnerabilities.json"
# Inspect the same merged filesystem Docker would use, without executing the image.
tmp=$(mktemp -d)
container=
cleanup() {
    if [[ -n "$container" ]]; then docker rm "$container" >/dev/null; fi
    rm -rf "$tmp"
}
trap cleanup EXIT
container=$(docker create "$image_id")
docker cp -L "$container:/etc/ssl/certs/ca-certificates.crt" "$tmp/ca-certificates.crt"
python3 scripts/check_container_scan.py "$output/$role.vulnerabilities.json" \
    --role "$role" --image-id "$image_id" --trust-bundle "$tmp/ca-certificates.crt"
