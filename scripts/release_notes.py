#!/usr/bin/env python3
"""Expand local links and verify curated GitHub Release downloads."""

import argparse
import json
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit

from check_release_downloads import ALIASES


# GitHub's release list truncates the source before it renders Markdown.
# Reserve three characters for the ellipsis in its 10,000-character preview.
PREVIEW_LIMIT = 9_997


def requires_disk_images(version):
    """Keep the historical ZIP-only inventory and preview builds intact."""
    return "-" not in version and tuple(map(int, version.split("."))) > (2, 16, 0)


# Release notes use inline Markdown links and reference definitions. Skip
# code examples so a command or a literal Markdown example stays unchanged.
LINK = re.compile(
    r"(?P<code>(?P<ticks>`+).*?(?P=ticks))|"
    r"(?P<prefix>\]\(\s*|^ {0,3}\[[^\]]+\]:[ \t]+)(?P<url>[^\s)]+)|"
    r"(?P<bare>https?://[^\s<>)]*/(?:releases/(?:latest/)?download|blob)/[^\s<>)]+)"
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
LIST_ITEM = re.compile(r"^ *(?:[-+*]|\d{1,9}[.)])[ \t]+")
BLOCK = re.compile(
    r"#{1,6}(?:\s|$)|>|<|\[[^]]+\]:|"  # Heading, quote, HTML or reference definition.
    r"=+$|(?:-\s*)+$|(?:\*\s*){3,}$|(?:_\s*){3,}$"  # Setext underline or rule.
)


def release_lines(text):
    """Yield (line, literal) pairs. GitHub displays soft wraps in release bodies."""
    fence = None
    indent = 0
    paragraph = []
    for line in text.splitlines(keepends=True):
        # Measure code indentation relative to the current list item's text.
        relative = line.removeprefix(" " * indent)
        if fence:
            if relative.strip().startswith(fence) and not relative.strip().rstrip(fence[0]):
                fence = None
            yield line, True
            continue
        literal = relative.startswith(("    ", "\t"))
        item = None if literal else LIST_ITEM.match(line)
        if item:
            indent = item.end()
            relative = line[indent:]
        if marker := FENCE.match(relative):
            fence = marker[1]
            literal = True
        content = line.strip()
        # Keep rows with or without outer pipes separate, including the header.
        block = literal or not content or "|" in line or BLOCK.match(content)
        if not item and (not content or not line.startswith(" ")):
            indent = 0
        if paragraph and (block or item):
            yield " ".join(paragraph), False
            paragraph.clear()
        if block:
            yield line, literal
            continue
        if paragraph:
            paragraph[-1] = paragraph[-1].rstrip(" \t\r\n")
            line = line.lstrip(" \t")
        paragraph.append(line)
        if line.rstrip("\r\n").endswith(("  ", "\\")):
            yield " ".join(paragraph), False
            paragraph.clear()
    if paragraph:
        yield " ".join(paragraph), False


def markdown_anchors(path):
    """Return the heading IDs used by our Markdown guides, ignoring code blocks."""
    anchors = set()
    fence = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if fence:
            if line.strip().startswith(fence) and not line.strip().rstrip(fence[0]):
                fence = None
        elif marker := FENCE.match(line):
            fence = marker[1]
        elif heading := re.match(r"^ {0,3}#{1,6}\s+(.+)$", line):
            title = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", heading[1].strip())
            slug = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
            anchor = slug
            suffix = 0
            while anchor in anchors:
                suffix += 1
                anchor = f"{slug}-{suffix}"
            anchors.add(anchor)
    return anchors


def render(text, root, repository, tag, assets=None, *, check_files=True):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", tag):
        raise ValueError("invalid release tag")
    root = root.resolve()
    folder = root / "docs/releases"
    linked = set()
    prefix = f"https://github.com/{repository}/releases/download/{tag}/"
    blob = f"/{repository}/blob/{tag}/"
    if requires_disk_images(tag[1:]) and "## Downloads" in text:
        images = [f"entropy-service_{tag[1:]}_darwin_{arch}_gui.dmg" for arch in ("arm64", "amd64")]
        links = [f"[{label}]({prefix}{name})" for label, name in zip(("Apple Silicon", "Intel"), images)
                 if prefix + name not in text]
        if links:
            text = re.sub(r"(?m)^## Downloads[ \t]*$", "## Downloads\n\n**Mac disk images** · " +
                          " · ".join(links), text, count=1)

    def expand(match):
        if match["code"]:
            return match[0]
        original = match["url"] or match["bare"].rstrip(".,;:!")
        if original.startswith("<") and original.endswith(">"):
            original = original[1:-1]
        url = urlsplit(original)
        if "/releases/download/" in url.path or "/releases/latest/download/" in url.path:
            name = unquote(url.path.rsplit("/", 1)[-1])
            if not name or name in {".", ".."} or original != prefix + quote(name, safe=""):
                raise ValueError(f"{tag}: expected a pinned download in {repository}: {original}")
            if assets is not None and name not in assets:
                raise ValueError(f"{tag}: download missing from release assets: {name}")
            linked.add(name)
            return match[0]
        absolute = url.netloc == "github.com" and url.path.startswith(blob)
        if absolute:
            target = (root / unquote(url.path[len(blob):])).resolve()
        elif url.scheme or url.netloc or not url.path:
            return match[0]
        else:
            target = (folder / unquote(url.path)).resolve()
        if not target.is_relative_to(root) or (check_files and not target.is_file()):
            raise ValueError(f"missing or out-of-tree release link: {original}")
        fragment = unquote(url.fragment)
        if (check_files and fragment and target.suffix == ".md"
                and not re.fullmatch(r"L\d+(-L\d+)?", fragment)
                and fragment not in markdown_anchors(target)):
            raise ValueError(f"missing release guide heading: {original}")
        if absolute:
            return match[0]
        path = quote(target.relative_to(root).as_posix())
        suffix = original[len(url.path):]
        return f"{match['prefix']}https://github.com/{repository}/blob/{tag}/{path}{suffix}"

    lines = []
    downloads = False
    position = 0
    for line, literal in release_lines(text):
        if not literal:
            if re.match(r"^ {0,3}#{1,2}[ \t]+", line):
                downloads = bool(re.match(r"^ {0,3}#{1,2}[ \t]+Downloads\b", line, re.I))
            line = LINK.sub(expand, line)
        # Count expanded links and include nested sections, tables and fenced commands.
        if (downloads or prefix in line) and line.strip() and position + len(line.rstrip()) > PREVIEW_LIMIT:
            raise ValueError(f"{tag}: move Downloads earlier to fit GitHub's {PREVIEW_LIMIT}-character release list")
        position += len(line)
        lines.append(line)
    if assets is not None:
        if "checksums.txt" not in assets:
            raise ValueError(f"{tag}: missing checksums.txt in release inventory")
        # Stable README aliases duplicate the versioned archives.
        missing = set(assets) - set(ALIASES) - linked
        if missing:
            raise ValueError(f"{tag}: unlinked release assets: {sorted(missing)}")
    return "".join(lines)


def check_published(root, repository, inventory):
    """Validate historical notes against uploaded assets, allowing VERSION to be staged."""
    current = "v" + (root / "VERSION").read_text().strip()
    checked = 0
    for source in sorted((root / "docs/releases").glob("v*.md")):
        tag = source.stem
        if tag not in inventory and tag != current:
            raise ValueError(f"{tag}: no published release for {source}")
        assets = inventory.get(tag)
        if tag == current and not assets:
            # The page of the release being published can exist before the
            # workflow uploads its files. Only an older release must have them.
            assets = None
        # The current checkout cannot prove which guides existed in an older tag.
        render(source.read_text(encoding="utf-8"), root, repository, tag, assets,
               check_files=tag == current)
        if assets is not None:
            checked += 1
    if not checked:
        raise ValueError("no published release inventories checked")
    return checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("tag", nargs="?")
    mode.add_argument("--check-published", type=Path, help="check all notes against GitHub asset lists (JSON lines)")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.check_published:
        with args.check_published.open(encoding="utf-8") as rows:
            inventory = {row["tag_name"]: set(row["assets"]) for row in map(json.loads, rows)}
        count = check_published(Path.cwd(), args.repository, inventory)
        print(f"Verified downloads for {count} published releases")
        return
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
