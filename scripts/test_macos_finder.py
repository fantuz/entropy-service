#!/usr/bin/env python3
"""Launch each relocated release app through macOS Launch Services and verify its window."""
import argparse
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile
import time

from build_macos_apps import (ARCHES, FINDER_MINIMUM, LAUNCHER_HELP, NOTICES, bundle_info, file_digest,
                              verify_extracted)
from macos_installed_tree import unchanged_tree
from macos_disk_image import create_image, verify_image
from release_notes import requires_disk_images


def app_process(app):
    # Match the unique temporary install, never another copy the user owns.
    paths = {str(base / "Contents/MacOS/entropy-gui") for base in (app, app.resolve(strict=True))}
    listing = subprocess.check_output(["/bin/ps", "-axww", "-o", "pid=,command="], text=True)
    for line in listing.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) != 2:
            continue
        if any(parts[1] == path or parts[1].startswith(path + " ") for path in paths):
            return int(parts[0]), parts[1]
    return None


def check_launcher_help(app):
    # A fast --help can exit before open -W installs its kevent watcher.
    # Wait on the actual child. The window test still uses Launch Services.
    executable = app / "Contents/MacOS/entropy-gui"
    output = subprocess.check_output([executable, "--help"], text=True, timeout=35)
    if LAUNCHER_HELP not in output:
        raise RuntimeError(f"{app.name} did not display the native launcher help")


def check_retired_options(app):
    """GTK mode ended with v2.17.0: its options are refused and open no window."""
    executable = app / "Contents/MacOS/entropy-gui"
    for option in (["--gtk"], ["--gtk", "--help"], ["--view", "client"]):
        result = subprocess.run([executable, *option], capture_output=True, text=True, timeout=35)
        if result.returncode != 64 or "Unsupported option: " + option[0] not in result.stderr or result.stdout:
            raise RuntimeError(f"{app.name} did not refuse the retired option {option[0]}")
    if app_process(app):
        raise RuntimeError(f"{app.name} left a process behind after refusing an option")


def check_native_contents(app):
    """The bundle holds two executables and the notices: no interpreter, script or module."""
    contents = app.resolve(strict=True) / "Contents"
    role = app.name.removeprefix("Entropy ").removesuffix(".app").lower()
    expected = {"Info.plist", "MacOS/entropy-gui", "Helpers/entropy-" + role, "_CodeSignature/CodeResources",
                *("Resources/" + name for name in NOTICES)}
    entries = list(contents.rglob("*"))
    if any(path.is_symlink() for path in entries):
        raise ValueError(f"unexpected link inside {app.name}")
    # Contents/CodeResources is the stapled ticket of a notarized app.
    actual = {path.relative_to(contents).as_posix() for path in entries if path.is_file()} - {"CodeResources"}
    if actual != expected:
        raise ValueError(f"unexpected files in {app.name}: {sorted(actual ^ expected)}")


