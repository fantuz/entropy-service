#!/usr/bin/env python3
"""Launch each relocated release app through macOS Launch Services and verify its window."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile
import time


def app_process(app):
    # Launch Services replaces the native entry point with the Homebrew GTK
    # process. Match this unique temporary app path, even with spaces in argv.
    prefix = str(app / "Contents/Resources/entropy-gui") + " "
    listing = subprocess.check_output(["/bin/ps", "-axww", "-o", "pid=,command="], text=True)
    for line in listing.splitlines():
        parts = line.strip().split(maxsplit=1)
        if len(parts) == 2 and prefix in parts[1]:
            return int(parts[0]), parts[1]
    return None


def launch(app, role, window_probe, root):
    stderr = root / f"{role}.log"
    stderr.touch()
    resource = app / "Contents/Resources/entropy-gui"
    helper = app / "Contents/Helpers" / ("entropy-" + role)
    expected = f"{resource} --view {role} --{role}-binary {helper}"
    subprocess.run(["/usr/bin/open", "-n", "-a", app,
                    "--env", "PATH=/usr/bin:/bin:/usr/sbin:/sbin", "--stderr", stderr], check=True)
    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            found = app_process(app)
            if found:
                pid, command = found
                if expected not in command:
                    raise ValueError(f"unexpected Finder arguments for {role}: {command}")
                # Window titles require Screen Recording permission on newer
                # systems. Quartz exposes window ownership and geometry without it.
                subprocess.run([window_probe, str(pid)], check=True, timeout=25)
                break
            time.sleep(.2)
        else:
            raise RuntimeError(f"{role} app did not launch its packaged GTK interface: {stderr.read_text()}")
    finally:
        found = app_process(app)
        if found:
            os.kill(found[0], signal.SIGINT)
            deadline = time.monotonic() + 8
            while app_process(app) and time.monotonic() < deadline:
                time.sleep(.1)
            if app_process(app):
                os.kill(found[0], signal.SIGKILL)
                raise RuntimeError(f"{role} Finder app did not close after SIGINT")
    # Launch and shutdown must not invalidate sealed resources (e.g. pycache).
    subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
    print(f"Finder opened the {role} window with its bundled CLI and the app seal survived launch.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packages", type=Path, required=True)
    parser.add_argument("--arch", choices=("arm64", "amd64"), required=True)
    parser.add_argument("--source-sha", required=True)
    args = parser.parse_args()
    host = {"x86_64": "amd64", "arm64": "arm64"}.get(platform.machine())
    if sys.platform != "darwin" or args.arch != host:
        parser.error("run on the native macOS architecture of the delivered package")
    archive, = args.packages.glob("*_darwin_" + args.arch + "_gui.zip")
    receipt = json.loads(archive.with_suffix(".json").read_text())
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if (receipt["source_sha"], receipt["arch"], receipt["archive"], receipt["sha256"]) != (
            args.source_sha, args.arch, archive.name, digest):
        raise ValueError(f"release evidence does not match {archive}")
    with tempfile.TemporaryDirectory(prefix="Relocated Entropy apps ") as tmp:
        root = Path(tmp).resolve()
        payload = root / "Applications"
        subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, payload], check=True)
        window_probe = root / "check-window"
        source = Path(__file__).with_name("check_macos_window.swift")
        subprocess.run(["/usr/bin/xcrun", "swiftc", source, "-o", window_probe], check=True, timeout=120)
        for role in ("server", "client"):
            app = payload / ("Entropy " + role.title() + ".app")
            subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
            launch(app, role, window_probe, root)


if __name__ == "__main__":
    main()
