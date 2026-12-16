from pathlib import Path
import unittest

from release_notes import render


ROOT = Path(__file__).resolve().parents[1]
REPO = "fantuz/entropy-service"


class ReleaseNoteTests(unittest.TestCase):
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
                self.assertEqual(render(source, ROOT, REPO, tag), expected)
                self.assertNotIn("](../", expected)

    def test_code_anchors_and_absolute_downloads_are_unchanged(self):
        text = ("[Downloads](#downloads) [Download](https://example.org/latest/a.zip)\n"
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
