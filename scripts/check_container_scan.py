#!/usr/bin/env python3
"""Verify the runtime trust store and enforce the final-image scan policy."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import ssl


# SHA-256 of DER certificates withdrawn by Debian in DLA-4845-1.
WITHDRAWN_ROOTS = {
    "d7a7a0fb5d7e2731d771e9484ebcdef71d5f0c3e0a2948782bc83ee0ea699ef4": "AAA Certificate Services",
    "86a1ecba089c4a8d3bbe2734c612ba341d813e043cf9e8a862cd5c57a36bbe6b": "emSign ECC Root CA - G3",
}


def check_trust_bundle(path):
    pem = Path(path).read_text(encoding="ascii")
    blocks = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", pem, re.DOTALL)
    roots = {ssl.PEM_cert_to_DER_cert(block) for block in blocks}
    if not roots:
        raise ValueError("image trust bundle contains no certificates")
    for root in roots:
        fingerprint = hashlib.sha256(root).hexdigest()
        if fingerprint in WITHDRAWN_ROOTS:
            raise ValueError(f"image trust bundle contains withdrawn root {WITHDRAWN_ROOTS[fingerprint]} ({fingerprint})")
    # Require a parseable CA from this file even when the auditor's OpenSSL
    # installation adds site-specific authorities to newly constructed contexts.
    store = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    store.load_verify_locations(cadata=pem)
    if roots.isdisjoint(store.get_ca_certs(binary_form=True)):
        raise ValueError("image trust bundle contains no CA certificates")


def check_report(report, image_id, role):
    if report.get("ArtifactType") != "container_image" or report.get("Metadata", {}).get("ImageID") != image_id:
        raise ValueError("scan does not describe the exact tested image")
    if not isinstance(report.get("Results"), list):
        raise ValueError("missing image scan results")
    expected = {"client": {"entropy-client"}, "server": {"entropy-server", "entropy-health"}}[role]
    seen_binaries = set()
    debian = False
    blockers = []
    for result in report["Results"]:
        if result.get("Type") == "debian" and result.get("Class") == "os-pkgs":
            debian = True
        if result.get("Type") == "gobinary" and result.get("Class") == "lang-pkgs":
            seen_binaries.add(result.get("Target", "").removeprefix("/"))
        findings = result.get("Vulnerabilities", [])
        if not isinstance(findings, list):
            raise ValueError("invalid vulnerability results")
        for finding in findings:
            severity = finding.get("Severity")
            if severity not in {"UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"}:
                raise ValueError("invalid or missing vulnerability severity")
            trust_update = result.get("Type") == "debian" and finding.get("PkgName") == "ca-certificates"
            if finding.get("FixedVersion") and (trust_update or severity in {"HIGH", "CRITICAL"}):
                blockers.append(f"{finding.get('VulnerabilityID', 'unknown CVE')} {finding.get('PkgName', 'unknown package')}: {severity}, fixed in {finding['FixedVersion']}")
    if not debian:
        raise ValueError("missing Debian OS package scan")
    missing = {"usr/local/bin/" + name for name in expected} - seen_binaries
    if missing:
        raise ValueError("missing Go binary scan: " + ", ".join(sorted(missing)))
    return blockers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report")
    parser.add_argument("--image-id", required=True)
    parser.add_argument("--role", choices=("server", "client"), required=True)
    parser.add_argument("--trust-bundle", required=True)
    args = parser.parse_args()
    check_trust_bundle(args.trust_bundle)
    with open(args.report, encoding="utf-8") as stream:
        blockers = check_report(json.load(stream), args.image_id, args.role)
    if blockers:
        raise SystemExit("Fixable image vulnerabilities:\n" + "\n".join(blockers))
    print("PASS image identity, expected scan targets, trust store and vulnerability policy:", args.report)


if __name__ == "__main__":
    main()