def launch(app, role, window_probe, root):
    stderr = root / f"{role}-SwiftUI.log"
    stderr.touch()
    subprocess.run(["/usr/bin/open", "-n", "-a", app,
                    "--env", "PATH=/usr/bin:/bin:/usr/sbin:/sbin", "--stderr", stderr], check=True, timeout=30)
    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            found = app_process(app)
            if found:
                # Window titles require Screen Recording permission on newer
                # systems. Quartz exposes window ownership and geometry without it.
                subprocess.run([window_probe, str(found[0])], check=True, timeout=25)
                print(f"Verified {role} SwiftUI window with system PATH")
                break
            time.sleep(.2)
        else:
            raise RuntimeError(f"{role} app did not launch its packaged SwiftUI interface")
    finally:
        found = app_process(app)
        if found:
            os.kill(found[0], signal.SIGTERM)
            deadline = time.monotonic() + 8
            while app_process(app) and time.monotonic() < deadline:
                time.sleep(.1)
            if app_process(app):
                os.kill(found[0], signal.SIGKILL)
                raise RuntimeError(f"{role} SwiftUI Finder app did not close")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, required=True)
    parser.add_argument("--arch", choices=("arm64", "amd64"), required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--require-notarized", action="store_true")
    parser.add_argument("--os-major", type=int, required=True,
                        help="require the requested macOS generation even on a rerun")
    args = parser.parse_args()
    host = {"x86_64": "amd64", "arm64": "arm64"}.get(platform.machine())
    if sys.platform != "darwin" or args.arch != host:
        parser.error("run on the native macOS architecture of the delivered package")
    product = subprocess.check_output(["/usr/bin/sw_vers", "-productVersion"], text=True).strip()
    if product.split(".")[0] != str(args.os_major):
        raise ValueError(f"this job requires macOS {args.os_major}, got {product}")
    subprocess.run(["/usr/bin/sw_vers"], check=True)
    print(f"Machine architecture: {platform.machine()}", flush=True)
    for cmd in (["/usr/bin/xcodebuild", "-version"],
                ["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-version"],
                ["/usr/bin/xcrun", "clang", "--version"]):
        subprocess.run(cmd, check=True)
    archive, = args.packages.glob("*_darwin_" + args.arch + "_gui.zip")
    receipt = json.loads(archive.with_suffix(".json").read_text())
    disks = requires_disk_images(receipt["version"])
    expected = (4 if disks else 3, "developer-id") if args.require_notarized else (2, "adhoc")
    if ((receipt["schema"], receipt["signing"]) != expected or receipt["minimum_macos"] != FINDER_MINIMUM):
        raise ValueError("a native executable identity receipt is required")
    if args.require_notarized and receipt["notarization"]["status"] != "Accepted":
        raise ValueError("Apple did not accept this package")
    digest = file_digest(archive)
    if (receipt["source_sha"], receipt["arch"], receipt["archive"], receipt["sha256"]) != (
            args.source_sha, args.arch, archive.name, digest):
        raise ValueError(f"release evidence does not match {archive}")
    with tempfile.TemporaryDirectory(prefix="Relocated Entropy apps ") as tmp:
        root = Path(tmp).resolve()
        # Exercise a movable installation reached through a stable directory symlink,
        # like the opt path that points at a versioned Homebrew Cellar directory.
        payload = root / "Installed Apps" / receipt["version"]
        payload.mkdir(parents=True)
        alias = root / "Current Apps"
        alias.symlink_to(payload, target_is_directory=True)
        subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, payload], check=True)
        swift_build = ["/usr/bin/swift", "build", "--package-path", Path(__file__).with_name("macos-window-probe"),
                       "--scratch-path", root / "Swift build"]
        subprocess.run(swift_build, check=True, timeout=120)
        bin_path = subprocess.check_output([*swift_build, "--show-bin-path"], text=True, timeout=30).strip()
        window_probe = Path(bin_path) / "check-window"
        for role in ("server", "client"):
            info = bundle_info(role, receipt["version"])
            app = alias / (info["CFBundleName"] + ".app")
            with unchanged_tree(app):
                if args.require_notarized:
                    subprocess.run(["/usr/bin/xcrun", "stapler", "validate", app.resolve(strict=True)],
                                   check=True, timeout=90)
                actual = verify_extracted(payload, role, info, ARCHES[args.arch],
                                          developer_id=args.require_notarized)
                check_native_contents(app)
                check_launcher_help(app)
                check_retired_options(app)
                launch(app, role, window_probe, root)
            for installed in (app, app.resolve(strict=True)):
                subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=4",
                                installed], check=True)
            if receipt["bundles"][role] != info["CFBundleIdentifier"] or actual != receipt["executables"][role]:
                raise ValueError(f"the signed {role} executables differ from the producing runner's receipt")
            print(f"{role}: verified macOS target {FINDER_MINIMUM}, launcher CDHash {actual['launcher']['cdhash']}, "
                  f"helper CDHash {actual['helper']['cdhash']}", flush=True)
            print(f"Launcher help, {role} window and shutdown preserved the installed bundle.")

        if args.require_notarized and disks:
            image = archive.with_suffix(".dmg")
            disk = receipt["disk_image"]
            if (image.is_symlink() or disk["name"] != image.name or disk["sha256"] != file_digest(image)
                    or disk["status"] != "Accepted" or disk["stapled"] is not True):
                raise ValueError("disk image differs from the accepted release")
            verify_image(image, payload, notarized=True)
        elif not args.require_notarized:
            # Exercise real disk creation and relocation without release credentials.
            image = root / "Finder compilation rehearsal.dmg"
            create_image(payload, image)
            verify_image(image, payload, notarized=False)

        # Negative control on the temporary extracted copy only. Never repair or
        # re-sign it: a modified sealed resource must fail even via the alias.
        with (app / "Contents/Resources" / NOTICES[0]).open("ab") as file:
            file.write(b"\npost-launch integrity control\n")
        result = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", "--verbose=4", app],
                                capture_output=True, text=True)
        if result.returncode == 0:
            raise RuntimeError("codesign accepted an edited resource in the temporary copy")
        print("Expected rejection for altered sealed resource:", result.stderr.strip())


if __name__ == "__main__":
    main()
