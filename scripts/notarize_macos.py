#!/usr/bin/env python3
"""Sign one trusted Darwin package pair without executing any packaged code."""

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import uuid
import zipfile

from build_macos_apps import (ARCHES, ROLES, archive_version, bundle_info, extract_inputs,
                              file_digest, native, verify_extracted, verify_signature)
from check_release_downloads import read_checksums
from macos_disk_image import create_image
from native_release import verified_macos_archive
from release_notes import requires_disk_images


def unpack_apps(archive, stage, inputs, metadata):
    """Accept only the two original bundles, with the same resources as the TAR."""
    resources = {path.relative_to(inputs).as_posix(): path for path in inputs.rglob("*")
                 if path.is_file() and path.name not in ("entropy-server", "entropy-client")}
    expected = {}
    for role, info in metadata.items():
        base = info["CFBundleName"] + ".app/Contents/"
        for name in ("Info.plist", "MacOS/entropy-gui", "Helpers/entropy-" + role, "_CodeSignature/CodeResources"):
            expected[base + name] = None
        expected.update({base + "Resources/" + name: path for name, path in resources.items()})
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            if entry.is_dir():
                continue
            if entry.filename not in expected or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG):
                raise ValueError("unexpected or linked Finder input: " + entry.filename)
            original = expected.pop(entry.filename)
            path = stage / entry.filename
            path.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            path.chmod((entry.external_attr >> 16) & 0o777)
            if original and file_digest(original) != file_digest(path):
                raise ValueError("Finder resource differs from portable package: " + entry.filename)
    if expected:
        raise ValueError("missing Finder bundle files")


def rewrite_tar(original, signed, inputs):
    """Preserve the complete portable payload, replacing just the two Mach-O files."""
    seen = set()
    with tarfile.open(original, "r:gz") as source, tarfile.open(signed, "w:gz") as target:
        for entry in source:
            path = PurePosixPath(entry.name)
            if (path.is_absolute() or ".." in path.parts or path in seen
                    or not (entry.isfile() or entry.isdir())):
                raise ValueError("unsafe or duplicate portable entry: " + entry.name)
            seen.add(path)
            if entry.name in ("entropy-server", "entropy-client"):
                entry.size = (inputs / entry.name).stat().st_size
                entry.pax_headers.pop("size", None)
                with (inputs / entry.name).open("rb") as stream:
                    target.addfile(entry, stream)
            else:
                target.addfile(entry, source.extractfile(entry) if entry.isfile() else None)


def verify_pair(stage, inputs, metadata, cpu, requirement, *, stapled):
    evidence = {}
    for role, info in metadata.items():
        app = stage / (info["CFBundleName"] + ".app")
        cli = inputs / ("entropy-" + role)
        helper = app / "Contents/Helpers" / cli.name
        for path in (cli, helper, app):
            native("/usr/bin/codesign", "--verify", "--strict", requirement, path)
        identity = verify_signature(cli, info["CFBundleIdentifier"] + ".cli", developer_id=True)
        evidence[role] = verify_extracted(stage, role, info, cpu, developer_id=True, execute=False)
        if evidence[role]["helper"] != {"cdhash": identity, "sha256": file_digest(cli)}:
            raise ValueError("signed CLI differs from app helper: " + role)
        if stapled:
            native("/usr/bin/xcrun", "stapler", "validate", app)
    return evidence


def submit(folder, keychain):
    submission = folder.parent / "submission.zip"
    native("/usr/bin/ditto", "-c", "-k", "--keepParent", folder, submission)
    return submit_file(submission, keychain)


def submit_file(submission, keychain):
    response = json.loads(subprocess.check_output([
        "/usr/bin/xcrun", "notarytool", "submit", submission, "--keychain-profile", "entropy-notary",
        "--keychain", keychain, "--wait", "--timeout", "30m", "--output-format", "json",
    ], text=True, timeout=1920))
    submission_id = uuid.UUID(str(response.get("id")))
    if not submission_id.int or response.get("status") != "Accepted":
        raise ValueError(f"Apple did not accept submission {submission_id}")
    print("Apple accepted submission", submission_id)
    return str(submission_id)


def sign_image(apps, image, identity, keychain, requirement):
    create_image(apps, image)
    native("/usr/bin/codesign", "--force", "--sign", identity, "--keychain", keychain,
           "--timestamp", "--identifier", "org.fantuz.entropy-service.disk", image)
    native("/usr/bin/codesign", "--verify", "--strict", requirement, image)
    submission = submit_file(image, keychain)
    native("/usr/bin/xcrun", "stapler", "staple", image)
    native("/usr/bin/xcrun", "stapler", "validate", image)
    native("/usr/bin/codesign", "--verify", "--strict", requirement, image)
    return {"name": image.name, "sha256": file_digest(image), "id": submission,
            "status": "Accepted", "stapled": True}


