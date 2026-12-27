"""Check Darwin distribution inputs and Finder metadata without a signing identity."""

import io
import subprocess
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from macos_installed_tree import unchanged_tree
from test_macos_finder import app_process, check_launcher_help

from build_macos_apps import (
    archive_version, build_launcher, bundle_info, check_deployment, check_system_libraries,
    extract_inputs, GUI, NOTICES, SCRIPTS, signature_cdhash,
)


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
    def test_short_lived_help_waits_for_the_relocated_child_and_checks_output(self):
        app = Path("Current Apps/Entropy Client.app")
        command = [app / "Contents/MacOS/entropy-gui", "--help"]
        with patch("test_macos_finder.subprocess.check_output", return_value="--view client") as run:
            check_launcher_help(app)
            run.assert_called_once_with(command, text=True, timeout=35)
            run.return_value = ""
            with self.assertRaisesRegex(RuntimeError, "packaged GUI help"):
                check_launcher_help(app)
            for error in (subprocess.CalledProcessError(1, command, output="--view client"),
                          subprocess.TimeoutExpired(command, 35)):
                run.side_effect = error
                with self.assertRaises(type(error)):
                    check_launcher_help(app)

    def test_finder_matches_only_the_app_under_test_through_alias_or_real_path(self):
        alias = Path("Current Apps/Entropy Server.app")
        physical = Path("Installed Apps/2.16.0/Entropy Server.app")
        for base in (alias, physical):
            executable = base / "Contents/MacOS/entropy-gui"
            resource = base / "Contents/Resources/entropy-gui"
            listing = (f"1 {executable}-other\n2 /bin/python {resource} --view server\n"
                       f"3 {executable} -psn_test\n")
            with patch.object(Path, "resolve", return_value=physical), \
                    patch("test_macos_finder.subprocess.check_output", return_value=listing):
                self.assertEqual(app_process(alias, gtk=True)[0], 2)
                self.assertEqual(app_process(alias, gtk=False)[0], 3)
            with patch.object(Path, "resolve", return_value=Path("Other.app")), \
                    patch("test_macos_finder.subprocess.check_output", return_value=listing):
                self.assertIsNone(app_process(Path("Elsewhere.app"), gtk=False))
                self.assertIsNone(app_process(Path("Elsewhere.app"), gtk=True))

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

    def test_installed_tree_reports_new_cache_and_modified_resource_through_alias(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            keg, alias = root / "versioned", root / "opt"
            keg.mkdir()
            alias.symlink_to(keg, target_is_directory=True)
            resource = keg / "options.py"
            resource.write_text("original")
            with unchanged_tree(alias):
                self.assertEqual((alias / resource.name).read_text(), "original")
            with self.assertRaisesRegex(RuntimeError, r"__pycache__.*options\.py"):
                with unchanged_tree(alias):
                    (keg / "__pycache__").mkdir()
                    resource.write_text("changed")

    def test_launcher_compiles_only_the_shipping_swift_files_and_gtk_adapter(self):
        for cpu in ("x86_64", "arm64"):
            with patch("build_macos_apps.native") as run:
                build_launcher(cpu, Path("App Folder/launcher"))
            clang, swift = (call.args for call in run.call_args_list)
            self.assertEqual(clang[1], "clang")
            self.assertIn("-c", clang)
            self.assertEqual(swift[1], "swiftc")
            self.assertIn(cpu + "-apple-macosx12.0", swift)
            self.assertIn(clang[-1], swift)
            sources = {arg.name for arg in swift if isinstance(arg, Path) and arg.suffix == ".swift"}
            self.assertEqual(sources, {"App.swift", "Entry.swift", "Views.swift", "OptionsView.swift", "Panels.swift",
                                       "Monitor.swift", "MonitorModel.swift", "Options.swift", "Dashboard.swift"})
        with self.assertRaises(ValueError):
            build_launcher("unexpected", Path("app"))

    def test_deployment_rejects_drift_and_allows_older_cli(self):
        check_deployment("12.0.0", "12", "11.6")
        check_deployment("12.0", "12.0.0", "12.0")
        for targets in [("11.0", "12.0", "12"), ("12.0", "11.0", "11"),
                        ("12", "12.0.1", "12"), ("12", "12", "13.0"),
                        ("12", "12", "12.0.1"), (None, "12", "12"), ("12", "12.", "12")]:
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                check_deployment(*targets)

    def test_cdhash_requires_one_selected_hash_for_the_expected_identifier(self):
        ident = "org.fantuz.entropy-service.server"
        base = f"Signature=adhoc\nIdentifier={ident}\nCandidateCDHash sha256={'1' * 40}\nCDHashFull={'2' * 64}\n"
        selected = f"CDHash={'AB' * 20}"
        self.assertEqual(signature_cdhash(base + selected, ident), "ab" * 20)
        for detail in (base, base + "CDHash=" + "a" * 39, base + "CDHash=" + "G" * 40,
                       base + selected + "\n" + selected, base.replace(ident, ident + ".other") + selected,
                       base.replace("Signature=adhoc", "Authority=unknown") + selected):
            with self.subTest(detail=detail), self.assertRaises(ValueError):
                signature_cdhash(detail, ident)

    def test_only_system_native_libraries_are_accepted(self):
        def listing(*paths):
            return "A directory with spaces/Entropy Server:\n" + "".join(
                f"\t{path} (compatibility version 1.0.0, current version 1.1.0)\n" for path in paths)
        check_system_libraries(listing("/usr/lib/libSystem.B.dylib",
                                       "/System/Library/Frameworks/Foundation.framework/Versions/C/Foundation"))
        for path in ("@rpath/mine.dylib", "@executable_path/relative.dylib", "/opt/homebrew/lib/libgtk.dylib",
                     "/usr/local/lib/other.dylib", "/usr/lib/../../Users/me/escape.dylib", ""):
            with self.subTest(path=path), self.assertRaises(ValueError):
                check_system_libraries(listing(path))
        with self.assertRaises(ValueError):
            check_system_libraries(listing())

    def test_developer_id_checks_are_distinct_from_ad_hoc_checks(self):
        identifier = "org.fantuz.entropy-service.server.cli"
        detail = (f"Identifier={identifier}\nCodeDirectory v=20500 flags=0x10000(runtime)\n"
                  "Authority=Developer ID Application: Fixture (TEAMID1234)\n"
                  "TeamIdentifier=TEAMID1234\nTimestamp=Dec 15, 2026\nCDHash=" + "AB" * 20)
        self.assertEqual(signature_cdhash(detail, identifier, developer_id=True), "ab" * 20)
        with self.assertRaises(ValueError):
            signature_cdhash(detail, identifier)
        for old, new in [("runtime", "adhoc"), ("Application:", "Installer:"), ("Timestamp=", "Signed Time="),
                         ("TeamIdentifier=TEAM", "TeamIdentifier=TEST"), ("Timestamp=Dec 15, 2026", "Timestamp=none"),
                         ("Authority=", "Signature=adhoc\nAuthority=")]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                signature_cdhash(detail.replace(old, new), identifier, developer_id=True)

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
            info = bundle_info(role, v)
            ids.add(info["CFBundleIdentifier"])
            self.assertEqual(info["CFBundleVersion"], "2.9.5")
            self.assertEqual(info["CFBundleExecutable"], "entropy-gui")
            self.assertEqual(info["EntropyView"], role)
            self.assertEqual(info["LSMinimumSystemVersion"], "12.0")
        self.assertEqual(ids, {"org.fantuz.entropy-service.server", "org.fantuz.entropy-service.client"})


if __name__ == "__main__":
    unittest.main()
