#!/usr/bin/env python3
"""Expand local Markdown links in curated notes for GitHub Releases."""

import argparse
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit


# Release notes use inline Markdown links and reference definitions. Skip
# code examples so a command or a literal Markdown example stays unchanged.
LINK = re.compile(
    r"(?P<code>(?P<ticks>`+).*?(?P=ticks))|"
    r"(?P<prefix>\]\(\s*|^ {0,3}\[[^\]]+\]:[ \t]+)(?P<url>[^\s)]+)"
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def render(text, root, repository, tag):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", tag):
        raise ValueError("invalid release tag")
    root = root.resolve()
    folder = root / "docs/releases"

    def expand(match):
        if match["code"]:
            return match[0]
        original = match["url"]
        url = urlsplit(original)
        if url.scheme or url.netloc or not url.path:
            return match[0]
        target = (folder / unquote(url.path)).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise ValueError(f"missing or out-of-tree release link: {original}")
        path = quote(target.relative_to(root).as_posix())
        suffix = original[len(url.path):]
        return f"{match['prefix']}https://github.com/{repository}/blob/{tag}/{path}{suffix}"

    fence = None
    lines = []
    for line in text.splitlines(keepends=True):
        if fence:
            if line.strip().startswith(fence) and not line.strip().rstrip(fence[0]):
                fence = None
        elif marker := FENCE.match(line):
            fence = marker[1]
        elif not line.startswith(("    ", "\t")):
            line = LINK.sub(expand, line)
        lines.append(line)
    return "".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tag")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = Path("docs/releases") / (args.tag + ".md")
    if source.parent != Path("docs/releases"):
        parser.error("invalid notes filename")
    result = render(source.read_text(encoding="utf-8"), Path.cwd(), args.repository, args.tag)
    if args.output:
        args.output.write_text(result, encoding="utf-8")
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
