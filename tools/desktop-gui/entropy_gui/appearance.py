"""Appearance preference for the desktop windows: modes, palettes and one tiny file.

Nothing here imports GTK, so the rules run in tests on every platform. A window
turns a mode into a palette and a stylesheet. The saved file holds one validated
word per user account and is never read for any other purpose. It is not a
startup option: no utility argument, endpoint, credential or sample is stored.
"""
import json
import os
from pathlib import Path
from string import Template
import sys
import tempfile

MODES = ("system", "light", "dark")
LABELS = {"system": "System", "light": "Light", "dark": "Dark"}
DEFAULT_MODE = "dark"
FILE_NAME = "gui.json"
MAX_FILE_BYTES = 4096
CONFIG_ENV = "ENTROPY_GUI_CONFIG_DIR"

# scripts/test_desktop_gui_appearance.py requires at least 4.5:1 contrast for
# every text pair and 3:1 for plot lines, borders of state pills and focus rings.
PALETTES = {
    "dark": {
        "bg": "#101318",
        "surface": "#1b2029",
        "control": "#262d37",
        "control_hover": "#333e4a",
        "border": "#2b323d",
        "border_strong": "#39424f",
        "text": "#edf2f9",
        "muted": "#a8b5c6",
        "accent": "#6be6bc",
        "accent_hover": "#9ff3d6",
        "accent_fg": "#0f2821",
        "warn": "#f6bf5d",
        "danger": "#ff8a97",
        "focus": "#a5d9ff",
        "plot": "#0a0d11",
    },
    "light": {
        "bg": "#f3f5f8",
        "surface": "#ffffff",
        "control": "#eef1f5",
        "control_hover": "#e2e7ee",
        "border": "#d6dce4",
        "border_strong": "#c3ccd7",
        "text": "#18202b",
        "muted": "#4d5a6b",
        "accent": "#0a7554",
        "accent_hover": "#096a4e",
        "accent_fg": "#ffffff",
        "warn": "#8a5100",
        "danger": "#b92239",
        "focus": "#1a5fb4",
        "plot": "#e6eaf0",
    },
}

