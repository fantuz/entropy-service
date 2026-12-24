"""Check that CI tool pins are visible to Dependabot and tested on update."""

from fnmatch import fnmatchcase
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    return yaml.load((ROOT / f".github/workflows/{name}.yml").read_text(), Loader=yaml.BaseLoader)


class DependencyUpdates(unittest.TestCase):
    def setUp(self):
        config = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text())
        self.rules = {rule["package-ecosystem"]: rule for rule in config["updates"]}

    def test_weekly_bounded_updates(self):
        for ecosystem in ("docker", "github-actions", "gomod", "pip"):
            rule = self.rules[ecosystem]
            self.assertEqual(rule["schedule"]["interval"], "weekly")
            self.assertGreater(rule["open-pull-requests-limit"], 0)
        self.assertEqual(self.rules["gomod"]["directory"], "/")
        self.assertTrue((ROOT / "go.mod").is_file())

    def test_swift_codeql_updates_together(self):
        patterns = self.rules["github-actions"]["groups"]["codeql"]["patterns"]
        steps = workflow("swift-codeql")["jobs"]["analyze"]["steps"]
        pins = dict(step["uses"].split("@") for step in steps
                    if step.get("uses", "").startswith("github/codeql-action/"))
        for action in ("github/codeql-action/init", "github/codeql-action/analyze"):
            self.assertIn(action, pins)
            self.assertTrue(any(fnmatchcase(action, pattern) for pattern in patterns))
        self.assertEqual(pins["github/codeql-action/init"], pins["github/codeql-action/analyze"])

    def test_pip_manifests_are_watched_and_exercised(self):
        tools = {
            ".github/ci-requirements.txt": ("PyYAML", "ci-docs"),
            "scripts/browser-requirements.txt": ("playwright", "browser-ui"),
            "scripts/coverage-requirements.txt": ("coverage", "extended-checks"),
            "scripts/screen-requirements.txt": ("websockets", "randomness-screen"),
            "drivers/quantis-pci/requirements.txt": ("virtme-ng", "quantis-driver"),
        }
        for path, (package, name) in tools.items():
            with self.subTest(path=path):
                self.assertIn("/" + Path(path).parent.as_posix(), self.rules["pip"]["directories"])
                self.assertRegex((ROOT / path).read_text(), rf"(?m)^{package}==[0-9.]+$")
                document = workflow(name)
                commands = [step.get("run", "") for job in document["jobs"].values()
                            for step in job.get("steps", [])]
                self.assertTrue(any(f"install -r {path}" in command for command in commands))
                # ci-docs is called for every PR by the required build workflow.
                if name != "ci-docs":
                    paths = document["on"]["pull_request"].get("paths", ["*"])
                    self.assertTrue(any(fnmatchcase(path, pattern) for pattern in paths))

    def test_pr_capture_skips_full_statistical_screen(self):
        jobs = workflow("randomness-screen")["jobs"]
        self.assertEqual(jobs["screen"]["if"], "github.event_name == 'workflow_dispatch'")
        self.assertEqual(jobs["capture"]["if"], "github.event_name == 'pull_request'")
