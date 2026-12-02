"""Check native Homebrew selection, dependency feedback and intact GUI arguments."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / "tools/desktop-gui/entropy-gui-macos"


@unittest.skipIf(sys.platform == "win32", "POSIX launcher fixture")
class MacLauncherTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="entropy launcher ")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        commands = root / "commands"
        self.prefix = root / "Homebrew prefix"
        app = root / "GUI source"
        bindings = root / "bindings"
        for directory in [commands, self.prefix / "bin", app, bindings / "gi"]:
            directory.mkdir(parents=True)

        self.launcher = app / "entropy-gui-macos"
        shutil.copyfile(LAUNCHER, self.launcher)
        (app / "entropy-gui").write_text(
            "import json, sys\nimport local_module\n"
            "print(json.dumps([sys.argv, sys.dont_write_bytecode]))\n"
        )
        (app / "local_module.py").touch()
        self.python = self.prefix / "bin/python3"
        self.python.symlink_to(sys.executable)

        (commands / "uname").write_text(
            '#!/bin/sh\ncase "$1" in -s) echo Darwin ;; -m) echo "$TEST_MACHINE" ;; esac\n'
        )
        (commands / "brew").write_text('#!/bin/sh\necho "$TEST_BREW_PREFIX"\n')
        for command in commands.iterdir():
            command.chmod(0o755)
        # Model Apple's machine names even on Linux ARM hosts (which report aarch64).
        (bindings / "platform.py").write_text(
            'import os\ndef machine(): return os.environ["TEST_PYTHON_MACHINE"]\n'
        )
        (bindings / "gi/__init__.py").write_text(
            'import os\n'
            'def require_foreign(namespace, symbol):\n'
            '    assert (namespace, symbol) == ("cairo", "Context")\n'
            '    if os.environ.get("MISSING_BRIDGE"):\n'
            '        raise ImportError("Cairo converter missing")\n'
            'def require_version(namespace, version):\n'
            '    assert (namespace, version) in (("Gtk", "4.0"), ("GdkMacos", "4.0"))\n'
        )
        (bindings / "gi/repository.py").write_text("Gtk = GdkMacos = object()\n")
        (bindings / "cairo.py").touch()
        self.environment = dict(os.environ, PATH=str(commands) + os.pathsep + os.defpath,
                                TEST_BREW_PREFIX=str(self.prefix), TEST_MACHINE="arm64", TEST_PYTHON_MACHINE="arm64",
                                PYTHONPATH=str(bindings), ENTROPY_GUI_FINDER="")

    def launch(self, *args):
        return subprocess.run(["/bin/sh", str(self.launcher), *args], env=self.environment,
                              capture_output=True, text=True, timeout=10)

    def test_homebrew_python_and_paths_with_spaces_preserve_arguments(self):
        arguments = ["--view", "server", "--server-binary", "/a path/server", "--", "-http=127.0.0.1:8080"]
        result = self.launch(*arguments)
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = self.launcher.with_name("entropy-gui").resolve()
        self.assertEqual(json.loads(result.stdout), [[str(entry), *arguments], True])
        self.assertFalse(self.launcher.with_name("__pycache__").exists())

    def test_child_python_cannot_create_bytecode_in_bundle_via_cache_prefix(self):
        cache = self.launcher.parent / "attempted bytecode cache"
        self.environment.update(PYTHONPYCACHEPREFIX=str(cache), PYTHONDONTWRITEBYTECODE="")
        self.launcher.with_name("entropy-gui").write_text(
            "import subprocess, sys\nfrom pathlib import Path\n"
            "subprocess.run([sys.executable, '-c', 'import local_module'], "
            "cwd=Path(__file__).parent, check=True)\n"
        )
        result = self.launch("--view", "client")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(cache.exists())
        self.assertFalse(self.launcher.with_name("__pycache__").exists())

    def test_inside_bundle_cwd_moves_to_home_and_external_cwd_is_kept(self):
        root = self.launcher.parent.parent
        home = root / "user home"
        home.mkdir()
        external = root / "working folder"
        external.mkdir()
        installed = root / "Cellar" / "entropy-service" / "2.10.0"
        app = installed / "Entropy Server.app"
        resources = app / "Contents" / "Resources"
        shutil.copytree(self.launcher.parent, resources)
        opt = root / "opt" / "entropy-service"
        opt.parent.mkdir()
        opt.symlink_to(installed, target_is_directory=True)
        alias = opt / app.name / "Contents" / "Resources"
        (resources / "entropy-gui").write_text(
            "from pathlib import Path\nprint(Path.cwd())\nPath('relative-output').write_bytes(b'sample')\n"
        )
        for start, entry, expected in ((resources, resources, home), (alias, alias, home),
                                       (app, alias, home), (external, alias, external)):
            with self.subTest(cwd=start, entry=entry):
                result = subprocess.run(["/bin/sh", str(entry / self.launcher.name), "--view", "server"],
                                        cwd=start, env=dict(self.environment, HOME=str(home)),
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(Path(result.stdout.strip()), expected.resolve())
                self.assertEqual((expected / "relative-output").read_bytes(), b"sample")
                (expected / "relative-output").unlink()
                self.assertEqual(list(app.rglob("relative-output")), [])

    def test_versioned_python_with_cairo_bridge_is_used(self):
        candidate = self.prefix / "opt/python@3.13/bin/python3.13"
        candidate.parent.mkdir(parents=True)
        self.python.unlink()
        self.python.write_text("#!/bin/sh\nexit 1\n")
        self.python.chmod(0o755)
        # Framework Python may report its original executable after a symlink
        # launch. Record the selected shell entry before handing it the probe.
        candidate.write_text('#!/bin/sh\nexport TEST_SELECTED="$0"\nexec "$TEST_HOST_PYTHON" "$@"\n')
        candidate.chmod(0o755)
        self.environment["TEST_HOST_PYTHON"] = sys.executable
        result = self.launch("--python-check", "-c", 'import os; print(os.environ["TEST_SELECTED"])')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(candidate.samefile(result.stdout.strip()), result.stdout)

    def test_missing_gi_cairo_bridge_is_reported_before_gui_start(self):
        self.environment["MISSING_BRIDGE"] = "1"
        result = self.launch("--view", "client")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Cairo converter missing", result.stderr)
        self.assertIn("install gtk4 pygobject3", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_incompatible_interpreter_architecture_fails_with_reason(self):
        self.environment["TEST_PYTHON_MACHINE"] = "x86_64"
        result = self.launch("--view", "server")
        self.assertEqual(result.returncode, 2)
        self.assertIn("interpreter architecture", result.stderr)
        self.assertIn(self.environment["TEST_MACHINE"], result.stderr)


class NativeLauncherTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "requires a native Homebrew installation")
    def test_finder_path_discovers_native_homebrew(self):
        default = Path("/opt/homebrew" if platform.machine() == "arm64" else "/usr/local")
        if not (default / "opt/pygobject3").is_dir() or not (default / "opt/gtk4").is_dir():
            self.skipTest("native Homebrew GTK is not installed at its standard prefix")
        environment = dict(os.environ, PATH="/usr/bin:/bin:/usr/sbin:/sbin")
        result = subprocess.run([str(LAUNCHER), "--python-check", "-c", "import sys; print(sys.executable)"],
                                env=environment, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(Path(result.stdout.strip()).resolve().is_relative_to(default.resolve()), result.stdout)

    @unittest.skipIf(sys.platform in ("darwin", "win32"), "POSIX non-macOS host")
    def test_non_macos_failure_is_actionable(self):
        result = subprocess.run(["/bin/sh", str(LAUNCHER)], capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"requires macOS", result.stderr)


if __name__ == "__main__":
    unittest.main()