STYLESHEET = Template(
    """
window.entropy-themed { background-color: $bg; color: $text; }
window.entropy-themed headerbar {
    min-height: 46px;
    background-color: $surface;
    background-image: none;
    color: $text;
    border-bottom: 1px solid $border;
    box-shadow: none;
}
window.entropy-themed .gui-content { padding: 16px 20px; }
window.entropy-themed .gui-window-title { font-weight: 700; }
window.entropy-themed .gui-title { font-size: 20px; font-weight: 700; }
window.entropy-themed .gui-heading { font-weight: 700; }
window.entropy-themed .heading { font-weight: 700; }
window.entropy-themed .gui-subtitle,
window.entropy-themed .dim-label { color: $muted; opacity: 1; }
window.entropy-themed .gui-caption { color: $muted; font-size: 12px; font-weight: 600; }
window.entropy-themed .gui-number {
    font-family: monospace;
    font-size: 22px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
}
window.entropy-themed .gui-status { padding: 4px 0; }
window.entropy-themed .error { color: $danger; }
window.entropy-themed .status-ok { color: $accent; }
window.entropy-themed .status-degraded { color: $warn; }
window.entropy-themed .status-warn { color: $danger; }

window.entropy-themed .gui-card,
window.entropy-themed .gui-web-actions {
    background-color: $surface;
    border: 1px solid $border;
    border-radius: 12px;
    box-shadow: none;
}
window.entropy-themed .gui-card { padding: 14px 16px; }
window.entropy-themed .gui-web-actions { padding: 8px 10px; }
window.entropy-themed .metric-card {
    padding: 10px 14px;
    transition: background-color 700ms ease-out, border-color 700ms ease-out;
}
window.entropy-themed .metric-card.flash {
    background-color: alpha($accent, 0.16);
    border-color: $accent;
    transition-duration: 60ms;
}

window.entropy-themed .state-pill {
    padding: 3px 10px;
    border: 1px solid $border_strong;
    border-radius: 999px;
    color: $muted;
    font-size: 11px;
    font-weight: 800;
}
window.entropy-themed .state-pill.status-ok {
    background-color: $accent;
    border-color: $accent;
    color: $accent_fg;
}
window.entropy-themed .state-pill.status-degraded {
    background-color: alpha($warn, 0.14);
    border-color: $warn;
    color: $warn;
}
window.entropy-themed .state-pill.status-warn {
    background-color: alpha($danger, 0.14);
    border-color: $danger;
    color: $danger;
}

window.entropy-themed separator { background-color: $border; min-height: 1px; min-width: 1px; }
window.entropy-themed .gui-workspace > separator {
    min-height: 6px;
    margin: 4px 0;
    background-color: $border;
    background-image: none;
    border: none;
    border-radius: 3px;
}
window.entropy-themed .gui-workspace > separator:hover,
window.entropy-themed .gui-workspace > separator:focus { background-color: $accent; }
window.entropy-themed scrolledwindow,
window.entropy-themed viewport,
window.entropy-themed flowbox,
window.entropy-themed flowboxchild { background-color: transparent; }
window.entropy-themed scrollbar { background-color: transparent; border: none; }
window.entropy-themed scrollbar slider { background-color: $border_strong; border-radius: 999px; }
window.entropy-themed scrollbar slider:hover { background-color: $muted; }

window.entropy-themed expander-widget > box > title {
    padding: 4px 2px;
    border-radius: 6px;
    font-weight: 600;
}
window.entropy-themed expander-widget > box > title:hover { color: $accent; }
window.entropy-themed expander-widget > box > title > expander { color: $muted; }

window.entropy-themed button {
    padding: 6px 12px;
    background-color: $control;
    background-image: none;
    border: 1px solid $border_strong;
    border-radius: 8px;
    box-shadow: none;
    color: $text;
    font-weight: 600;
    text-shadow: none;
    transition: background-color 120ms ease-out, border-color 120ms ease-out;
}
window.entropy-themed button:hover { background-color: $control_hover; border-color: $accent; }
window.entropy-themed button:active,
window.entropy-themed button:checked {
    background-color: $accent;
    border-color: $accent;
    color: $accent_fg;
}
window.entropy-themed button:disabled { opacity: 0.5; }
window.entropy-themed button.suggested-action {
    background-color: $accent;
    border-color: $accent;
    color: $accent_fg;
    font-weight: 700;
}
window.entropy-themed button.suggested-action:hover { background-color: $accent_hover; }
window.entropy-themed button.image-button { padding: 6px 8px; }
window.entropy-themed dropdown > button { font-weight: 400; }
window.entropy-themed button.link,
window.entropy-themed button.link:hover,
window.entropy-themed button.link:active {
    padding: 2px 0;
    background-color: transparent;
    border-color: transparent;
    color: $accent;
}
window.entropy-themed button.link > label { text-decoration: underline; }
window.entropy-themed windowcontrols > button {
    min-width: 24px;
    min-height: 24px;
    padding: 4px;
    background-color: transparent;
    border-color: transparent;
    border-radius: 999px;
    color: $text;
}
window.entropy-themed windowcontrols > button:hover {
    background-color: $control_hover;
    border-color: transparent;
}
window.entropy-themed windowcontrols > button:active { color: $text; }
window.entropy-themed button:focus-visible,
window.entropy-themed entry:focus-within,
window.entropy-themed checkbutton:focus-visible,
window.entropy-themed expander-widget > box > title:focus-visible {
    outline: 2px solid $focus;
    outline-offset: 1px;
}

window.entropy-themed entry,
window.entropy-themed textview,
window.entropy-themed textview > text {
    background-color: $control;
    background-image: none;
    color: $text;
}
window.entropy-themed entry {
    min-height: 32px;
    border: 1px solid $border_strong;
    border-radius: 8px;
    box-shadow: none;
}
window.entropy-themed entry:disabled { color: $muted; opacity: 0.8; }
window.entropy-themed entry > text > placeholder { color: $muted; opacity: 0.85; }
window.entropy-themed textview { padding: 8px; }
window.entropy-themed .gui-log {
    background-color: $control;
    border: 1px solid $border;
    border-radius: 8px;
}
window.entropy-themed selection { background-color: $accent; color: $accent_fg; }
window.entropy-themed label > selection { background-color: $accent; color: $accent_fg; }

window.entropy-themed check {
    min-width: 16px;
    min-height: 16px;
    background-color: $control;
    background-image: none;
    border: 1px solid $border_strong;
    border-radius: 4px;
    box-shadow: none;
    color: $accent_fg;
}
window.entropy-themed check:checked { background-color: $accent; border-color: $accent; }
/* Validated startup values are shown as read-only facts, not as broken controls. */
window.entropy-themed checkbutton.gui-readonly:disabled { opacity: 1; }
window.entropy-themed checkbutton.gui-readonly:disabled > label { color: $text; opacity: 1; }
window.entropy-themed checkbutton.gui-readonly:disabled > check { opacity: 0.9; }

window.entropy-themed popover > contents {
    padding: 6px;
    background-color: $surface;
    border: 1px solid $border_strong;
    border-radius: 10px;
    box-shadow: none;
    color: $text;
}
window.entropy-themed popover > arrow { background-color: $surface; border: 1px solid $border_strong; }
window.entropy-themed popover listview { background-color: transparent; color: $text; }
window.entropy-themed popover listview > row { padding: 6px 10px; border-radius: 6px; }
window.entropy-themed popover listview > row > box { border-spacing: 10px; }
window.entropy-themed popover listview > row:hover { background-color: $control_hover; }
window.entropy-themed popover listview > row:selected {
    background-color: $accent;
    color: $accent_fg;
}
window.entropy-themed .gui-waterfall-placeholder { color: $muted; font-weight: 600; }
tooltip.background {
    background-color: $surface;
    border: 1px solid $border_strong;
    border-radius: 8px;
    color: $text;
}
tooltip.background label { color: $text; }
"""
)


