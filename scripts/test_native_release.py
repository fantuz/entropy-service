"""Check the native build identity, all published aliases, and tamper rejection."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import yaml

from native_release import main, native_assets, publication_config, stage, verified_macos_apps, verify_native


class NativeReleaseTests(unittest.TestCase):
    version = "2.9.1"
    sha = "f" * 40

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.stage_version(self.version)

    def stage_version(self, version):
        self.version = version
        self.dist = self.root / ("dist-" + version)
        self.native = self.root / ("native-" + version)
        self.dist.mkdir()
        self.files = native_assets(self.version)
        for name in set(self.files.values()):
            (self.dist / name).write_text(name)
        checksums = {n: hashlib.sha256(f.encode()).hexdigest() for n, f in self.files.items()}
        (self.dist / "checksums.txt").write_text("".join(f"{digest}  {n}\n" for n, digest in checksums.items()))
        (self.dist / "metadata.json").write_text(json.dumps({
            "project_name": "entropy-service", "version": self.version, "tag": "v" + self.version,
            "commit": self.sha}))
        stage(self.dist, self.native, self.version, self.sha)

    def verify(self):
        return verify_native(self.native, self.version, self.sha, staged=True)

    def test_staged_files_become_only_publication_inputs(self):
        files = self.verify()
        self.assertEqual(12, len(set(files.values())))
        self.assertEqual(18, len(files))
        config = yaml.safe_load(publication_config(files))
        self.assertEqual(yaml.safe_load(Path(".goreleaser.yml").read_text())["changelog"], config["changelog"])
        self.assertEqual([{"skip": True}], config["builds"])
        mappings = config["release"]["extra_files"]
        self.assertEqual(mappings, config["checksum"]["extra_files"])
        self.assertEqual({f["name_template"]: Path(f["glob"]).resolve() for f in mappings}, files)

    def test_wrong_source_and_snapshot_rejected(self):
        with self.assertRaisesRegex(ValueError, "metadata"):
            verify_native(self.native, self.version, "e" * 40, staged=True)
        with self.assertRaisesRegex(ValueError, "metadata"):
            verify_native(self.native, self.version + "-SNAPSHOT", self.sha, staged=True)

    def macos_fixtures(self, notarized=False):
        directory = self.root / ("macos-gui-" + self.version)
        files = self.verify()
        for arch in ("amd64", "arm64"):
            folder = directory / ("macos-gui-" + arch)
            folder.mkdir(parents=True)
            stem = f"entropy-service_{self.version}_darwin_{arch}"
            archive = folder / (stem + "_gui.zip")
            executables = {}
            with zipfile.ZipFile(archive, "w") as bundle:
                for role in ("client", "server"):
                    identities = {}
                    for kind, binary in (("launcher", "MacOS/entropy-gui"), ("helper", "Helpers/entropy-" + role)):
                        member = f"Entropy {role.title()}.app/Contents/{binary}"
                        content = f"signed fixture {arch}: {member}".encode()
                        bundle.writestr(member, content)
                        digest = hashlib.sha256(content).hexdigest()
                        identities[kind] = {"cdhash": "a" * 40, "sha256": digest}
                    executables[role] = identities
            receipt = {
                "schema": 2, "source_sha": self.sha, "version": self.version, "arch": arch, "minimum_macos": "12.0",
                "archive": archive.name, "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                "portable_sha256": hashlib.sha256(files[stem + ".tar.gz"].read_bytes()).hexdigest(),
                "executables": executables,
                "signing": "adhoc", "bundles": {"server": "org.fantuz.entropy-service.server",
                                                "client": "org.fantuz.entropy-service.client"},
            }
            if notarized:
                portable = folder / (stem + ".tar.gz")
                with zipfile.ZipFile(archive) as bundle, tarfile.open(portable, "w:gz") as package:
                    for role in ("client", "server"):
                        data = bundle.read(f"Entropy {role.title()}.app/Contents/Helpers/entropy-{role}")
                        member = tarfile.TarInfo("entropy-" + role)
                        member.mode, member.size = 0o755, len(data)
                        package.addfile(member, io.BytesIO(data))
                serial = "1" if arch == "amd64" else "2"
                receipt.update(schema=3, signing="developer-id", original_portable_sha256=receipt["portable_sha256"],
                               portable_sha256=hashlib.sha256(portable.read_bytes()).hexdigest(),
                               notarization={"id": "bb577158-892d-4a66-876e-9285c711324" + serial,
                                             "status": "Accepted", "stapled": ["server", "client"]})
            archive.with_suffix(".json").write_text(json.dumps(receipt))
        return directory

    def test_stable_release_policy_cannot_be_downgraded_by_an_ad_hoc_artifact(self):
        for version in ("2.15.0", "2.15.1-ci.3", "2.16.0-SNAPSHOT", "2.15.1", "2.16.0", "3.0.0"):
            with self.subTest(version=version):
                self.stage_version(version)
                directory = self.macos_fixtures()
                if version in ("2.15.1", "2.16.0", "3.0.0"):
                    with self.assertRaisesRegex(ValueError, "inventory"):
                        verified_macos_apps(directory, self.native, self.version, self.sha)
                else:
                    self.assertEqual(len(verified_macos_apps(directory, self.native, self.version, self.sha)), 4)

    def test_prepare_replaces_both_darwin_archives_and_aliases_only_after_validation(self):
        self.stage_version("2.15.1")
        directory = self.macos_fixtures(notarized=True)
        output = self.root / "publication.yml"
        args = ["native_release.py", "prepare", "--native", str(self.native), "--gui", str(self.root),
                "--macos-gui", str(directory), "--oci-artifacts", str(self.root), "--version", self.version,
                "--repository", "fantuz/entropy-service", "--source-sha", self.sha, "--output", str(output)]
        # Exercise the publisher used by both the tag and recovery workflows.
        # Windows, OCI and the release notes have independent fixture suites.
        with patch.object(sys, "argv", args), patch("native_release.verify_artifacts", return_value=[]), \
                patch("native_release.verify_oci"), patch("native_release.render"):
            main()
            config = yaml.safe_load(output.read_text())
            mappings = config["release"]["extra_files"]
            self.assertEqual(mappings, config["checksum"]["extra_files"])
            paths = {item["name_template"]: Path(item["glob"]).resolve() for item in mappings}
            for name, original in self.verify().items():
                if "_darwin_" in name:
                    arch = name.split("_darwin_")[1].split(".")[0]
                    self.assertEqual(paths[name], directory / ("macos-gui-" + arch) / original.name)
                else:
                    self.assertEqual(paths[name], original)
            for path in directory.glob("*/*"):
                self.assertEqual(paths[path.name], path)
            output.unlink()
            # Even an original TAR.GZ that would be replaced must pass staging.
            (self.native / f"entropy-service_{self.version}_darwin_amd64.tar.gz").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "native package checksum"):
                main()
            self.assertFalse(output.exists())

    def test_runner_explicitly_selects_notarized_or_ad_hoc_qualification(self):
        self.stage_version("2.15.1")
        for notarized in (False, True):
            directory = self.macos_fixtures(notarized=notarized)
            args = ["native_release.py", "verify-macos-app", "--native", str(self.native), "--arch", "arm64",
                    "--version", self.version, "--source-sha", self.sha,
                    "--artifacts", str(directory / "macos-gui-arm64")]
            for required in (False, True):
                command = args + (["--require-notarized"] if required else [])
                with self.subTest(notarized=notarized, required=required), patch.object(sys, "argv", command):
                    if required == notarized:
                        main()
                    else:
                        with self.assertRaisesRegex(ValueError, "inventory"):
                            main()
            directory.rename(self.root / ("checked-" + str(notarized)))

    def test_disk_images_are_pinned_to_architecture_and_separate_acceptances(self):
        self.stage_version("2.16.1")
        directory = self.macos_fixtures(notarized=True)

        def verified():
            return verified_macos_apps(directory, self.native, self.version, self.sha)

        with self.assertRaisesRegex(ValueError, "inventory"):
            verified()
        for index, arch in enumerate(("amd64", "arm64")):
            folder = directory / ("macos-gui-" + arch)
            path, = folder.glob("*.json")
            receipt = json.loads(path.read_text())
            image = path.with_suffix(".dmg")
            image.write_bytes(arch.encode())
            item = {"name": image.name, "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                    "status": "Accepted", "stapled": True,
                    "id": f"abcdef12-3456-7890-abcd-01234567890{index}"}
            receipt.update(schema=4, disk_image=item)
            path.write_text(json.dumps(receipt))
        files = verified()
        self.assertEqual(len(files), 8)
        self.assertEqual(sum(f.suffix == ".dmg" for f in files), 2)
        config = yaml.safe_load(publication_config({f.name: f for f in files}))
        self.assertEqual(config["release"]["extra_files"], config["checksum"]["extra_files"])
        for key, value in (("id", "abcdef12-3456-7890-abcd-012345678900"),
                           ("id", receipt["notarization"]["id"]), ("name", "another.dmg"),
                           ("stapled", False), ("stapled", 1), ("status", "Rejected")):
            path.write_text(json.dumps({**receipt, "disk_image": {**item, key: value}}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                verified()
        path.write_text(json.dumps(receipt))
        image.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "evidence"):
            verified()

    def test_notarized_packages_require_exact_receipts_and_distinct_acceptances(self):
        self.stage_version("2.15.1")
        directory = self.macos_fixtures(notarized=True)
        path = next((directory / "macos-gui-arm64").glob("*.json"))
        receipt = json.loads(path.read_text())
        intel = json.loads(next((directory / "macos-gui-amd64").glob("*.json")).read_text())
        acceptance = receipt["notarization"]
        for field, value in (("id", intel["notarization"]["id"]), ("id", acceptance["id"].upper()),
                             ("id", "invalid"), ("status", "Invalid"), ("stapled", ["server"])):
            path.write_text(json.dumps({**receipt, "notarization": {**acceptance, field: value}}))
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                verified_macos_apps(directory, self.native, self.version, self.sha)
        for field, value in (("schema", 2), ("schema", 3.0), ("signing", "adhoc"), ("notarization", None),
                             ("portable_sha256", "0" * 64), ("original_portable_sha256", "0" * 64)):
            path.write_text(json.dumps({**receipt, field: value}))
            with self.subTest(field=field), self.assertRaises(ValueError):
                verified_macos_apps(directory, self.native, self.version, self.sha)
        path.write_text(json.dumps(receipt).replace('"status":', '"status": "Invalid", "status":'))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            verified_macos_apps(directory, self.native, self.version, self.sha)

    def test_signed_portable_rejects_changed_missing_or_unsafe_cli_with_updated_digest(self):
        self.stage_version("2.15.1")
        directory = self.macos_fixtures(notarized=True)
        folder = directory / "macos-gui-arm64"
        archive, = folder.glob("*.tar.gz")
        path, = folder.glob("*.json")
        receipt = json.loads(path.read_text())
        with tarfile.open(archive, "r:gz") as package:
            binaries = {entry.name: package.extractfile(entry).read() for entry in package}
        for fault in ("changed", "missing", "duplicate", "symlink", "traversal"):
            with tarfile.open(archive, "w:gz") as package:
                for name, content in binaries.items():
                    if name == "entropy-server" and fault == "missing":
                        continue
                    if name == "entropy-client" and fault == "changed":
                        content = b"another build"
                    member = tarfile.TarInfo(name)
                    member.mode, member.size = 0o755, len(content)
                    package.addfile(member, io.BytesIO(content))
                if fault == "duplicate":
                    package.addfile(tarfile.TarInfo("./entropy-client"))
                if fault == "symlink":
                    link = tarfile.TarInfo("other")
                    link.type, link.linkname = tarfile.SYMTYPE, "entropy-server"
                    package.addfile(link)
                if fault == "traversal":
                    package.addfile(tarfile.TarInfo("../other"))
            receipt["portable_sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
            path.write_text(json.dumps(receipt))
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                verified_macos_apps(directory, self.native, self.version, self.sha)

    def test_macos_publication_includes_both_exact_zips_and_receipts_in_checksums(self):
        directory = self.macos_fixtures()
        assets = verified_macos_apps(directory, self.native, self.version, self.sha)
        files = self.verify()
        files.update({p.name: p for p in assets})
        config = yaml.safe_load(publication_config(files))
        self.assertEqual(config["release"]["extra_files"], config["checksum"]["extra_files"])
        self.assertEqual({p.name for p in assets}, {
            f"entropy-service_{self.version}_darwin_{arch}_gui.{extension}"
            for arch in ("amd64", "arm64") for extension in ("zip", "json")})
        self.assertEqual({a["name_template"] for a in config["checksum"]["extra_files"]}, set(files))

    def test_native_runner_exercises_the_receipt_check_before_upload(self):
        directory = self.macos_fixtures()
        command = [sys.executable, "scripts/native_release.py", "verify-macos-app",
                   "--artifacts", str(directory / "macos-gui-arm64"), "--arch", "arm64",
                   "--native", str(self.native), "--version", self.version, "--source-sha", self.sha]
        check = subprocess.run(command, capture_output=True, text=True, check=True)
        self.assertIn("_darwin_arm64_gui.zip", check.stdout)
        (self.native / f"entropy-service_{self.version}_darwin_arm64.tar.gz").write_bytes(b"different portable build")
        check = subprocess.run(command, capture_output=True, text=True)
        self.assertNotEqual(0, check.returncode)
        self.assertIn("signature evidence", check.stderr)

    def test_macos_rejects_incorrect_signature_or_input_evidence(self):
        directory = self.macos_fixtures()
        path = next((directory / "macos-gui-arm64").glob("*.json"))
        receipt = json.loads(path.read_text())
        for field, value in (("source_sha", "a" * 40), ("version", "2.9.0"), ("arch", "amd64"),
                             ("archive", "other.zip"), ("sha256", "0" * 64), ("portable_sha256", "b" * 64),
                             ("signing", "unverified"), ("bundles", {"client": "org.fantuz.entropy-service.client"})):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "signature evidence"):
                path.write_text(json.dumps({**receipt, field: value}))
                verified_macos_apps(directory, self.native, self.version, self.sha)
        path.write_text(json.dumps(receipt))
        path.with_suffix(".zip").write_bytes(b"altered after qualification")
        with self.assertRaisesRegex(ValueError, "signature evidence"):
            verified_macos_apps(directory, self.native, self.version, self.sha)

    def test_macos_rejects_a_swapped_signed_binary_after_zip_hash_is_updated(self):
        directory = self.macos_fixtures()
        path = next((directory / "macos-gui-arm64").glob("*.json"))
        archive = path.with_suffix(".zip")
        with zipfile.ZipFile(archive) as bundle:
            contents = {name: bundle.read(name) for name in bundle.namelist()}
        client = "Entropy Client.app/Contents/Helpers/entropy-client"
        server = "Entropy Server.app/Contents/Helpers/entropy-server"
        contents[client], contents[server] = contents[server], contents[client]
        with zipfile.ZipFile(archive, "w") as bundle:
            for name, content in contents.items():
                bundle.writestr(name, content)
        receipt = json.loads(path.read_text())
        receipt["sha256"] = hashlib.sha256(archive.read_bytes()).hexdigest()
        path.write_text(json.dumps(receipt))
        with self.assertRaisesRegex(ValueError, "executable checksum mismatch"):
            verified_macos_apps(directory, self.native, self.version, self.sha)

    def test_macos_rejects_incomplete_or_malformed_signed_identities(self):
        directory = self.macos_fixtures()
        path = next((directory / "macos-gui-arm64").glob("*.json"))
        original = path.read_text()
        for key, value, message in (("cdhash", "0" * 64, "CDHash"), ("sha256", "a" * 64, "checksum mismatch")):
            receipt = json.loads(original)
            receipt["executables"]["client"]["launcher"][key] = value
            path.write_text(json.dumps(receipt))
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, message):
                verified_macos_apps(directory, self.native, self.version, self.sha)
        receipt = json.loads(original)
        del receipt["executables"]["server"]["helper"]
        path.write_text(json.dumps(receipt))
        with self.assertRaisesRegex(ValueError, "signed macOS executables"):
            verified_macos_apps(directory, self.native, self.version, self.sha)

    def test_macos_requires_both_immutable_artifact_directories(self):
        directory = self.macos_fixtures()
        folder = directory / "macos-gui-arm64"
        moved = self.root / "old-artifact"
        folder.rename(moved)
        with self.assertRaisesRegex(ValueError, "per architecture"):
            verified_macos_apps(directory, self.native, self.version, self.sha)
        folder.symlink_to(moved, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "inventory"):
            verified_macos_apps(directory, self.native, self.version, self.sha)

    def test_payload_corruption_rejected(self):
        (self.native / next(iter(self.files.values()))).write_text("different")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.verify()

    def test_extra_payload_and_alias_mismatch_rejected(self):
        extra = self.native / "old-binary.zip"
        extra.write_text("stale")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            self.verify()
        extra.unlink()
        manifest = self.native / "checksums.txt"
        lines = manifest.read_text().splitlines(keepends=True)
        alias = next(name for name, file in self.files.items() if name != file)
        manifest.write_text("".join("0" * 64 + line[64:] if line.rstrip().endswith("  " + alias) else line for line in lines))
        with self.assertRaisesRegex(ValueError, "alias"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
