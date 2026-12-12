import copy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from validate_armeb_qualification import (
    RecordError,
    _load_record,
    validate_record,
    validate_template,
)


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = json.loads(
    (ROOT / "docs/hardware-validation/armeb-openwrt-record.template.json").read_text()
)
SHA = "1" * 64


def compilation(level="compilation"):
    record = copy.deepcopy(TEMPLATE)
    record.update(record_status="complete", evidence_level=level, record_id="armeb-test-1")
    record["observation"].update(
        started_at_utc="2026-12-11T10:00:00Z",
        ended_at_utc="2026-12-11T10:01:00Z",
        operator_alias="fixture",
    )
    record["target"].update(
        physical_hardware=False,
        openwrt_release="OpenWrt fixture",
        kernel_release="6.6.0-fixture",
    )
    record["software"].update(
        application_ref="a" * 40,
        binary_sha256=SHA,
        binary_size_bytes=123456,
        toolchain="fixture armeb toolchain",
        target_triplet="armeb-openwrt-linux-muslgnueabi",
        build_flags=["-fixture"],
        compilation_result="pass",
    )
    record["evidence"] = [
        {"kind": "build_report", "path": "evidence/build.txt", "sha256": "2" * 64}
    ]
    return record


def emulation():
    record = compilation("emulation")
    record["emulation"].update(result="pass", emulator="qemu-armeb", rootfs_sha256="2" * 64)
    record["runtime"].update(
        result="pass", ready_observed=True, actual_loader="/lib/ld-musl-arm.so.1",
        actual_libraries=["libc.so"],
    )
    record["evidence"].append(
        {"kind": "runtime_report", "path": "evidence/runtime.txt", "sha256": "3" * 64})
    return record


def physical(stage="usb-root"):
    record = compilation("physical")
    record["stage"] = stage
    record["observation"]["ended_at_utc"] = "2026-12-11T11:10:00Z"
    record["target"].update(
        physical_hardware=True, device_model="fixture 32 MiB board", mem_total_kib=30000,
        pretest_mem_available_kib=12000, loader="/lib/ld-musl-arm.so.1", libraries=["libc.so"],
    )
    record["software"]["service_flags"] = ["-enable-https=true", "-https=:8443"]
    record["runtime"].update(
        result="pass", ready_observed=True, actual_loader="/lib/ld-musl-arm.so.1",
        actual_libraries=["libc.so"],
    )
    record["tls_query"].update(
        result="pass", external_load_host=True,
        url="https://armeb-fixture.example:8443/v1/data/random?bytes=4096",
        certificate_verified=True, hostname_verified=True, requested_bytes=4096, received_bytes=4096,
    )
    record["acceptance"]["idle"].update(result="pass", rss_mib=5.5)
    record["acceptance"]["single_tls_query"].update(
        result="pass", rss_after_mib=8.0, peak_rss_mib=8.5)
    record["acceptance"]["concurrent_queries"].update(
        result="pass", peak_overlapping=8, successful=8, rejected=0,
        serialized=False, peak_rss_mib=11.5)
    record["acceptance"]["system_memory"].update(
        result="pass", sample_count=3601, minimum_mem_available_kib=4096)
    record["acceptance"]["endurance"].update(
        result="pass", fixed_workload=True, completed_queries=500, query_errors=0,
        oom_events=0, service_restarts=0, sustained_rss_growth=False)
    record["acceptance"]["system_memory"]["sample_interval_seconds"] = 1
    record["evidence"] = [
        {"kind": "build_report", "path": "evidence/build.txt", "sha256": "1" * 64},
        {"kind": "runtime_report", "path": "evidence/runtime.txt", "sha256": "2" * 64},
        {"kind": "rss_memavailable_timeseries", "path": "evidence/resources.csv", "sha256": "3" * 64},
        {"kind": "query_results", "path": "evidence/queries.jsonl", "sha256": "4" * 64},
        {"kind": "kernel_oom_log", "path": "evidence/kernel.log", "sha256": "5" * 64},
    ]
    if stage == "ram-image":
        record["image"].update(
            parent_usb_root_record_id="armeb-usb-root-1",
            parent_usb_root_record_path="usb-root.json",
            parent_usb_root_record_sha256="8" * 64,
            service_only=True,
            rescue_image_unchanged=True, image_sha256="6" * 64, manifest_sha256="7" * 64)
    return record


