#!/usr/bin/env python3
"""Build, seal and re-open the Finder apps from a checksummed Darwin CLI archive."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

from check_release_downloads import read_checksums

GUI = Path(__file__).resolve().parents[1] / "tools/desktop-gui"
SWIFT_UI = GUI.parent / "native-macos"
ARCHES = {"amd64": "x86_64", "arm64": "arm64"}
ROLES = ("server", "client")
FINDER_MINIMUM = "12.0"  # Matches the published Darwin CLIs.
NOTICES = ("LICENSE", "WORDLIST_NOTICES.txt", "QUANTIS_NOTICES.txt")
SCRIPTS = ("entropy-gui-macos", "entropy-gui")
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*)?"


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive_version(archive, arch):
    match = re.fullmatch(rf"entropy-service_({VERSION})_darwin_{arch}\.tar\.gz", archive.name)
    if not match:
        raise ValueError(f"expected a versioned {arch} Darwin archive, got {archive.name}")
    return match[1]


def extract_inputs(archive, folder):
    """Copy only known regular inputs. No archive-controlled extraction paths."""
    modules = {"entropy_gui/" + p.name for p in (GUI / "entropy_gui").glob("*.py")}
    executables = {*SCRIPTS, "entropy-server", "entropy-client"}
    missing = {*NOTICES, *executables, *modules}
    wanted = missing.copy()
    with tarfile.open(archive, "r:gz") as source:
        for member in source:
            if member.name not in wanted:
                continue
            if member.name not in missing or not member.isfile():
                raise ValueError(f"duplicate or non-regular package input: {member.name}")
            path = folder / member.name
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.extractfile(member) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            path.chmod(0o755 if member.name in executables else 0o644)
            missing.remove(member.name)
    if missing:
        raise ValueError("missing portable package inputs: " + ", ".join(sorted(missing)))


def native(*args, stdin=None):
    return subprocess.run(args, input=stdin, text=True, stdout=subprocess.PIPE,
                          check=True, timeout=90).stdout.strip()


def deployment_target(binary):
    commands = native("/usr/bin/otool", "-l", binary)
    version = re.search(r"^\s*minos\s+([0-9.]+)\s*$", commands, re.M)
    if not version:
        version = re.search(r"\bcmd LC_VERSION_MIN_MACOSX\s+cmdsize \d+\s+version ([0-9.]+)", commands)
    if not version:
        raise ValueError(f"no macOS deployment target in {binary}")
    return version[1]


def version_components(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", value):
        raise ValueError(f"invalid macOS version: {value!r}")
    return tuple(map(int, (value.split(".") + ["0", "0"])[:3]))


def check_deployment(plist_minimum, launcher_minimum, helper_minimum):
    pinned = version_components(FINDER_MINIMUM)
    if version_components(plist_minimum) != pinned or version_components(launcher_minimum) != pinned:
        raise ValueError(f"Info.plist ({plist_minimum}) and Finder launcher ({launcher_minimum}) "
                         f"must both target macOS {FINDER_MINIMUM}")
    if version_components(helper_minimum) > pinned:
        raise ValueError(f"CLI helper requires {helper_minimum}, above Finder target {FINDER_MINIMUM}")


def check_system_libraries(listing):
    # The native launcher and Go CLI link system libraries only. GTK belongs
    # to a separate Homebrew Python process selected at launch.
    dependencies = listing.splitlines()[1:]
    if not dependencies:
        raise ValueError("otool reported no linked libraries")
    for line in dependencies:
        path, marker, _ = line.strip().partition(" (compatibility version ")
        if not marker or not path.startswith(("/usr/lib/", "/System/Library/")) or ".." in Path(path).parts:
            raise ValueError(f"unexpected native library in Finder executable: {line.strip()}")


def bundle_info(role, version):
    return {
        "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": "Entropy " + role.title(), "CFBundleExecutable": "entropy-gui",
        "CFBundleIdentifier": "org.fantuz.entropy-service." + role,
        "CFBundleVersion": version.split("-")[0], "CFBundleShortVersionString": version.split("-")[0],
        "EntropyView": role, "LSMinimumSystemVersion": FINDER_MINIMUM, "NSHighResolutionCapable": True,
    }


def sign(path, identifier):
    native("/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none",
           "--identifier", identifier, path)


def signature_cdhash(detail, identifier, developer_id=False):
    lines = detail.splitlines()
    if "Identifier=" + identifier not in lines:
        raise ValueError(f"unexpected signature identifier for {identifier}")
    if developer_id:
        team = re.search(r"^TeamIdentifier=([A-Z0-9]{10})$", detail, re.M)
        if (not team or "Signature=adhoc" in lines
                or not any(line.startswith("Authority=Developer ID Application: ")
                           and line.endswith(f" ({team[1]})") for line in lines)
                or not re.search(r"^Timestamp=(?!none$).+", detail, re.M)
                or not re.search(r"\bflags=0x[0-9a-fA-F]+\([^)]*\bruntime\b", detail)):
            raise ValueError(f"expected a timestamped Developer ID runtime signature for {identifier}")
    elif "Signature=adhoc" not in lines:
        raise ValueError(f"expected ad-hoc signature for {identifier}")
    # codesign lists alternative CandidateCDHash and CDHashFull fields too.
    # CDHash is the selected, 20-byte code directory identifier.
    hashes = [line.removeprefix("CDHash=") for line in lines if line.startswith("CDHash=")]
    if len(hashes) != 1 or not re.fullmatch("[0-9a-fA-F]{40}", hashes[0]):
        raise ValueError(f"missing or ambiguous CDHash for {identifier}")
    return hashes[0].lower()


def verify_signature(path, identifier, executable=None, developer_id=False):
    requirement = ["-R=anchor apple generic"] if developer_id else []
    native("/usr/bin/codesign", "--verify", "--strict", *requirement, path)
    detail = subprocess.check_output(["/usr/bin/codesign", "--display", "--verbose=4", executable or path],
                                     stderr=subprocess.STDOUT, text=True)
    return signature_cdhash(detail, identifier, developer_id)


def make_bundle(root, role, inputs, launcher, info):
    contents = root / (info["CFBundleName"] + ".app") / "Contents"
    for sub in ("MacOS", "Resources", "Helpers"):
        (contents / sub).mkdir(parents=True)
    native("/usr/bin/plutil", "-convert", "xml1", "-o", contents / "Info.plist", "-",
           stdin=json.dumps(info))
    shutil.copy2(launcher, contents / "MacOS/entropy-gui")
    cli = "entropy-" + role
    helper = contents / "Helpers" / cli
    shutil.copy2(inputs / cli, helper)
    for name in (*NOTICES, *SCRIPTS):
        shutil.copy2(inputs / name, contents / "Resources" / name)
    shutil.copytree(inputs / "entropy_gui", contents / "Resources/entropy_gui")
    sign(helper, info["CFBundleIdentifier"] + ".cli")
    sign(contents.parent, info["CFBundleIdentifier"])


def verify_extracted(root, role, info, cpu, developer_id=False, *, execute=True):
    app = root / (info["CFBundleName"] + ".app")
    contents = app / "Contents"
    identifier = info["CFBundleIdentifier"]
    actual_info = json.loads(native("/usr/bin/plutil", "-convert", "json", "-o", "-", contents / "Info.plist"))
    helper = contents / "Helpers" / ("entropy-" + role)
    main = contents / "MacOS/entropy-gui"
    check_deployment(actual_info.get("LSMinimumSystemVersion"), deployment_target(main), deployment_target(helper))
    actual_info["LSMinimumSystemVersion"] = FINDER_MINIMUM  # Plist 12.0.0 and 12.0 are equivalent.
    if actual_info != info or not (contents / "_CodeSignature/CodeResources").is_file():
        raise ValueError(f"missing or incorrect application metadata or resource seal: {app}")
    for executable in (main, helper):
        if native("/usr/bin/lipo", "-archs", executable) != cpu:
            raise ValueError(f"expected thin {cpu} executable: {executable}")
        check_system_libraries(native("/usr/bin/otool", "-L", executable))
    executables = {
        "launcher": {"cdhash": verify_signature(app, identifier, main, developer_id), "sha256": file_digest(main)},
        "helper": {"cdhash": verify_signature(helper, identifier + ".cli", developer_id=developer_id),
                   "sha256": file_digest(helper)},
    }
    # codesign can rewrite Mach-O load commands. Exercise the finished helper
    # just as the GTK startup inspector does, without starting any listener.
    if execute:
        description = json.loads(native(helper, "-describe-json"))
        if description.get("role") != role or description.get("type") != "configuration":
            raise ValueError(f"unexpected packaged CLI configuration for {role}")
        if "--view" not in native(main, "--help"):
            raise ValueError(f"relocated {app.name} did not run its packaged GUI launcher")
    # Starting Python must not add bytecode or modify the sealed resources.
    native("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
    return executables


def build_launcher(cpu, launcher):
    """Produce the same thin binary for both roles, using only the macOS SDK."""
    if cpu not in ARCHES.values():
        raise ValueError("unexpected macOS target")
    adapter = launcher.with_suffix(".o")
    native("/usr/bin/xcrun", "clang", "-arch", cpu, "-mmacosx-version-min=" + FINDER_MINIMUM,
           "-Wall", "-Wextra", "-Werror", "-c", GUI / "macos/launcher.m", "-o", adapter)
    native("/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library",
           "-target", f"{cpu}-apple-macosx{FINDER_MINIMUM}", "-O",
           "-import-objc-header", GUI / "macos/Legacy.h", *sorted(SWIFT_UI.glob("*.swift")),
           adapter, "-framework", "Foundation", "-o", launcher)


def build(archive, arch, version, source_sha, output, *, stage_only=False):
    cpu = ARCHES[arch]
    if sys.platform != "darwin" or platform.machine() != cpu:
        raise ValueError(f"bundle qualification requires native macOS {cpu}")
    if not re.fullmatch("[0-9a-f]{40}", source_sha):
        raise ValueError("a full source commit is required")
    portable_sha = file_digest(archive)
    if read_checksums(archive.parent / "checksums.txt").get(archive.name) != portable_sha:
        raise ValueError("portable archive differs from its published build checksum")
    name = f"entropy-service_{version}_darwin_{arch}_gui"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="entropy apps ", dir=output) as temporary:
        work = Path(temporary)
        inputs, stage = work / "portable", work / "apps"
        extract_inputs(archive, inputs)
        launcher = work / "launcher"
        build_launcher(cpu, launcher)
        metadata = {role: bundle_info(role, version) for role in ROLES}
        for role, info in metadata.items():
            make_bundle(stage, role, inputs, launcher, info)
        zipped = work / (name + ".zip")
        # Archive stage contents; Finder can move the two independent apps separately.
        native("/usr/bin/ditto", "-c", "-k", "--norsrc", stage, zipped)
        unpacked = work / "Moved Applications"
        native("/usr/bin/ditto", "-x", "-k", zipped, unpacked)
        executables = {role: verify_extracted(unpacked, role, info, cpu, execute=not stage_only)
                       for role, info in metadata.items()}
        receipt = {
            "schema": 2, "source_sha": source_sha, "version": version, "arch": arch,
            "archive": zipped.name, "sha256": file_digest(zipped), "portable_sha256": portable_sha,
            "bundles": {role: info["CFBundleIdentifier"] for role, info in metadata.items()},
            "signing": "adhoc", "minimum_macos": FINDER_MINIMUM, "executables": executables,
        }
        evidence = work / (name + ".json")
        evidence.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        os.replace(zipped, output / zipped.name)
        os.replace(evidence, output / evidence.name)
    print(f"Verified extracted {arch} server and client apps: {receipt['sha256']}  {zipped.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--arch", choices=ARCHES, required=True)
    parser.add_argument("--version", help="also require the archive to match this version")
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--stage-only", action="store_true",
                        help="verify the staged bundles without running package code in a signing job")
    args = parser.parse_args()
    version = archive_version(args.archive, args.arch)
    if args.version is not None and args.version != version:
        parser.error("portable archive version differs from --version")
    build(args.archive.resolve(), args.arch, version, args.source_sha, args.output.resolve(), stage_only=args.stage_only)


if __name__ == "__main__":
    main()
