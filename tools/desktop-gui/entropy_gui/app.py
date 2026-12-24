"""Small native GTK 4 view over the existing command-line utilities.

Each view can launch and stop its own utility using validated startup options.
Server health can also monitor an independently running local or remote server.
"""
import math
import os
import shlex
import signal
import sys
import threading
from collections import deque
from datetime import datetime
from urllib.parse import urlsplit

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from . import appearance
from .model import StreamModel, client_failure_text, performance_text, received_throughput, safe_text
from .process import ClientSession, describe
from .health import LOCAL_HEALTH_URLS, HealthSession, MetricsSession, is_loopback_url, listener_health_url
from .controls import SettingsWindow
from .server_process import ServerSession
from .options import initial_arguments, initial_values
from .web import web_application_url


HISTORY_ROWS = 128
LABELS = {
    "drbg": "DRBG algorithm", "seed_source": "Requested seed source",
    "http_address": "HTTP listener", "private_http_address": "Private operational HTTP listener",
    "https_address": "HTTPS listener", "trusted_hosts": "Additional trusted HTTP Host names",
    "reseed_interval_ms": "Reseed interval (ms)", "max_reseed_age_ms": "Maximum seed age (ms)",
    "reseed_bytes": "Reseed bytes", "reseed_failure_policy": "Reseed failure policy",
    "source_timeout": "Source read timeout", "max_bytes": "Maximum sample bytes",
    "mode": "Transport", "endpoint": "Endpoint", "server_metrics_url": "Server Prometheus endpoint",
    "server_metrics_ca_configured": "Private metrics CA configured",
    "refresh": "Request interval",
    "payload_bytes": "Bytes per response", "analysis_bytes": "Analysis prefix bytes",
    "analysis_interval": "Analysis interval", "display_interval": "Terminal display interval",
    "shannon_threshold_bits_per_byte": "Shannon threshold (bits/byte)",
    "duration": "Run duration", "retries": "Transport retries", "retry_delay": "Initial retry delay",
    "output_kind": "Export destination type", "output_limit_bytes": "Export limit (bytes)",
    "https": "HTTPS requested", "require_device": "Require requested device", "cpu_mix": "CPU mixing",
    "rdrand_mix": "RDRAND mixing", "debug": "Debug listener", "cookie": "Cookie preferences",
    "lab": "Server-side LAB routes", "lab_registry": "LAB registry configured", "certificate_configured": "Certificate paths supplied",
    "headless": "Headless CLI", "writeout": "Mix into system random device", "output": "Raw export",
    "report_waterfall": "Sample-prefix reporting", "report": "Statistics reporting",
    "waterfall": "Terminal waterfall", "matrix": "Terminal matrix",
    "lab_allow_remote": "LAB remote access allowed",
    "lab_max_connections": "LAB connections", "lab_memory_mib": "LAB memory (MiB)",
    "ws_max_connections": "WebSocket connections", "ws_memory_mib": "WebSocket memory (MiB)",
    "http_max_requests": "HTTP generation requests", "http_memory_mib": "HTTP memory (MiB)",
    "public_max_connections": "Public connections", "private_max_connections": "Private connections",
    "debug_max_connections": "Debug connections",
    "waterfall_mode": "Terminal waterfall mapping", "waterfall_columns": "Terminal columns (0 = automatic)",
    "waterfall_rows": "Terminal history rows (0 = automatic)", "color": "Terminal color policy",
    "layout": "Terminal layout",
}
STATUS_CLASSES = ("status-ok", "status-degraded", "status-warn")
GTK_COLOR_SCHEME = "gtk-interface-color-scheme"
GTK_PREFER_DARK = "gtk-application-prefer-dark-theme"
APPEARANCE_HELP = ("System follows the GTK theme preference. Older GTK versions may not read the "
                   "desktop's setting; choose Light or Dark there.")


def label(text, css=None):
    widget = Gtk.Label(label=text, xalign=0, wrap=True)
    if css:
        widget.add_css_class(css)
    return widget


def set_status_class(widget, name=None):
    """Give a state label exactly one of the status colors, or none."""
    for css in STATUS_CLASSES:
        if css != name:
            widget.remove_css_class(css)
    if name:
        widget.add_css_class(name)


def themed_icon_available(name):
    """True only if the icon theme can really supply this icon.

    A theme can list a symbolic SVG that this GTK runtime cannot load, for
    example without the SVG image loader. GTK then substitutes its
    broken-image glyph, which has_icon() alone does not reveal.
    """
    icons = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    if not icons.has_icon(name):
        return False
    found = icons.lookup_icon(name, None, 16, 1, Gtk.TextDirection.NONE, 0)
    return found.get_icon_name() == name