def materialize_evidence(root, record, namespace=""):
    for item in record["evidence"]:
        content = item["kind"].encode()
        name = Path(item["path"]).name
        item["path"] = str(Path("evidence") / namespace / name)
        path = root / item["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content + namespace.encode())
        item["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()


def validate_with_files(record, *, require_physical=False):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        materialize_evidence(root, record)
        return validate_record(record, require_physical=require_physical, evidence_root=root)


def materialize_ram_pair(root):
    parent = physical()
    parent["record_id"] = "armeb-usb-root-1"
    materialize_evidence(root, parent, "usb")
    parent_path = root / "usb-root.json"
    parent_path.write_text(json.dumps(parent))

    record = physical("ram-image")
    materialize_evidence(root, record, "ram")
    record["image"]["parent_usb_root_record_sha256"] = hashlib.sha256(
        parent_path.read_bytes()).hexdigest()
    return parent_path, record


class ARMEBQualificationTests(unittest.TestCase):
    def test_blank_template_is_explicitly_not_evidence(self):
        validate_template(copy.deepcopy(TEMPLATE))
        with self.assertRaisesRegex(RecordError, "record_status"):
            validate_record(copy.deepcopy(TEMPLATE))

    def test_json_loader_rejects_duplicate_keys_and_oversized_records(self):
        with TemporaryDirectory() as directory:
            record = Path(directory) / "record.json"
            record.write_text('{"record_id":"first","record_id":"second"}')
            with self.assertRaisesRegex(RecordError, "duplicate JSON key"):
                _load_record(record)
            record.write_bytes(b" " * ((1 << 20) + 1))
            with self.assertRaisesRegex(RecordError, "exceeds 1 MiB"):
                _load_record(record)

    def test_compilation_and_emulation_are_valid_but_not_physical(self):
        for record, level in ((compilation(), "compilation"), (emulation(), "emulation")):
            with self.subTest(level=level):
                self.assertEqual(validate_with_files(record), level)
                with self.assertRaisesRegex(RecordError, "cannot satisfy physical"):
                    validate_with_files(record, require_physical=True)

    def test_compilation_and_emulation_require_hashed_reports(self):
        for record, missing in ((compilation(), "build_report"),
                                (emulation(), "runtime_report")):
            record["evidence"] = [item for item in record["evidence"]
                                  if item["kind"] != missing]
            if not record["evidence"]:
                record["evidence"].append(
                    {"kind": "other_report", "path": "evidence/other.txt", "sha256": "f" * 64})
            with self.subTest(missing=missing), self.assertRaisesRegex(RecordError, missing):
                validate_with_files(record)

    def test_lower_evidence_levels_reject_physical_claims(self):
        mutations = (
            ("stage", lambda record: record.update(stage="usb-root")),
            ("device", lambda record: record["target"].update(device_model="board")),
            ("memory", lambda record: record["target"].update(mem_total_kib=32768)),
            ("image", lambda record: record["image"].update(service_only=True)),
            ("tls", lambda record: record["tls_query"].update(result="pass")),
            ("acceptance", lambda record: record["acceptance"]["idle"].update(result="pass")),
        )
        for factory in (compilation, emulation):
            for name, mutate in mutations:
                record = factory()
                mutate(record)
                with self.subTest(level=record["evidence_level"], claim=name), \
                        self.assertRaises(RecordError):
                    validate_with_files(record)

        record = compilation()
        record["runtime"]["result"] = "pass"
        with self.assertRaisesRegex(RecordError, "runtime.result"):
            validate_with_files(record)

    def test_lower_evidence_levels_allow_explicitly_blocked_physical_gates(self):
        for record in (compilation(), emulation()):
            record["tls_query"]["result"] = "blocked"
            for section in record["acceptance"].values():
                section["result"] = "blocked"
            if record["evidence_level"] == "compilation":
                record["emulation"]["result"] = "blocked"
                record["runtime"]["result"] = "blocked"
            with self.subTest(level=record["evidence_level"]):
                self.assertEqual(validate_with_files(record), record["evidence_level"])

    def test_complete_usb_root_physical_record_passes(self):
        self.assertEqual(validate_with_files(physical(), require_physical=True), "physical")

    def test_every_completed_record_requires_actual_evidence_files(self):
        for record in (compilation(), emulation(), physical()):
            with self.subTest(level=record["evidence_level"]), self.assertRaisesRegex(
                    RecordError, "evidence directory"):
                validate_record(record)

    def test_unmeasured_or_partial_records_are_rejected(self):
        for mutate in (
            lambda record: record.update(record_status="partial"),
            lambda record: record["acceptance"]["endurance"].update(result="not_tested"),
            lambda record: record["runtime"].update(ready_observed=None),
        ):
            record = physical()
            mutate(record)
            with self.assertRaises(RecordError):
                validate_with_files(record)

    def test_every_physical_limit_is_enforced(self):
        cases = (
            ("idle", "rss_mib", 6.01),
            ("single_tls_query", "rss_after_mib", 9.01),
            ("concurrent_queries", "peak_rss_mib", 12.01),
            ("system_memory", "minimum_mem_available_kib", 2047),
            ("endurance", "duration_seconds", 3599),
            ("endurance", "oom_events", 1),
            ("endurance", "service_restarts", 1),
            ("endurance", "query_errors", 1),
        )
        for section, field, value in cases:
            with self.subTest(section=section, field=field):
                record = physical()
                record["acceptance"][section][field] = value
                with self.assertRaises(RecordError):
                    validate_with_files(record)

    def test_concurrency_must_be_real_and_successful(self):
        for field, value in (("peak_overlapping", 7), ("successful", 7),
                             ("rejected", 1), ("serialized", True)):
            record = physical()
            record["acceptance"]["concurrent_queries"][field] = value
            with self.subTest(field=field), self.assertRaises(RecordError):
                validate_with_files(record)

    def test_physical_record_requires_hashed_evidence_without_path_escape(self):
        for mutation in ("missing", "duplicate_kind", "duplicate_path", "escape"):
            record = physical()
            if mutation == "missing":
                record["evidence"].pop()
            elif mutation == "duplicate_kind":
                record["evidence"][1]["kind"] = record["evidence"][0]["kind"]
            elif mutation == "duplicate_path":
                record["evidence"][1]["path"] = record["evidence"][0]["path"]
            else:
                record["evidence"][0]["path"] = "../resources.csv"
            with self.subTest(mutation=mutation), self.assertRaises(RecordError):
                validate_record(record, evidence_root=Path("/does-not-exist"))

    def test_evidence_files_are_read_back_and_hashed(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            record = physical()
            materialize_evidence(root, record)
            with patch.object(Path, "read_bytes", side_effect=AssertionError("unbounded read")):
                self.assertEqual(validate_record(record, evidence_root=root), "physical")
            (root / "evidence/kernel.log").write_bytes(b"changed")
            with self.assertRaisesRegex(RecordError, "does not match"):
                validate_record(record, evidence_root=root)

    def test_ram_image_repeats_gates_and_links_usb_root_record(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            _, record = materialize_ram_pair(root)
            self.assertEqual(validate_record(record, evidence_root=root), "physical")
        for field, value in (("parent_usb_root_record_id", None),
                             ("parent_usb_root_record_path", None),
                             ("parent_usb_root_record_sha256", None),
                             ("service_only", False),
                             ("rescue_image_unchanged", False),
                             ("image_sha256", None)):
            record = physical("ram-image")
            record["image"][field] = value
            with self.subTest(field=field), self.assertRaises(RecordError):
                validate_record(record)

    def test_ram_image_parent_is_hashed_revalidated_and_exact(self):
        for mutation in ("hash", "stage", "binary"):
            with TemporaryDirectory() as directory:
                root = Path(directory)
                parent_path, record = materialize_ram_pair(root)
                if mutation == "hash":
                    record["image"]["parent_usb_root_record_sha256"] = "9" * 64
                elif mutation == "stage":
                    parent = json.loads(parent_path.read_text())
                    parent["stage"] = "ram-image"
                    parent_path.write_text(json.dumps(parent))
                    record["image"]["parent_usb_root_record_sha256"] = hashlib.sha256(
                        parent_path.read_bytes()).hexdigest()
                else:
                    record["software"]["binary_sha256"] = "9" * 64
                with self.subTest(mutation=mutation), self.assertRaises(RecordError):
                    validate_record(record, evidence_root=root)

    def test_tls_url_contains_no_userinfo_or_fragment(self):
        for url in ("https://user:secret@example.test/data",
                    "https://example.test/data#summary"):
            record = physical()
            record["tls_query"]["url"] = url
            with self.subTest(url=url), self.assertRaises(RecordError):
                validate_with_files(record)

    def test_target_memory_loader_and_libraries_are_consistent(self):
        mutations = (
            lambda record: record["target"].update(pretest_mem_available_kib=30001),
            lambda record: record["acceptance"]["system_memory"].update(
                minimum_mem_available_kib=12001),
            lambda record: record["runtime"].update(actual_loader="/wrong/loader"),
            lambda record: record["runtime"].update(actual_libraries=["libother.so"]),
        )
        for mutate in mutations:
            record = physical()
            mutate(record)
            with self.assertRaises(RecordError):
                validate_with_files(record)

    def test_memory_sampling_covers_the_endurance_window(self):
        for field, value in (("sample_interval_seconds", 1.01), ("sample_count", 3600)):
            record = physical()
            record["acceptance"]["system_memory"][field] = value
            with self.subTest(field=field), self.assertRaises(RecordError):
                validate_with_files(record)

    def test_observation_span_covers_endurance_duration(self):
        record = physical()
        record["observation"]["ended_at_utc"] = "2026-12-11T10:59:59Z"
        with self.assertRaisesRegex(RecordError, "observation span"):
            validate_with_files(record)

    def test_little_endian_arm_is_never_accepted_as_armeb(self):
        record = compilation()
        record["target"].update(architecture="armv7", endianness="little")
        with self.assertRaisesRegex(RecordError, "armeb"):
            validate_with_files(record)


if __name__ == "__main__":
    unittest.main()
