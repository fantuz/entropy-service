import hashlib
from pathlib import Path
import tempfile
import unittest

from update_homebrew_formula import ARCHES, FORMULA, formula_for_release


class FormulaPinsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tag = "v3.0.0"
        self.current = FORMULA.read_text()
        self.manifest = Path(directory.name) / "checksums.txt"
        self.assets = []
        lines = []
        for arch in ARCHES.values():
            name = f"entropy-service_3.0.0_darwin_{arch}.tar.gz"
            digest = hashlib.sha256(name.encode()).hexdigest()
            lines.append(f"{digest}  {name}\n")
            self.assets.append({"name": name, "digest": f"sha256:{digest}", "state": "uploaded"})
        self.manifest.write_text("".join(lines))
        digest = hashlib.sha256(self.manifest.read_bytes()).hexdigest()
        self.assets.append({"name": "checksums.txt", "digest": f"sha256:{digest}", "state": "uploaded"})
        self.release = {"tag_name": self.tag, "draft": False, "prerelease": False,
                        "published_at": "2026-12-02T12:00:00Z", "assets": self.assets}

    def updated(self):
        return formula_for_release(self.current, self.tag, self.release, self.manifest)

    def test_both_architectures_are_updated_from_the_same_release(self):
        updated = self.updated()
        for asset in self.assets[:2]:
            self.assertIn(f'/v3.0.0/{asset["name"]}"\n    sha256 "{asset["digest"][7:]}"', updated)
        self.assertIn('version "3.0.0"', updated)
        self.assertEqual(updated, formula_for_release(updated, self.tag, self.release, self.manifest))

    def test_mismatched_checksum_or_unpublished_release_cannot_update_pins(self):
        self.assets[1]["digest"] = "sha256:" + "1" * 64
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.updated()
        self.release["draft"] = True
        with self.assertRaisesRegex(ValueError, "published stable release"):
            self.updated()

    def test_altered_manifest_is_rejected_even_if_the_requested_entries_match(self):
        with self.manifest.open("a") as stream:
            stream.write("0" * 64 + "  other.file\n")
        with self.assertRaisesRegex(ValueError, r"checksum[s]\.txt"):
            self.updated()


if __name__ == "__main__":
    unittest.main()
