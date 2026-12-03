#!/usr/bin/env python3
"""Check (or update with --write) the tap's pins against a published stable release."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile
from urllib.request import urlopen

from check_release_downloads import read_checksums


REPOSITORY = "fantuz/entropy-service"
DOWNLOAD = f"https://github.com/{REPOSITORY}/releases/download"
FORMULA = Path(__file__).resolve().parents[1] / "Formula/entropy-service.rb"
ARCHES = {"arm": "arm64", "intel": "amd64"}


def formula_for_release(current, tag, release, manifest):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("expected a stable tag such as v2.9.5")
    if release["tag_name"] != tag or release["draft"] or release["prerelease"] or not release["published_at"]:
        raise ValueError(f"{tag} is not a published stable release")

    assets = {asset["name"]: asset for asset in release["assets"]}
    if len(assets) != len(release["assets"]):
        raise ValueError("release contains duplicate asset names")

    def check_digest(name, digest):
        asset = assets.get(name, {})
        if asset.get("state") != "uploaded" or asset.get("digest") != f"sha256:{digest}":
            raise ValueError(f"missing asset or digest mismatch for {name}")

    check_digest("checksums.txt", hashlib.sha256(manifest.read_bytes()).hexdigest())
    checksums = read_checksums(manifest)
    version = tag[1:]
    updated, count = re.subn(r'^  version "[^"]+"$', f'  version "{version}"', current, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("expected exactly one formula version")
    for cpu, arch in ARCHES.items():
        name = f"entropy-service_{version}_darwin_{arch}.tar.gz"
        if name not in checksums:
            raise ValueError(f"checksum manifest lacks {name}")
        digest = checksums[name]
        check_digest(name, digest)
        pattern = rf'^  on_{cpu} do\n    url "[^"]+"\n    sha256 "[0-9a-f]{{64}}"\n  end$'
        block = f'  on_{cpu} do\n    url "{DOWNLOAD}/{tag}/{name}"\n    sha256 "{digest}"\n  end'
        updated, count = re.subn(pattern, block, updated, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f"expected exactly one on_{cpu} archive pin")
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", help="published stable release, e.g. v2.9.5")
    parser.add_argument("--write", action="store_true", help="update Formula/entropy-service.rb")
    args = parser.parse_args()
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.tag):
        parser.error("expected a stable tag such as v2.9.5")

    with urlopen(f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{args.tag}", timeout=30) as response:
        release = json.load(response)
    with tempfile.TemporaryDirectory() as temporary:
        manifest = Path(temporary) / "checksums.txt"
        with urlopen(f"{DOWNLOAD}/{args.tag}/checksums.txt", timeout=30) as response:
            manifest.write_bytes(response.read())
        current = FORMULA.read_text()
        updated = formula_for_release(current, args.tag, release, manifest)
    if current != updated:
        if not args.write:
            raise SystemExit(f"Formula differs from {args.tag}. Review and rerun with --write to update.")
        FORMULA.write_text(updated)
    print(f"Verified Homebrew archive URLs and checksums for {args.tag} (Intel and Apple Silicon)")


if __name__ == "__main__":
    main()
