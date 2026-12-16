"""Synthetic unit fixtures only. Hardware records require separate operator evidence."""

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import validate_physical_qualification as check


TEMPLATE = json.loads((check.ROOT / "physical-record.template.json").read_text())


class PhysicalQualificationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.log = self.root / "fixture.txt"
        self.log.write_bytes(b"unit test only")
        self.record = r = copy.deepcopy(TEMPLATE)
        r.update(record_id="fixture", operator_alias="fixture", record_status="partial",
                 observed_at_utc="2000-01-01T01:00:00Z")
        r["device"].update(family="chaoskey", model="fixture", serial_or_alias="test",
                           vendor_id="1d50", product_id="60c6", notes="firmware unavailable")
        r["source"].update(requested="chaoskey-usb:0", actual="chaoskey-usb:0",
                           output_kind="cooked", endpoint="0x85")
        r["host"].update(os="Linux", os_version_or_build="fixture", architecture="amd64",
                         kernel_release="fixture")
        r["driver"].update(name="fixture", notes="version unavailable")
        r["software"].update(application_ref="a" * 40, binary_sha256="f" * 64)
        r["identity_probe"].update(result="pass", command="unit fixture", health_available=False)
        r["evidence"] = [dict(kind="probe", path=self.log.name,
                              sha256=hashlib.sha256(self.log.read_bytes()).hexdigest())]

    def reject(self, section, **changes):
        r = copy.deepcopy(self.record)
        target = r
        for key in section.split("."):
            target = target[key]
        target.update(changes)
        with self.subTest(section=section, changes=changes), self.assertRaises(check.RecordError):
            check.validate_record(r, self.root)

    def test_template_and_empty_session_do_not_count(self):
        check.validate_template(TEMPLATE)
        with self.assertRaisesRegex(check.RecordError, "record_status"):
            check.validate_record(TEMPLATE, self.root)
        self.reject("identity_probe", result="not_tested")
        self.reject("identity_probe", result="simulated")
        self.record["record_kind"] = "emulation"
        with self.assertRaisesRegex(check.RecordError, "physical_device"):
            check.validate_record(self.record, self.root)

    def test_partial_and_failed_results_are_preserved(self):
        check.validate_record(self.record, self.root)
        self.reject("cancellation.close", result="blocked")
        self.reject("cancellation.disconnect", result="not_tested", pending_io_drained=True)
        self.reject("throughput", result="not_applicable", mib_per_second=1)
        self.record["record_status"] = "complete"
        self.record["cancellation"]["close"].update(result="blocked", notes="no pending read")
        self.record["identity_probe"].update(result="fail", notes="open failed")
        self.record["source"]["actual"] = None
        check.validate_record(self.record, self.root)

    def test_source_identity_and_device_specific_endpoints(self):
        self.reject("device", product_id="60")
        self.reject("driver", notes=None)
        self.reject("software", binary_sha256="unknown")
        self.reject("source", actual="/dev/urandom")
        self.reject("source", actual="/dev/urandom", requested="/dev/urandom")
        self.reject("source", endpoint="0x86")
        self.reject("identity_probe", health_available=True)
        self.reject("identity_probe", health_available="false")
        self.record["source"].update(output_kind="raw", endpoint="0x86")
        check.validate_record(self.record, self.root)
        self.record["device"].update(family="quantis-usb", vendor_id="0aba", product_id="0102")
        self.record["source"].update(requested="quantis-usb:0", actual="quantis-usb:0", output_kind="entropy")
        check.validate_record(self.record, self.root)
        self.reject("source", endpoint="0x85")

    def test_rate_uses_total_accepted_bytes_and_elapsed_time(self):
        self.record["throughput"].update(
            result="pass", measurement_boundary="whole_probe", method="fixture", read_chunk_bytes=1024,
            runs=[dict(accepted_bytes=524288, elapsed_seconds=0.5),
                  dict(accepted_bytes=524288, elapsed_seconds=1.5)],
            accepted_bytes_total=1048576, elapsed_seconds_total=2, mib_per_second=0.5,
            timeout_count=0, error_count=0)
        check.validate_record(self.record, self.root)
        for field, invalid in (("measurement_boundary", "http"), ("runs", []), ("mib_per_second", 0.6),
                               ("elapsed_seconds_total", 0), ("accepted_bytes_total", 1048577),
                               ("error_count", True), ("mib_per_second", float("nan"))):
            self.reject("throughput", **{field: invalid})

    def test_every_passing_cancellation_requires_observations(self):
        for name in check.CANCELLATION:
            case = self.record["cancellation"][name]
            case.update(result="pass", method="fixture", trials=3, expected_budget_ms=10,
                        max_return_latency_ms=9.5, returned_within_budget=True,
                        accepted_bytes_after_cancellation=0, pending_io_drained=True)
            check.validate_record(self.record, self.root)
            for field, invalid in (("method", None), ("trials", 0), ("max_return_latency_ms", 11),
                                   ("returned_within_budget", False), ("pending_io_drained", False),
                                   ("accepted_bytes_after_cancellation", 1)):
                self.reject("cancellation." + name, **{field: invalid})

    def test_evidence_must_match_local_artifacts(self):
        for path in ("../fixture.txt", "unknown.txt", self.log.name):
            self.log.write_bytes(b"changed fixture")
            self.record["evidence"][0]["path"] = path
            with self.subTest(path=path), self.assertRaises(check.RecordError):
                check.validate_record(self.record, self.root)

    def test_repository_check_detects_template_submitted_as_a_record(self):
        (self.root / "physical-record.template.json").write_text(json.dumps(TEMPLATE))
        physical = self.root / "physical"
        physical.mkdir()
        with patch.object(check, "ROOT", self.root), patch("builtins.print"):
            self.assertEqual(check.main(["--check-repository"]), 0)
            (physical / "fixture.json").write_text(json.dumps(TEMPLATE))
            self.assertEqual(check.main(["--check-repository"]), 1)

    def test_repeated_sessions_require_distinct_ids(self):
        (self.root / "physical-record.template.json").write_text(json.dumps(TEMPLATE))
        physical = self.root / "physical"
        physical.mkdir()
        (physical / self.log.name).write_bytes(self.log.read_bytes())
        with patch.object(check, "ROOT", self.root), patch("builtins.print"):
            (physical / "first.json").write_text(json.dumps(self.record))
            self.assertEqual(check.main(["--check-repository"]), 0)
            (physical / "second.json").write_text(json.dumps(self.record))
            self.assertEqual(check.main(["--check-repository"]), 1)


if __name__ == "__main__":
    unittest.main()
