#!/usr/bin/env python3
"""Native appearance checks used by the GTK suite.

The parent suite supplies real companion binaries. Like the controls module,
this file imports no GUI package at module load, so the core unittest discovery
can import it without GTK.
"""
from collections import deque
import os
from pathlib import Path
import sys
import tempfile
from unittest import mock

from test_desktop_gui_gtk import capture_window, close_window, wait_for


def _window(context, application_type, role, binary, arguments, identifier, **options):
    app = application_type(role, str(binary), arguments, **options)
    app.set_application_id("org.entropyservice.Desktop.TestAppearance" + identifier)
    assert app.register(None)
    app.activate()
    window = app.window
    wait_for(context, lambda: window.descriptor is not None and window.get_mapped(), role + " appearance window")
    return app, window


def _pump(context, seconds=.2):
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        time.sleep(.01)


def _pixel(surface, x, y):
    """Return (red, green, blue) from a Cairo RGB24/ARGB32 image surface."""
    import sys

    surface.flush()
    offset = int(y) * surface.get_stride() + int(x) * 4
    data = bytes(surface.get_data()[offset:offset + 4])
    return (data[2], data[1], data[0]) if sys.byteorder == "little" else (data[1], data[2], data[3])


def _palette_bytes(appearance, variant, name):
    return tuple(round(value * 255) for value in appearance.color(variant, name))


def _close(context, app, window):
    if window.get_visible():
        close_window(context, window)
    app.quit()


def _portal_appearance(context, window, editor):
    """The Linux suite runs under dbus-run-session. Never claim the real portal name."""
    from gi.repository import Gio, GLib
    from entropy_gui import portal

    bus = window.get_application().get_dbus_connection()
    assert bus is not None, "Run the Linux GTK suite under dbus-run-session"
    xml = f"""<node><interface name="{portal.INTERFACE}">
        <method name="ReadOne"><arg type="s" direction="in"/><arg type="s" direction="in"/>
        <arg type="v" direction="out"/></method></interface></node>"""
    reads = []

    def read(_bus, _sender, _path, _interface, method, params, invocation):
        assert method == "ReadOne" and params.unpack() == (portal.NAMESPACE, portal.KEY)
        reads.append(invocation)

    def expect(variant):
        wait_for(context, lambda: window._portal.dark is (variant == "dark") and
                 window.appearance_variant == variant, "portal " + variant)
        assert window.has_css_class("entropy-" + variant) and editor.has_css_class("entropy-" + variant)

    info = Gio.DBusNodeInfo.new_for_xml(xml)
    registration = bus.register_object(portal.PATH, info.interfaces[0], read, None, None)
    try:
        with mock.patch.object(portal, "NAME", "org.entropyservice.Desktop.TestPortal"):
            window.apply_appearance("system")
            assert window.system_dark == window.system_is_dark()
            owner = Gio.bus_own_name_on_connection(bus, portal.NAME, Gio.BusNameOwnerFlags.NONE, None, None)
            try:
                for value, variant in ((1, "dark"), (2, "light")):
                    wait_for(context, lambda: reads, "portal read")
                    # The already-mapped window can process events before the portal replies.
                    assert window.get_mapped()
                    reads.pop().return_value(GLib.Variant("(v)", (GLib.Variant("u", value),)))
                    expect(variant)
                    if value == 1:
                        window.apply_appearance("light")
                        assert window._portal is None
                        window.apply_appearance("system")
                changed = GLib.Variant("(ssv)", (portal.NAMESPACE, portal.KEY, GLib.Variant("u", 1)))
                bus.emit_signal(None, portal.PATH, portal.INTERFACE, "SettingChanged", changed)
                expect("dark")
            finally:
                Gio.bus_unown_name(owner)
            wait_for(context, lambda: window._portal.dark is None, "portal disappearance")
            assert window.system_dark == window.system_is_dark()
    finally:
        bus.unregister_object(registration)


