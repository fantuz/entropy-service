"""Package the two Finder apps. Only credential-free qualification mounts disks."""
import os
from pathlib import Path
import subprocess
import tempfile

from build_macos_apps import file_digest, native


APPS = ("Entropy Server.app", "Entropy Client.app")


def create_image(apps, image):
    # ditto preserves the stapled ticket and extended attributes. Keep the
    # Applications link outside the original ZIP and its extraction tree.
    with tempfile.TemporaryDirectory(prefix="DMG source ", dir=image.parent) as temp:
        root = Path(temp) / "Entropy Service"
        root.mkdir()
        root.chmod(0o755)
        for name in APPS:
            native("/usr/bin/ditto", apps / name, root / name)
        (root / "Applications").symlink_to("/Applications", target_is_directory=True)
        native("/usr/bin/hdiutil", "create", "-fs", "HFS+", "-format", "UDZO",
               "-volname", "Entropy Service", "-srcfolder", root, image)


def _contents(app):
    if app.is_symlink() or not app.is_dir():
        raise ValueError("expected a regular app directory on the disk image")
    files = {}
    for item in app.rglob("*"):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("unexpected link or special entry inside a Finder app")
        if item.is_file():
            files[item.relative_to(app)] = file_digest(item)
    if not files:
        raise ValueError("empty app on the disk image")
    return files


def check_layout(volume, apps):
    shortcut = volume / "Applications"
    if not shortcut.is_symlink() or os.readlink(shortcut) != "/Applications":
        raise ValueError("expected an Applications shortcut")
    if {p.name for p in volume.iterdir() if not p.name.startswith(".")} != {*APPS, "Applications"}:
        raise ValueError("unexpected disk image contents")
    for name in APPS:
        if _contents(volume / name) != _contents(apps / name):
            raise ValueError(f"{name} differs from the verified Finder ZIP")


def verify_image(image, apps, *, notarized):
    # Use an isolated mount point rather than relying on a volume's display
    # name. No downloaded code is launched by the disk-image verifier.
    native("/usr/bin/hdiutil", "verify", image)
    if notarized:
        native("/usr/bin/codesign", "--verify", "--strict", "-R=anchor apple generic", image)
        native("/usr/bin/xcrun", "stapler", "validate", image)
        native("/usr/sbin/spctl", "--assess", "--type", "open", "--context",
               "context:primary-signature", image)
    with tempfile.TemporaryDirectory(prefix="Mounted Entropy ") as temp:
        volume = Path(temp).resolve() / "Disk"
        volume.mkdir()
        try:
            native("/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen",
                   "-mountpoint", volume, image)
            if not os.path.ismount(volume) or not os.statvfs(volume).f_flag & os.ST_RDONLY:
                raise ValueError("the disk image must be mounted read-only")
            check_layout(volume, apps)
            for name in APPS:
                app = volume / name
                native("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
                if notarized:
                    native("/usr/bin/xcrun", "stapler", "validate", app)
                    native("/usr/sbin/spctl", "--assess", "--type", "execute", app)
        finally:
            if os.path.ismount(volume):
                try:
                    native("/usr/bin/hdiutil", "detach", volume)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                    if os.path.ismount(volume):
                        native("/usr/bin/hdiutil", "detach", "-force", volume)
