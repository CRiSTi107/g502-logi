"""Minimal HID++ 2.0 client for the wired G502 (046d:c332).

Used for changes that must be instant and must not wear the mouse's flash
memory: current DPI, current lighting, and switching onboard profile slot.
"""
import glob
import os
import select
import time

VENDOR, PRODUCT = 0x046D, 0xC332
DEVICE_INDEX = 0xFF          # wired devices always answer on 0xFF
SOFTWARE_ID = 0x0B           # tags our requests so we can ignore replies meant for ratbagd
LONG_REPORT, LONG_LEN = 0x11, 20

F_ADJUSTABLE_DPI = 0x2201
F_COLOR_LED = 0x8070
F_REPORT_RATE = 0x8060
F_ONBOARD_PROFILES = 0x8100


class HidppError(Exception):
    pass


def find_hidraw():
    """Return the hidraw node that speaks HID++ (the one with long reports)."""
    want = f"{VENDOR:08X}:{PRODUCT:08X}"
    for path in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(f"{path}/device/uevent") as f:
                if want not in f.read().upper():
                    continue
            with open(f"{path}/device/report_descriptor", "rb") as f:
                descriptor = f.read()
        except OSError:
            continue
        if bytes([0x85, LONG_REPORT]) in descriptor:
            return "/dev/" + os.path.basename(path)
    return None


class Hidpp:
    def __init__(self, path=None):
        self.path = path or find_hidraw()
        if not self.path:
            raise HidppError("G502 not found")
        self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        self._features = {}

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def _request(self, index, function, params=b"", timeout=1.0):
        while select.select([self.fd], [], [], 0)[0]:      # drop stale input
            os.read(self.fd, 64)
        address = (function << 4) | SOFTWARE_ID
        message = bytes([LONG_REPORT, DEVICE_INDEX, index, address]) + bytes(params)
        os.write(self.fd, message.ljust(LONG_LEN, b"\0"))
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            if not select.select([self.fd], [], [], left)[0]:
                break
            reply = os.read(self.fd, 64)
            if len(reply) < 5 or reply[0] not in (0x10, 0x11):
                continue
            if reply[2] == index and reply[3] == address:
                return reply[4:]
            if reply[2] in (0xFF, 0x8F) and reply[3] == index and reply[4] == address:
                raise HidppError(f"mouse refused request {index:#x}/{function}: error {reply[5]}")
        raise HidppError("mouse did not answer")

    def feature(self, feature_id):
        if feature_id not in self._features:
            reply = self._request(0x00, 0, feature_id.to_bytes(2, "big"))
            if reply[0] == 0:
                raise HidppError(f"feature {feature_id:#06x} not supported")
            self._features[feature_id] = reply[0]
        return self._features[feature_id]

    def call(self, feature_id, function, params=b""):
        return self._request(self.feature(feature_id), function, params)

    # --- DPI -------------------------------------------------------------
    def get_dpi(self):
        return int.from_bytes(self.call(F_ADJUSTABLE_DPI, 2, [0])[1:3], "big")

    def set_dpi(self, dpi):
        self.call(F_ADJUSTABLE_DPI, 3, bytes([0]) + int(dpi).to_bytes(2, "big"))

    # --- Onboard profile slots (1-based on the wire) ------------------------
    def get_onboard_mode(self):
        return self.call(F_ONBOARD_PROFILES, 2)[0]          # 1 = onboard, 2 = host

    def get_slot(self):
        return int.from_bytes(self.call(F_ONBOARD_PROFILES, 4)[0:2], "big")

    def set_slot(self, slot):
        self.call(F_ONBOARD_PROFILES, 3, int(slot).to_bytes(2, "big"))

    # --- Lighting (temporary, never stored on the mouse) ----------------------
    def control_lighting(self, enabled):
        """Take the lights over from the onboard profile, or hand them back."""
        self.call(F_COLOR_LED, 8, [1, 1] if enabled else [0, 0])

    def set_light(self, zone, mode, color="#000000", period=5000, brightness=100):
        rgb = bytes.fromhex(color.lstrip("#"))
        if mode == "solid":
            # Solid has no brightness setting of its own, so scale the colour.
            effect, params = 1, bytes(c * brightness // 100 for c in rgb) + b"\x02"
        elif mode == "breathing":
            effect, params = 2, rgb + int(period).to_bytes(2, "big") + bytes([0, brightness])
        elif mode == "cycle":
            effect, params = 3, bytes(5) + int(period).to_bytes(2, "big") + bytes([brightness])
        else:
            effect, params = 0, b""
        self.call(F_COLOR_LED, 3, bytes([zone, effect]) + params.ljust(10, b"\0") + b"\0")
