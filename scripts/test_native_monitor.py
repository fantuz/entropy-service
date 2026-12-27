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


def smoke(portable, root):
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(root), "TMPDIR": str(root)}
    parser = root / "model-tests"
    compile_test(parser, "ModelTests.swift", "MonitorModel.swift", "Options.swift")
    subprocess.run([parser], env=env, check=True, timeout=30)
    contents = root / "Session tests.app/Contents"
    for folder in ("MacOS", "Helpers"):
        (contents / folder).mkdir(parents=True)
    for role in ROLES:
        shutil.copy2(portable / ("entropy-" + role), contents / "Helpers")
    binary = contents / "MacOS/session-tests"
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "org.fantuz.entropy-service.session-tests",
        "CFBundleExecutable": binary.name,
        "CFBundlePackageType": "APPL",
    }))
    compile_test(binary, "SessionTests.swift", "MonitorModel.swift", "Options.swift", "Monitor.swift")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    subprocess.run([binary, str(port)], env=env, cwd=root, check=True, timeout=120)
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            raise RuntimeError("server listener still active after app shutdown")


if __name__ == "__main__":
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("--bin", required=True, type=Path)
    args = arguments.parse_args()
    with tempfile.TemporaryDirectory(prefix="Local monitor ") as directory:
        smoke(args.bin.resolve(), Path(directory).resolve())
