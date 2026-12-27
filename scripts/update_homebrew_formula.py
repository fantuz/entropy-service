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
CASK = Path(__file__).resolve().parents[1] / "Casks/entropy-service.rb"
ARCHES = {"arm": "arm64", "intel": "amd64"}
# The first stable release with signed, notarized disk images.
FIRST_DISK_IMAGE = (2, 16, 1)
# The last release whose Mac downloads include GTK. Later releases install
# the two command-line tools only, and their Finder apps need macOS 15.
LAST_GTK = (2, 17, 0)
GTK_DEPENDENCIES = ('  depends_on "gtk4"\n', '  depends_on "pygobject3"\n')
NATIVE_INSTALL = '''  def install
    bin.install "entropy-server", "entropy-client"
    doc.install "docs/macos.md", "WORDLIST_NOTICES.txt", "QUANTIS_NOTICES.txt"
  end

  test do
    %w[server client].each do |role|
      utility = bin/"entropy-#{role}"
      assert_equal role, JSON.parse(shell_output("#{utility} -describe-json")).fetch("role")
      refute_path_exists bin/"entropy-#{role}-gui"
    end
  end
end
'''
GTK_CASK = '''  depends_on macos: :monterey
'''
NATIVE_CASK = '''  depends_on macos: :sequoia
'''
GTK_CAVEATS = re.compile(r"\n  caveats <<~EOS\n.*?\n  EOS\n", re.DOTALL)


def after_gtk(version):
    return tuple(map(int, version.split("."))) > LAST_GTK


def native_formula(current):
    """Drop the GTK dependencies and Terminal launchers. Applying it twice changes nothing."""
    present = [line in current for line in GTK_DEPENDENCIES]
    start = current.find("  def install\n")
    if start < 0 or any(present) != all(present):
        raise ValueError("unexpected formula layout: cannot remove the GTK dependencies")
    for line in GTK_DEPENDENCIES:
        current = current.replace(line, "")
    return current[:current.index("  def install\n")] + NATIVE_INSTALL


def native_cask(current):
    """Require macOS 15 and drop the GTK advice. Applying it twice changes nothing."""
    if NATIVE_CASK not in current:
        if current.count(GTK_CASK) != 1:
            raise ValueError("unexpected cask layout: cannot raise the macOS requirement")
        current = current.replace(GTK_CASK, NATIVE_CASK)
    return GTK_CAVEATS.sub("", current)


def verified_checksums(tag, release, manifest):
    """Return a digest lookup that accepts only names the release and its manifest agree on."""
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

    def digest_for(name):
        if name not in checksums:
            raise ValueError(f"checksum manifest lacks {name}")
        check_digest(name, checksums[name])
        return checksums[name]

    return digest_for


def cask_for_release(current, tag, release, manifest):
    """Pin the Finder-app cask to the signed disk images of one release."""
    digest_for = verified_checksums(tag, release, manifest)
    version = tag[1:]
    if tuple(map(int, version.split("."))) < FIRST_DISK_IMAGE:
        raise ValueError("disk images start with v" + ".".join(map(str, FIRST_DISK_IMAGE)))
    updated, count = re.subn(r'^  version "[^"]+"$', f'  version "{version}"', current, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("expected exactly one cask version")
    digests = {cpu: digest_for(f"entropy-service_{version}_darwin_{arch}_gui.dmg") for cpu, arch in ARCHES.items()}
    pattern = r'^  sha256 arm:   "[0-9a-f]{64}",\n         intel: "[0-9a-f]{64}"$'
    block = f'  sha256 arm:   "{digests["arm"]}",\n         intel: "{digests["intel"]}"'
    updated, count = re.subn(pattern, block, updated, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("expected exactly one pair of cask disk-image pins")
    if after_gtk(version):
        return native_cask(updated)
    if NATIVE_CASK in updated:
        raise ValueError("this cask describes native-only apps and cannot be pinned to a GTK release")
    return updated


def formula_for_release(current, tag, release, manifest):
    digest_for = verified_checksums(tag, release, manifest)
    version = tag[1:]
    updated, count = re.subn(r'^  version "[^"]+"$', f'  version "{version}"', current, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("expected exactly one formula version")
    for cpu, arch in ARCHES.items():
        name = f"entropy-service_{version}_darwin_{arch}.tar.gz"
        digest = digest_for(name)
        pattern = rf'^  on_{cpu} do\n    url "[^"]+"\n    sha256 "[0-9a-f]{{64}}"\n  end$'
        block = f'  on_{cpu} do\n    url "{DOWNLOAD}/{tag}/{name}"\n    sha256 "{digest}"\n  end'
        updated, count = re.subn(pattern, block, updated, flags=re.MULTILINE)
        if count != 1:
            raise ValueError(f"expected exactly one on_{cpu} archive pin")
    if after_gtk(version):
        return native_formula(updated)
    if GTK_DEPENDENCIES[0] not in updated:
        raise ValueError("this formula describes native-only releases and cannot be pinned to a GTK release")
    return updated


def write_native_preview(directory):
    """Lay out a tap with the native recipes and the pins of the current files."""
    for path, convert in ((FORMULA, native_formula), (CASK, native_cask)):
        target = directory / path.parent.name / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(convert(path.read_text()))
    print(f"Wrote the native formula and cask with today's pins to {directory}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag", nargs="?", help="published stable release, e.g. v2.9.5")
    parser.add_argument("--write", action="store_true", help="update the formula and the cask")
    parser.add_argument("--native-preview", type=Path, metavar="DIRECTORY",
                        help="write the recipes that the first release after v%s will get, keeping "
                             "today's pins, so a Mac can install them before that release exists"
                             % ".".join(map(str, LAST_GTK)))
    args = parser.parse_args()
    if args.native_preview:
        if args.tag or args.write:
            parser.error("--native-preview takes no tag and writes only to its directory")
        write_native_preview(args.native_preview)
        return
    if not args.tag or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.tag):
        parser.error("expected a stable tag such as v2.9.5")

    with urlopen(f"https://api.github.com/repos/{REPOSITORY}/releases/tags/{args.tag}", timeout=30) as response:
        release = json.load(response)
    with tempfile.TemporaryDirectory() as temporary:
        manifest = Path(temporary) / "checksums.txt"
        with urlopen(f"{DOWNLOAD}/{args.tag}/checksums.txt", timeout=30) as response:
            manifest.write_bytes(response.read())
        pins = [(FORMULA, "Formula", formula_for_release), (CASK, "Cask", cask_for_release)]
        changes = []
        for path, label, pin in pins:
            current = path.read_text()
            updated = pin(current, args.tag, release, manifest)
            if current != updated:
                changes.append((path, label, updated))
    if changes and not args.write:
        labels = " and ".join(label for _, label, _ in changes)
        raise SystemExit(f"{labels} differs from {args.tag}. Review and rerun with --write to update.")
    for path, _, updated in changes:
        path.write_text(updated)
    print(f"Verified Homebrew archive, disk-image URLs and checksums for {args.tag} (Intel and Apple Silicon)")


if __name__ == "__main__":
    main()
