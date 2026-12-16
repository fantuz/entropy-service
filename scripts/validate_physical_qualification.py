#!/usr/bin/env python3
"""Check physical source records for consistency without certifying a device."""

import argparse
import math
from pathlib import Path
import re
import sys

from validate_armeb_qualification import (
    RecordError, _boolean, _field, _integer, _load_record, _number, _object,
    _sha256, _text, _utc, _validate_evidence,
)


ROOT = Path(__file__).resolve().parents[1] / "docs/hardware-validation"
CANCELLATION = ("deadline", "context_cancel", "close", "disconnect", "shutdown")
CHECKS = ("identity_probe", "throughput", *("cancellation." + name for name in CANCELLATION))
RESULTS = ("pass", "fail", "not_tested", "not_applicable", "blocked")


def _check_structure(record):
    _object(record, "record")
    if _integer(record, "schema_version") != 1:
        raise RecordError("expected schema_version 1")
    if record.get("record_kind") != "physical_device":
        raise RecordError("expected a physical_device record")
    for check in CHECKS:
        if _field(record, check + ".result") not in RESULTS:
            raise RecordError(f"{check}.result must be one of {RESULTS}")


def validate_template(record):
    _check_structure(record)
    if record.get("record_status") != "template" or record.get("record_id") is not None:
        raise RecordError("expected a blank physical device template")
    if record.get("evidence") != [] or any(_field(record, c + ".result") != "not_tested" for c in CHECKS):
        raise RecordError("template must remain unmeasured")


def _check_source(record):
    requested = _text(record, "source.requested")
    if requested in ("/dev/urandom", "/dev/random", "windows-csprng", "macos-csprng"):
        raise RecordError("an OS source cannot establish device qualification")
    if _text(record, "source.actual") != requested:
        raise RecordError("source.actual must match source.requested for a passing measurement")
    family = _text(record, "device.family").lower()
    if _field(record, "identity_probe.health_available") is not None:
        _boolean(record, "identity_probe.health_available")
    endpoint = _field(record, "source.endpoint")
    if family == "chaoskey":
        kind = _text(record, "source.output_kind")
        if (kind, endpoint) not in (("cooked", "0x85"), ("raw", "0x86")):
            raise RecordError("ChaosKey requires cooked 0x85 or raw 0x86")
        if _field(record, "identity_probe.health_available") is True:
            raise RecordError("ChaosKey has no documented per-read health query")
    if family == "quantis-usb" and endpoint != "0x86":
        raise RecordError("Quantis USB requires endpoint 0x86")


def _check_throughput(data):
    if data.get("measurement_boundary") not in ("source_read", "whole_probe"):
        raise RecordError("throughput requires a source_read or whole_probe measurement boundary")
    _text(data, "method")
    _integer(data, "read_chunk_bytes", minimum=1)
    _integer(data, "timeout_count", minimum=0)
    _integer(data, "error_count", minimum=0)
    runs = data.get("runs")
    if not isinstance(runs, list) or not runs:
        raise RecordError("throughput.runs must include the individual measurements")
    accepted = sum(_integer(run, "accepted_bytes", minimum=0) for run in runs)
    elapsed = math.fsum(_number(run, "elapsed_seconds", minimum=0) for run in runs)
    if accepted != _integer(data, "accepted_bytes_total", minimum=1):
        raise RecordError("accepted_bytes_total disagrees with individual runs")
    if not elapsed or not math.isclose(elapsed, _number(data, "elapsed_seconds_total")):
        raise RecordError("elapsed_seconds_total must match the positive sum of run times")
    rate = _number(data, "mib_per_second", minimum=0)
    if not math.isclose(rate, accepted / elapsed / (1 << 20), abs_tol=0.5e-6):
        raise RecordError("mib_per_second disagrees with accepted bytes and elapsed time")


def _check_cancellation(record, path):
    _text(record, path + ".method")
    _integer(record, path + ".trials", minimum=1)
    budget = _number(record, path + ".expected_budget_ms", minimum=0)
    latency = _number(record, path + ".max_return_latency_ms", minimum=0)
    if latency > budget:
        raise RecordError(f"{path} exceeded its declared budget")
    _boolean(record, path + ".returned_within_budget", True)
    _boolean(record, path + ".pending_io_drained", True)
    _integer(record, path + ".accepted_bytes_after_cancellation", minimum=0, maximum=0)


def validate_record(record, evidence_root):
    """Validate a reported session. Each individual outcome remains independent."""
    _check_structure(record)
    if record.get("record_status") not in ("partial", "complete"):
        raise RecordError("record_status must be partial or complete")
    _utc(record, "observed_at_utc")
    for path in ("record_id", "operator_alias", "device.family", "device.model", "device.serial_or_alias",
                 "source.requested", "host.os", "host.os_version_or_build", "host.architecture",
                 "software.application_ref"):
        _text(record, path)
    for path in ("device.vendor_id", "device.product_id"):
        if not re.fullmatch(r"[0-9a-fA-F]{4}", _text(record, path)):
            raise RecordError(f"{path} must contain four hexadecimal digits")
    for path, notes in (("host.kernel_release", "host.notes"), ("driver.name", "driver.notes"),
                        ("driver.version", "driver.notes"), ("device.firmware_or_core_version", "device.notes")):
        _text(record, path if _field(record, path) is not None else notes)
    _sha256(record, "software.binary_sha256")

    outcomes = {path: _field(record, path + ".result") for path in CHECKS}
    if not any(result in ("pass", "fail", "blocked") for result in outcomes.values()):
        raise RecordError("a session must report at least one observation or blocked attempt")
    if "pass" in outcomes.values():
        _check_source(record)
    for path, result in outcomes.items():
        if result in ("fail", "blocked"):
            _text(record, path + ".notes")
        if result in ("not_tested", "not_applicable"):
            for key in ("runs", "accepted_bytes_total", "elapsed_seconds_total", "mib_per_second",
                        "trials", "max_return_latency_ms", "returned_within_budget",
                        "pending_io_drained", "accepted_bytes_after_cancellation"):
                if _field(record, path + "." + key) not in (None, []):
                    raise RecordError(f"{path}.{key} cannot report an unperformed measurement")
        if result != "pass":
            continue
        if path == "identity_probe":
            _text(record, "identity_probe.command")
        elif path == "throughput":
            _check_throughput(record["throughput"])
        else:
            _check_cancellation(record, path)
    _validate_evidence(record, evidence_root, required=set())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("record", nargs="?", type=Path)
    mode.add_argument("--check-repository", action="store_true",
                      help="check the template and all submitted physical records")
    args = parser.parse_args(argv)
    try:
        if args.check_repository:
            validate_template(_load_record(ROOT / "physical-record.template.json"))
            records = sorted((ROOT / "physical").glob("*.json"))
        else:
            records = [args.record]
        seen = set()
        for path in records:
            try:
                if path.is_symlink():
                    raise RecordError("use the original record file instead of a symlink")
                record = _load_record(path)
                validate_record(record, path.parent)
                if record["record_id"] in seen:
                    raise RecordError("duplicate record_id")
                seen.add(record["record_id"])
            except (OSError, ValueError, OverflowError) as error:
                raise RecordError(f"{path}: {error}") from error
    except (OSError, ValueError) as error:
        print(f"Invalid hardware record: {error}", file=sys.stderr)
        return 1
    print(f"Checked {len(records)} physical record(s) for consistency.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
