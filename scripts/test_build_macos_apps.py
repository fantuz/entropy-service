"""Check Darwin distribution inputs and Finder metadata without a signing identity."""

import io
import subprocess
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from macos_installed_tree import unchanged_tree
from test_macos_finder import app_process, check_launcher_help, check_native_contents, check_retired_options

from build_macos_apps import (
    archive_version, build_launcher, bundle_info, check_deployment, check_system_libraries,
    extract_inputs, LAUNCHER_HELP, native, NOTICES, signature_cdhash,
)

# Shipped in the Darwin archive for other uses; never copied into the apps.
RETIRED = ("entropy-gui-macos", "entropy-gui", "entropy_gui/app.py")


def fixture(archive, *, missing=None, replace=None, duplicate=None):
    names = ["entropy-server", "entropy-client", *NOTICES, *RETIRED]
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
        with patch("test_macos_finder.subprocess.check_output", return_value=LAUNCHER_HELP) as run:
            check_launcher_help(app)
            run.assert_called_once_with(command, text=True, timeout=35)
            for other in ("", "--view client"):
                run.return_value = other
                with self.assertRaisesRegex(RuntimeError, "native launcher help"):
                    check_launcher_help(app)
            for error in (subprocess.CalledProcessError(1, command, output=LAUNCHER_HELP),
                          subprocess.TimeoutExpired(command, 35)):
                run.side_effect = error
                with self.assertRaises(type(error)):
                    check_launcher_help(app)

    def test_retired_gtk_options_must_be_refused_without_a_window(self):
        app = Path("Current Apps/Entropy Server.app")

        def answer(code=64, stderr="Unsupported option: {}\n", stdout=""):
            return lambda command, **_: subprocess.CompletedProcess(command, code, stdout, stderr.format(command[1]))

        with patch("test_macos_finder.app_process", return_value=None) as running, \
                patch("test_macos_finder.subprocess.run", side_effect=answer()) as run:
            check_retired_options(app)
            self.assertEqual([call.args[0][1:] for call in run.call_args_list],
                             [["--gtk"], ["--gtk", "--help"], ["--view", "client"]])
            # Opening the old interface, printing its help or ignoring the option all fail.
            for wrong in (answer(code=0), answer(stderr="usage\n"), answer(stdout="--view server")):
                run.side_effect = wrong
                with self.assertRaisesRegex(RuntimeError, "retired option --gtk"):
                    check_retired_options(app)
            run.side_effect = answer()
            running.return_value = (7, "entropy-gui")
            with self.assertRaisesRegex(RuntimeError, "left a process behind"):
                check_retired_options(app)

    def test_app_holds_only_two_executables_and_the_notices(self):
        with tempfile.TemporaryDirectory() as temp:
            app = Path(temp) / "Entropy Client.app"
            contents = app / "Contents"
            for name in ("Info.plist", "MacOS/entropy-gui", "Helpers/entropy-client", "_CodeSignature/CodeResources",
                         *("Resources/" + notice for notice in NOTICES)):
                (contents / name).parent.mkdir(parents=True, exist_ok=True)
                (contents / name).write_text("fixture")
            check_native_contents(app)
            (contents / "CodeResources").write_text("stapled ticket")
            check_native_contents(app)
            for extra in ("Resources/entropy-gui-macos", "Resources/entropy_gui/options.py", "Helpers/entropy-server",
                          "Frameworks/libgtk-4.dylib"):
                with self.subTest(extra=extra):
                    (contents / extra).parent.mkdir(parents=True, exist_ok=True)
                    (contents / extra).write_text("unexpected")
                    with self.assertRaisesRegex(ValueError, "unexpected files"):
                        check_native_contents(app)
                    (contents / extra).unlink()
            (contents / "Resources" / NOTICES[0]).unlink()
            with self.assertRaisesRegex(ValueError, "unexpected files"):
                check_native_contents(app)
            (contents / "Resources" / NOTICES[0]).symlink_to(contents / "Info.plist")
            with self.assertRaisesRegex(ValueError, "unexpected link"):
                check_native_contents(app)

    def test_finder_matches_only_the_app_under_test_through_alias_or_real_path(self):
        alias = Path("Current Apps/Entropy Server.app")
        physical = Path("Installed Apps/2.16.0/Entropy Server.app")
        for base in (alias, physical):
            executable = base / "Contents/MacOS/entropy-gui"
            listing = (f"1 {executable}-other\n2 /bin/python {executable} --view server\n"
                       f"3 {executable} -psn_test\n")
            with patch.object(Path, "resolve", return_value=physical), \
                    patch("test_macos_finder.subprocess.check_output", return_value=listing):
                self.assertEqual(app_process(alias)[0], 3)
            with patch.object(Path, "resolve", return_value=Path("Other.app")), \
                    patch("test_macos_finder.subprocess.check_output", return_value=listing):
                self.assertIsNone(app_process(Path("Elsewhere.app")))

    def test_inputs_are_copied_from_the_archive_by_exact_name(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            portable = work / "archive.tar.gz"
            fixture(portable)
            extract_inputs(portable, work / "in")
            self.assertEqual({path.name for path in (work / "in").iterdir()},
                             {"entropy-server", "entropy-client", *NOTICES})
            self.assertEqual((work / "in/entropy-client").stat().st_mode & 0o777, 0o755)
            self.assertEqual((work / "in" / NOTICES[0]).stat().st_mode & 0o777, 0o644)
            self.assertFalse((work / "outside").exists())

    def test_reject_missing_duplicate_or_linked_inputs(self):
        for args, match in [({"missing": "LICENSE"}, "missing.*LICENSE"),
                            ({"duplicate": "entropy-client"}, "duplicate.*entropy-client"),
                            ({"replace": "entropy-server"}, "non-regular.*entropy-server")]:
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

    def test_launcher_compiles_only_the_shipping_swift_files(self):
        for cpu in ("x86_64", "arm64"):
            with patch("build_macos_apps.native") as run:
                build_launcher(cpu, Path("App Folder/launcher"))
            swift, = (call.args for call in run.call_args_list)
            self.assertEqual(swift[1], "swiftc")
            self.assertIn(cpu + "-apple-macosx15.0", swift)
            # No Objective-C adapter, bridging header or extra framework: Swift sources only.
            self.assertFalse({"clang", "-import-objc-header", "-framework"} & set(map(str, swift)))
            inputs = [arg for arg in swift if isinstance(arg, Path)]
            self.assertEqual({arg.suffix for arg in inputs[:-1]}, {".swift"})
            self.assertEqual({arg.name for arg in inputs[:-1]},
                             {"App.swift", "Entry.swift", "Views.swift", "OptionsView.swift", "Panels.swift",
                              "Monitor.swift", "MonitorModel.swift", "Options.swift", "Dashboard.swift"})
            self.assertEqual(inputs[-1], Path("App Folder/launcher"))
        with self.assertRaises(ValueError):
            build_launcher("unexpected", Path("app"))

    def test_the_optimized_compile_gets_minutes_and_short_commands_keep_their_limit(self):
        # An Intel runner needed more than 90 seconds for the optimized build of
        # the whole app once; a quick tool that hangs must still stop early.
        done = subprocess.CompletedProcess((), 0, stdout="")
        with patch("build_macos_apps.subprocess.run", return_value=done) as run:
            build_launcher("x86_64", Path("App Folder/launcher"))
            native("/usr/bin/lipo", "-archs", "launcher")
        compile_call, short_call = run.call_args_list
        self.assertEqual(compile_call.args[0][1], "swiftc")
        self.assertEqual(compile_call.kwargs["timeout"], 600)
        self.assertEqual(short_call.kwargs["timeout"], 90)

    def test_deployment_rejects_drift_and_allows_older_cli(self):
        check_deployment("15.0.0", "15", "12.0")
        check_deployment("15.0", "15.0.0", "15.0")
        for targets in [("12.0", "15.0", "12"), ("15.0", "12.0", "12"),
                        ("15", "15.0.1", "12"), ("15", "15", "26.0"),
                        ("15", "15", "15.0.1"), (None, "15", "12"), ("15", "15.", "12")]:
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
            self.assertEqual(info["LSMinimumSystemVersion"], "15.0")
        self.assertEqual(ids, {"org.fantuz.entropy-service.server", "org.fantuz.entropy-service.client"})


if __name__ == "__main__":
    unittest.main()
