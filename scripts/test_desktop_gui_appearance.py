#!/usr/bin/env python3
"""GTK-independent rules for the desktop appearance preference and palettes."""
import importlib.machinery
import importlib.util
import io
import json
import os
from contextlib import redirect_stderr
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

GUI_SOURCE = Path(__file__).resolve().parents[1] / "tools/desktop-gui"
sys.path.insert(0, str(GUI_SOURCE))
from entropy_gui import appearance


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_module_stays_importable_without_gtk(self):
        source = (GUI_SOURCE / "entropy_gui/appearance.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*(import|from)\s+(gi|cairo)\b", source, re.MULTILINE))

    def test_modes_default_and_validation(self):
        self.assertEqual(appearance.MODES, ("system", "light", "dark"))
        self.assertEqual(appearance.DEFAULT_MODE, "dark")
        self.assertEqual(set(appearance.LABELS), set(appearance.MODES))
        for mode in appearance.MODES:
            self.assertEqual(appearance.normalize(mode), mode)
        for bad in ("Dark", " dark", "auto", "", None, 3, ["dark"], b"dark"):
            self.assertIsNone(appearance.normalize(bad))

    def test_system_follows_the_platform_and_explicit_modes_do_not(self):
        self.assertEqual(appearance.resolve("system", True), "dark")
        self.assertEqual(appearance.resolve("system", False), "light")
        for system_dark in (True, False):
            self.assertEqual(appearance.resolve("dark", system_dark), "dark")
            self.assertEqual(appearance.resolve("light", system_dark), "light")
            self.assertEqual(appearance.resolve("invalid", system_dark), "dark")

    def test_both_palettes_fill_the_stylesheet_and_keep_text_readable(self):
        self.assertEqual(set(appearance.PALETTES["dark"]), set(appearance.PALETTES["light"]))
        text_pairs = (
            ("text", "bg"), ("text", "surface"), ("text", "control"), ("text", "control_hover"),
            ("muted", "bg"), ("muted", "surface"), ("muted", "control"), ("muted", "control_hover"),
            # The waterfall placeholder is drawn over the plot background.
            ("muted", "plot"),
            ("accent_fg", "accent"), ("accent_fg", "accent_hover"),
            # Status words, links and state pills use these as text colors.
            ("accent", "bg"), ("accent", "surface"), ("accent", "control"),
            ("warn", "bg"), ("warn", "surface"),
            ("danger", "bg"), ("danger", "surface"), ("danger", "control"),
        )
        graphic_pairs = (
            ("accent", "plot"), ("accent", "control"),
            ("focus", "bg"), ("focus", "surface"), ("focus", "control"),
        )
        for variant, palette in appearance.PALETTES.items():
            css = appearance.stylesheet(variant)
            self.assertNotIn("$", css, variant)
            self.assertEqual(css.count("{"), css.count("}"), variant)
            for selector in (
                    "window.entropy-themed .gui-card", ".state-pill.status-ok", ".state-pill.status-degraded",
                    ".state-pill.status-warn", ".metric-card.flash", ".gui-waterfall-placeholder",
                    "checkbutton.gui-readonly:disabled", "button.suggested-action", "windowcontrols > button",
                    "popover > contents", ".gui-workspace > separator", "tooltip.background"):
                self.assertIn(selector, css)
            for color in palette.values():
                self.assertRegex(color, r"^#[0-9a-f]{6}$")
            for foreground, background in text_pairs:
                ratio = appearance.contrast_ratio(palette[foreground], palette[background])
                self.assertGreaterEqual(ratio, 4.5, (variant, foreground, background))
            for foreground, background in graphic_pairs:
                ratio = appearance.contrast_ratio(palette[foreground], palette[background])
                self.assertGreaterEqual(ratio, 3, (variant, foreground, background))
        self.assertNotEqual(appearance.stylesheet("dark"), appearance.stylesheet("light"))

    def test_every_rule_is_scoped_to_the_application_windows(self):
        # Only the tooltip, which GTK shows in its own surface, is display-wide.
        css = re.sub(r"/\*.*?\*/", "", appearance.stylesheet("dark"), flags=re.DOTALL)
        for block in css.split("}"):
            selectors = block.split("{")[0].strip()
            if not selectors:
                continue
            for selector in selectors.split(","):
                selector = selector.strip()
                self.assertTrue(selector.startswith(("window.entropy-themed", "tooltip.background")), selector)

    def test_contrast_and_cairo_colors(self):
        self.assertAlmostEqual(appearance.contrast_ratio("#000000", "#ffffff"), 21, places=6)
        self.assertAlmostEqual(appearance.contrast_ratio("#777777", "#777777"), 1, places=6)
        self.assertEqual(appearance.rgb("#ff0080"), (1.0, 0.0, 128 / 255))
        red, green, blue = appearance.color("dark", "accent")
        self.assertEqual((round(red * 255), round(green * 255), round(blue * 255)), (107, 230, 188))
        for variant, palette in appearance.PALETTES.items():
            for name in palette:
                self.assertTrue(all(0 <= value <= 1 for value in appearance.color(variant, name)))

    def test_config_directory_per_platform_and_test_override(self):
        home = Path("/home/example")
        with mock.patch.object(Path, "home", return_value=home):
            self.assertEqual(appearance.config_directory({"ENTROPY_GUI_CONFIG_DIR": "/tmp/x"}, "linux"),
                             Path("/tmp/x"))
            self.assertEqual(appearance.config_directory({}, "linux"), home / ".config" / "entropy-service")
            # Python 3.13 on Windows no longer treats "/xdg" as absolute.
            xdg = os.path.abspath(os.sep + "xdg")
            self.assertEqual(appearance.config_directory({"XDG_CONFIG_HOME": xdg}, "linux"),
                             Path(xdg) / "entropy-service")
            # A relative XDG path is ignored, as the specification requires.
            self.assertEqual(appearance.config_directory({"XDG_CONFIG_HOME": "relative"}, "linux"),
                             home / ".config" / "entropy-service")
            self.assertEqual(appearance.config_directory({}, "darwin"),
                             home / "Library" / "Application Support" / "Entropy Service")
            # The bundled Windows GUI already keeps its state in this directory.
            self.assertEqual(appearance.config_directory({"LOCALAPPDATA": "/local"}, "win32"),
                             Path("/local") / "Entropy Service")
            self.assertEqual(appearance.config_directory({}, "win32"),
                             home / "AppData" / "Local" / "Entropy Service")

    def test_saved_choice_round_trips_atomically_and_privately(self):
        target = self.root / "nested" / "entropy-service"
        self.assertEqual(appearance.load_mode(target), "dark")
        for mode in appearance.MODES:
            self.assertTrue(appearance.save_mode(mode, target))
            self.assertEqual(appearance.load_mode(target), mode)
        self.assertEqual(json.loads((target / appearance.FILE_NAME).read_text()), {"appearance": "dark"})
        self.assertEqual([path.name for path in target.iterdir()], [appearance.FILE_NAME])
        if os.name != "nt":
            self.assertEqual((target / appearance.FILE_NAME).stat().st_mode & 0o777, 0o600)
            self.assertEqual(target.stat().st_mode & 0o777, 0o700)

    def test_environment_override_is_used_for_loading_and_saving(self):
        with mock.patch.dict(os.environ, {"ENTROPY_GUI_CONFIG_DIR": str(self.root)}):
            self.assertTrue(appearance.save_mode("light"))
            self.assertEqual(appearance.load_mode(), "light")
        self.assertEqual(json.loads((self.root / appearance.FILE_NAME).read_text()), {"appearance": "light"})

    def test_other_saved_keys_survive_a_change(self):
        (self.root / appearance.FILE_NAME).write_text('{"future": [1, 2], "appearance": "dark"}')
        self.assertTrue(appearance.save_mode("light", self.root))
        self.assertEqual(json.loads((self.root / appearance.FILE_NAME).read_text()),
                         {"future": [1, 2], "appearance": "light"})

    def test_unreadable_or_hostile_files_fall_back_to_the_default(self):
        path = self.root / appearance.FILE_NAME
        for content in (
                b"", b"not json", b"\xff\xfe\x00binary", b"[]", b'"dark"', b"null",
                b'{"appearance": 7}', b'{"appearance": "Light"}', b'{"appearance": "../../etc/passwd"}',
                b'{"appearance": ["dark"]}',
                # Deep nesting raises RecursionError, not ValueError, before Python 3.12.
                b"[" * appearance.MAX_FILE_BYTES,
                b'{"a":' * (appearance.MAX_FILE_BYTES // 5),
                b'{"appearance": "light", "padding": "' + b"x" * appearance.MAX_FILE_BYTES + b'"}'):
            path.write_bytes(content)
            self.assertEqual(appearance.load_mode(self.root), "dark", content[:30])
            # A damaged file must not block saving a new choice either.
            self.assertTrue(appearance.save_mode("light", self.root), content[:30])
            self.assertEqual(appearance.load_mode(self.root), "light", content[:30])
        path.unlink()
        self.assertEqual(appearance.load_mode(self.root), "dark")
        path.mkdir()
        self.assertEqual(appearance.load_mode(self.root), "dark")

    def test_failed_or_invalid_saves_report_false_without_raising(self):
        self.assertFalse(appearance.save_mode("sepia", self.root))
        self.assertFalse((self.root / appearance.FILE_NAME).exists())
        blocker = self.root / "blocker"
        blocker.write_text("a file, not a directory")
        self.assertFalse(appearance.save_mode("light", blocker))
        self.assertFalse(appearance.save_mode("light", blocker / "child"))
        self.assertEqual(blocker.read_text(), "a file, not a directory")
        # A failed replace leaves neither a partial file nor a temporary one.
        with mock.patch.object(appearance.os, "replace", side_effect=OSError("denied")):
            self.assertFalse(appearance.save_mode("light", self.root))
        # Compare names: MSYS2 Python can spell the same path with either separator.
        self.assertEqual([path.name for path in self.root.iterdir()], [blocker.name])


class LauncherThemeOptionTests(unittest.TestCase):
    def launch(self, arguments):
        launcher = GUI_SOURCE / "entropy-gui"
        loader = importlib.machinery.SourceFileLoader("entropy_gui_launcher_theme", str(launcher))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        calls = []
        application = mock.Mock()
        application.run = lambda *args, **kwargs: calls.append((args, kwargs)) or 0
        with mock.patch.object(sys, "argv", [str(launcher), *arguments]), \
                mock.patch.dict(sys.modules, {"entropy_gui.app": application}):
            status = module.main()
        return status, calls

    def test_theme_reaches_the_window_for_one_run(self):
        status, calls = self.launch(["--view", "client"])
        self.assertEqual(status, 0)
        self.assertIsNone(calls[0][1]["theme"])
        for mode in appearance.MODES:
            status, calls = self.launch(["--view", "server", "--theme", mode, "--", "-http=127.0.0.1:8080"])
            self.assertEqual(status, 0)
            (role, _binary, utility), keywords = calls[0]
            self.assertEqual((role, utility, keywords["theme"]), ("server", ["-http=127.0.0.1:8080"], mode))

    def test_unknown_theme_is_rejected_before_gtk_is_imported(self):
        with redirect_stderr(io.StringIO()) as output, self.assertRaises(SystemExit) as stopped:
            self.launch(["--theme", "sepia"])
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("--theme", output.getvalue())


if __name__ == "__main__":
    unittest.main()
