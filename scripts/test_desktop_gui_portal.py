"""Exercise Gio variants and callback ordering without GTK, a display or a bus."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/desktop-gui"))
try:
    from gi.repository import Gio, GLib
except ImportError:
    Gio = None


@unittest.skipIf(Gio is None, "PyGObject is only installed for native GUI checks")
class PortalTests(unittest.TestCase):
    def setUp(self):
        from entropy_gui import portal

        self.bus = mock.Mock()
        self.changed = mock.Mock()
        with mock.patch.object(Gio, "bus_watch_name_on_connection", return_value=17):
            self.preference = portal.PortalPreference(self.bus, self.changed)
        self.preference._appeared(self.bus, portal.NAME, ":1.5")

    def reply(self, value=None, error=None):
        callback, request = self.bus.call.call_args.args[-2:]
        self.bus.call_finish.side_effect = error
        if value is not None:
            self.bus.call_finish.return_value = GLib.Variant("(v)", (value,))
        callback(self.bus, None, request)

    def signal(self, value, key="color-scheme"):
        params = GLib.Variant("(ssv)", ("org.freedesktop.appearance", key, value))
        self.preference._signal(self.bus, None, None, None, None, params)

    def test_missing_method_uses_version_one_double_variant(self):
        self.assertEqual(self.bus.call.call_args.args[3], "ReadOne")
        self.reply(error=GLib.Error.new_literal(Gio.dbus_error_quark(), "unknown", Gio.DBusError.UNKNOWN_METHOD))
        self.assertEqual(self.bus.call.call_args.args[3], "Read")
        self.reply(GLib.Variant("v", GLib.Variant("u", 1)))
        self.assertIs(self.preference.dark, True)

    def test_timeout_and_unknown_values_leave_gtk_in_control(self):
        flags, timeout = self.bus.call.call_args.args[6:8]
        self.assertEqual(flags, Gio.DBusCallFlags.NO_AUTO_START)
        self.assertTrue(0 < timeout <= 500)
        self.reply(error=GLib.Error.new_literal(Gio.io_error_quark(), "timeout", Gio.IOErrorEnum.TIMED_OUT))
        self.bus.call.assert_called_once()
        self.changed.assert_not_called()
        for value in (GLib.Variant("u", 0), GLib.Variant("u", 99),
                      GLib.Variant("s", "dark"), GLib.Variant("b", True)):
            self.signal(GLib.Variant("u", 2))
            self.assertIs(self.preference.dark, False)
            self.signal(value)
            self.assertIsNone(self.preference.dark)

    def test_signal_supersedes_initial_reply(self):
        self.signal(GLib.Variant("u", 2), "contrast")
        self.changed.assert_not_called()
        self.signal(GLib.Variant("u", 1))
        self.reply(GLib.Variant("u", 2))
        self.assertIs(self.preference.dark, True)
        self.changed.assert_called_once_with()

    def test_close_releases_watches_and_ignores_pending_read(self):
        pending = self.bus.call.call_args.args[8]
        with mock.patch.object(Gio, "bus_unwatch_name") as unwatch:
            self.preference.close()
        self.assertTrue(pending.is_cancelled())
        unwatch.assert_called_once_with(17)
        self.bus.signal_unsubscribe.assert_called_once_with(self.bus.signal_subscribe.return_value)
        self.reply(GLib.Variant("u", 1))
        self.changed.assert_not_called()