def normalize(mode):
    """Return a supported mode word, or None for anything else."""
    if isinstance(mode, str) and mode in MODES:
        return mode
    return None


def resolve(mode, system_dark):
    """Choose the palette for a saved mode and the system's current preference."""
    mode = normalize(mode) or DEFAULT_MODE
    if mode == "system":
        return "dark" if system_dark else "light"
    return mode


def stylesheet(variant):
    return STYLESHEET.substitute(PALETTES[variant])


def rgb(color):
    """Convert #rrggbb to cairo's 0..1 floats."""
    return tuple(int(color[index:index + 2], 16) / 255 for index in (1, 3, 5))


def color(variant, name):
    """One palette entry as a cairo triple, for widgets that draw themselves."""
    return rgb(PALETTES[variant][name])


def luminance(value):
    def channel(component):
        return component / 12.92 if component <= 0.03928 else ((component + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(component) for component in rgb(value))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first, second):
    """WCAG 2 contrast between two #rrggbb colors."""
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def config_directory(environ=None, platform=None):
    """Per-user directory for the one preference file."""
    environ = os.environ if environ is None else environ
    override = environ.get(CONFIG_ENV)
    if override:
        return Path(override)
    platform = sys.platform if platform is None else platform
    if platform.startswith("win"):
        # The bundled Windows GUI already keeps its per-user state here.
        base = environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "Entropy Service"
    if platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Entropy Service"
    base = environ.get("XDG_CONFIG_HOME")
    if not base or not os.path.isabs(base):
        base = str(Path.home() / ".config")
    return Path(base) / "entropy-service"


def read_settings(directory=None):
    """Read the saved object; a missing, oversized or malformed file is empty."""
    path = Path(directory or config_directory()) / FILE_NAME
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            return {}
        value = json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        # Deeply nested brackets exhaust the parser's stack before Python 3.12.
        return {}
    return value if isinstance(value, dict) else {}


def load_mode(directory=None):
    return normalize(read_settings(directory).get("appearance")) or DEFAULT_MODE


def save_mode(mode, directory=None):
    """Replace the file atomically. Return False if the choice could not be kept."""
    mode = normalize(mode)
    if mode is None:
        return False
    directory = Path(directory or config_directory())
    try:
        values = read_settings(directory)
        values["appearance"] = mode
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(prefix=FILE_NAME + ".", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(values, stream)
                stream.write("\n")
            os.replace(name, directory / FILE_NAME)
        except BaseException:
            try:
                os.unlink(name)
            except OSError:
                pass
            raise
    except (OSError, ValueError):
        return False
    return True
