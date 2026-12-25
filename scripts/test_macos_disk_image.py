"""Portable disk image gates. The native matrix exercises actual hdiutil mounts."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import macos_disk_image as disk
import notarize_macos as signing
from release_notes import render, requires_disk_images


class DiskImageTests(unittest.TestCase):
    def test_publication_links_and_historical_notes(self):
        self.assertFalse(requires_disk_images("2.16.0"))
        self.assertFalse(requires_disk_images("2.16.1-beta.1"))
        notes = "## Downloads\n\n[Checksums](https://github.com/fantuz/entropy-service/releases/download/v2.16.1/checksums.txt)\n"
        names = {f"entropy-service_2.16.1_darwin_{arch}_gui.dmg" for arch in ("amd64", "arm64")}
        inputs = (Path.cwd(), "fantuz/entropy-service", "v2.16.1")
        text = render(notes, *inputs, names | {"checksums.txt"})
        for name in names:
            self.assertEqual(text.count("/v2.16.1/" + name), 1)
        with self.assertRaisesRegex(ValueError, "missing from release"):
            render(notes, *inputs, {"checksums.txt"})

    def test_ticket_precedes_final_digest_and_failure_propagates(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        image = folder / "Entropy Service.dmg"
        self.enterContext(patch.object(signing, "create_image",
                                      side_effect=lambda _, path: path.write_bytes(b"image")))
        def run(*args):
            if "staple" in args:
                image.write_bytes(b"stapled")
        commands = self.enterContext(patch.object(signing, "native", side_effect=run))
        submit = self.enterContext(patch.object(signing, "submit_file", return_value="disk-test"))
        args = (folder, image, "fixture", folder / "keychain", "test requirement")
        receipt = signing.sign_image(*args)
        submit.assert_called_once_with(image, args[3])
        self.assertEqual(receipt["sha256"], disk.file_digest(image))
        self.assertEqual(image.read_bytes(), b"stapled")
        self.assertIn("validate", commands.call_args_list[-2].args)
        self.assertIn("--verify", commands.call_args_list[-1].args)
        submit.side_effect = ValueError("Apple rejected image")
        with self.assertRaisesRegex(ValueError, "rejected"):
            signing.sign_image(*args)
        self.assertEqual(image.read_bytes(), b"image")

    def test_mount_is_read_only_and_detaches_even_on_rejection(self):
        for fail in (False, True):
            with self.subTest(fail=fail), patch.object(disk.os.path, "ismount", return_value=True), \
                    patch.object(disk.os, "statvfs", create=True, return_value=SimpleNamespace(f_flag=1)), \
                    patch.object(disk.os, "ST_RDONLY", 1, create=True), \
                    patch.object(disk, "check_layout") as layout, patch.object(disk, "native") as run:
                if fail:
                    layout.side_effect = ValueError("unexpected disk image contents")
                    with self.assertRaisesRegex(ValueError, "unexpected"):
                        disk.verify_image(Path("bad.dmg"), Path("apps"), notarized=True)
                else:
                    disk.verify_image(Path("good.dmg"), Path("apps"), notarized=True)
                    self.assertEqual(sum("stapler" in c.args for c in run.call_args_list), 3)
                    self.assertEqual(sum("--assess" in c.args for c in run.call_args_list), 3)
                attach, = [c for c in run.call_args_list if "attach" in c.args]
                self.assertIn("-readonly", attach.args)
                self.assertIn("detach", run.call_args.args)
                self.assertIn(run.call_args.args[-1], attach.args)

    def test_disk_must_contain_the_same_apps(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for sub in ("volume", "original"):
            for name in disk.APPS:
                app = root / sub / name
                app.mkdir(parents=True)
                (app / "binary").write_bytes(name.encode())
        shortcut = root / "volume/Applications"
        shortcut.touch()
        with self.assertRaisesRegex(ValueError, "shortcut"):
            disk.check_layout(root / "volume", root / "original")
        with patch.object(Path, "is_symlink", lambda path: path == shortcut), \
                patch.object(disk.os, "readlink", return_value="/Applications"):
            disk.check_layout(root / "volume", root / "original")
            (root / "volume" / disk.APPS[0] / "binary").write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "differs"):
                disk.check_layout(root / "volume", root / "original")