def _modes_restyle_and_persist(context, application_type, server_binary, config, artifacts):
    import cairo
    from gi.repository import Gtk
    from entropy_gui import app as desktop, appearance

    settings = Gtk.Settings.get_default()
    before = desktop.DesktopWindow.gtk_preference()
    saved = Path(config) / appearance.FILE_NAME
    app, window = _window(context, application_type, "server", server_binary,
                          ["-http=127.0.0.1:1", "-enable-https=false"], "Modes")
    screenshots = {}
    try:
        assert window.appearance_mode == "dark" and window.appearance_variant == "dark"
        assert window.css_errors == [], window.css_errors
        assert window.has_css_class("entropy-themed") and window.has_css_class("entropy-dark")
        # Unstyled GTK parts follow an explicit choice through GTK's own setting.
        assert window.system_is_dark() is True
        # Opening a window never writes; only an explicit choice is saved.
        assert not saved.exists()
        assert window.appearance_choice.get_selected() == appearance.MODES.index("dark")
        assert window.process_state_label.has_css_class("state-pill")
        assert window.health_labels["state"].has_css_class("state-pill")
        assert all(check.has_css_class("gui-readonly") for check in window.feature_checks.values())
        screenshots["server_dark"] = capture_window(context, window, artifacts / "appearance-server-dark.png")

        window.options_button.emit("clicked")
        wait_for(context, lambda: window.settings_window is not None and window.settings_window.get_mapped(),
                 "themed options editor")
        editor = window.settings_window
        assert editor.has_css_class("entropy-themed") and editor.has_css_class("entropy-dark")
        title = editor.get_titlebar().get_title_widget()
        assert title.get_wrap() is False, "The Options title must stay on one line"
        screenshots["options_dark"] = capture_window(context, editor, artifacts / "appearance-options-dark.png")

        system_variant = "dark" if window.system_dark else "light"
        for mode, variant in (("light", "light"), ("system", system_variant), ("dark", "dark")):
            window.appearance_choice.set_selected(appearance.MODES.index(mode))
            _pump(context)
            other = "light" if variant == "dark" else "dark"
            assert window.appearance_mode == mode and window.appearance_variant == variant, mode
            assert window.css_errors == [], (mode, window.css_errors)
            for themed in (window, editor):
                assert themed.has_css_class("entropy-" + variant) and not themed.has_css_class("entropy-" + other), mode
            assert appearance.load_mode(config) == mode
            assert window.appearance_status == "Saved for this user account."
            assert window.appearance_status in window.appearance_choice.get_tooltip_text()
            assert window.system_is_dark() is (variant == "dark"), mode
            if mode == "system":
                assert desktop.DesktopWindow.gtk_preference() == before, "System must not override GTK"
                # System follows a change that GTK reports while the window is open.
                name = window._gtk_appearance_setting()
                for dark in (not window.system_dark, window.system_dark):
                    if name == desktop.GTK_COLOR_SCHEME:
                        value = Gtk.InterfaceColorScheme.DARK if dark else Gtk.InterfaceColorScheme.LIGHT
                    else:
                        value = dark
                    settings.set_property(name, value)
                    _pump(context)
                    followed = "dark" if dark else "light"
                    assert window.appearance_mode == "system" and window.appearance_variant == followed, followed
                    assert window.has_css_class("entropy-" + followed) and editor.has_css_class("entropy-" + followed)
                    assert window.css_errors == [], window.css_errors
                settings.reset_property(name)
                _pump(context)
                if sys.platform == "linux" and name == desktop.GTK_PREFER_DARK:
                    _portal_appearance(context, window, editor)
                assert window.appearance_variant == variant
                assert appearance.load_mode(config) == "system", "Following the desktop must not rewrite the choice"
            # Self-drawn widgets follow the palette, not a fixed color.
            surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 160, 32)
            window.metric_history["appearance_probe"] = deque((1.0, 2.0, 4.0), maxlen=60)
            window._draw_metric_history(cairo.Context(surface), 160, 32, "appearance_probe")
            del window.metric_history["appearance_probe"]
            marker = _pixel(surface, 156, 4)
            accent = _palette_bytes(appearance, variant, "accent")
            assert all(abs(left - right) <= 24 for left, right in zip(marker, accent)), (mode, marker, accent)
            assert _pixel(surface, 80, 2) == _palette_bytes(appearance, variant, "control"), mode
            if mode == "light":
                screenshots["options_light"] = capture_window(context, editor, artifacts / "appearance-options-light.png")
                screenshots["server_light"] = capture_window(context, window, artifacts / "appearance-server-light.png")
        editor.close()
        wait_for(context, lambda: window.settings_window is None, "options editor close")

        # A choice that cannot be saved still applies and says so in words.
        blocker = Path(config) / "blocker"
        blocker.write_text("a file where a directory is needed")
        with mock.patch.dict(os.environ, {appearance.CONFIG_ENV: str(blocker)}):
            window.appearance_choice.set_selected(appearance.MODES.index("light"))
            _pump(context)
        assert window.appearance_mode == "light" and window.has_css_class("entropy-light")
        assert "this session only" in window.appearance_status
        assert "this session only" in window.status_label.get_text()
        assert appearance.load_mode(config) == "dark", "The failed save must leave the earlier choice"
        # An explicit choice does not react to the desktop.
        name = window._gtk_appearance_setting()
        overridden = settings.get_property(name)
        settings.notify(name)
        _pump(context)
        assert window.appearance_variant == "light" and settings.get_property(name) == overridden
        close_window(context, window)
        assert desktop.DesktopWindow.gtk_preference() == before, "Closing must restore GTK's own preference"
    finally:
        _close(context, app, window)
    return screenshots


