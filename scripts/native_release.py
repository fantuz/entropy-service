#!/usr/bin/env python3
"""Stage GoReleaser's native packages and prepare a publication-only configuration."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import zipfile

from check_release_downloads import ALIASES, read_checksums
from oci_release import names_for, regular, verify as verify_oci
from prepare_gui_release import verify_artifacts
from release_notes import render


VERSION_PATTERN = r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?"
MACOS_ARCHES = ("amd64", "arm64")


def native_assets(version):
    """Map every public native asset name, including stable aliases, to its file."""
    if not re.fullmatch(VERSION_PATTERN, version):
        raise ValueError("invalid native package version")
    aliases = {name: template.replace("{{ .Version }}", version) for name, template in ALIASES.items()}
    canonical = set(aliases.values())
    for arch in ("amd64", "arm64", "armv7"):
        canonical.update(f"entropy-service_{version}_linux_{arch}.{fmt}" for fmt in ("deb", "rpm"))
    return {**{name: name for name in canonical}, **aliases}


def verify_native(directory, version, source_sha, staged):
    names = native_assets(version)
    if not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("invalid source commit")
    for name in ("metadata.json", "checksums.txt"):
        regular(directory / name)
    meta = json.loads((directory / "metadata.json").read_text())
    if (meta.get("project_name"), meta.get("version"), meta.get("tag"), meta.get("commit")) != (
            "entropy-service", version, "v" + version, source_sha):
        raise ValueError("native GoReleaser metadata differs from the requested source or version")
    files = set(names.values())
    if staged and {p.name for p in directory.iterdir()} != files | {"metadata.json", "checksums.txt"}:
        raise ValueError("unexpected or missing staged native files")
    checksums = read_checksums(directory / "checksums.txt")
    if set(checksums) != set(names):
        raise ValueError("native checksum inventory differs from expected release assets")
    for name in files:
        path = directory / name
        regular(path)
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != checksums[name]:
                raise ValueError("native package checksum mismatch: " + name)
    if any(checksums[name] != checksums[file] for name, file in names.items()):
        raise ValueError("stable native alias differs from its canonical file")
    return {name: directory / file for name, file in names.items()}


def stage(dist, native, version, source_sha):
    files = verify_native(dist, version, source_sha, staged=False)
    native.mkdir(parents=True)
    for path in set(files.values()) | {dist / "metadata.json", dist / "checksums.txt"}:
        shutil.copyfile(path, native / path.name)


def verify_signed_executables(archive, executables):
    """Match each macOS-reported CDHash to the exact bytes at its signed path."""
    roles = ("client", "server")
    if not isinstance(executables, dict) or set(executables) != set(roles):
        raise ValueError("missing or unexpected signed macOS executable roles")
    with zipfile.ZipFile(archive) as bundle:
        members = {entry.filename: entry for entry in bundle.infolist()}
        if len(members) != len(bundle.infolist()):
            raise ValueError("duplicate macOS GUI archive members")
        for role in roles:
            contents = f"Entropy {role.title()}.app/Contents/"
            paths = {"launcher": contents + "MacOS/entropy-gui", "helper": contents + "Helpers/entropy-" + role}
            identities = executables[role]
            if not isinstance(identities, dict) or identities.keys() != paths.keys():
                raise ValueError("missing or unexpected signed macOS executables for " + role)
            for kind, path in paths.items():
                entry = members.get(path)
                if (entry is None or not entry.file_size or entry.is_dir()
                        or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG}):
                    raise ValueError("missing or invalid signed macOS executable: " + path)
                identity = identities[kind]
                if (not isinstance(identity, dict) or set(identity) != {"sha256", "cdhash"}
                        or not isinstance(identity["cdhash"], str) or not re.fullmatch("[0-9a-f]{40}", identity["cdhash"])):
                    raise ValueError("invalid macOS CDHash evidence: " + path)
                with bundle.open(entry) as executable:
                    if hashlib.file_digest(executable, "sha256").hexdigest() != identity["sha256"]:
                        raise ValueError("signed macOS executable checksum mismatch: " + path)


def verified_macos_archive(folder, native, version, source_sha, arch):
    """Check the ad-hoc signature receipt against the staged ZIP and portable CLI archive."""
    if not re.fullmatch(VERSION_PATTERN, version) or not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("invalid macOS qualification identity")
    stem = f"entropy-service_{version}_darwin_{arch}"
    archive = folder / (stem + "_gui.zip")
    receipt = archive.with_suffix(".json")
    if folder.is_symlink() or not folder.is_dir() or {p.name for p in folder.iterdir()} != {archive.name, receipt.name}:
        raise ValueError("unexpected macOS GUI artifact inventory: " + arch)
    regular(archive)
    regular(receipt)
    portable = native / (stem + ".tar.gz")
    regular(portable)
    with archive.open("rb") as stream:
        archive_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    with portable.open("rb") as stream:
        portable_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    expected = {"schema": 2, "source_sha": source_sha, "version": version, "arch": arch, "minimum_macos": "12.0",
                "archive": archive.name, "sha256": archive_hash, "portable_sha256": portable_hash,
                "signing": "adhoc", "bundles": {"server": "org.fantuz.entropy-service.server",
                                                 "client": "org.fantuz.entropy-service.client"}}
    if receipt.stat().st_size > 16 * 1024:
        raise ValueError("oversized macOS signature evidence")
    evidence = json.loads(receipt.read_text())
    executables = evidence.pop("executables", None) if isinstance(evidence, dict) else None
    if evidence != expected:
        raise ValueError("macOS GUI signature evidence does not match the staged release: " + arch)
    verify_signed_executables(archive, executables)
    return archive, receipt


def verified_macos_apps(directory, native, version, source_sha):
    """Require both immutable artifacts, preserving their original names."""
    if directory.is_symlink() or not directory.is_dir() or {p.name for p in directory.iterdir()} != {
            "macos-gui-" + arch for arch in MACOS_ARCHES}:
        raise ValueError("expected one macOS GUI artifact per architecture")
    files = []
    for arch in MACOS_ARCHES:
        files.extend(verified_macos_archive(directory / ("macos-gui-" + arch), native, version, source_sha, arch))
    return files


def publication_config(files):
    # GoReleaser globs are relative to its working directory. Keep staged inputs
    # outside the clean output directory and reference alias bytes in place.
    extras = [{"glob": "./" + path.resolve().relative_to(Path.cwd()).as_posix(), "name_template": name}
              for name, path in sorted(files.items())]
    config = {"version": 2, "project_name": "entropy-service", "dist": "bin/publication-dist",
              "builds": [{"skip": True}], "release": {"extra_files": extras},
              "checksum": {"name_template": "checksums.txt", "algorithm": "sha256", "extra_files": extras}}
    # Use the tag's existing changelog policy when a release has no curated notes.
    # JSON values are valid inline YAML and need no optional Python YAML runtime.
    lines = [f"{key}: {json.dumps(value)}" for key, value in config.items()]
    base = Path(".goreleaser.yml").read_text()
    changelog = re.search(r"^changelog:[^\n]*(?:\n(?:[ \t#][^\n]*|(?=\n)))*", base, re.MULTILINE)
    if changelog:
        lines.append(changelog[0])
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    stage_parser = commands.add_parser("stage", help="verify and copy the native payloads from the build")
    stage_parser.add_argument("--dist", type=Path, default=Path("dist"))
    rehearse = commands.add_parser("rehearse", help="prepare a native-only configuration for a CI dry run")
    prepare = commands.add_parser("prepare", help="verify native, GUI and OCI payloads for publication")
    macos = commands.add_parser("verify-macos-app", help="rehearse publication checks on one native runner")
    macos.add_argument("--artifacts", type=Path, required=True)
    macos.add_argument("--arch", choices=MACOS_ARCHES, required=True)
    for command in (stage_parser, rehearse, prepare, macos):
        command.add_argument("--native", type=Path, required=True)
        command.add_argument("--version", required=True)
        command.add_argument("--source-sha", required=True)
    for command in (rehearse, prepare):
        command.add_argument("--output", type=Path, required=True)
    prepare.add_argument("--gui", type=Path, required=True)
    prepare.add_argument("--macos-gui", type=Path, help="native macOS ZIPs and qualification receipts")
    prepare.add_argument("--oci-artifacts", type=Path, required=True)
    prepare.add_argument("--repository", required=True)
    args = parser.parse_args()
    if args.command == "verify-macos-app":
        archive, _ = verified_macos_archive(args.artifacts, args.native, args.version, args.source_sha, args.arch)
        print("Verified native macOS qualification for", archive.name)
        return
    if args.command == "stage":
        stage(args.dist, args.native, args.version, args.source_sha)
        return
    files = verify_native(args.native, args.version, args.source_sha, staged=True)
    if args.command == "prepare":
        gui_files = verify_artifacts(args.gui, args.version, args.source_sha)
        if args.macos_gui is not None:
            gui_files.extend(verified_macos_apps(args.macos_gui, args.native, args.version, args.source_sha))
        elif Path("scripts/build_macos_apps.py").is_file():
            # Recovery also uses this tool in older tagged source checkouts.
            parser.error("--macos-gui is required for releases with Finder apps")
        verify_oci(args.oci_artifacts, args.source_sha, args.version, args.repository)
        for path in gui_files + [args.oci_artifacts / name for name in names_for(args.version).values()]:
            files[path.name] = path
        # Include the checksum manifest that GoReleaser adds to the verified files.
        # Recovery uses this same command in the original source checkout.
        tag = "v" + args.version
        notes = Path("docs/releases") / (tag + ".md")
        if notes.is_file():
            render(notes.read_text(encoding="utf-8"), Path.cwd(), args.repository, tag,
                   assets={*files, "checksums.txt"})
    args.output.write_text(publication_config(files))
    print(f"Verified {len(files)} payload names for v{args.version} at {args.source_sha}")


if __name__ == "__main__":
    main()
