"""Report Node web asset and Python GUI unit coverage with separate scopes."""

import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
WEB = Path("cmd/entropy-server/web")
GUI = Path("tools/desktop-gui/entropy_gui")
OUT = Path("coverage/ui")


def browser():
    suites = sorted(Path("scripts").glob("test-*.mjs")) + [Path("scripts/test_gallery.mjs")]
    report = OUT / "web.lcov"
    subprocess.run([
        "node", "--import", "./scripts/web-coverage.mjs", "--test", "--experimental-test-coverage",
        f"--test-coverage-include={WEB}/*.js",
        "--test-reporter=spec", "--test-reporter-destination=stdout",
        "--test-reporter=lcov", f"--test-reporter-destination={report}", *suites,
    ], check=True)
    records = report.read_text().splitlines()
    files = {Path(row[3:]) for row in records if row.startswith("SF:")}
    # The crypto module is loaded with require(). Also check a vm-loaded
    # asset so a broken preload cannot silently report crypto alone.
    if not {WEB / "analysis-math.js", WEB / "certificate-crypto.js"} <= files:
        raise RuntimeError("Expected both vm and CommonJS assets in the LCOV report")
    assets = set(WEB.glob("*.js"))
    omitted = ", ".join(path.name for path in sorted(assets - files))
    hits = sum(int(row[3:]) for row in records if row.startswith("LH:"))
    lines = sum(int(row[3:]) for row in records if row.startswith("LF:"))
    return (f"Node suites ({len(suites)}), loaded JS lines: {hits}/{lines} ({hits / lines:.2%}) "
            f"across {len(files)}/{len(assets)} assets.\n\nOutside the JS denominator: {omitted or 'none'}.")


def desktop():
    with tempfile.TemporaryDirectory() as temp:
        env = dict(os.environ, COVERAGE_FILE=str(Path(temp) / ".coverage"))
        # Require the real certificate fixture rather than skipping TLS tests.
        env.setdefault("ENTROPY_GUI_TEST_SERVER", str(ROOT / "bin/entropy-server"))
        command = [sys.executable, "-m", "coverage"]
        for pattern in ("test_desktop_gui*.py", "test_gui_health.py"):
            subprocess.run([*command, "run", "--append", f"--source={GUI}",
                            "-m", "unittest", "discover", "-s", "scripts", "-p", pattern],
                           check=True, env=env)
        report = OUT / "desktop.json"
        subprocess.run([*command, "json", "-o", report], check=True, env=env)
        data = json.loads(report.read_text())
    totals = data["totals"]
    return (f"Desktop GUI statements (coverage.py {data['meta']['version']}): "
            f"{totals['covered_lines']}/{totals['num_statements']} ({totals['percent_covered']:.2f}%) "
            f"across {len(data['files'])} Python modules, including unimported modules.")


if __name__ == "__main__":
    os.chdir(ROOT)
    OUT.mkdir(parents=True, exist_ok=True)
    node = subprocess.check_output(["node", "--version"], text=True).strip()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    summary = (f"### UI coverage at {revision}\n\n{platform.system()} {platform.machine()}, "
               f"Node {node}, Python {platform.python_version()}\n\n{browser()}\n\n{desktop()}\n")
    (OUT / "summary.md").write_text(summary)
    print(summary)
