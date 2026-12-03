"""Check that exercising an installed GUI leaves its files, modes and links intact."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys


def inventory(root):
    entries = {}
    for path in root.rglob("*"):
        mode = path.lstat().st_mode
        value = None
        if stat.S_ISLNK(mode):
            value = os.readlink(path)
        elif stat.S_ISREG(mode):
            with path.open("rb") as stream:
                value = hashlib.file_digest(stream, "sha256").hexdigest()
        entries[path.relative_to(root)] = (mode, value)
    return entries


@contextmanager
def unchanged_tree(path):
    root = path.resolve(strict=True)
    before = inventory(root)
    try:
        yield
    finally:
        if root != path.resolve(strict=True):
            raise RuntimeError(f"The installation link changed during launch: {path}")
        after = inventory(root)
        changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
        if changed:
            raise RuntimeError(f"Installed files changed under {path}: " + ", ".join(map(str, changed)))


if __name__ == "__main__":
    # The calling CI step supplies the installed directory and the test command.
    with unchanged_tree(Path(sys.argv[1])):
        subprocess.run(sys.argv[2:], check=True)
