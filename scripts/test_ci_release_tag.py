import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("ci_release_tag.py").resolve()


class ReleaseTagTests(unittest.TestCase):
    def test_publication_verifies_both_tag_formats_and_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", "user.name=Release Test", "-c", "user.email=test@example.org",
                     "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],
                    cwd=directory, text=True
                ).strip()

            def verify(sha):
                return subprocess.run(
                    [sys.executable, str(SCRIPT), "--check-target", sha], cwd=directory,
                    env=dict(os.environ, RELEASE_TAG="v2.4.1", GITHUB_REF_TYPE="tag"),
                    capture_output=True, text=True
                )

            git("init", "-q")
            Path(directory, "VERSION").write_text("2.4.1\n")
            git("add", "VERSION")
            git("commit", "-qm", "Release candidate")
            original = git("rev-parse", "HEAD")
            git("tag", "v2.4.1")
            self.assertEqual(verify(original).returncode, 0)
            git("tag", "-f", "-a", "v2.4.1", "-m", "Annotated")
            self.assertEqual(verify(original).returncode, 0)
            git("commit", "--allow-empty", "-qm", "Another commit")
            self.assertIn("HEAD resolves to", verify(original).stderr)
            self.assertIn("refs/tags/v2.4.1 resolves to", verify(git("rev-parse", "HEAD")).stderr)

    def test_tag_version_and_ref_type_must_match(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "VERSION").write_text("2.4.1\n")
            for tag, ref_type, expected in (("v2.4.1", "tag", 0), ("v2.4.0", "tag", 1),
                                             ("v2.4.1", "branch", 1), ("main", "branch", 1), ("", "branch", 0)):
                result = subprocess.run([sys.executable, str(SCRIPT)], cwd=directory,
                                        env=dict(os.environ, RELEASE_TAG=tag, GITHUB_REF_TYPE=ref_type),
                                        capture_output=True, text=True)
                self.assertEqual(expected, result.returncode, result.stdout + result.stderr)