def notarize(archive, apps, arch, version, source_sha, output):
    cpu = ARCHES[arch]
    if sys.platform != "darwin" or platform.machine() != cpu:
        raise ValueError(f"signing requires native macOS {cpu}")
    if archive_version(archive, arch) != version or native("/usr/bin/git", "rev-parse", "HEAD") != source_sha:
        raise ValueError("wrong archive version or source revision")
    if read_checksums(archive.parent / "checksums.txt").get(archive.name) != file_digest(archive):
        raise ValueError("original portable checksum mismatch")
    original_zip, original_json = verified_macos_archive(apps, archive.parent, version, source_sha, arch)
    receipt = json.loads(original_json.read_text(encoding="utf-8"))
    fingerprint, team = os.environ["APPLE_SIGN_ID"], os.environ["APPLE_TEAM_ID"]
    keychain = Path(os.environ["APPLE_KEYCHAIN"])
    if (not re.fullmatch("[0-9a-fA-F]{40}", fingerprint) or not re.fullmatch("[A-Z0-9]{10}", team)
            or not keychain.is_absolute() or not keychain.is_file()):
        raise ValueError("invalid Developer ID identity or temporary keychain")
    requirement = (f'-R=anchor apple generic and certificate leaf = H"{fingerprint}" '
                   f'and certificate leaf[subject.OU] = "{team}"')
    sign = ("/usr/bin/codesign", "--force", "--sign", fingerprint, "--keychain", keychain,
            "--options", "runtime", "--timestamp")
    output.mkdir(parents=True, exist_ok=True)
    if output.is_symlink() or any(output.iterdir()):
        raise ValueError("expected an empty output directory")
    with tempfile.TemporaryDirectory(prefix="signing-", dir=output) as temp:
        work = Path(temp)
        inputs, stage, final = work / "portable", work / "apps", work / "final"
        final.mkdir()
        metadata = {role: bundle_info(role, version) for role in ROLES}
        extract_inputs(archive, inputs)
        unpack_apps(original_zip, stage, inputs, metadata)
        for role, info in metadata.items():
            actual = verify_extracted(stage, role, info, cpu, execute=False)
            if actual != receipt["executables"][role]:
                raise ValueError("original app differs from the qualified input: " + role)

        # The signed portable tools double as the helpers inside the Finder apps.
        for role, info in metadata.items():
            cli = inputs / ("entropy-" + role)
            native(*sign, "--identifier", info["CFBundleIdentifier"] + ".cli", cli)
            app = stage / (info["CFBundleName"] + ".app")
            shutil.copyfile(cli, app / "Contents/Helpers" / cli.name)
            native(*sign, app)
        signed = final / archive.name
        rewrite_tar(archive, signed, inputs)
        before = verify_pair(stage, inputs, metadata, cpu, requirement, stapled=False)
        submission = work / "Entropy Service"
        shutil.copytree(stage, submission)
        for role in ROLES:
            shutil.copy2(inputs / ("entropy-" + role), submission)
        submission_id = submit(submission, keychain)
        for info in metadata.values():
            app = stage / (info["CFBundleName"] + ".app")
            native("/usr/bin/xcrun", "stapler", "staple", app)
            native("/usr/bin/xcrun", "stapler", "validate", app)

        # Check the actual redistributed bytes, including both tickets after extraction.
        zipped = final / original_zip.name
        native("/usr/bin/ditto", "-c", "-k", stage, zipped)
        reopened, portable = work / "Moved Apps", work / "Moved CLI"
        native("/usr/bin/ditto", "-x", "-k", zipped, reopened)
        extract_inputs(signed, portable)
        after = verify_pair(reopened, portable, metadata, cpu, requirement, stapled=True)
        if before != after:
            raise ValueError("signed executables changed during packaging")
        receipt.update(schema=3, signing="developer-id", sha256=file_digest(zipped), executables=after,
                       original_portable_sha256=receipt["portable_sha256"], portable_sha256=file_digest(signed),
                       notarization={"id": submission_id, "status": "Accepted", "stapled": list(ROLES)})
        if requires_disk_images(version):
            image = zipped.with_suffix(".dmg")
            receipt.update(schema=4, disk_image=sign_image(stage, image, fingerprint, keychain, requirement))
        evidence = final / original_json.name
        evidence.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        verified_macos_archive(final, archive.parent, version, source_sha, arch, require_notarized=True)
        for path in sorted(final.iterdir()):
            path.replace(output / path.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "apps", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--arch", choices=ARCHES, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-sha", required=True)
    notarize(**vars(parser.parse_args()))


if __name__ == "__main__":
    main()