def byte_hue(value):
    """Same vivid byte mapping as the terminal waterfall."""
    hue = value * 6
    rising = 36 + (hue % 256) * 206 // 255
    falling = 278 - rising
    return ((242, rising, 36), (falling, 242, 36), (36, 242, rising),
            (36, falling, 242), (rising, 36, 242), (242, 36, falling))[hue // 256]


BYTE_COLORS = tuple(byte_hue(value) for value in range(256))


def launch_web_application(target):
    """Use the desktop handler only after an explicit button activation."""
    return Gio.AppInfo.launch_default_for_uri(target, None)


class DesktopWindow(Gtk.ApplicationWindow):
    def __init__(self, application, role, binary, arguments, health_url=None, health_ca=None, theme=None):
        super().__init__(application=application)
        self.role, self.binary, self.arguments = role, binary, initial_arguments(role, arguments)
        self.css_errors = []
        self.appearance_status = ""
        self._appearance_applying = False
        self._gtk_watch = None
        self._portal = None
        self.system_dark = self.system_is_dark()
        self.css_provider = Gtk.CssProvider()
        self.css_provider.connect("parsing-error", self._css_error)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css_provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # --theme applies to this run only; the saved choice is left untouched.
        self.apply_appearance(appearance.normalize(theme) or appearance.load_mode())
        settings = Gtk.Settings.get_default()
        if settings is not None:
            self._gtk_watch = settings.connect("notify::" + self._gtk_appearance_setting(),
                                               self._gtk_preference_changed)
        self.model = StreamModel(history_limit=HISTORY_ROWS)
        self.session = None
        self.descriptor = None
        self.settings_window = None
        self._inspection_busy = False
        self._inspection_serial = 0
        self._inspection_thread = None
        self.inspection_error_label = None
        self.feature_checks = {}
        self.feature_options_button = None
        self.client_log_expander = None
        self._client_log_text = ""
        self.stat_labels = {}
        self.stat_cards = {}
        self._shown_assessment = None
        self.health_session = None
        self.health_labels = {}
        self.health_ca = health_ca
        self.metrics_session = None
        self._pending_metrics_target = None
        self.metrics_url = None
        self.metrics_summary_label = None
        self.metrics_grid = None
        self.metric_rows = {}
        self.metric_history = {}
        self._metrics_revision = -1
        self._metrics_checked_at = None
        self._automatic_health = health_url is None
        self._finding_local = False
        self._pending_owned_url = None
        self._health_revision = -1
        self._fullscreen = False
        self._native_fullscreen_pending = None
        self._fullscreen_source = None
        self._closing = False
        self._destroyed = False
        self._stopping = False
        self._was_running = False
        self._last_error = ""
        self._revision = -1
        self._surface = None
        self._pixels = None
        self._rows = ()
        self._palette = "byte"
        self._pane_defaults_pending = True
        self._pane_default_geometry = None
        self._normal_pane_positions = None
        self._restore_dividers = False
        self._restore_geometry = None
        self.set_title(f"Entropy {role.title()}")
        # A sensible normal size when restored or if the compositor does
        # not honor the startup maximize request.
        self.set_default_size(960, 640)
        self.set_size_request(640, 480)
        self.connect("close-request", self._on_close)

        self.header = Gtk.HeaderBar()
        title = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        for text, css in ((f"Entropy {role.title()}", "gui-window-title"),
                          (f"{ {'win32': 'Windows', 'darwin': 'macOS'}.get(sys.platform, 'Linux') } desktop interface", "gui-subtitle")):
            line = label(text, css)
            # A centered title keeps both lines together at every header height.
            line.set_xalign(.5)
            line.set_wrap(False)
            line.set_ellipsize(Pango.EllipsizeMode.END)
            title.append(line)
        self.header.set_title_widget(title)
        self.set_titlebar(self.header)
        self.start_button = Gtk.Button(label="Start", sensitive=False)
        self.start_button.add_css_class("suggested-action")
        self.start_button.set_tooltip_text(f"Start a local {role} owned by this window")
        self.start_button.connect("clicked", lambda _button: self.start_client() if role == "client" else self.start_server())
        self.header.pack_start(self.start_button)
        self.stop_button = Gtk.Button(label="Stop", sensitive=False)
        self.stop_button.set_tooltip_text(f"Stop only this window's local {role}")
        self.stop_button.connect("clicked", lambda _button: self.stop_client())
        self.header.pack_start(self.stop_button)
        self.options_button = Gtk.Button(label="Options…", sensitive=False)
        self.options_button.connect("clicked", lambda _button: self.open_options())
        self.header.pack_end(self.options_button)
        if role == "client":
            # A runtime that cannot supply this themed icon would otherwise show
            # a broken-image glyph; a word is always readable.
            if themed_icon_available("view-fullscreen-symbolic"):
                fullscreen = Gtk.Button(icon_name="view-fullscreen-symbolic")
            else:
                fullscreen = Gtk.Button(label="Fullscreen")
            fullscreen.set_tooltip_text("Fullscreen waterfall (F11)")
            fullscreen.update_property([Gtk.AccessibleProperty.LABEL], ["Fullscreen waterfall"])
            fullscreen.connect("clicked", lambda _button: self.set_fullscreen(not self._fullscreen))
            self.fullscreen_button = fullscreen
            self.header.pack_end(fullscreen)
        keys = Gtk.EventControllerKey()
        # Fullscreen Escape must run before a focused divider's own cancel
        # shortcut. Other keys still reach GTK's native handle bindings.
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8 if role == "server" else 12)
        body.add_css_class("gui-content")
        self.set_child(body)
        self._build_web_actions(body)
        self.status_label = label("Inspecting local startup options…", "gui-status")
        self.status_label.set_lines(3)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.set_selectable(True)
        self.binary_label = label(f"Local {role} executable: {safe_text(str(binary))}", "gui-subtitle")
        self.binary_label.set_selectable(True)
        self.binary_label.set_lines(2)
        self.binary_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.binary_label.set_tooltip_text(safe_text(str(binary)))
        if role == "server":
            self._build_local_server_panel(body)
            health_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            self._build_health_panel(health_box, health_url)
            self.top_pane = self._pane_scroller(health_box)
            startup_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            startup_box.append(label("Requested startup configuration", "gui-title"))
            startup_box.append(label("Options edits local startup settings. Start launches a new local server; Connect monitors the selected endpoint independently.", "gui-subtitle"))
            startup_box.append(self.binary_label)
            self.settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            startup_box.append(self.settings_box)
            self.middle_pane = self._pane_scroller(startup_box)
            self.bottom_pane = self._pane_scroller(self.server_log_expander)
        else:
            stats = Gtk.Box(spacing=10, homogeneous=True)
            for key, heading, initial in (
                    ("shannon", "Shannon · bits/byte", "—"), ("threshold", "Threshold", "—"),
                    ("assessment", "Status", "WAIT"), ("throughput", "Avg received · MiB/s", "—")):
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                card.add_css_class("gui-card")
                card.add_css_class("metric-card")
                caption = label(heading, "gui-caption")
                caption.set_wrap(False)
                caption.set_ellipsize(Pango.EllipsizeMode.END)
                caption.set_tooltip_text(heading)
                card.append(caption)
                value = label(initial, "gui-number")
                value.set_hexpand(True)
                value.set_wrap(False)
                value.set_ellipsize(Pango.EllipsizeMode.END)
                card.append(value)
                stats.append(card)
                self.stat_labels[key] = value
                self.stat_cards[key] = card
            body.append(stats)
            self.performance_label = label("Server capabilities and performance appear after Start", "gui-subtitle")
            self.performance_label.set_selectable(True)
            self.performance_label.set_tooltip_text("Rates are averages over the measured run. Receive wait includes server pacing, generation and transfer; it is not network latency. Receive/output timings cover the latest processed frame; analysis covers the latest analysed sample.")
            self.performance_expander = Gtk.Expander(label="Connection & performance", expanded=True)
            self.performance_expander.set_child(self.performance_label)
            client_status = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            client_status.append(self.performance_expander)
            self._build_metrics_panel(client_status)
            self.top_pane = self._pane_scroller(client_status)
            self.drawing_area = Gtk.DrawingArea(hexpand=True, vexpand=True)
            self.drawing_area.set_content_width(1)
            self.drawing_area.set_content_height(1)
            self.drawing_area.set_draw_func(self._draw_waterfall)
            overlay = Gtk.Overlay(hexpand=True, vexpand=True)
            overlay.set_child(self.drawing_area)
            self.placeholder = Gtk.Label(label="Start the client to view analysed sample prefixes")
            # The plot keeps its own background; theme text colors would vanish on it.
            self.placeholder.add_css_class("gui-waterfall-placeholder")
            self.placeholder.set_wrap(True)
            self.placeholder.set_justify(Gtk.Justification.CENTER)
            self.placeholder.set_can_target(False)
            overlay.add_overlay(self.placeholder)
            self.middle_pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True, vexpand=True)
            self.middle_pane.append(overlay)
            self.controls = Gtk.Box(spacing=10)
            self.controls.append(label("Waterfall"))
            self.palette_dropdown = Gtk.DropDown.new_from_strings(["Byte hue", "RGB triplets", "Grayscale"])
            self.palette_dropdown.connect("notify::selected", self._select_palette)
            self.controls.append(self.palette_dropdown)
            hint = label("Preview · 256 bytes/sample · 128 rows · F11 / Escape", "gui-subtitle")
            # Without this a wrapping label takes a narrow natural width and
            # breaks into two lines beside an empty row.
            hint.set_hexpand(True)
            self.controls.append(hint)
            self.middle_pane.append(self.controls)
            self.settings_expander = Gtk.Expander(label="Startup options · read only")
            self.settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            self.settings_box.append(label("Options edits the next run. Start uses headless JSONL reporting for the GUI.", "gui-subtitle"))
            self.settings_box.append(self.binary_label)
            settings_scroller = Gtk.ScrolledWindow()
            settings_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            settings_scroller.set_min_content_height(60)
            settings_scroller.set_vexpand(True)
            settings_scroller.set_child(self.settings_box)
            self.settings_expander.set_child(settings_scroller)
            self.settings_expander.connect("notify::expanded", lambda widget, _prop: widget.set_vexpand(widget.get_expanded()))
            details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True)
            details_box.append(self.settings_expander)
        if role == "client":
            self.client_log_view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False)
            self.client_log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
            diagnostics = Gtk.ScrolledWindow()
            diagnostics.add_css_class("gui-log")
            diagnostics.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            diagnostics.set_min_content_height(80)
            diagnostics.set_vexpand(True)
            diagnostics.set_child(self.client_log_view)
            self.client_log_expander = Gtk.Expander(label="Client diagnostics")
            self.client_log_expander.connect("notify::expanded", lambda widget, _prop: widget.set_vexpand(widget.get_expanded()))
            self.client_log_expander.set_child(diagnostics)
            details_box.append(self.client_log_expander)
            self.bottom_pane = self._pane_scroller(details_box)
        self.details_paned = self._vertical_split(self.middle_pane, self.bottom_pane,
            "Resize startup configuration and logs" if role == "server" else "Resize waterfall and startup/diagnostic details")
        self.workspace_paned = self._vertical_split(self.top_pane, self.details_paned,
            "Resize live health and startup configuration" if role == "server" else "Resize performance details and waterfall")
        # Keep the top band stable when the window grows; give new space to
        # configuration/waterfall while retaining a useful lower details band.
        self.workspace_paned.set_resize_start_child(False)
        self.details_paned.set_resize_end_child(False)
        body.append(self.workspace_paned)
        if role == "server":
            self._url_changed_handler = self.health_url_entry.connect("changed", self._health_url_edited)
        self._update_web_application()
        body.append(self.status_label)
        self._tick_id = GLib.timeout_add(50, self._tick)
        # Inspection is bounded by describe(). Keep its cleanup alive if the
        # window closes before the short-lived description child has exited.
        self._start_inspection(self.binary, self.arguments)
        if role == "server" and self._automatic_health and not arguments:
            self.find_local()

    @staticmethod
    def _pane_scroller(child):
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(0)
        scroller.set_child(child)
        return scroller

    @staticmethod
    def _vertical_split(start, end, description):
        paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        paned.add_css_class("gui-workspace")
        paned.set_wide_handle(True)
        paned.set_shrink_start_child(True)
        paned.set_shrink_end_child(True)
        paned.set_start_child(start)
        paned.set_end_child(end)
        paned.set_focusable(True)
        help_text = "Drag up or down to resize. F8 focuses the divider; use arrow keys to adjust it."
        paned.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION],
                              [description, help_text])
        # GtkPaned owns the native separator and its keyboard/accessibility
        # behavior. Give that handle a tooltip without covering child content.
        handle = paned.get_first_child()
        while handle is not None:
            if handle != start and handle != end:
                handle.set_tooltip_text(description + ". " + help_text)
            handle = handle.get_next_sibling()
        return paned

    def _maintain_pane_layout(self):
        if self._pane_defaults_pending and not self._fullscreen:
            height = self.workspace_paned.get_height()
            if height > 0:
                top_share, bottom_share = (.45, .12) if self.role == "server" else (.20, .14)
                geometry = (self.workspace_paned.get_width(), height,
                            self.details_paned.get_height(), self.workspace_paned.get_position())
                if geometry != self._pane_default_geometry:
                    self.workspace_paned.set_position(round(height * top_share))
                    self._pane_default_geometry = geometry
                    return
                # Set the inner divider only after its outer allocation has
                # settled; otherwise GTK preserves a stale lower-pane size.
                self.details_paned.set_position(max(0, self.details_paned.get_height() - round(height * bottom_share) - 10))
                self._pane_defaults_pending = False
                self._pane_default_geometry = None
        if (self._restore_dividers and not self._fullscreen and not self.is_fullscreen()
                and self._native_fullscreen_pending is None):
            if self._normal_pane_positions is not None:
                main, details = self._normal_pane_positions
                geometry = (self.workspace_paned.get_width(), self.workspace_paned.get_height(),
                            self.details_paned.get_height(), self.workspace_paned.get_position())
                # Outer allocation happens after set_position(). Restoring the
                # inner handle against its old height would move it again when
                # GTK preserves the lower child's size during the outer resize.
                if geometry != self._restore_geometry:
                    self.workspace_paned.set_position(main)
                    self._restore_geometry = geometry
                    return
                self.details_paned.set_position(details)
            self._restore_dividers = False
            self._restore_geometry = None

    def _build_web_actions(self, body):
        # Keep browser access outside the resizable workspace. Put the control
        # before the flexible detail so a long host cannot hide its action.
        self.web_application_box = Gtk.Box(spacing=12)
        self.web_application_box.add_css_class("gui-web-actions")
        self.web_application_button = Gtk.Button(label="Open web application", sensitive=False)
        self.web_application_button.add_css_class("suggested-action")
        self.web_application_button.connect("clicked", lambda _button: self.open_web_application())
        self.web_application_box.append(self.web_application_button)
        self.web_application_note = label("", "gui-subtitle")
        self.web_application_note.set_hexpand(True)
        self.web_application_note.set_wrap(False)
        self.web_application_note.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.web_application_note.set_width_chars(8)
        self.web_application_box.append(self.web_application_note)
        caption = label("Appearance", "gui-subtitle")
        caption.set_wrap(False)
        self.web_application_box.append(caption)
        self.appearance_choice = Gtk.DropDown.new_from_strings(
            [appearance.LABELS[mode] for mode in appearance.MODES])
        self.appearance_choice.set_selected(appearance.MODES.index(self.appearance_mode))
        self.appearance_choice.set_valign(Gtk.Align.CENTER)
        self.appearance_choice.update_property([Gtk.AccessibleProperty.LABEL], ["Appearance"])
        self.appearance_choice.set_tooltip_text(APPEARANCE_HELP)
        self.appearance_choice.connect("notify::selected", self._appearance_selected)
        self.web_application_box.append(self.appearance_choice)
        body.append(self.web_application_box)

    @staticmethod
    def _gtk_setting(name):
        """A GTK setting's value, or None where this GTK version does not have it."""
        settings = Gtk.Settings.get_default()
        if settings is None or settings.find_property(name) is None:
            return None
        return settings.get_property(name)

    @classmethod
    def _gtk_appearance_setting(cls):
        """The setting this GTK uses for light or dark; GTK 4.20 replaced the older one."""
        settings = Gtk.Settings.get_default()
        if settings is not None and settings.find_property(GTK_COLOR_SCHEME) is not None:
            return GTK_COLOR_SCHEME
        return GTK_PREFER_DARK

    @classmethod
    def gtk_preference(cls):
        """GTK's light or dark preference as plain values: (color scheme or None, prefer dark)."""
        scheme = cls._gtk_setting(GTK_COLOR_SCHEME)
        return (None if scheme is None else str(getattr(scheme, "value_nick", scheme)).lower(),
                bool(cls._gtk_setting(GTK_PREFER_DARK)))

    @classmethod
    def system_is_dark(cls):
        """Whether GTK currently reports a dark preference."""
        scheme, prefer_dark = cls.gtk_preference()
        if scheme and "dark" in scheme:
            return True
        if scheme and "light" in scheme:
            return False
        if prefer_dark:
            return True
        return str(cls._gtk_setting("gtk-theme-name") or "").lower().endswith("dark")

    def _css_error(self, _provider, _section, error):
        self.css_errors.append(error.message)

    @staticmethod
    def mark_themed(window, variant):
        for name in ("entropy-light", "entropy-dark"):
            window.remove_css_class(name)
        window.add_css_class("entropy-themed")
        window.add_css_class("entropy-" + variant)

    def _follow_gtk(self):
        """Drop this window's override, so GTK reports the desktop's preference again."""
        settings = Gtk.Settings.get_default()
        if settings is not None:
            settings.reset_property(self._gtk_appearance_setting())

    def _override_gtk(self, dark):
        """Make unstyled GTK parts, such as file choosers, match an explicit choice."""
        settings = Gtk.Settings.get_default()
        if settings is None:
            return
        name = self._gtk_appearance_setting()
        if name == GTK_COLOR_SCHEME:
            wanted = Gtk.InterfaceColorScheme.DARK if dark else Gtk.InterfaceColorScheme.LIGHT
        else:
            wanted = bool(dark)
        if settings.get_property(name) != wanted:
            settings.set_property(name, wanted)

    def _stop_portal(self):
        if self._portal is not None:
            self._portal.close()
            self._portal = None

    def _gtk_preference_changed(self, _settings=None, _property=None):
        # System follows the desktop while the window is open. Explicit choices
        # and this window's own changes are not reactions to the desktop.
        if self._appearance_applying or self._closing or self.appearance_mode != "system":
            return
        dark = self._portal.dark if self._portal is not None else None
        if dark is None:
            dark = self.system_is_dark()
        if dark != self.system_dark:
            self.system_dark = dark
            self._restyle(appearance.resolve("system", dark))

    def _restyle(self, variant):
        self.appearance_variant = variant
        del self.css_errors[:]
        self.css_provider.load_from_data(appearance.stylesheet(variant).encode())
        for window in (self, getattr(self, "settings_window", None)):
            if window is not None:
                self.mark_themed(window, variant)
        drawing_area = getattr(self, "drawing_area", None)
        if drawing_area is not None:
            drawing_area.queue_draw()
        for row in getattr(self, "metric_rows", {}).values():
            row["chart"].queue_draw()

    def apply_appearance(self, mode):
        """Restyle this window and its Options editor; nothing is saved here."""
        mode = appearance.normalize(mode) or appearance.DEFAULT_MODE
        self._appearance_applying = True
        try:
            self.appearance_mode = mode
            self._stop_portal()
            if mode == "system":
                self._follow_gtk()
                self.system_dark = self.system_is_dark()
                if sys.platform == "linux" and self._gtk_appearance_setting() == GTK_PREFER_DARK:
                    # Reuse GTK's registered bus and keep startup independent of any portal reply.
                    bus = self.get_application().get_dbus_connection()
                    if bus is not None:
                        from .portal import PortalPreference
                        self._portal = PortalPreference(bus, self._gtk_preference_changed)
            variant = appearance.resolve(mode, self.system_dark)
            if mode != "system":
                self._override_gtk(variant == "dark")
        finally:
            self._appearance_applying = False
        self._restyle(variant)

    def _appearance_selected(self, dropdown, _property):
        mode = appearance.MODES[dropdown.get_selected()]
        if mode == self.appearance_mode or self._closing:
            return
        self.apply_appearance(mode)
        if appearance.save_mode(mode):
            self.appearance_status = "Saved for this user account."
        else:
            self.appearance_status = "Could not save this choice; it applies to this session only."
            self.status_label.set_text("Appearance: " + self.appearance_status)
        self.appearance_choice.set_tooltip_text(self.appearance_status + " " + APPEARANCE_HELP)

    def _pulse(self, card):
        """Briefly highlight a card whose state changed, unless animations are off."""
        settings = Gtk.Settings.get_default()
        if self._closing or settings is None or not settings.get_property("gtk-enable-animations"):
            return
        card.add_css_class("flash")
        GLib.timeout_add(140, self._end_pulse, card)

    def _end_pulse(self, card):
        if not self._destroyed:
            card.remove_css_class("flash")
        return GLib.SOURCE_REMOVE

    def _web_application_target(self):
        try:
            if self.role == "server":
                endpoint = self.health_url_entry.get_text()
            elif self.descriptor is not None:
                values = initial_values("client", self.arguments, self.descriptor)
                endpoint = values["wsurl" if values["mode"] == "push" else "url"]
            else:
                return ""
            return web_application_url(endpoint)
        except ValueError:
            return ""

    def _update_web_application(self):
        target = "" if self._closing else self._web_application_target()
        self.web_application_button.set_sensitive(bool(target))
        if self._closing:
            note = "The window is closing."
        elif target:
            note = f"Opens {target} in your browser"
        elif self.role == "server":
            note = "Enter a complete server URL under Live server health."
        else:
            note = "Select a complete server endpoint in Options."
        self.web_application_note.set_text(note)
        self.web_application_note.set_tooltip_text(note)
        self.web_application_button.set_tooltip_text(
            target or note + " The URL cannot contain credentials."
        )

    def open_web_application(self):
        target = self._web_application_target()
        if not target or self._closing:
            return
        try:
            if not launch_web_application(target):
                self.status_label.set_text("The web application could not be opened. Open the server homepage in your browser.")
        except GLib.Error:
            self.status_label.set_text("The web application could not be opened. Open the server homepage in your browser.")

    def _build_local_server_panel(self, body):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.process_state_label = label("Local server · not started", "state-pill")
        self.process_state_label.set_wrap(False)
        self.process_state_label.set_halign(Gtk.Align.START)
        box.append(self.process_state_label)
        self.server_log_view = Gtk.TextView(editable=False, monospace=True, cursor_visible=False)
        self.server_log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        scroller = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scroller.add_css_class("gui-log")
        scroller.set_min_content_height(90)
        scroller.set_child(self.server_log_view)
        self.server_log_expander = Gtk.Expander(label="Local server logs", expanded=True, vexpand=True)
        self.server_log_expander.set_child(scroller)
        body.append(box)

    def open_options(self, focus_field=None):
        if self._closing or self._inspection_busy or self._stopping:
            return
        if self.session and self.session.snapshot()["running"]:
            return
        if self.settings_window is None:
            try:
                self.settings_window = SettingsWindow(self, self.role, str(self.binary), self.arguments,
                                                       self.descriptor, self._apply_settings)
            except ValueError as error:
                self.status_label.set_text("Options could not be opened: " + safe_text(str(error)))
                return
            self.mark_themed(self.settings_window, self.appearance_variant)
            self.settings_window.connect("close-request", self._settings_closed)
        self.settings_window.present()
        if focus_field in self.settings_window.controls:
            editor = self.settings_window
            attempts = 0
            def focus_option():
                nonlocal attempts
                attempts += 1
                if not editor.get_visible() or attempts >= 50:
                    return GLib.SOURCE_REMOVE
                return GLib.SOURCE_REMOVE if editor.reveal_control(focus_field) else GLib.SOURCE_CONTINUE
            GLib.timeout_add(20, focus_option)

    def _settings_closed(self, _window):
        self.settings_window = None
        return False

    def _apply_settings(self, editor, binary, arguments):
        if self._closing or self._inspection_busy or self._stopping or self.session and self.session.snapshot()["running"]:
            editor.set_error("Stop the owned process before applying startup options.")
            return
        if not binary.strip():
            editor.set_error("Select the local utility executable.")
            return
        self._start_inspection(binary, arguments, editor)

    def _build_health_panel(self, body, health_url):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("gui-card")
        heading = Gtk.Box(spacing=12)
        heading.append(label("Live server health", "gui-heading"))
        state = label("DISCONNECTED", "state-pill")
        state.set_wrap(False)
        state.set_valign(Gtk.Align.CENTER)
        heading.append(state)
        self.health_labels["state"] = state
        card.append(heading)
        # Give the URL its own line. The monitor buttons remain an ordered,
        # horizontal group and never compete with the entry for its width.
        self.health_url_entry = Gtk.Entry(hexpand=True)
        self.health_url_entry.set_placeholder_text("https://127.0.0.1:8443")
        self.health_url_entry.set_text(health_url or "")
        self.health_url_entry.set_tooltip_text("An existing server's base URL. Connect queries /live and /ready without changing its configuration.")
        self.health_url_entry.connect("activate", lambda _entry: self.connect_health())
        card.append(self.health_url_entry)
        self.health_actions = Gtk.Box(spacing=8)
        self.health_connect_button = Gtk.Button(label="Connect")
        self.health_connect_button.connect("clicked", lambda _button: self.connect_health())
        self.health_actions.append(self.health_connect_button)
        self.health_find_button = Gtk.Button(label="Find local")
        self.health_find_button.set_tooltip_text("Look for local HTTPS on port 8443 using the supplied CA." if self.health_ca else
                                                "Look for private HTTP on port 6061, then local HTTPS on port 8443 and HTTP on port 8080.")
        self.health_find_button.connect("clicked", lambda _button: self.find_local())
        self.health_actions.append(self.health_find_button)
        self.health_disconnect_button = Gtk.Button(label="Disconnect", sensitive=False)
        self.health_disconnect_button.connect("clicked", lambda _button: self.disconnect_health())
        self.health_actions.append(self.health_disconnect_button)
        card.append(self.health_actions)
        card.append(label("TLS verification uses the supplied CA file." if self.health_ca else "TLS verification uses system trust.", "gui-subtitle"))
        cert_setup = Gtk.Expander(label="Set up a self-signed certificate")
        cert_help = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        shell = "PowerShell" if sys.platform == "win32" else "a terminal"
        cert_help.append(label(f"In {shell}, open a private folder you own and run:", "gui-subtitle"))
        self.cert_command = label("")
        self.cert_command.add_css_class("monospace")
        self.cert_command.set_selectable(True)
        self._update_cert_command()
        cert_help.append(self.cert_command)
        cert_help.append(label("In Options → Listeners and TLS, select the full paths to cert.pem and key.pem. "
                               "For local testing, bind the listeners to 127.0.0.1. To trust this certificate in the "
                               "monitor, launch the GUI with --health-ca pointing to the public cert.pem.", "gui-subtitle"))
        cert_help.append(Gtk.LinkButton(uri="https://github.com/fantuz/entropy-service/blob/main/docs/tls-certificates.md#generate-a-local-identity",
                                        label="Certificate setup guide", halign=Gtk.Align.START))
        cert_setup.set_child(cert_help)
        card.append(cert_setup)
        grid = Gtk.Grid(column_spacing=20, row_spacing=5)
        fields = (
            ("listener", "Selected listener"), ("live", "Process"),
            ("ready", "Readiness"), ("generation_allowed", "Generation"),
            ("rng_drbg", "Observed DRBG"), ("rng_source", "Observed seed source"),
            ("reseed_age_ms", "Seed age"), ("reseed_failures_total", "Reseed failures"),
        )
        for index, (key, caption) in enumerate(fields):
            row, column = divmod(index, 2)
            grid.attach(label(caption, "gui-subtitle"), column * 2, row, 1, 1)
            value = label("—")
            value.set_hexpand(True)
            value.set_selectable(True)
            value.set_max_width_chars(40)
            value.set_ellipsize(Pango.EllipsizeMode.END)
            grid.attach(value, column * 2 + 1, row, 1, 1)
            self.health_labels[key] = value
        card.append(grid)
        self.health_labels["checked_at"] = label("No live check has been made.", "gui-subtitle")
        self.health_labels["checked_at"].set_lines(2)
        self.health_labels["checked_at"].set_ellipsize(Pango.EllipsizeMode.END)
        card.append(self.health_labels["checked_at"])

        self._build_metrics_panel(card)
        body.append(card)

    def _metrics_heading(self):
        return ("Prometheus indicators · local origin" if self.role == "server" else
                "Server Prometheus indicators · configured endpoint")

    def _build_metrics_panel(self, parent):
        metrics_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        initial = ("Full Prometheus indicators are collected only from a numeric loopback listener."
                   if self.role == "server" else
                   "Server metrics polling is off. Configure an exact /metrics URL in Options to enable it.")
        self.metrics_summary_label = label(initial, "gui-subtitle")
        self.metrics_summary_label.set_selectable(True)
        metrics_body.append(self.metrics_summary_label)
        self.metrics_grid = Gtk.Grid(column_spacing=18, row_spacing=5, hexpand=True)
        metrics_body.append(self.metrics_grid)
        self.metrics_expander = Gtk.Expander(label=self._metrics_heading(), expanded=False)
        self.metrics_expander.set_tooltip_text(
            "Every labeled series returned by the selected canonical /metrics endpoint is plotted separately. "
            "Healthy polling uses a jittered nominal five-second cadence."
        )
        self.metrics_expander.set_child(metrics_body)
        parent.append(self.metrics_expander)

    def _update_cert_command(self):
        # Provide a copyable command even when the executable is outside PATH.
        binary = str(self.binary)
        if os.path.dirname(binary):
            binary = os.path.abspath(binary)
        if sys.platform == "win32":
            # PowerShell treats typographic single quotes as delimiters too.
            quoted = "".join("'" + c if c in "'‘’‚‛" else c for c in binary)
            command = "& '" + quoted + "'"
        else:
            command = shlex.quote(binary)
        self.cert_command.set_text(command + " generate-cert -if-missing")

    def _set_health_url(self, url):
        with self.health_url_entry.handler_block(self._url_changed_handler):
            self.health_url_entry.set_text(url)
        self._update_web_application()

    def _health_url_edited(self, _entry):
        self._automatic_health = False
        self._pending_owned_url = None
        if self._finding_local:
            self.disconnect_health()
        self._update_web_application()

    def find_local(self):
        self._connect_health(None)

    def connect_health(self):
        self._connect_health(self.health_url_entry.get_text().strip())

    def _connect_health(self, url, *, owned=False):
        if self.role != "server" or self._closing:
            return
        if self.health_session:
            state = self.health_session.snapshot()
            if state["running"] or state.get("stopping"):
                if owned:
                    # A local server can start while discovery is still in flight.
                    # Join the selected listener's polling cycle only after the
                    # previous worker has drained; a manual edit cancels the switch.
                    self._finding_local = False
                    self._pending_owned_url = url
                    self.health_session.stop()
                return
        self._finding_local = url is None
        self._automatic_health = self._finding_local or owned
        # Move focus out of GtkEntry's internal text widget before disabling
        # the URL control, including when Connect was activated with Enter.
        self.set_focus(None)
        try:
            self.health_session = HealthSession(url, ca_file=self.health_ca, direct=owned)
            self.health_session.start()
        except (OSError, RuntimeError, ValueError) as error:
            self._finding_local = False
            self.health_session = None
            self._health_revision = -1
            self._show_health({"state": "invalid", "fresh": False, "listener": "unknown", "running": False,
                               "stopping": False, "health": {}, "live": None, "ready": None,
                               "checked_at": None, "error": str(error)})
            self._set_metrics_target(None, "Local metrics are unavailable until a valid loopback health URL is selected.")
            return
        self._set_metrics_target(
            url,
            "Looking for a local server before starting same-origin metrics monitoring." if url is None else None,
        )
        self._health_revision = -1
        self._tick_health()

    def disconnect_health(self):
        self._pending_owned_url = None
        self._automatic_health = False
        self._finding_local = False
        self._set_metrics_target(None, "Local metrics monitoring is disconnected.")
        if self.health_session:
            self.health_session.stop()
            self._health_revision = -1
            self._tick_health()

    def _tick_health(self):
        if self.health_session is None:
            return
        state = self.health_session.snapshot()
        active = state["running"] or state.get("stopping", False)
        if self._pending_owned_url is not None and not active:
            url, self._pending_owned_url = self._pending_owned_url, None
            self._connect_health(url, owned=True)
            return
        if self._finding_local and state["state"] != "discovering":
            self._finding_local = False
            if state.get("url"):
                self._set_health_url(state["url"])
                self._set_metrics_target(state["url"])
        self.health_url_entry.set_sensitive(self._finding_local or not state["running"])
        self.health_connect_button.set_sensitive(not active)
        self.health_find_button.set_sensitive(not active)
        self.health_disconnect_button.set_sensitive(state["running"])
        revision = (state["revision"], state["state"], state.get("fresh"), state.get("checked_at"))
        if revision != self._health_revision:
            self._health_revision = revision
            self._show_health(state)

    def _show_health(self, state):
        fresh = state.get("fresh", False)
        heading = self.health_labels["state"]
        heading.set_text(state["state"].replace("-", " ").upper())
        if fresh and state["state"] == "ready":
            set_status_class(heading, "status-ok")
        elif fresh and state["state"] == "degraded":
            # Reachable but not ready is a caution; unreachable or invalid is a failure.
            set_status_class(heading, "status-degraded")
        elif state["state"] not in ("disconnected", "checking", "discovering"):
            set_status_class(heading, "status-warn")
        else:
            set_status_class(heading)
        listener = state.get("listener", "unknown")
        self.health_labels["listener"].set_text({"unknown": "Not checked", "reachable": "Reachable",
                                                "unreachable": "Unreachable", "tls-unverified": "TLS not trusted"}.get(listener, "Unknown"))
        health = state.get("health", {}) if fresh else {}
        self.health_labels["live"].set_text("ONLINE" if fresh and state.get("live") is True else "NOT OK" if fresh and state.get("live") is False else "—")
        self.health_labels["ready"].set_text("READY" if fresh and state.get("ready") is True else "DEGRADED" if fresh and state.get("ready") is False else "—")
        self.health_labels["generation_allowed"].set_text("Allowed" if health.get("generation_allowed") is True else "Paused" if health.get("generation_allowed") is False else "—")
        for key in ("rng_drbg", "rng_source", "reseed_failures_total"):
            self.health_labels[key].set_text(str(health[key]) if key in health else "—")
        age = health.get("reseed_age_ms")
        self.health_labels["reseed_age_ms"].set_text(f"{age:,} ms" if age is not None else "—")
        checked = state.get("checked_at")
        detail = "Checked " + datetime.fromtimestamp(checked).astimezone().strftime("%H:%M:%S %Z") if checked else {
            "disconnected": "Live monitoring is disconnected.",
            "checking": "Checking the selected endpoint…",
            "discovering": "Looking for a local entropy-server…",
        }.get(state["state"], "No fresh live response is available.")
        if state.get("error"):
            detail += " · " + state["error"]
        self.health_labels["checked_at"].set_text(detail)
        self.health_labels["checked_at"].set_tooltip_text(detail)

    def _clear_metric_rows(self):
        if self.metrics_grid is not None:
            child = self.metrics_grid.get_first_child()
            while child is not None:
                self.metrics_grid.remove(child)
                child = self.metrics_grid.get_first_child()
        self.metric_rows.clear()
        self.metric_history.clear()
        self._metrics_checked_at = None
        if hasattr(self, "metrics_expander"):
            self.metrics_expander.set_label(self._metrics_heading())

    def _set_metrics_target(self, url, message=None, *, exact=False, allow_remote=False, ca_file=None):
        request = (url, message, exact, allow_remote, ca_file)
        if self._closing:
            self._pending_metrics_target = None
            return
        if self._pending_metrics_target is not None:
            # An OS lookup or Windows response-header read can outlive
            # MetricsSession.stop(). Keep its session reachable and replace
            # only the queued destination; _tick_metrics owns the eventual
            # handoff once that worker exits.
            self._pending_metrics_target = request
            self.metrics_summary_label.set_text(
                "Previous metrics lookup is still stopping; the latest target is queued."
            )
            return
        if self.metrics_session is not None:
            state = self.metrics_session.snapshot()
            if not state.get("stopping", False):
                self.metrics_session.stop()
                state = self.metrics_session.snapshot()
            if state["running"] or state.get("stopping", False):
                self._pending_metrics_target = request
                self.metrics_url = None
                self._metrics_revision = -1
                self._clear_metric_rows()
                self.metrics_summary_label.set_text(
                    "Previous metrics lookup is still stopping; the latest target is queued."
                )
                return
        self.metrics_session = None
        self.metrics_url = None
        self._metrics_revision = -1
        self._clear_metric_rows()
        target = url if exact else self._local_metrics_target(url)
        if target:
            try:
                metrics_ca = None
                if urlsplit(target).scheme == "https":
                    metrics_ca = ca_file if self.role == "client" else self.health_ca
                session = MetricsSession(target, ca_file=metrics_ca, interval=5.0, timeout=2.0,
                                         exact=exact, allow_remote=allow_remote)
                session.start()
            except (OSError, RuntimeError, ValueError) as error:
                subject = "Server metrics" if self.role == "client" else "Local metrics"
                self.metrics_summary_label.set_text(subject + " could not start: " + safe_text(str(error)))
                return
            self.metrics_session = session
            self.metrics_url = session.endpoint if exact else target
            qualifier = "configured" if exact else "selected local"
            self.metrics_summary_label.set_text(f"Checking the {qualifier} metrics endpoint at {session.endpoint}…")
        else:
            self.metrics_summary_label.set_text(message or (
                "Remote monitoring uses public /live and /ready only; full metrics are not probed remotely."
            ))

    def _local_metrics_target(self, health_url):
        if not health_url or not is_loopback_url(health_url):
            return ""
        # Keep metrics and health on the exact same origin. Guessing a second
        # port could combine health from one local instance with metrics from
        # another. Discovery already prefers 6061, and an owned server selects
        # its configured private listener directly.
        return health_url

    def _tick_metrics(self):
        if self.metrics_session is None:
            return
        state = self.metrics_session.snapshot()
        if self._pending_metrics_target is not None:
            if self._closing:
                self._pending_metrics_target = None
                return
            if state["running"] or state.get("stopping", False):
                return
            url, message, exact, allow_remote, ca_file = self._pending_metrics_target
            self._pending_metrics_target = None
            self.metrics_session = None
            self._set_metrics_target(url, message, exact=exact, allow_remote=allow_remote, ca_file=ca_file)
            return
        revision = (state["revision"], state["state"], state.get("checked_at"))
        if revision != self._metrics_revision:
            self._metrics_revision = revision
            self._show_metrics(state)

    def _rebuild_metric_rows(self, series):
        self._clear_metric_rows()
        for column, heading in enumerate(("Indicator", "Value", "History")):
            header = label(heading, "gui-heading")
            header.set_hexpand(column == 2)
            self.metrics_grid.attach(header, column, 0, 1, 1)
        for row, item in enumerate(series, 1):
            identifier = item["id"]
            name = label(safe_text(identifier))
            name.add_css_class("monospace")
            name.set_selectable(True)
            name.set_max_width_chars(34)
            name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            help_text = safe_text(item.get("help") or "No HELP description supplied.")
            # The label may be shortened in the middle; keep the full series readable.
            name.set_tooltip_text(f"{safe_text(identifier)}\n{item.get('type', 'untyped')} · {help_text}")
            self.metrics_grid.attach(name, 0, row, 1, 1)
            value = label(safe_text(item["raw"]))
            value.add_css_class("monospace")
            value.set_selectable(True)
            value.set_width_chars(14)
            value.set_max_width_chars(22)
            value.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            value.set_tooltip_text(safe_text(item["raw"]))
            value.set_xalign(1)
            self.metrics_grid.attach(value, 1, row, 1, 1)
            chart = Gtk.DrawingArea(hexpand=True)
            chart.set_content_width(160)
            chart.set_content_height(32)
            chart.set_tooltip_text(help_text)
            chart.set_draw_func(
                lambda _area, context, width, height, key=identifier: self._draw_metric_history(
                    context, width, height, key
                )
            )
            self.metrics_grid.attach(chart, 2, row, 1, 1)
            self.metric_rows[identifier] = {"value": value, "chart": chart}
            self.metric_history[identifier] = deque(maxlen=60)
        self.metrics_expander.set_label(f"{self._metrics_heading()} · {len(series)} series")

    def _show_metrics(self, state):
        if state["state"] != "ready":
            # Never leave old values looking current after a failed or stale
            # scrape. The next valid exposition rebuilds all rows.
            if self.metric_rows:
                self._clear_metric_rows()
            noun = "server metrics" if self.role == "client" else "local metrics"
            messages = {
                "checking": f"Checking the configured {noun} endpoint…",
                "disconnected": f"{noun.capitalize()} monitoring is disconnected.",
            }
            detail = messages.get(state["state"], f"The {noun} endpoint is unavailable.")
            if state.get("error"):
                detail += " " + state["error"]
            self.metrics_summary_label.set_text(detail)
            return
        series = tuple(sorted(state["series"], key=lambda item: item["id"]))
        checked_at = state.get("checked_at")
        if checked_at == self._metrics_checked_at:
            return
        if tuple(self.metric_rows) != tuple(item["id"] for item in series):
            self._rebuild_metric_rows(series)
        self._metrics_checked_at = checked_at
        for item in series:
            row = self.metric_rows[item["id"]]
            raw_value = safe_text(item["raw"])
            row["value"].set_text(raw_value)
            row["value"].set_tooltip_text(raw_value)
            history = self.metric_history[item["id"]]
            if item.get("type") == "counter" and history and item["value"] < history[-1]:
                history.clear()  # Process restart or counter reset: start a new plot epoch.
            history.append(item["value"])
            row["chart"].queue_draw()
        timestamp = datetime.fromtimestamp(checked_at).astimezone().strftime("%H:%M:%S %Z") if checked_at else "now"
        scope = "configured endpoint" if self.role == "client" else "full same-origin view"
        self.metrics_summary_label.set_text(
            f"{len(series)} labeled series · {scope} · updated {timestamp} · 5 s polling"
        )

    def _draw_metric_history(self, context, width, height, identifier):
        accent = appearance.color(self.appearance_variant, "accent")
        context.set_source_rgb(*appearance.color(self.appearance_variant, "control"))
        radius = min(6, width / 2, height / 2)
        context.new_sub_path()
        for x, y, start in ((width - radius, radius, -.5), (width - radius, height - radius, 0),
                            (radius, height - radius, .5), (radius, radius, 1)):
            context.arc(x, y, radius, start * math.pi, (start + .5) * math.pi)
        context.close_path()
        context.fill()
        values = tuple(self.metric_history.get(identifier, ()))
        if not values:
            return
        low, high = min(values), max(values)
        magnitude = max(1.0, abs(low), abs(high))
        scaled_low = low / magnitude
        scaled_span = high / magnitude - scaled_low
        margin = 4
        usable_width = max(1, width - 2 * margin)
        usable_height = max(1, height - 2 * margin)
        points = []
        for index, value in enumerate(values):
            x = margin if len(values) == 1 else margin + index * usable_width / (len(values) - 1)
            ratio = .5 if scaled_span == 0 else (value / magnitude - scaled_low) / scaled_span
            points.append((x, margin + (1 - min(1.0, max(0.0, ratio))) * usable_height))
        if len(points) == 1:
            points.append((width - margin, points[0][1]))
        context.set_line_join(cairo.LINE_JOIN_ROUND)
        context.set_line_cap(cairo.LINE_CAP_ROUND)
        context.move_to(points[0][0], height - margin)
        for point in points:
            context.line_to(*point)
        context.line_to(points[-1][0], height - margin)
        context.close_path()
        fill = cairo.LinearGradient(0, margin, 0, height - margin)
        fill.add_color_stop_rgba(0, *accent, .28)
        fill.add_color_stop_rgba(1, *accent, .03)
        context.set_source(fill)
        context.fill()
        context.set_source_rgba(*accent, .95)
        context.set_line_width(1.5)
        context.move_to(*points[0])
        for point in points[1:]:
            context.line_to(*point)
        context.stroke()
        # Mark the newest sample so a flat line still shows where "now" is.
        context.arc(*points[-1], 2.5, 0, math.tau)
        context.fill()

    def _start_inspection(self, binary, arguments, editor=None):
        self._inspection_busy = True
        self._inspection_serial += 1
        serial = self._inspection_serial
        self.options_button.set_sensitive(False)
        self.start_button.set_sensitive(False)
        set_status_class(self.status_label)
        self.status_label.set_text("Validating local startup options…")
        self._inspection_thread = threading.Thread(target=self._inspect,
            args=(binary, list(arguments), serial, editor), name="entropy-gui-inspection")
        self._inspection_thread.start()

    def _inspect(self, binary, arguments, serial, editor):
        try:
            result = describe(binary, arguments, self.role)
        except (OSError, RuntimeError, ValueError) as error:
            if not self._closing:
                GLib.idle_add(self._inspection_failed, str(error), serial, editor)
        else:
            if not self._closing:
                GLib.idle_add(self._inspection_finished, result, binary, arguments, serial, editor)

    def _inspection_failed(self, message, serial=None, editor=None):
        if not self._closing and (serial is None or serial == self._inspection_serial):
            self._inspection_busy = False
            self.options_button.set_sensitive(True)
            self.start_button.set_sensitive(self.descriptor is not None)
            if editor is not None:
                editor.set_error(message)
                self.status_label.set_text("Options were not applied. The last validated settings are retained.")
                return GLib.SOURCE_REMOVE
            self.inspection_error_label = label(safe_text(message), "gui-status")
            self.inspection_error_label.set_selectable(True)
            self.settings_box.append(self.inspection_error_label)
            if self.role == "server":
                self.status_label.set_text("Local startup settings unavailable. Live server health can still be checked independently.")
            else:
                self.settings_expander.set_expanded(True)
                self.status_label.set_text("Local startup settings unavailable. Select a compatible client executable to enable Start.")
        return GLib.SOURCE_REMOVE

    def _group(self, title, values):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.add_css_class("gui-card")
        box.append(label(title, "gui-heading"))
        grid = Gtk.Grid(column_spacing=22, row_spacing=8)
        for row, (key, value) in enumerate(values):
            grid.attach(label(LABELS.get(key, key.replace("_", " ").capitalize())), 0, row, 1, 1)
            content = label(str(value))
            content.set_selectable(True)
            content.set_hexpand(True)
            grid.attach(content, 1, row, 1, 1)
        box.append(grid)
        self.settings_box.append(box)

    def _inspection_finished(self, descriptor, binary=None, arguments=None, serial=None, editor=None):
        if self._closing or serial is not None and serial != self._inspection_serial:
            return GLib.SOURCE_REMOVE
        previous_mode = self.descriptor["settings"].get("waterfall_mode") if self.descriptor else None
        if binary is not None:
            self.binary = binary
            self.arguments = list(arguments)
        self._inspection_busy = False
        self.descriptor = descriptor
        self.inspection_error_label = None
        self.binary_label.set_text(f"Local {self.role} executable: {safe_text(str(self.binary))}")
        self.binary_label.set_tooltip_text(safe_text(str(self.binary)))
        child = self.settings_box.get_first_child()
        while child is not None:
            self.settings_box.remove(child)
            child = self.settings_box.get_first_child()
        self.feature_checks.clear()
        if self.role == "client":
            self.settings_box.append(label("Validated startup options. Use Options to edit the next run.", "gui-subtitle"))
            self.settings_box.append(self.binary_label)
        settings = descriptor["settings"]
        features = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3, row_spacing=6, column_spacing=16)
        for key, enabled in descriptor["features"].items():
            if key == "external_ui_locales":
                continue  # Build metadata, not an editable startup option.
            check = Gtk.CheckButton(label=LABELS.get(key, key.replace("_", " ").capitalize()), active=enabled, sensitive=False)
            check.add_css_class("gui-readonly")
            check.set_tooltip_text("Validated startup value. Use Options to edit the next run; live health is separate.")
            self.feature_checks[key] = check
            features.append(check)
        feature_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        feature_box.add_css_class("gui-card")
        feature_heading = Gtk.Box(spacing=12)
        feature_title = label("Validated startup features", "gui-heading")
        feature_title.set_hexpand(True)
        feature_heading.append(feature_title)
        if self.role == "server":
            self.feature_options_button = Gtk.Button(label="Edit features…")
            self.feature_options_button.set_tooltip_text("Edit LAB, debug, cookies and other settings for the next local server run.")
            self.feature_options_button.connect("clicked", lambda _button: self.open_options("cookie"))
            self.options_button.bind_property("sensitive", self.feature_options_button, "sensitive",
                                             GObject.BindingFlags.SYNC_CREATE)
            feature_heading.append(self.feature_options_button)
        feature_box.append(feature_heading)
        feature_box.append(features)
        if self.role == "server":
            self._update_cert_command()
            shortcuts = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2,
                                    min_children_per_line=1, column_spacing=6, row_spacing=6)
            self.lab_options_button = Gtk.Button(label="LAB options…")
            self.debug_options_button = Gtk.Button(label="Debug / pprof…")
            for button, field in ((self.lab_options_button, "enable-lab"), (self.debug_options_button, "debug")):
                button.connect("clicked", lambda _button, field=field: self.open_options(field))
                self.options_button.bind_property("sensitive", button, "sensitive", GObject.BindingFlags.SYNC_CREATE)
                shortcuts.append(button)
            feature_box.append(shortcuts)
            feature_box.append(label("Enable server-side LAB routes for registered sources; browser-local capture remains available without them.", "gui-subtitle"))
            feature_box.append(label("Enable Debug / pprof for the next Start to listen at http://127.0.0.1:6060/debug/pprof/ on the server host.", "gui-subtitle"))
            self.settings_box.append(feature_box)
            if self._automatic_health:
                secure = descriptor["features"].get("https", False)
                suggestion = listener_health_url(descriptor, secure, allow_private=not self.health_ca)
                session = self.health_session.snapshot() if self.health_session else None
                if not session or self._finding_local or not session["running"]:
                    self._set_health_url(suggestion)
                if self.health_session is None and editor is None:
                    listeners = [listener_health_url(descriptor, False, allow_private=False), suggestion]
                    if secure:
                        listeners.append(listener_health_url(descriptor, True, allow_private=False))
                    listeners = [url for url in listeners if url]
                    if all(url in LOCAL_HEALTH_URLS for url in listeners):
                        self.find_local()
            groups = [("DRBG & seed configuration", ("drbg", "seed_source", "reseed_failure_policy", "reseed_interval_ms", "max_reseed_age_ms", "reseed_bytes", "source_timeout")),
                      ("Network configuration", ("http_address", "private_http_address", "https_address", "trusted_hosts",
                                                  "public_max_connections", "private_max_connections", "debug_max_connections"))]
        else:
            groups = [("Connection & sampling", (
                "mode", "endpoint", "server_metrics_url", "server_metrics_ca_configured",
                "payload_bytes", "refresh", "analysis_bytes", "analysis_interval",
                "shannon_threshold_bits_per_byte",
            ))]
            if not self.model.snapshot()["sample"]:
                self.stat_labels["threshold"].set_text(f"{settings.get('shannon_threshold_bits_per_byte', 0):.6f}")
            mode = settings.get("waterfall_mode", "byte")
            if previous_mode is None or previous_mode != mode:
                self.palette_dropdown.set_selected(("byte", "rgb", "gray").index(mode))
        shown = set()
        for title, keys in groups:
            values = [(key, settings[key]) for key in keys if key in settings]
            shown.update(key for key, _value in values)
            if values:
                self._group(title, values)
        other = [(key, value) for key, value in settings.items() if key not in shown]
        if other:
            self._group("Limits & other startup options", other)
        if self.role == "client":
            self.settings_box.append(feature_box)
        self.start_button.set_sensitive(True)
        self.options_button.set_sensitive(True)
        self._update_web_application()
        if editor is not None:
            editor.destroy()
            self.settings_window = None
        self.status_label.set_text("Options validated. Start launches an owned local server; Connect checks the selected health URL independently." if self.role == "server" else "Ready · Start launches an owned client process. Options edits the next run.")
        return GLib.SOURCE_REMOVE

    def start_client(self):
        if self.role != "client" or self.descriptor is None or self._closing or self._stopping or self._inspection_busy:
            return
        if self.session and self.session.snapshot()["running"]:
            return
        metrics_url = self.descriptor.get("settings", {}).get("server_metrics_url", "")
        metrics_ca = initial_values("client", self.arguments, self.descriptor)["metrics-ca-file"] or None
        try:
            self.session = ClientSession(self.binary, self.arguments, self.model,
                                         report_performance="report_performance" in self.descriptor["features"],
                                         suppress_metrics_polling=bool(metrics_url))
            self.session.start()
        except (OSError, RuntimeError, ValueError) as error:
            self.session = None
            set_status_class(self.status_label, "status-warn")
            self.status_label.set_text("Client could not start: " + str(error))
            return
        if metrics_url:
            self._set_metrics_target(metrics_url, exact=True, allow_remote=True, ca_file=metrics_ca)
        else:
            self._set_metrics_target(
                None,
                "Server metrics polling is off. Configure an exact /metrics URL in Options to enable it.",
            )
        self._revision = -1
        self._was_running = True
        self._last_error = ""
        self._rows = ()
        self._surface = self._pixels = None
        for key in ("shannon", "throughput"):
            self.stat_labels[key].set_text("—")
        self.stat_labels["assessment"].set_text("WAIT")
        set_status_class(self.stat_labels["assessment"])
        self._shown_assessment = None
        self.placeholder.set_visible(True)
        self.drawing_area.queue_draw()
        self.start_button.set_sensitive(False)
        self.stop_button.set_sensitive(True)
        self.options_button.set_sensitive(False)
        set_status_class(self.status_label)
        self.status_label.set_text("Connecting · waiting for the first analysed sample…")

    def start_server(self):
        if self.role != "server" or self.descriptor is None or self._closing or self._stopping or self._inspection_busy:
            return
        if self.session and self.session.snapshot()["running"]:
            return
        try:
            self.session = ServerSession(self.binary, self.arguments)
            self.session.start()
        except (OSError, RuntimeError, ValueError) as error:
            self.session = None
            set_status_class(self.status_label, "status-warn")
            self.status_label.set_text("Server could not start: " + safe_text(str(error)))
            return
        self._revision = -1
        self.start_button.set_sensitive(False)
        self.stop_button.set_sensitive(True)
        self.options_button.set_sensitive(False)
        self.process_state_label.set_text("Local server · starting")
        set_status_class(self.process_state_label, "status-degraded")
        set_status_class(self.status_label)
        self.status_label.set_text("Starting the owned local server. Connect checks the selected endpoint independently.")
        if self._automatic_health:
            url = listener_health_url(self.descriptor, self.descriptor["features"].get("https", False),
                                      allow_private=not self.health_ca)
            if is_loopback_url(url) and (not self.health_ca or url.startswith("https://")):
                self._set_health_url(url)
                self._connect_health(url, owned=True)

    def stop_server(self):
        self.stop_client()

    def stop_client(self):
        if not self.session or self._stopping:
            return
        self._stopping = True
        self.stop_button.set_sensitive(False)
        self.status_label.set_text(f"Stopping owned {self.role}…")
        def stop():
            try:
                self.session.stop()
            finally:
                GLib.idle_add(self._stopped)
        threading.Thread(target=stop, daemon=True).start()

    def _stopped(self):
        self._stopping = False
        if self._closing:
            self._finish_close()
        return GLib.SOURCE_REMOVE

    def _tick(self):
        if self._closing:
            return GLib.SOURCE_CONTINUE
        self._maintain_pane_layout()
        if self.role == "server":
            self._tick_health()
            self._tick_metrics()
            self._tick_server()
            return GLib.SOURCE_CONTINUE
        self._tick_metrics()
        if not self.session:
            return GLib.SOURCE_CONTINUE
        state = self.session.snapshot()
        ended = self._was_running and not state["running"]
        new_error = state["error"] and state["error"] != self._last_error
        if self._fullscreen and (ended or new_error):
            # A frozen final sample must not hide a transport/process outcome.
            # Keep its statistical assessment, but reveal the status message.
            self.set_fullscreen(False)
        self._was_running, self._last_error = state["running"], state["error"]
        if ended and self.metrics_session is not None:
            self._set_metrics_target(None, "Server metrics monitoring stopped with the client run.")
        diagnostic_text = state["stderr"]
        if state["error"]:
            diagnostic_text = client_failure_text(state["error"], state["stderr"]) + "\n\nCLI output:\n" + diagnostic_text
            self.client_log_expander.set_expanded(True)
        if diagnostic_text != self._client_log_text:
            self.client_log_view.get_buffer().set_text(diagnostic_text)
            self._client_log_text = diagnostic_text
        self.start_button.set_sensitive(not state["running"] and not self._stopping and not self._inspection_busy)
        self.stop_button.set_sensitive(state["running"] and not self._stopping)
        self.options_button.set_sensitive(not state["running"] and not self._stopping and not self._inspection_busy)
        if state["revision"] != self._revision:
            self._revision = state["revision"]
            self.performance_label.set_text(performance_text(state))
            sample, settings = state["sample"], state["settings"]
            if settings:
                self.stat_labels["threshold"].set_text(f"{settings['shannon_threshold_bits_per_byte']:.6f}")
            if sample:
                self.stat_labels["shannon"].set_text(f"{sample['shannon_bits_per_byte']:.6f}")
                assessment = sample["shannon_assessment"]
                self.stat_labels["assessment"].set_text(assessment)
                set_status_class(self.stat_labels["assessment"], "status-ok" if assessment == "OK" else "status-warn")
                if assessment != self._shown_assessment:
                    # The first verdict and every later change are worth a glance;
                    # per-sample Shannon digits are not and never flash.
                    self._shown_assessment = assessment
                    self._pulse(self.stat_cards["assessment"])
            rate = received_throughput(state)
            self.stat_labels["throughput"].set_text("—" if rate is None else f"{rate:.3f}")
            if state["rows"] != self._rows:
                self._rows = state["rows"]
                self.placeholder.set_visible(not self._rows)
                self._make_surface()
                self.drawing_area.queue_draw()
        if not self._stopping:
            # An error must not read like ordinary progress text.
            set_status_class(self.status_label, "status-warn" if state["error"] else None)
            if state["error"]:
                message = "Client error: " + client_failure_text(state["error"], state["stderr"])
                self.status_label.set_text(message)
                self.status_label.set_tooltip_text(message)
            elif not state["running"]:
                self.status_label.set_tooltip_text(None)
                final = state["summary"].get("termination", "process exited")
                detail = state["stderr"].strip().splitlines()
                self.status_label.set_text(f"Stopped · {final}" + (" · " + detail[-1] if state["returncode"] and detail else ""))
            elif state["sample"]:
                self.status_label.set_tooltip_text(None)
                sample = state["sample"]
                self.status_label.set_text(f"Receiving · {sample.get('received_frames', 0):,} frames · {sample.get('received_bytes', 0) / (1 << 20):.2f} MiB · statistics cover the latest analysed sample")
        return GLib.SOURCE_CONTINUE

    def _tick_server(self):
        if self.session is None:
            return
        state = self.session.snapshot()
        self.start_button.set_sensitive(not state["running"] and not self._stopping and not self._inspection_busy)
        self.stop_button.set_sensitive(state["running"] and not self._stopping)
        self.options_button.set_sensitive(not state["running"] and not self._stopping and not self._inspection_busy)
        view_revision = (state["revision"], state["running"], state["returncode"], self._stopping)
        if view_revision != self._revision:
            self._revision = view_revision
            self.server_log_view.get_buffer().set_text(state["logs"])
            if state["running"]:
                self.process_state_label.set_text("Local server · running")
                set_status_class(self.process_state_label, "status-ok")
                if not self._stopping:
                    self.status_label.set_text("Owned local server is running.")
            else:
                self.process_state_label.set_text(f"Local server · stopped (exit {state['returncode']})")
                set_status_class(self.process_state_label, "status-warn" if state["error"] else None)
                if state["error"]:
                    self.server_log_expander.set_expanded(True)
                if not self._stopping:
                    set_status_class(self.status_label, "status-warn" if state["error"] else None)
                    self.status_label.set_text("Server error: " + state["error"] if state["error"] else "Owned server stopped.")

    def _select_palette(self, dropdown, _property):
        self._palette = ("byte", "rgb", "gray")[dropdown.get_selected()]
        self._make_surface()
        self.drawing_area.queue_draw()

    def _make_surface(self):
        if not self._rows:
            self._surface = self._pixels = None
            return
        stride = 3 if self._palette == "rgb" else 1
        columns = max(1, max(len(row) // stride for row in self._rows))
        pixels = bytearray(columns * len(self._rows) * 4)
        for y, row in enumerate(self._rows):
            for x in range(len(row) // stride):
                if stride == 3:
                    red, green, blue = row[x * 3:x * 3 + 3]
                elif self._palette == "gray":
                    red = green = blue = row[x]
                else:
                    red, green, blue = BYTE_COLORS[row[x]]
                offset = (y * columns + x) * 4
                pixels[offset:offset + 4] = bytes((blue, green, red, 0)) if sys.byteorder == "little" else bytes((0, red, green, blue))
        self._pixels = pixels
        self._surface = cairo.ImageSurface.create_for_data(pixels, cairo.FORMAT_RGB24, columns, len(self._rows), columns * 4)

    def _draw_waterfall(self, _area, context, width, height):
        # Rows that have not arrived yet show the palette's plot background.
        context.set_source_rgb(*appearance.color(self.appearance_variant, "plot"))
        context.paint()
        if self._surface:
            context.save()
            context.scale(width / self._surface.get_width(), height / HISTORY_ROWS)
            context.set_source_surface(self._surface, 0, 0)
            context.get_source().set_filter(cairo.FILTER_NEAREST)
            context.paint()
            context.restore()

    def set_fullscreen(self, enabled):
        if self.role != "client":
            return
        if enabled and not self._fullscreen:
            if not self._restore_dividers and not self._pane_defaults_pending:
                self._normal_pane_positions = (self.workspace_paned.get_position(), self.details_paned.get_position())
            self._restore_dividers = False
            self._restore_geometry = None
        elif not enabled and self._fullscreen:
            self._restore_dividers = True
            self._restore_geometry = None
        self._fullscreen = bool(enabled)
        self.header.set_visible(not enabled)
        self.top_pane.set_visible(not enabled)
        self.bottom_pane.set_visible(not enabled)
        self.controls.set_visible(not enabled)
        self.status_label.set_visible(not enabled)
        self.web_application_box.set_visible(not enabled)
        if sys.platform == "darwin":
            self._advance_macos_fullscreen()
        else:
            self.fullscreen() if enabled else self.unfullscreen()

    def _advance_macos_fullscreen(self):
        if self._destroyed:
            return
        from .macos import fullscreen_transition_active
        actual = self.is_fullscreen()
        pending = self._native_fullscreen_pending
        if pending is not None:
            if actual != pending or fullscreen_transition_active(self.get_surface()):
                self._queue_fullscreen_check()
                return
            self._native_fullscreen_pending = None
        elif fullscreen_transition_active(self.get_surface()):
            self._queue_fullscreen_check()
            return
        desired = False if self._closing else self._fullscreen
        if actual != desired:
            self._native_fullscreen_pending = desired
            self.fullscreen() if desired else self.unfullscreen()
            self._queue_fullscreen_check()
        elif self._closing:
            self._finish_close(native_ready=True)

    def _queue_fullscreen_check(self):
        if self._fullscreen_source is not None:
            return
        def advance():
            self._fullscreen_source = None
            self._advance_macos_fullscreen()
            return GLib.SOURCE_REMOVE
        self._fullscreen_source = GLib.timeout_add(50, advance)

    def _on_key(self, _controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_F11 and self.role == "client":
            self.set_fullscreen(not self._fullscreen)
            return True
        if keyval == Gdk.KEY_Escape and self._fullscreen:
            self.set_fullscreen(False)
            return True
        return False

    def _on_close(self, _window):
        self._closing = True
        self._pending_metrics_target = None
        self._update_web_application()
        if self.health_session:
            self.health_session.stop()
        if self.metrics_session:
            self.metrics_session.stop()
        if self.session and self.session.snapshot()["running"]:
            self.stop_client()
            return True
        self._finish_close()
        return True

    def _finish_close(self, *, native_ready=False):
        if self._destroyed:
            return
        if sys.platform == "darwin" and not native_ready:
            self._advance_macos_fullscreen()
            return
        if self._stopping or self.session and self.session.snapshot()["running"]:
            return
        self._destroyed = True
        self._stop_portal()
        if self._fullscreen_source is not None:
            GLib.source_remove(self._fullscreen_source)
            self._fullscreen_source = None
        if self.settings_window is not None:
            self.settings_window.destroy()
            self.settings_window = None
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = None
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.remove_provider_for_display(display, self.css_provider)
        settings = Gtk.Settings.get_default()
        if settings is not None and self._gtk_watch is not None:
            settings.disconnect(self._gtk_watch)
            self._gtk_watch = None
        # Leave GTK's own preference as this window found it.
        self._follow_gtk()
        self.set_focus(None)
        self.destroy()


class DesktopApplication(Gtk.Application):
    def __init__(self, role, binary, arguments, health_url=None, health_ca=None, theme=None):
        super().__init__(application_id="org.entropyservice.Desktop", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.role, self.binary, self.arguments = role, binary, list(arguments)
        self.health_url, self.health_ca, self.theme = health_url, health_ca, theme
        self.window = None

    def do_activate(self):
        first_show = self.window is None
        if first_show:
            # The window owns its style provider and removes it again on close.
            self.window = DesktopWindow(self, self.role, self.binary, self.arguments, self.health_url,
                                        self.health_ca, self.theme)
        self.window.present()
        if first_show:
            # Ask once on the mapped window. Before mapping, GTK can store
            # the state as "maximized" even on an X11 display with no window
            # manager to handle restoring it.
            self.window.maximize()

    def stop_owned_resources(self):
        """Finish owned work even if a signal has already stopped the GTK loop."""
        window = self.window
        if window is None:
            return
        window._closing = True
        window._pending_metrics_target = None
        try:
            if window.health_session:
                window.health_session.stop()
            if window.metrics_session:
                window.metrics_session.stop()
        finally:
            try:
                if window.session:
                    # Closing the event loop does not emit close-request. Join
                    # the existing bounded stop/drain path synchronously here;
                    # an idle callback cannot finish after run() has returned.
                    window.session.stop()
            finally:
                window._finish_close()
                window._inspection_thread.join(timeout=4)


def run(role, binary, arguments, health_url=None, health_ca=None, theme=None):
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        print("No graphical display is available. Launch entropy-gui from a desktop session.", file=sys.stderr)
        return 2
    application = DesktopApplication(role, binary, arguments, health_url, health_ca, theme)
    interrupted = False
    quit_source = None
    previous_handlers = {}

    def quit_after_interrupt():
        nonlocal quit_source
        quit_source = None
        if application.window is not None:
            application.window.close()
        else:
            application.quit()
        return GLib.SOURCE_REMOVE

    def interrupt(_signum, _frame):
        nonlocal interrupted, quit_source
        interrupted = True
        if quit_source is None:
            # Defer into GTK, including a signal arriving just before run().
            # PyGObject's default fallback re-raises KeyboardInterrupt after
            # quitting, without closing the owned client window first.
            quit_source = GLib.idle_add(quit_after_interrupt)

    try:
        signals = [signal.SIGINT]
        if sys.platform == "win32":
            signals.append(signal.SIGBREAK)
        for signum in signals:
            previous_handlers[signum] = signal.signal(signum, interrupt)
        try:
            result = application.run([])
        except KeyboardInterrupt:
            # Also cover an interrupt delivered by an embedding GI fallback.
            interrupted, result = True, 130
    finally:
        try:
            application.stop_owned_resources()
        finally:
            if quit_source is not None:
                GLib.source_remove(quit_source)
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
    return 130 if interrupted else result
