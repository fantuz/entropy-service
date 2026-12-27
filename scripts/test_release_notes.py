from pathlib import Path
import tempfile
import unittest

from release_notes import PREVIEW_LIMIT, check_published, render


ROOT = Path(__file__).resolve().parents[1]
REPO = "fantuz/entropy-service"


class ReleaseNoteTests(unittest.TestCase):
    def test_soft_wraps_join_inside_paragraphs_and_nested_list_items(self):
        source = ("## Changes\nFirst sentence\ncontinues here.\n\nNext\nparagraph.\n"
                  "- Parent\n  with details\n  1. Child\n     with a [guide](../macos.md)\n"
                  "     and more.\n  2. Second child\n- Sibling\n  on two lines.")
        expected = ("## Changes\nFirst sentence continues here.\n\nNext paragraph.\n"
                    "- Parent with details\n"
                    f"  1. Child with a [guide](https://github.com/{REPO}/blob/v1.2.3/docs/macos.md) and more.\n"
                    "  2. Second child\n- Sibling on two lines.")
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=eol):
                rendered = render(source.replace("\n", eol), ROOT, REPO, "v1.2.3")
                self.assertEqual(rendered, expected.replace("\n", eol))
                self.assertEqual(render(rendered, ROOT, REPO, "v1.2.3"), rendered)

    def test_markdown_boundaries_and_intentional_breaks_survive(self):
        text = ("Heading\n=======\nParagraph  \nHard break\\\nNext line\n"
                "---\n# Heading\n> Quoted\n> lines\n"
                "| System | Link |\n| --- | --- |\n| Linux | [ZIP] |\n"
                "[ZIP]: https://example.org/archive\n"
                "Name | Bytes\n--- | ---\nArchive | 123\n"
                "\n    [literal](../missing.md)\n    untouched\n\n"
                "````md\nfirst\n```\n[example](../missing.md)\nsecond\n````\n"
                "~~~sh\nfirst\nsecond\n~~~\n"
                "- ```sh\n  first\n  [example](../missing.md)\n  ```\n- Next item\n")
        self.assertEqual(render(text, ROOT, REPO, "v1.2.3"), text)

    def test_historical_wrapped_notes_preserve_tables_commands_and_bullets(self):
        for tag in ("v2.13.1", "v2.14.0", "v2.14.1", "v2.14.2"):
            with self.subTest(tag=tag):
                source = (ROOT / f"docs/releases/{tag}.md").read_text(encoding="utf-8")
                # These notes use blank lines between blocks and only top-level dash lists.
                expected = []
                for block in source.removesuffix("\n").split("\n\n"):
                    if block.startswith(("|", "```", "#")):
                        expected.append(block)
                    else:
                        items = block.split("\n- ")
                        expected.append("\n- ".join(" ".join(line.strip() for line in item.splitlines())
                                                     for item in items))
                body = "\n\n".join(expected) + "\n"
                body = body.replace("](../", f"](https://github.com/{REPO}/blob/{tag}/docs/")
                self.assertEqual(render(source, ROOT, REPO, tag, check_files=False), body)

    def test_download_list_preview_counts_expanded_links_and_complete_commands(self):
        downloads = "\n## Downloads\n\n[Guide](../macos.md)\n\n### Containers\n\n~~~sh\ndocker pull example\n~~~"
        expanded = render(downloads, ROOT, REPO, "v1.2.3")
        lead = "é" * (PREVIEW_LIMIT - len(expanded))
        self.assertEqual(len(render(lead + downloads, ROOT, REPO, "v1.2.3")), PREVIEW_LIMIT)
        with self.assertRaisesRegex(ValueError, "move Downloads earlier"):
            render(lead + "x" + downloads, ROOT, REPO, "v1.2.3")
        # Long technical notes after a complete download section are fine.
        render(downloads + "\n\n## Changes\n" + lead * 2, ROOT, REPO, "v1.2.3")

    def test_download_outside_section_cannot_be_hidden_by_preview_truncation(self):
        url = f"https://github.com/{REPO}/releases/download/v1.2.3/a.zip"
        with self.assertRaisesRegex(ValueError, "move Downloads earlier"):
            render("x" * PREVIEW_LIMIT + "\n[ZIP](" + url + ")", ROOT, REPO, "v1.2.3")

    def test_reject_moving_cross_tag_and_wrong_repository_downloads(self):
        for path in ("latest/download/a.zip", "download/v1.2.2/a.zip"):
            url = f"https://github.com/{REPO}/releases/{path}"
            for text in (f"[ZIP]({url})", f"[ZIP]: {url}", f"<{url}>"):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, "pinned"):
                    render(text, ROOT, REPO, "v1.2.3")
        with self.assertRaisesRegex(ValueError, "pinned"):
            render("[ZIP](https://github.com/other/project/releases/download/v1.2.3/a.zip)",
                   ROOT, REPO, "v1.2.3")

    def test_every_canonical_file_is_linked_and_present(self):
        prefix = f"https://github.com/{REPO}/releases/download/v1.2.3/"
        text = f"[ZIP]({prefix}a.zip)\n[Checksums]: {prefix}checksums.txt\n"
        assets = {"a.zip", "checksums.txt", "entropy-service_windows_amd64.zip"}
        self.assertEqual(render(text, ROOT, REPO, "v1.2.3", assets), text)
        with self.assertRaisesRegex(ValueError, "missing from release assets"):
            render(text.replace("a.zip", "b.zip"), ROOT, REPO, "v1.2.3", assets)
        with self.assertRaisesRegex(ValueError, "unlinked.*app.exe"):
            render(text, ROOT, REPO, "v1.2.3", assets | {"app.exe"})
        with self.assertRaisesRegex(ValueError, "unlinked.*checksums.txt"):
            render(text.splitlines()[0], ROOT, REPO, "v1.2.3", assets)

    def test_tagged_guides_and_headings(self):
        base = f"https://github.com/{REPO}/blob/v1.2.3/docs/"
        for prefix in ("../", base):
            with self.subTest(prefix=prefix):
                valid = f"[Guide]({prefix}macos.md#finder-apps)"
                self.assertEqual(render(valid, ROOT, REPO, "v1.2.3"), f"[Guide]({base}macos.md#finder-apps)")
                with self.assertRaisesRegex(ValueError, "missing release guide heading"):
                    render(valid.replace("finder-apps", "missing"), ROOT, REPO, "v1.2.3")
                with self.assertRaisesRegex(ValueError, "missing or out-of-tree"):
                    render(valid.replace("macos.md", "missing.md"), ROOT, REPO, "v1.2.3")

    def test_missing_historical_inventory_fails_but_current_version_can_be_unpublished(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "docs/releases"
            folder.mkdir(parents=True)
            (root / "VERSION").write_text("1.2.3")
            published = f"https://github.com/{REPO}/releases/download/v1.2.2/checksums.txt"
            (folder / "v1.2.2.md").write_text(f"[Original guide](../retired.md) [SHA]({published})")
            (folder / "v1.2.3.md").write_text("Next release")
            self.assertEqual(check_published(root, REPO, {"v1.2.2": {"checksums.txt"}}), 1)
            with self.assertRaisesRegex(ValueError, "no published release"):
                check_published(root, REPO, {})

    def test_release_page_without_files_is_tolerated_only_for_the_version_being_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "docs/releases"
            folder.mkdir(parents=True)
            (root / "VERSION").write_text("1.2.3")
            base = f"https://github.com/{REPO}/releases/download/"
            (folder / "v1.2.2.md").write_text(f"[SHA]({base}v1.2.2/checksums.txt)")
            (folder / "v1.2.3.md").write_text(f"[SHA]({base}v1.2.3/checksums.txt) [Tools]({base}v1.2.3/tools.tar.gz)")
            old = {"v1.2.2": {"checksums.txt"}}
            # A page created by hand before the workflow has uploaded anything.
            self.assertEqual(check_published(root, REPO, {**old, "v1.2.3": set()}), 1)
            # Once files exist they must match the notes exactly, as for any release.
            self.assertEqual(check_published(root, REPO, {**old, "v1.2.3": {"checksums.txt", "tools.tar.gz"}}), 2)
            with self.assertRaisesRegex(ValueError, "download missing from release assets: tools.tar.gz"):
                check_published(root, REPO, {**old, "v1.2.3": {"checksums.txt"}})
            # An older release that lost its files is still an error.
            with self.assertRaisesRegex(ValueError, "v1.2.2: download missing from release assets"):
                check_published(root, REPO, {"v1.2.2": set(), "v1.2.3": set()})
            with self.assertRaisesRegex(ValueError, "no published release inventories checked"):
                (folder / "v1.2.2.md").unlink()
                check_published(root, REPO, {"v1.2.3": set()})

    def test_published_guides_and_benchmarks_point_at_their_own_tag(self):
        for tag, paths in {
            "v2.14.0": ["source-labs.md", "macos.md#homebrew-installation"],
            "v2.13.1": ["benchmark-results/http-pull-reuse-2026-12-11/README.md",
                        "benchmark-results/http-pull-reuse-2026-12-11/summary.csv",
                        "source-io.md", "macos.md#homebrew-installation"],
        }.items():
            with self.subTest(tag=tag):
                source = (ROOT / f"docs/releases/{tag}.md").read_text(encoding="utf-8")
                expected = source
                for path in paths:
                    expected = expected.replace(f"](../{path})", f"](https://github.com/{REPO}/blob/{tag}/docs/{path})")
                rendered = render(source, ROOT, REPO, tag)
                self.assertEqual(rendered.split(), expected.split())
                self.assertNotIn("](../", rendered)

    def test_code_anchors_and_absolute_downloads_are_unchanged(self):
        text = ("[Downloads](#downloads) [Download](https://example.org/latest/a.zip)\n\n"
                "`[guide](../literal.md)`\n"
                "```md\n[guide](../literal.md)\n```\n"
                "~~~\n[guide](../literal.md)\n~~~\n")
        ref = "[guide]: ../source-io.md\n"
        url = "https://github.com/owner/repo/blob/v1.2.3/docs/source-io.md"
        self.assertEqual(render(text + ref, ROOT, "owner/repo", "v1.2.3"), text + f"[guide]: {url}\n")

    def test_missing_or_outside_links_stop_publication(self):
        for path in ("../missing.md", "../../../VERSION", "%2e%2e/../../VERSION"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                render(f"[broken]({path})", ROOT, REPO, "v1.2.3")

    def test_current_notes_render_before_publication(self):
        tag = "v" + (ROOT / "VERSION").read_text().strip()
        notes = ROOT / f"docs/releases/{tag}.md"
        if notes.exists():
            rendered = render(notes.read_text(encoding="utf-8"), ROOT, REPO, tag)
            self.assertEqual(render(rendered, ROOT, REPO, tag), rendered)