def _client_follows_saved_choice(context, application_type, client_binary, config, artifacts):
    import cairo
    from gi.repository import Gtk
    from entropy_gui import appearance

    settings = Gtk.Settings.get_default()
    animations = settings.get_property("gtk-enable-animations")
    assert appearance.save_mode("light", config)
    app, window = _window(context, application_type, "client", client_binary,
                          ["-url=http://127.0.0.1:1/v1/data/random", "-retries=0"], "Saved")
    result = {}
    try:
        assert window.appearance_mode == "light" and window.has_css_class("entropy-light")
        assert window.appearance_choice.get_selected() == appearance.MODES.index("light")
        assert window.css_errors == [], window.css_errors
        assert set(window.stat_cards) == set(window.stat_labels) == {"shannon", "threshold", "assessment", "throughput"}
        wait_for(context, lambda: all(card.get_width() > 0 for card in window.stat_cards.values()),
                 "allocated headline cards")
        widths = [card.get_width() for card in window.stat_cards.values()]
        # A row width that is not a multiple of four leaves one spare pixel.
        assert max(widths) - min(widths) <= 1, ("Headline cards must share one width", widths)
        # The empty plot and its hint come from the same palette, so the hint
        # stays readable in both appearances.
        assert window.placeholder.get_visible() and window.placeholder.has_css_class("gui-waterfall-placeholder")
        for mode in ("light", "dark"):
            window.apply_appearance(mode)
            surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 64, 32)
            window._draw_waterfall(None, cairo.Context(surface), 64, 32)
            assert _pixel(surface, 32, 16) == _palette_bytes(appearance, mode, "plot"), mode
            palette = appearance.PALETTES[mode]
            assert appearance.contrast_ratio(palette["muted"], palette["plot"]) >= 4.5, mode
        window.apply_appearance("light")
        # apply_appearance is a view change only; the saved choice is untouched.
        assert appearance.load_mode(config) == "light"
        hint = window.controls.get_last_child()
        assert hint.get_hexpand(), "The waterfall hint must take the free row width instead of wrapping"
        _pump(context)
        assert hint.get_height() < 2 * window.palette_dropdown.get_height(), "The waterfall hint wrapped"
        assert window.fullscreen_button.get_tooltip_text() == "Fullscreen waterfall (F11)"
        from entropy_gui.app import themed_icon_available
        # Never the broken-image glyph: the real icon, or a word.
        assert not themed_icon_available("entropy-service-no-such-icon")
        if themed_icon_available("view-fullscreen-symbolic"):
            assert window.fullscreen_button.get_icon_name() == "view-fullscreen-symbolic"
        else:
            assert window.fullscreen_button.get_label() == "Fullscreen"
        result["client_light"] = capture_window(context, window, artifacts / "appearance-client-light.png")

        card = window.stat_cards["assessment"]
        settings.set_property("gtk-enable-animations", True)
        window._pulse(card)
        assert card.has_css_class("flash")
        wait_for(context, lambda: not card.has_css_class("flash"), "pulse end", timeout=3)
        settings.set_property("gtk-enable-animations", False)
        window._pulse(card)
        assert not card.has_css_class("flash"), "Disabled GTK animations must turn the pulse off"

        # A failed start is shown as an error, and the next attempt clears it.
        settings.set_property("gtk-enable-animations", True)
        window.start_button.emit("clicked")
        wait_for(context, lambda: window.session is not None and not window.session.snapshot()["running"] and
                 window.status_label.get_text().startswith("Client error"), "refused connection status", timeout=15)
        assert window.status_label.has_css_class("status-warn")
        assert window.stat_labels["assessment"].get_text() == "WAIT"
        assert not card.has_css_class("flash"), "No verdict arrived, so nothing may flash"
        result["client_error"] = capture_window(context, window, artifacts / "appearance-client-error.png")
    finally:
        settings.set_property("gtk-enable-animations", animations)
        _close(context, app, window)
    return result


