#!/usr/bin/env python3
"""Verify normal release jobs run on the exact tag named by VERSION."""

import argparse
import os
from pathlib import Path
import re
import subprocess


def check_target(tag, sha):
    """Both lightweight and annotated tags must peel to the validated checkout."""
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", tag):
        raise SystemExit("Expected a version tag")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit("Expected the source commit SHA")
    for ref in ("HEAD", f"refs/tags/{tag}"):
        actual = subprocess.check_output(
            ["git", "rev-parse", "--verify", ref + "^{commit}"], text=True
        ).strip()
        if actual != sha:
            raise SystemExit(f"{ref} resolves to {actual}, expected {sha}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-target", metavar="SHA", help="verify a full checkout before publication")
    args = parser.parse_args()
    tag = os.environ.get("RELEASE_TAG", "")
    if tag or args.check_target is not None:
        expected = "v" + Path("VERSION").read_text(encoding="utf-8").strip()
        if os.environ.get("GITHUB_REF_TYPE") != "tag" or tag != expected:
            raise SystemExit(f"Select the exact VERSION tag {expected!r}; received {tag!r}")
        if args.check_target is not None:
            check_target(tag, args.check_target)
        print(f"Validated release source tag {tag}")
