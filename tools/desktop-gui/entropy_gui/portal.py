"""Follow a running Linux settings portal on GTK versions before 4.20."""
from gi.repository import Gio, GLib


NAME = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
INTERFACE = "org.freedesktop.portal.Settings"
NAMESPACE = "org.freedesktop.appearance"
KEY = "color-scheme"


def _dark(value):
    # Settings.Read wraps the uint32 twice. ReadOne and SettingChanged wrap it once.
    value = value.get_variant()
    if value.get_type_string() == "v":
        value = value.get_variant()
    if value.get_type_string() == "u":
        return {1: True, 2: False}.get(value.get_uint32())
    return None


class PortalPreference:
    """Watch only the current name owner. Missing or slow portals leave GTK in charge."""

    def __init__(self, bus, changed):
        self.dark = None
        self._bus = bus
        self._changed = changed
        self._pending = None
        self._subscription = None
        self._watch = Gio.bus_watch_name_on_connection(
            bus, NAME, Gio.BusNameWatcherFlags.NONE, self._appeared, self._vanished)

    def _set(self, dark):
        if self.dark != dark:
            self.dark = dark
            self._changed()

    def _appeared(self, bus, _name, owner):
        self._subscription = bus.signal_subscribe(
            owner, INTERFACE, "SettingChanged", PATH, NAMESPACE, Gio.DBusSignalFlags.NONE, self._signal)
        self._read(owner, "ReadOne")

    def _read(self, owner, method):
        self._pending = Gio.Cancellable()
        self._bus.call(owner, PATH, INTERFACE, method, GLib.Variant("(ss)", (NAMESPACE, KEY)),
                       GLib.VariantType.new("(v)"), Gio.DBusCallFlags.NO_AUTO_START, 500,
                       self._pending, self._reply, (owner, method, self._pending))

    def _reply(self, bus, result, request):
        owner, method, pending = request
        if pending is not self._pending:
            return
        self._pending = None
        try:
            reply = bus.call_finish(result)
        except GLib.Error as error:
            if method == "ReadOne" and error.matches(Gio.dbus_error_quark(), Gio.DBusError.UNKNOWN_METHOD):
                self._read(owner, "Read")  # Version 1 of the Settings portal.
            return
        self._set(_dark(reply.get_child_value(0)))

    def _signal(self, _bus, _sender, _path, _interface, _signal, params, *_data):
        if params.get_type_string() != "(ssv)" or params[0] != NAMESPACE or params[1] != KEY:
            return
        # A late initial reply must never replace a more recent signal.
        self._cancel_read()
        self._set(_dark(params.get_child_value(2)))

    def _cancel_read(self):
        if self._pending is not None:
            self._pending.cancel()
            self._pending = None

    def _disconnect(self):
        self._cancel_read()
        if self._subscription is not None:
            self._bus.signal_unsubscribe(self._subscription)
            self._subscription = None

    def _vanished(self, _bus, _name):
        self._disconnect()
        self._set(None)

    def close(self):
        Gio.bus_unwatch_name(self._watch)
        self._disconnect()
