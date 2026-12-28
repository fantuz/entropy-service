"""Offline package round trips with fake Apple tools and synthetic executables."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import build_macos_apps as apps
import notarize_macos as signing
from native_release import verified_macos_archive


SHA = "1" * 40
VERSION = "2.15.1"
IDENTITY = "A" * 40
TEAM = "TEAMID1234"
SUBMISSION = "A1234567-1234-4567-8901-0123456789AB"


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))  # Keep fixture acceptances out of CI logs.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = root
        keychain = root / "test keychain"
        keychain.touch()
        self.enterContext(patch.dict(os.environ, APPLE_SIGN_ID=IDENTITY, APPLE_TEAM_ID=TEAM,
                                     APPLE_KEYCHAIN=str(keychain)))
        self.enterContext(patch.object(signing.sys, "platform", "darwin"))
        self.enterContext(patch.object(signing.platform, "machine", side_effect=lambda: self.cpu))
        self.enterContext(patch.object(signing.subprocess, "check_output", side_effect=self.output))
        for module in (apps, signing):
            self.enterContext(patch.object(module, "native", side_effect=self.native))
        self.signatures = []
        self.status = "Accepted"
        self.drop_ticket = False
        self.submissions = 0

    def output(self, args, **kwargs):
        if args[0] == "/usr/bin/codesign":
            self.assertEqual(args[1], "--display")
            text = Path(args[-1]).read_text()
            kind, identifier = text.split()
            details = ("Signature=adhoc" if kind == "adhoc" else
                       f"Authority=Developer ID Application: Example ({TEAM})\nTeamIdentifier={TEAM}\n"
                       "CodeDirectory v=20500 flags=0x10000(runtime)\nTimestamp=Jan 12, 2026")
            return f"Identifier={identifier}\n{details}\nCDHash=" + ("1" if kind == "adhoc" else "2") * 40
        self.assertEqual(args[:3], ["/usr/bin/xcrun", "notarytool", "submit"])
        self.assertEqual(args[4:8], ["--keychain-profile", "entropy-notary", "--keychain",
                                     Path(os.environ["APPLE_KEYCHAIN"])])
        self.assertIn("--wait", args)
        with zipfile.ZipFile(args[3]) as archive:
            self.assertEqual({name.split("/")[1] for name in archive.namelist()},
                             {"Entropy Server.app", "Entropy Client.app", "entropy-server", "entropy-client"})
        self.submissions += 1
        return json.dumps({"status": self.status, "id": SUBMISSION})

    def native(self, tool, *args, stdin=None, seconds=90):
        # Reject any invocation of a packaged helper, launcher or interpreter.
        self.assertTrue(str(tool).startswith("/usr/bin/"), tool)
        if tool == "/usr/bin/git":
            return SHA
        path = Path(args[-1])
        if tool == "/usr/bin/lipo":
            return self.cpu
        if tool == "/usr/bin/otool":
            # The native launcher targets the tested macOS; the Go tools keep their older target.
            minimum = "15.0" if path.name in ("entropy-gui", "launcher") else "12.0"
            return ("minos " + minimum if "-l" in args else
                    "binary:\n\t/usr/lib/libSystem.B.dylib (compatibility version 1)")
        if tool == "/usr/bin/plutil":
            if stdin:
                Path(args[-2]).write_text(stdin)
            else:
                return path.read_text()
        elif tool == "/usr/bin/xcrun":
            if args[0] == "swiftc":
                # Swift sources only: no Objective-C adapter is compiled or linked.
                self.assertIn("-parse-as-library", args)
                self.assertFalse([arg for arg in args[:-1] if Path(str(arg)).suffix in (".o", ".m", ".h")])
                path.write_text("launcher")
            elif args[0:2] == ("stapler", "staple"):
                (path / "Contents/ticket").touch()
            else:
                self.assertEqual(args[:2], ("stapler", "validate"))
                if not (path / "Contents/ticket").exists():
                    raise ValueError("ticket missing")
        elif tool == "/usr/bin/codesign":
            if "--verify" in args:
                if any(str(arg).startswith("-R=") and "leaf" in str(arg) for arg in args):
                    self.assertIn(IDENTITY, args[-2])
                    self.assertIn(TEAM, args[-2])
                return
            kind = "adhoc" if args[args.index("--sign") + 1] == "-" else "signed"
            if kind == "signed":
                self.assertEqual(args[args.index("--sign") + 1], IDENTITY)
                self.assertIn("--timestamp", args)
                self.assertIn("runtime", args)
                self.assertNotIn("--deep", args)
                self.signatures.append(path.name)
            if path.suffix == ".app":
                contents = path / "Contents"
                identifier = json.loads((contents / "Info.plist").read_text())["CFBundleIdentifier"]
                (contents / "_CodeSignature").mkdir(exist_ok=True)
                (contents / "_CodeSignature/CodeResources").write_text("seal")
                path = contents / "MacOS/entropy-gui"
            else:
                identifier = args[args.index("--identifier") + 1]
            path.write_text(kind + " " + identifier)
        elif tool == "/usr/bin/ditto":
            source = Path(args[-2])
            if "-c" in args:
                base = source.parent if "--keepParent" in args else source
                with zipfile.ZipFile(path, "w") as archive:
                    for file in source.rglob("*"):
                        if file.is_file() and not (self.drop_ticket and file.name == "ticket"):
                            archive.write(file, file.relative_to(base))
            else:
                with zipfile.ZipFile(source) as archive:
                    archive.extractall(path)
        else:
            self.fail(f"unexpected command {tool}")

    def stage(self, arch="amd64"):
        self.cpu = apps.ARCHES[arch]
        folder = self.work / arch
        folder.mkdir()
        archive = folder / f"entropy-service_{VERSION}_darwin_{arch}.tar.gz"
        # The Darwin archive still carries files the apps no longer bundle.
        names = ["entropy-server", "entropy-client", *apps.NOTICES, "entropy-gui-macos", "entropy_gui/app.py",
                 "docs/macos.md"]
        with tarfile.open(archive, "w:gz") as out:
            for name in names:
                entry = tarfile.TarInfo(name)
                entry.size = 7
                entry.mode = 0o755 if name.startswith("entropy-") else 0o644
                out.addfile(entry, io.BytesIO(b"fixture"))
        (folder / "checksums.txt").write_text(f"{apps.file_digest(archive)}  {archive.name}\n")
        apps.build(archive, arch, VERSION, SHA, folder / "apps", stage_only=True)
        return archive, folder / "apps", arch, VERSION, SHA, folder / "out"

    def test_both_architectures_round_trip_without_package_execution(self):
        for arch in apps.ARCHES:
            with self.subTest(arch=arch):
                args = self.stage(arch)
                archive, original, *_, output = args
                self.signatures.clear()
                signing.notarize(*args)
                self.assertEqual(self.signatures, ["entropy-server", "Entropy Server.app",
                                                   "entropy-client", "Entropy Client.app"])
                verified_macos_archive(original, archive.parent, VERSION, SHA, arch)
                _, evidence = verified_macos_archive(output, archive.parent, VERSION, SHA, arch, require_notarized=True)
                self.assertEqual(json.loads(evidence.read_text())["notarization"]["id"], SUBMISSION.lower())
                with tarfile.open(output / archive.name) as package:
                    self.assertEqual(package.extractfile("docs/macos.md").read(), b"fixture")
        self.assertEqual(self.submissions, 2)

    def test_disk_image_and_zip_are_staged_together_only_after_both_acceptances(self):
        def accepted_image(apps_folder, image, *args):
            for role in ("Server", "Client"):
                self.assertTrue((apps_folder / f"Entropy {role}.app/Contents/ticket").is_file())
            image.write_bytes(b"compressed disk")
            return {"name": image.name, "sha256": apps.file_digest(image),
                    "id": "11223344-5566-7788-9900-123456789abc",
                    "status": "Accepted", "stapled": True}

        with patch(__name__ + ".VERSION", "2.16.1"), patch.object(signing, "sign_image") as image:
            image.side_effect = accepted_image
            args = self.stage("amd64")
            signing.notarize(*args)
            output = args[-1]
            self.assertEqual(len(list(output.iterdir())), 4)
            evidence = json.loads(next(output.glob("*.json")).read_text())
            self.assertEqual(evidence["schema"], 4)
            self.assertEqual(evidence["disk_image"]["name"], next(output.glob("*.dmg")).name)
            image.side_effect = ValueError("image not accepted")
            args = self.stage("arm64")
            with self.assertRaisesRegex(ValueError, "image not accepted"):
                signing.notarize(*args)
            self.assertFalse(list(args[-1].iterdir()))

    def test_reject_altered_inputs_before_signing(self):
        args = self.stage()
        archive, original, *_ = args
        for path in [archive, next(original.glob("*.zip"))]:
            contents = path.read_bytes()
            path.write_bytes(contents + b"changed")
            with self.assertRaises(ValueError):
                signing.notarize(*args)
            path.write_bytes(contents)
        self.assertFalse(self.signatures)
        self.assertEqual(self.submissions, 0)

    def test_reject_wrong_cpu_commit_or_version_before_signing(self):
        args = self.stage()
        for index, value in [(2, "arm64"), (3, "2.14.1"), (4, "a" * 40)]:
            changed = list(args)
            changed[index] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                signing.notarize(*changed)
        self.assertFalse(self.signatures)
        self.assertEqual(self.submissions, 0)

    def test_rejection_and_lost_ticket_leave_no_release_files(self):
        args = self.stage()
        for self.status, self.drop_ticket, reason in [("Invalid", False, "did not accept"),
                                                     ("Accepted", True, "ticket missing")]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                signing.notarize(*args)
            self.assertEqual(list(args[-1].iterdir()), [])


if __name__ == "__main__":
    unittest.main()
