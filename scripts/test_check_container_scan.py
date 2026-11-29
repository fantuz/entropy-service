import copy
import hashlib
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from check_container_scan import WITHDRAWN_ROOTS, check_report, check_trust_bundle


def scan_report(role, image_id):
    names = ["entropy-client"] if role == "client" else ["entropy-server", "entropy-health"]
    return {"ArtifactType": "container_image", "Metadata": {"ImageID": image_id},
            "Results": [{"Class": "os-pkgs", "Type": "debian", "Target": "test image (debian 13)"}]
            + [{"Class": "lang-pkgs", "Type": "gobinary", "Target": "usr/local/bin/" + name} for name in names]}


class ContainerScanTests(unittest.TestCase):
    image_id = "sha256:" + "a" * 64

    def report(self, findings):
        report = scan_report("client", self.image_id)
        report["Results"][0]["Vulnerabilities"] = findings
        return report

    def test_fixable_high_and_critical_block_but_all_findings_are_retained(self):
        report = self.report([{"Severity": "HIGH", "FixedVersion": "2", "VulnerabilityID": "CVE-example", "PkgName": "example"},
                              {"Severity": "CRITICAL", "FixedVersion": "3"},
                              {"Severity": "HIGH", "FixedVersion": ""},
                              {"Severity": "MEDIUM", "FixedVersion": "2"}])
        original = copy.deepcopy(report)
        self.assertEqual(len(check_report(report, self.image_id, "client")), 2)
        self.assertEqual(report, original)

    def test_fixable_ca_advisory_blocks_even_without_a_severity(self):
        report = self.report([{"Severity": "UNKNOWN", "PkgName": "ca-certificates",
                               "VulnerabilityID": "DLA-4845-1", "FixedVersion": "20250419~deb12u2"},
                              {"Severity": "UNKNOWN", "PkgName": "tzdata", "FixedVersion": "other"}])
        blockers = check_report(report, self.image_id, "client")
        self.assertEqual(len(blockers), 1)
        self.assertIn("DLA-4845-1", blockers[0])

    def test_wrong_image_or_missing_results_fail_closed(self):
        for report, expected_id in [({}, self.image_id),
                                    ({"ArtifactType": "container_image", "Metadata": {"ImageID": self.image_id}}, self.image_id),
                                    (self.report([]), "sha256:" + "b" * 64)]:
            with self.assertRaises(ValueError):
                check_report(report, expected_id, "client")

    def test_all_expected_targets_must_be_present_for_the_role(self):
        report = scan_report("server", self.image_id)
        self.assertEqual(check_report(report, self.image_id, "server"), [])
        for index in range(len(report["Results"])):
            incomplete = copy.deepcopy(report)
            del incomplete["Results"][index]
            with self.assertRaises(ValueError):
                check_report(incomplete, self.image_id, "server")
        with self.assertRaisesRegex(ValueError, "entropy-client"):
            check_report(report, self.image_id, "client")
        report["Results"].clear()
        with self.assertRaises(ValueError):
            check_report(report, self.image_id, "server")

    def test_malformed_finding_is_not_treated_as_clean_scan(self):
        with self.assertRaises(ValueError):
            check_report(self.report([{}]), self.image_id, "client")

    def test_only_the_shipped_trust_bundle_is_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            cert = Path(temp) / "root.pem"
            cert.write_text("")
            with self.assertRaisesRegex(ValueError, "no certificates"):
                check_trust_bundle(cert)
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                            "-nodes", "-days", "1", "-subj", "/CN=Test CA", "-addext", "basicConstraints=critical,CA:TRUE",
                            "-keyout", str(Path(temp) / "key.pem"), "-out", str(cert)], check=True, capture_output=True)
            check_trust_bundle(cert)
            fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
            with patch.dict(WITHDRAWN_ROOTS, {fingerprint: "test CA"}):
                with self.assertRaisesRegex(ValueError, "withdrawn root test CA"):
                    check_trust_bundle(cert)


if __name__ == "__main__":
    unittest.main()
