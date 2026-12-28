"""Prepare the spare onboard slot through ratbagd.

In our slot the nine remappable buttons send F13..F21 from the mouse's own
keyboard interface. The service grabs only that interface, so movement and
left/right click never pass through software. Slots 2 and 3 are never written.
"""
import dbus

from .hidpp import Hidpp

BUS = "org.freedesktop.ratbag1"
ROOT = "/org/freedesktop/ratbag1"
OUR_INDEX = 0                       # ratbagd counts from 0 ...
OUR_SLOT = OUR_INDEX + 1            # ... the mouse itself counts from 1
KEY_F13 = 183                       # KEY_F13..KEY_F24 are consecutive
ACTION_KEY = 3

# onboard button index -> id used in the configuration
BUTTONS = {2: "middle", 3: "back", 4: "forward", 5: "sniper", 6: "dpi_down",
           7: "dpi_up", 8: "g9", 9: "tilt_right", 10: "tilt_left"}
KEYCODES = {KEY_F13 + n: name for n, name in enumerate(BUTTONS.values())}


class OnboardError(Exception):
    pass


class Ratbag:
    def __init__(self):
        self.bus = dbus.SystemBus()
        for path in self.get(ROOT, "Manager", "Devices"):
            if str(self.get(path, "Device", "Model")).startswith("usb:046d:c332"):
                self.device = path
                break
        else:
            raise OnboardError("ratbagd does not see the G502")
        self.profile = self.get(self.device, "Device", "Profiles")[OUR_INDEX]

    def _props(self, path):
        return dbus.Interface(self.bus.get_object(BUS, path), dbus.PROPERTIES_IFACE)

    def get(self, path, iface, name):
        return self._props(path).Get(f"{BUS}.{iface}", name)

    def set(self, path, iface, name, value):
        self._props(path).Set(f"{BUS}.{iface}", name, value)

    def is_prepared(self, report_rate):
        if self.get(self.profile, "Profile", "Disabled"):
            return False
        if int(self.get(self.profile, "Profile", "ReportRate")) != report_rate:
            return False
        paths = self.get(self.profile, "Profile", "Buttons")
        for keycode, index in zip(KEYCODES, BUTTONS):
            kind, value = self.get(paths[index], "Button", "Mapping")
            if int(kind) != ACTION_KEY or int(value) != keycode:
                return False
        return True

    def prepare(self, report_rate):
        """Write our slot, only if needed. Returns True if flash was written."""
        if self.is_prepared(report_rate):
            return False
        self.set(self.profile, "Profile", "Disabled", dbus.Boolean(False))
        self.set(self.profile, "Profile", "ReportRate", dbus.UInt32(report_rate))
        paths = self.get(self.profile, "Profile", "Buttons")
        for keycode, index in zip(KEYCODES, BUTTONS):
            mapping = dbus.Struct((dbus.UInt32(ACTION_KEY), dbus.UInt32(keycode, variant_level=1)),
                                  signature="uv")
            self.set(paths[index], "Button", "Mapping", mapping)
        dev = dbus.Interface(self.bus.get_object(BUS, self.device), f"{BUS}.Device")
        status = int(dev.Commit())
        if status:
            raise OnboardError(f"writing the mouse failed (code {status})")
        return True


def restore_slot(slot):
    """Go back to the slot that was active before the service started."""
    mouse = Hidpp()
    try:
        mouse.set_slot(slot)
    finally:
        mouse.close()
