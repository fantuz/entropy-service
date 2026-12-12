#!/usr/bin/env python3
"""Validate ARMEB/OpenWrt service evidence without promoting simulations.

The record format deliberately separates compilation, emulated runtime and
physical qualification.  A structurally valid compile or emulation record is
useful evidence, but only a complete physical record can satisfy
``--require-physical-pass``.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
from urllib.parse import urlsplit


SCHEMA_VERSION = 1
KIND = "armeb_openwrt_service_qualification"
LEVELS = {"compilation", "emulation", "physical"}
RESULTS = {"pass", "fail", "not_tested", "blocked"}
SHA256 = re.compile(r"^[0-9a-f]{64}$")
SOURCE_REF = re.compile(r"^(?:[0-9a-f]{40}|v[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?)$")
MAX_RECORD_BYTES = 1 << 20


class RecordError(ValueError):
    """A record is malformed or does not establish its claimed evidence."""


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise RecordError(f"duplicate JSON key {key!r}")
        value[key] = item
    return value


def _load_record(path):
    if path.stat().st_size > MAX_RECORD_BYTES:
        raise RecordError("qualification record exceeds 1 MiB")
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)


def _object(value, name):
    if not isinstance(value, dict):
        raise RecordError(f"{name} must be an object")
    return value


def _field(record, path):
    value = record
    for part in path.split("."):
        value = _object(value, path).get(part)
    return value


def _text(record, path):
    value = _field(record, path)
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f"{path} must be a non-empty string")
    return value


def _boolean(record, path, expected=None):
    value = _field(record, path)
    if not isinstance(value, bool):
        raise RecordError(f"{path} must be boolean")
    if expected is not None and value is not expected:
        raise RecordError(f"{path} must be {str(expected).lower()}")
    return value


def _number(record, path, *, minimum=None, maximum=None):
    value = _field(record, path)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RecordError(f"{path} must be a finite number")
    if minimum is not None and value < minimum:
        raise RecordError(f"{path} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise RecordError(f"{path} must be at most {maximum}")
    return value


def _integer(record, path, *, minimum=None, maximum=None):
    value = _number(record, path, minimum=minimum, maximum=maximum)
    if not isinstance(value, int):
        raise RecordError(f"{path} must be an integer")
    return value


def _result(record, path, expected="pass"):
    value = _field(record, path)
    if value not in RESULTS:
        raise RecordError(f"{path} must be one of {sorted(RESULTS)}")
    if expected is not None and value != expected:
        raise RecordError(f"{path} must be {expected!r}, got {value!r}")
    return value


def _sha256(record, path):
    value = _text(record, path)
    if not SHA256.fullmatch(value):
        raise RecordError(f"{path} must be a lowercase SHA-256 digest")
    return value


def _utc(record, path):
    value = _text(record, path)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise RecordError(f"{path} must be an ISO 8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise RecordError(f"{path} must identify UTC")
    return parsed


def _string_list(record, path, *, nonempty=False):
    value = _field(record, path)
    if not isinstance(value, list) or (nonempty and not value):
        raise RecordError(f"{path} must be a{' non-empty' if nonempty else ''} list")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise RecordError(f"{path} entries must be non-empty strings")
    return value


def _validate_common(record):
    if record.get("schema_version") != SCHEMA_VERSION:
        raise RecordError(f"schema_version must be {SCHEMA_VERSION}")
    if record.get("record_kind") != KIND:
        raise RecordError(f"record_kind must be {KIND!r}")
    if record.get("record_status") != "complete":
        raise RecordError("record_status must be 'complete'; templates and partial runs are not evidence")
    level = record.get("evidence_level")
    if level not in LEVELS:
        raise RecordError(f"evidence_level must be one of {sorted(LEVELS)}")

    _text(record, "record_id")
    started = _utc(record, "observation.started_at_utc")
    ended = _utc(record, "observation.ended_at_utc")
    if ended <= started:
        raise RecordError("observation.ended_at_utc must be later than started_at_utc")
    _text(record, "observation.operator_alias")
    if _field(record, "target.architecture") != "armeb":
        raise RecordError("target.architecture must be 'armeb', not little-endian arm")
    if _field(record, "target.endianness") != "big":
        raise RecordError("target.endianness must be 'big'")
    _text(record, "target.openwrt_release")
    _text(record, "target.kernel_release")

    source = _text(record, "software.application_ref")
    if not SOURCE_REF.fullmatch(source):
        raise RecordError("software.application_ref must be a full commit SHA or vMAJOR.MINOR.PATCH tag")
    _sha256(record, "software.binary_sha256")
    _integer(record, "software.binary_size_bytes", minimum=1)
    _text(record, "software.toolchain")
    _text(record, "software.target_triplet")
    _string_list(record, "software.build_flags")
    _result(record, "software.compilation_result")
    return level


def _validate_runtime(record, *, emulated):
    _result(record, "runtime.result")
    _boolean(record, "runtime.ready_observed", True)
    _text(record, "runtime.actual_loader")
    _string_list(record, "runtime.actual_libraries", nonempty=True)
    if emulated:
        _result(record, "emulation.result")
        _text(record, "emulation.emulator")
        _sha256(record, "emulation.rootfs_sha256")
    elif _field(record, "emulation.result") not in ("not_tested", "blocked"):
        raise RecordError("physical records must not present emulation as their runtime evidence")


def _inactive_result(record, path):
    value = _result(record, path, expected=None)
    if value not in {"not_tested", "blocked"}:
        raise RecordError(f"{path} is reserved for physical evidence at this level")


def _validate_nonphysical_boundary(record, *, compilation_only):
    if record.get("stage") is not None:
        raise RecordError("stage is reserved for physical evidence")
    for path in ("target.device_model", "target.mem_total_kib",
                 "target.pretest_mem_available_kib"):
        if _field(record, path) is not None:
            raise RecordError(f"{path} is reserved for physical evidence")
    image = _object(_field(record, "image"), "image")
    if any(value is not None for value in image.values()):
        raise RecordError("image fields are reserved for physical RAM-image evidence")
    _inactive_result(record, "tls_query.result")
    for path in ("acceptance.idle.result", "acceptance.single_tls_query.result",
                 "acceptance.concurrent_queries.result", "acceptance.system_memory.result",
                 "acceptance.endurance.result"):
        _inactive_result(record, path)
    if compilation_only:
        _inactive_result(record, "emulation.result")
        _inactive_result(record, "runtime.result")


def _stream_sha256(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _relative_file(root, path, label):
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts:
        raise RecordError(f"{label} must stay inside the record directory")
    root = Path(root).resolve()
    candidate = (root / Path(*pure.parts)).resolve()
    if root != candidate and root not in candidate.parents:
        raise RecordError(f"{label} escapes the record directory")
    if not candidate.is_file():
        raise RecordError(f"{label} does not identify a file")
    return pure, candidate


def _validate_evidence(record, evidence_root, required):
    evidence = _field(record, "evidence")
    if not isinstance(evidence, list) or not evidence:
        raise RecordError("evidence must contain hashed, repository-relative artifacts")
    kinds = set()
    paths = set()
    checked = []
    for index, item in enumerate(evidence):
        item = _object(item, f"evidence[{index}]")
        kind = item.get("kind")
        path = item.get("path")
        digest = item.get("sha256")
        if not isinstance(kind, str) or not kind:
            raise RecordError(f"evidence[{index}].kind must be a non-empty string")
        if not isinstance(path, str) or not path:
            raise RecordError(f"evidence[{index}].path must be a non-empty relative path")
        pure = PurePosixPath(path)
        if pure.is_absolute() or ".." in pure.parts:
            raise RecordError(f"evidence[{index}].path must stay inside the evidence directory")
        normalized = pure.as_posix()
        if normalized in paths:
            raise RecordError(f"duplicate evidence path {normalized!r}")
        paths.add(normalized)
        if not isinstance(digest, str) or not SHA256.fullmatch(digest):
            raise RecordError(f"evidence[{index}].sha256 must be a lowercase SHA-256 digest")
        if kind in kinds:
            raise RecordError(f"duplicate evidence kind {kind!r}")
        kinds.add(kind)
        checked.append((index, path, digest))
    missing = required - kinds
    if missing:
        raise RecordError(f"record lacks evidence kinds: {', '.join(sorted(missing))}")
    for index, path, digest in checked:
        _, candidate = _relative_file(evidence_root, path, f"evidence[{index}].path")
        if _stream_sha256(candidate) != digest:
            raise RecordError(f"evidence[{index}].sha256 does not match {path!r}")


def _validate_physical(record, evidence_root=None):
    _boolean(record, "target.physical_hardware", True)
    stage = _field(record, "stage")
    if stage not in {"usb-root", "ram-image"}:
        raise RecordError("stage must be 'usb-root' or 'ram-image'")
    _text(record, "target.device_model")
    total_memory = _integer(record, "target.mem_total_kib", minimum=1, maximum=32768)
    available_memory = _integer(record, "target.pretest_mem_available_kib", minimum=1)
    if available_memory > total_memory:
        raise RecordError("target.pretest_mem_available_kib cannot exceed target.mem_total_kib")
    target_loader = _text(record, "target.loader")
    target_libraries = _string_list(record, "target.libraries", nonempty=True)
    _string_list(record, "software.service_flags", nonempty=True)
    _validate_runtime(record, emulated=False)
    if _field(record, "runtime.actual_loader") != target_loader:
        raise RecordError("runtime.actual_loader must match target.loader")
    actual_libraries = _field(record, "runtime.actual_libraries")
    if len(set(target_libraries)) != len(target_libraries) or len(set(actual_libraries)) != len(actual_libraries):
        raise RecordError("target/runtime library declarations must not contain duplicates")
    if set(actual_libraries) != set(target_libraries):
        raise RecordError("runtime.actual_libraries must match target.libraries")

    _result(record, "tls_query.result")
    _boolean(record, "tls_query.external_load_host", True)
    url = _text(record, "tls_query.url")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise RecordError("tls_query.url must be an HTTPS URL with a hostname")
    if parsed.username is not None or parsed.password is not None:
        raise RecordError("tls_query.url must not contain user information")
    if parsed.fragment:
        raise RecordError("tls_query.url must not contain a fragment")
    _boolean(record, "tls_query.certificate_verified", True)
    _boolean(record, "tls_query.hostname_verified", True)
    requested = _integer(record, "tls_query.requested_bytes", minimum=1)
    if _integer(record, "tls_query.received_bytes", minimum=1) != requested:
        raise RecordError("tls_query.received_bytes must equal requested_bytes")

    _result(record, "acceptance.idle.result")
    _number(record, "acceptance.idle.rss_mib", minimum=0, maximum=6)

    _result(record, "acceptance.single_tls_query.result")
    after = _number(record, "acceptance.single_tls_query.rss_after_mib", minimum=0, maximum=9)
    peak = _number(record, "acceptance.single_tls_query.peak_rss_mib", minimum=0)
    if peak < after:
        raise RecordError("single-query peak RSS cannot be below post-query RSS")

    _result(record, "acceptance.concurrent_queries.result")
    if _integer(record, "acceptance.concurrent_queries.requested", minimum=1) != 8:
        raise RecordError("concurrent_queries.requested must be exactly 8")
    if _integer(record, "acceptance.concurrent_queries.peak_overlapping", minimum=8) < 8:
        raise RecordError("at least eight queries must be observed overlapping")
    if _integer(record, "acceptance.concurrent_queries.successful", minimum=8) != 8:
        raise RecordError("all eight concurrent queries must succeed")
    if _integer(record, "acceptance.concurrent_queries.rejected", minimum=0) != 0:
        raise RecordError("rejected queries do not satisfy the concurrency gate")
    _boolean(record, "acceptance.concurrent_queries.serialized", False)
    _number(record, "acceptance.concurrent_queries.peak_rss_mib", minimum=0, maximum=12)

    _result(record, "acceptance.system_memory.result")
    sample_count = _integer(record, "acceptance.system_memory.sample_count", minimum=2)
    sample_interval = _number(record, "acceptance.system_memory.sample_interval_seconds",
                              minimum=0.001, maximum=1)
    minimum_available = _integer(record, "acceptance.system_memory.minimum_mem_available_kib",
                                 minimum=2048)
    if minimum_available > available_memory:
        raise RecordError("minimum observed MemAvailable cannot exceed its pre-test value")

    _result(record, "acceptance.endurance.result")
    duration = _integer(record, "acceptance.endurance.duration_seconds", minimum=3600)
    observed = (_utc(record, "observation.ended_at_utc") -
                _utc(record, "observation.started_at_utc")).total_seconds()
    if observed < duration:
        raise RecordError("observation span must cover the declared endurance duration")
    if (sample_count - 1) * sample_interval < duration:
        raise RecordError("system-memory samples do not cover the declared endurance duration")
    _boolean(record, "acceptance.endurance.fixed_workload", True)
    _integer(record, "acceptance.endurance.completed_queries", minimum=1)
    if _integer(record, "acceptance.endurance.query_errors", minimum=0) != 0:
        raise RecordError("endurance query_errors must be zero")
    if _integer(record, "acceptance.endurance.oom_events", minimum=0) != 0:
        raise RecordError("endurance oom_events must be zero")
    if _integer(record, "acceptance.endurance.service_restarts", minimum=0) != 0:
        raise RecordError("endurance service_restarts must be zero")
    _boolean(record, "acceptance.endurance.sustained_rss_growth", False)

    if stage == "ram-image":
        parent_id = _text(record, "image.parent_usb_root_record_id")
        parent_path = _text(record, "image.parent_usb_root_record_path")
        parent_digest = _sha256(record, "image.parent_usb_root_record_sha256")
        _boolean(record, "image.service_only", True)
        _boolean(record, "image.rescue_image_unchanged", True)
        _sha256(record, "image.image_sha256")
        _sha256(record, "image.manifest_sha256")
        if evidence_root is None:
            raise RecordError("RAM-image parent validation requires the record directory")
        _, parent_file = _relative_file(evidence_root, parent_path,
                                        "image.parent_usb_root_record_path")
        try:
            parent = _load_record(parent_file)
        except (OSError, UnicodeError, json.JSONDecodeError, RecordError) as error:
            raise RecordError("parent USB-root record is not valid JSON") from error
        if _stream_sha256(parent_file) != parent_digest:
            raise RecordError("image.parent_usb_root_record_sha256 does not match the parent record")
        if parent.get("record_id") != parent_id:
            raise RecordError("parent USB-root record ID does not match its linkage")
        if parent.get("stage") != "usb-root":
            raise RecordError("RAM-image parent must be a USB-root physical record")
        validate_record(parent, require_physical=True, evidence_root=parent_file.parent)
        if _field(parent, "software.binary_sha256") != _field(record, "software.binary_sha256"):
            raise RecordError("RAM image must reuse the USB-root-tested binary")
        if (_field(parent, "target.loader") != target_loader or
                set(_field(parent, "target.libraries")) != set(target_libraries)):
            raise RecordError("RAM image must reuse the USB-root-tested loader and libraries")


def validate_record(record, *, require_physical=False, evidence_root=None):
    """Return the evidence level after validating a completed record."""
    record = _object(record, "record")
    level = _validate_common(record)
    if evidence_root is None:
        raise RecordError("completed records require an evidence directory and actual files")
    if level == "compilation":
        _boolean(record, "target.physical_hardware", False)
        _validate_nonphysical_boundary(record, compilation_only=True)
        required = {"build_report"}
    elif level == "emulation":
        _boolean(record, "target.physical_hardware", False)
        _validate_nonphysical_boundary(record, compilation_only=False)
        _validate_runtime(record, emulated=True)
        required = {"build_report", "runtime_report"}
    else:
        _validate_physical(record, evidence_root)
        required = {"build_report", "runtime_report", "rss_memavailable_timeseries",
                    "query_results", "kernel_oom_log"}
    _validate_evidence(record, evidence_root, required)
    if require_physical and level != "physical":
        raise RecordError(f"{level} evidence cannot satisfy physical qualification")
    return level


def validate_template(record):
    """Check the immutable discriminator fields of the distributed template."""
    record = _object(record, "template")
    if record.get("schema_version") != SCHEMA_VERSION or record.get("record_kind") != KIND:
        raise RecordError("template schema discriminator is invalid")
    if record.get("record_status") != "template" or record.get("evidence_level") != "template":
        raise RecordError("template must remain explicitly unmeasured")
    if record.get("record_id") is not None:
        raise RecordError("template record_id must be null")
    if _field(record, "target.architecture") != "armeb" or _field(record, "target.endianness") != "big":
        raise RecordError("template must pin ARMEB and big endian")
    for path in ("software.compilation_result", "emulation.result", "runtime.result", "tls_query.result",
                 "acceptance.idle.result", "acceptance.single_tls_query.result",
                 "acceptance.concurrent_queries.result", "acceptance.system_memory.result",
                 "acceptance.endurance.result"):
        if _field(record, path) != "not_tested":
            raise RecordError(f"template {path} must be 'not_tested'")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--template", action="store_true", help="validate the distributed blank template")
    parser.add_argument("--require-physical-pass", action="store_true",
                        help="reject compilation and emulation evidence")
    args = parser.parse_args(argv)
    try:
        record = _load_record(args.record)
        if args.template:
            if args.require_physical_pass:
                raise RecordError("a template can never be a physical pass")
            validate_template(record)
            print(f"Validated unmeasured ARMEB template schema v{SCHEMA_VERSION}: {args.record}")
        else:
            level = validate_record(record, require_physical=args.require_physical_pass,
                                    evidence_root=args.record.parent)
            print(f"Validated complete ARMEB {level} evidence: {args.record}")
    except (OSError, UnicodeError, json.JSONDecodeError, RecordError) as error:
        print(f"ARMEB qualification record rejected: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
