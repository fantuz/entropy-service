import hashlib
from pathlib import Path
import re
import tempfile
import unittest

from update_homebrew_formula import (ARCHES, CASK, FORMULA, cask_for_release, formula_for_release,
                                     native_cask, native_formula, write_native_preview)

# The tap as it was for v2.17.0, the last release with GTK on the Mac. Later
# pins must produce the same native recipe whichever state the files are in.
GTK_FORMULA = '''class EntropyService < Formula
  desc "Self-hosted random data server and analysis client"
  homepage "https://github.com/fantuz/entropy-service"
  version "2.17.0"
  license "MIT"

  depends_on "gtk4"
  depends_on :macos
  depends_on "pygobject3"

  on_arm do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.17.0/entropy-service_2.17.0_darwin_arm64.tar.gz"
    sha256 "4bacbd8349894bf213e179db876ff89b83d8e4f13258afdb45a22f2da93f3374"
  end

  on_intel do
    url "https://github.com/fantuz/entropy-service/releases/download/v2.17.0/entropy-service_2.17.0_darwin_amd64.tar.gz"
    sha256 "ece9c641ee1c7a5eeb0bf6e4b5fdd53959224d982248dc6e5729b0352a11b648"
  end

  def install
    libexec.install "entropy-gui", "entropy-gui-macos", "entropy_gui"
    %w[server client].each do |role|
      (bin/"entropy-#{role}-gui").write "launcher"
    end
  end

  test do
    assert_predicate libexec/"entropy-gui-macos", :executable?
  end
end
'''
GTK_CASK = '''cask "entropy-service" do
  arch arm: "arm64", intel: "amd64"

  version "2.17.0"
  sha256 arm:   "cbdc86f04e9d42899df760890eebce8f792b72f18b2ce90ef1c8c7b62720e70b",
         intel: "2fdb96d4a8370952cf1865067b24d28cd3ebe3bfd5c34b74823e0d659d5a419c"

  url "https://github.com/fantuz/entropy-service/releases/download/v#{version}/entropy-service_#{version}_darwin_#{arch}_gui.dmg"
  name "Entropy Service"

  depends_on macos: :monterey

  app "Entropy Server.app"
  app "Entropy Client.app"

  caveats <<~EOS
    The native windows need macOS 15 or later and no other Homebrew package.
    On macOS 12-14, and for the advanced GTK mode on any version, also run:
      brew install gtk4 pygobject3
  EOS
end
'''


class FormulaPinsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.current = FORMULA.read_text()
        self.publish("v3.0.0")

    def publish(self, tag):
        """Describe a published release whose files have predictable digests."""
        self.tag, version = tag, tag[1:]
        self.manifest = self.directory / "checksums.txt"
        self.assets = []
        lines = []
        for arch in ARCHES.values():
            name = f"entropy-service_{version}_darwin_{arch}.tar.gz"
            digest = hashlib.sha256(name.encode()).hexdigest()
            lines.append(f"{digest}  {name}\n")
            self.assets.append({"name": name, "digest": f"sha256:{digest}", "state": "uploaded"})
        for arch in ARCHES.values():
            name = f"entropy-service_{version}_darwin_{arch}_gui.dmg"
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

    def test_cask_pins_both_disk_images_from_the_same_release(self):
        self.publish("v2.17.0")
        current = GTK_CASK.replace("2.17.0", "2.16.1")
        updated = cask_for_release(current, self.tag, self.release, self.manifest)
        arm, intel = (asset["digest"][7:] for asset in self.assets[2:4])
        self.assertIn(f'  version "2.17.0"\n  sha256 arm:   "{arm}",\n         intel: "{intel}"\n', updated)
        self.assertEqual(updated, cask_for_release(updated, self.tag, self.release, self.manifest))
        # The URL is derived from the version and CPU, so only the pins change.
        self.assertEqual(sum(a != b for a, b in zip(current.splitlines(), updated.splitlines(), strict=True)), 3)
        self.assertIn('_darwin_#{arch}_gui.dmg"', updated)
        self.assertNotIn("depends_on formula", updated)
        self.assertNotIn("gtk4\"", updated)

    def test_first_release_after_gtk_writes_the_native_formula_and_cask(self):
        for tag in ("v2.17.1", "v2.18.0", "v3.0.0"):
            with self.subTest(tag=tag):
                self.publish(tag)
                formula = formula_for_release(GTK_FORMULA, tag, self.release, self.manifest)
                self.assertIn(f'  version "{tag[1:]}"\n  license "MIT"\n\n  depends_on :macos\n\n  on_arm do\n', formula)
                self.assertIn('    bin.install "entropy-server", "entropy-client"\n', formula)
                self.assertIn('refute_path_exists bin/"entropy-#{role}-gui"', formula)
                for gone in ("gtk4", "pygobject3", "entropy-gui", "entropy_gui", "libexec", "PYTHON"):
                    self.assertNotIn(gone, formula.replace('entropy-#{role}-gui', ""))
                self.assertTrue(formula.endswith("  end\nend\n"))
                self.assertEqual(formula.count("\n  def install\n"), 1)
                self.assertEqual(formula.count("\n  test do\n"), 1)
                cask = cask_for_release(GTK_CASK, tag, self.release, self.manifest)
                self.assertIn("  depends_on macos: :sequoia\n", cask)
                for gone in ("monterey", "caveats", "gtk4", "pygobject3", "GTK"):
                    self.assertNotIn(gone, cask)
                self.assertTrue(cask.endswith('  app "Entropy Client.app"\nend\n'))
                # A later pin starts from the native files and changes only the pins.
                self.assertEqual(formula, formula_for_release(formula, tag, self.release, self.manifest))
                self.assertEqual(cask, cask_for_release(cask, tag, self.release, self.manifest))
                self.assertEqual(formula, native_formula(formula))
                self.assertEqual(cask, native_cask(cask))

    def test_gtk_releases_keep_their_recipe_and_native_files_cannot_go_back(self):
        self.publish("v2.17.0")
        formula = formula_for_release(GTK_FORMULA.replace("2.17.0", "2.16.1"), self.tag, self.release, self.manifest)
        for kept in ('depends_on "gtk4"', 'depends_on "pygobject3"', "entropy-gui-macos"):
            self.assertIn(kept, formula)
        cask = cask_for_release(GTK_CASK, self.tag, self.release, self.manifest)
        self.assertIn("depends_on macos: :monterey", cask)
        self.assertIn("caveats", cask)
        with self.assertRaisesRegex(ValueError, "cannot be pinned to a GTK release"):
            formula_for_release(native_formula(GTK_FORMULA), self.tag, self.release, self.manifest)
        with self.assertRaisesRegex(ValueError, "cannot be pinned to a GTK release"):
            cask_for_release(native_cask(GTK_CASK), self.tag, self.release, self.manifest)

    def test_unexpected_layouts_are_refused_rather_than_half_converted(self):
        for broken in (GTK_FORMULA.replace('  depends_on "pygobject3"\n', ""),
                       GTK_FORMULA.replace("  def install\n", "  def setup\n")):
            with self.assertRaisesRegex(ValueError, "unexpected formula layout"):
                native_formula(broken)
        with self.assertRaisesRegex(ValueError, "unexpected cask layout"):
            native_cask(GTK_CASK.replace(":monterey", ":ventura"))

    def test_native_preview_keeps_the_pins_and_touches_only_its_directory(self):
        before = FORMULA.read_text(), CASK.read_text()
        write_native_preview(self.directory / "tap")
        self.assertEqual(before, (FORMULA.read_text(), CASK.read_text()))
        formula = (self.directory / "tap/Formula/entropy-service.rb").read_text()
        cask = (self.directory / "tap/Casks/entropy-service.rb").read_text()
        self.assertEqual(formula, native_formula(before[0]))
        self.assertEqual(cask, native_cask(before[1]))
        for text, original in ((formula, before[0]), (cask, before[1])):
            self.assertEqual(re.findall(r'"[0-9a-f]{64}"', text), re.findall(r'"[0-9a-f]{64}"', original))
            self.assertEqual(re.findall(r'^  version .*$', text, re.M), re.findall(r'^  version .*$', original, re.M))

    def test_tap_files_match_one_of_the_two_known_recipes(self):
        formula, cask = FORMULA.read_text(), CASK.read_text()
        gtk = 'depends_on "gtk4"' in formula
        self.assertEqual(gtk, "depends_on macos: :monterey" in cask, "formula and cask are from different eras")
        if not gtk:
            self.assertEqual(formula, native_formula(formula))
            self.assertEqual(cask, native_cask(cask))
        # Either way the tool can take the files as they are to the next release.
        self.publish("v3.0.0")
        self.assertNotIn("gtk4", formula_for_release(formula, self.tag, self.release, self.manifest))
        self.assertIn(":sequoia", cask_for_release(cask, self.tag, self.release, self.manifest))

    def test_cask_rejects_mismatched_images_and_releases_without_them(self):
        self.assets[3]["digest"] = "sha256:" + "2" * 64
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            cask_for_release(CASK.read_text(), self.tag, self.release, self.manifest)
        self.assets[3]["digest"] = "sha256:" + hashlib.sha256(self.assets[3]["name"].encode()).hexdigest()
        self.publish("v2.15.1")
        with self.assertRaisesRegex(ValueError, "disk images start with v2.16.1"):
            cask_for_release(CASK.read_text(), self.tag, self.release, self.manifest)

    def test_tap_pins_the_same_version_in_formula_and_cask(self):
        version = re.search(r'^  version "([^"]+)"$', FORMULA.read_text(), re.MULTILINE).group(1)
        self.assertIn(f'  version "{version}"\n', CASK.read_text())


if __name__ == "__main__":
    unittest.main()