def _theme_option_is_for_one_run(context, application_type, client_binary, config, artifacts):
    from entropy_gui import app as desktop, appearance

    assert appearance.save_mode("light", config)
    with mock.patch.object(desktop, "themed_icon_available", return_value=False) as available:
        app, window = _window(context, application_type, "client", client_binary,
                              ["-url=http://127.0.0.1:1/v1/data/random"], "Option", theme="dark")
    try:
        assert window.appearance_mode == "dark" and window.has_css_class("entropy-dark")
        assert window.appearance_choice.get_selected() == appearance.MODES.index("dark")
        assert appearance.load_mode(config) == "light", "--theme must not replace the saved choice"
        # Without the themed icon the button falls back to a readable word.
        available.assert_called_once_with("view-fullscreen-symbolic")
        assert window.fullscreen_button.get_label() == "Fullscreen"
        assert window.fullscreen_button.get_icon_name() is None
        screenshot = capture_window(context, window, artifacts / "appearance-client-dark.png")
        close_window(context, window)
        assert appearance.load_mode(config) == "light"
    finally:
        _close(context, app, window)
    # An unknown word from any caller selects the default instead of failing.
    app, window = _window(context, application_type, "client", client_binary,
                          ["-url=http://127.0.0.1:1/v1/data/random"], "Invalid", theme="sepia")
    try:
        assert window.appearance_mode == "light", "An invalid override falls back to the saved choice"
    finally:
        _close(context, app, window)
    return screenshot


def appearance_and_cues(context, application_type, server_binary, client_binary, artifacts):
    """Dark, Light and System restyle both windows; the choice is one private word."""
    from entropy_gui import appearance

    with tempfile.TemporaryDirectory(prefix="entropy-gui-appearance-") as config, \
            mock.patch.dict(os.environ, {appearance.CONFIG_ENV: config}):
        screenshots = _modes_restyle_and_persist(context, application_type, server_binary, config, artifacts)
        screenshots.update(_client_follows_saved_choice(context, application_type, client_binary, config, artifacts))
        screenshots["client_dark"] = _theme_option_is_for_one_run(context, application_type, client_binary,
                                                                 config, artifacts)
        leftovers = sorted(path.name for path in Path(config).iterdir())
    assert leftovers == ["blocker", appearance.FILE_NAME], leftovers
    return {"modes": list(appearance.MODES), "default": appearance.DEFAULT_MODE, "saved_choice_reused": True,
            "theme_option_not_saved": True, "unwritable_choice_reported": True, "gtk_preference_restored": True,
            "pulse_respects_animations": True, "screenshots": screenshots}
