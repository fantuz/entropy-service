"""Run compiler and local process checks before installing any desktop runtime."""
import argparse
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess
import tempfile

from build_macos_apps import SWIFT_UI, ROLES


def compile_test(output, test, *sources):
    subprocess.run(["/usr/bin/xcrun", "swiftc", "-swift-version", "5", "-parse-as-library",
                    "-target", os.uname().machine + "-apple-macosx15.0",
                    *[SWIFT_UI / name for name in sources], SWIFT_UI / "tests" / test,
                    "-o", output], check=True, timeout=120)


def bundle(root, name, portable):
    """Return the executable path of a test bundle that holds both helpers."""
    contents = root / (name.capitalize() + ".app/Contents")
    for folder in ("MacOS", "Helpers"):
        (contents / folder).mkdir(parents=True)
    for role in ROLES:
        shutil.copy2(portable / ("entropy-" + role), contents / "Helpers")
    binary = contents / "MacOS" / name.replace(" ", "-")
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "org.fantuz.entropy-service." + binary.name,
        "CFBundleExecutable": binary.name,
        "CFBundlePackageType": "APPL",
    }))
    return binary


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def require_closed(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError("server listener still active after app shutdown")


def smoke(portable, root):
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(root), "TMPDIR": str(root)}
    parser = root / "model-tests"
    compile_test(parser, "ModelTests.swift", "MonitorModel.swift", "Options.swift", "Dashboard.swift")
    subprocess.run([parser], env=env, check=True, timeout=30)
    binary = bundle(root, "session tests", portable)
    compile_test(binary, "SessionTests.swift", "MonitorModel.swift", "Options.swift", "Dashboard.swift",
                 "Monitor.swift")
    port, secure = free_port(), free_port()
    subprocess.run([binary, str(port), str(secure)], env=env, cwd=root, check=True, timeout=180)
    require_closed(port)
    require_closed(secure)
    return env


def snapshots(portable, root, env, output):
    """Draw the real windows and the Options sheet into PNG files."""
    binary = bundle(root, "window images", portable)
    compile_test(binary, "Snapshots.swift", "MonitorModel.swift", "Options.swift", "Dashboard.swift",
                 "Monitor.swift", "Views.swift", "OptionsView.swift", "Panels.swift")
    output.mkdir(parents=True, exist_ok=True)
    port, secure = free_port(), free_port()
    subprocess.run([binary, str(port), str(secure), output], env=env, cwd=root, check=True, timeout=300)
    require_closed(port)
    require_closed(secure)
    drawn = sorted(path for path in output.glob("[0-9][0-9]-*.png") if not path.stem.endswith("-screen"))
    if len(drawn) != 20 or any(path.stat().st_size < 2000 for path in drawn):
        raise RuntimeError(f"expected 20 window images in {output}, found {[p.name for p in drawn]}")
    captured = len(list(output.glob("*-screen.png")))
    print(f"Window images: {len(drawn)} drawn, {captured} captured by the system, in {output}")


if __name__ == "__main__":
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--bin", required=True, type=Path)
    arguments.add_argument("--snapshots", type=Path,
                           help="also draw the native windows into PNG files in this directory")
    args = arguments.parse_args()
    with tempfile.TemporaryDirectory(prefix="Local monitor ") as directory:
        environment = smoke(args.bin.resolve(), Path(directory).resolve())
        if args.snapshots:
            snapshots(args.bin.resolve(), Path(directory).resolve(), environment, args.snapshots.resolve())
