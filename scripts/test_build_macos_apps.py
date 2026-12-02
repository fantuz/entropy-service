"""Check Darwin distribution inputs and Finder metadata without a signing identity."""

import io
from pathlib import Path
import tarfile
import tempfile
import unittest

from build_macos_apps import archive_version, bundle_info, extract_inputs, GUI, NOTICES, SCRIPTS


def fixture(archive, *, missing=None, replace=None, duplicate=None):
    names = ["entropy-server", "entropy-client", *NOTICES, *SCRIPTS]
    names.extend("entropy_gui/" + p.name for p in (GUI / "entropy_gui").glob("*.py"))
    with tarfile.open(archive, "w:gz") as output:
        for name in [*names, "../../outside", "entropy_gui/__pycache__/unexpected.pyc"]:
            if name == missing:
                continue
            member = tarfile.TarInfo(name)
            if name == replace:
                member.type = tarfile.SYMTYPE
                member.linkname = "../../outside"
            else:
                member.size = 7
            output.addfile(member, io.BytesIO(b"fixture"))
            if name == duplicate:
                output.addfile(member, io.BytesIO(b"fixture"))


class AppPackageTests(unittest.TestCase):
    def test_inputs_are_copied_from_the_archive_by_exact_name(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            portable = work / "archive.tar.gz"
            fixture(portable)
            extract_inputs(portable, work / "in")
            self.assertEqual((work / "in/entropy_gui/app.py").read_bytes(), b"fixture")
            self.assertEqual((work / "in/entropy-client").stat().st_mode & 0o777, 0o755)
            self.assertFalse((work / "in/entropy_gui/__pycache__").exists())
            self.assertFalse((work / "outside").exists())

    def test_reject_missing_duplicate_or_linked_inputs(self):
        for args, match in [({"missing": "LICENSE"}, "missing.*LICENSE"),
                            ({"duplicate": "entropy-client"}, "duplicate.*entropy-client"),
                            ({"replace": "entropy-gui-macos"}, "non-regular.*entropy-gui-macos")]:
            with self.subTest(args=args), tempfile.TemporaryDirectory() as temp:
                work = Path(temp)
                portable = work / "archive.tar.gz"
                fixture(portable, **args)
                with self.assertRaisesRegex(ValueError, match):
                    extract_inputs(portable, work / "in")

    def test_versions_and_role_identity(self):
        v = "2.9.5-ci.10045.2"
        archive = Path(f"entropy-service_{v}_darwin_arm64.tar.gz")
        self.assertEqual(archive_version(archive, "arm64"), v)
        with self.assertRaisesRegex(ValueError, "amd64"):
            archive_version(archive, "amd64")
        with self.assertRaisesRegex(ValueError, "versioned"):
            archive_version(Path("entropy-service_darwin_arm64.tar.gz"), "arm64")
        ids = set()
        for role in ("server", "client"):
            info = bundle_info(role, v, "12.0")
            ids.add(info["CFBundleIdentifier"])
            self.assertEqual(info["CFBundleVersion"], "2.9.5")
            self.assertEqual(info["CFBundleExecutable"], "entropy-gui")
            self.assertEqual(info["EntropyView"], role)
            self.assertEqual(info["LSMinimumSystemVersion"], "12.0")
        self.assertEqual(ids, {"org.fantuz.entropy-service.server", "org.fantuz.entropy-service.client"})


if __name__ == "__main__":
    unittest.main()
