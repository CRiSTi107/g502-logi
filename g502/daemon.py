"""Background service: reads the G502's buttons and carries out the configured actions."""
import errno
import json
import os
import queue
import signal
import subprocess
import threading
import time
import traceback
from collections import Counter

import dbus
import dbus.mainloop.glib
import dbus.service
import evdev
from evdev import ecodes
from gi.repository import GLib

from . import config as cfg
from .engine import Engine
from .hidpp import PRODUCT, VENDOR, Hidpp, HidppError
from .onboard import KEYCODES, Onboard
from .text import Typist

NAME = "io.github.G502Manager"
KWIN_PLUGIN = "g502-manager-tracker"
LEARN_SECONDS = 3


def log(*args):
    print(*args, flush=True)


class Timers:
    def later(self, ms, callback):
        def fire():
            callback()
            return False
        return GLib.timeout_add(ms, fire)

    def cancel(self, handle):
        GLib.source_remove(handle)


class WriteOnlyUInput(evdev.UInput):
    """evdev waits 2 s trying to open the new device for reading, which we may not and need not do."""

    def _find_device(self, *_args):
        return None


class VirtualOutput:
    """A virtual keyboard and a virtual mouse. Counts presses so two buttons can share a key."""

    def __init__(self):
        e = ecodes
        keys = [c for c in e.KEY if 0 < c < 248]
        self.keyboard = WriteOnlyUInput({e.EV_KEY: keys}, name="G502 Manager Keyboard", vendor=VENDOR, product=1)
        self.pointer = WriteOnlyUInput({
            e.EV_KEY: list(range(e.BTN_LEFT, e.BTN_TASK + 1)),
            e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL, e.REL_HWHEEL, e.REL_WHEEL_HI_RES, e.REL_HWHEEL_HI_RES],
        }, name="G502 Manager Mouse", vendor=VENDOR, product=2)
        self.count = Counter()

    def _write(self, code, value):
        device = self.pointer if ecodes.BTN_LEFT <= code <= ecodes.BTN_TASK else self.keyboard
        device.write(ecodes.EV_KEY, code, value)
        device.syn()

    def key(self, code, down):
        if down:
            self.count[code] += 1
            if self.count[code] == 1:
                self._write(code, 1)
        elif self.count[code] > 0:
            self.count[code] -= 1
            if self.count[code] == 0:
                self._write(code, 0)

    def wheel(self, direction):
        e = ecodes
        vertical = direction in ("up", "down")
        step = 1 if direction in ("up", "right") else -1
        self.pointer.write(e.EV_REL, e.REL_WHEEL if vertical else e.REL_HWHEEL, step)
        self.pointer.write(e.EV_REL, e.REL_WHEEL_HI_RES if vertical else e.REL_HWHEEL_HI_RES, step * 120)
        self.pointer.syn()

    def release_all(self):
        for code in [c for c, n in self.count.items() if n]:
            self._write(code, 0)
        self.count.clear()


class MouseSettings:
    """Sends DPI and lighting from a separate thread, so buttons never wait for the mouse."""

    def __init__(self):
        self.hidpp, self.lock = None, threading.Lock()
        self.wanted, self.wake = {}, queue.Queue()
        threading.Thread(target=self._work, daemon=True).start()

    def attach(self, hidpp):
        with self.lock:
            self.hidpp = hidpp

    def detach(self):
        with self.lock:
            if self.hidpp:
                self.hidpp.close()
            self.hidpp = None

    def set_dpi(self, value):
        self._want("dpi", value)

    def set_lighting(self, lighting):
        self._want("lighting", lighting)

    def _want(self, key, value):
        self.wanted[key] = value
        self.wake.put(key)

    def _work(self):
        while True:
            key = self.wake.get()
            value = self.wanted.pop(key, None)      # None: a newer request already covered it
            with self.lock:
                if value is None or not self.hidpp:
                    continue
                try:
                    if key == "dpi":
                        self.hidpp.set_dpi(value)
                    else:
                        for zone, light in enumerate((value["primary"], value["logo"])):
                            self.hidpp.set_light(zone, light["mode"], light["color"],
                                                 light["period"], light["brightness"])
                except (OSError, HidppError) as error:
                    log(f"Could not set {key}: {error}")


class Service(dbus.service.Object):
    def __init__(self, loop):
        self.loop = loop
        self.bus = dbus.SessionBus()
        self.bus_name = dbus.service.BusName(NAME, self.bus, do_not_queue=True)
        super().__init__(self.bus, "/")
        self.device = self.watch = None
        self.error, self.windows, self.learn_until = "", {}, 0
        self.output, self.mouse = VirtualOutput(), MouseSettings()
        self.engine = Engine(self.output, self.mouse, Timers(), Typist(self._layout_index).keys,
                             self._run_command, self._show_osd)
        self.config_error = ""
        self._load_config()
        self._connect()
        GLib.timeout_add_seconds(2, self._keep_connected)
        self.bus.watch_name_owner("org.kde.KWin", self._kwin_owner)
        dbus.SystemBus().add_signal_receiver(self._sleep, "PrepareForSleep", "org.freedesktop.login1.Manager")

    # --- mouse ------------------------------------------------------------------
    def _find_buttons_device(self):
        for path in evdev.list_devices():
            try:
                device = evdev.InputDevice(path)
            except OSError:
                continue
            keys = device.capabilities().get(ecodes.EV_KEY, [])
            if (device.info.vendor, device.info.product) == (VENDOR, PRODUCT) and ecodes.KEY_F13 in keys:
                return device
            device.close()
        return None

    def _connect(self):
        device = hidpp = None
        try:
            device = self._find_buttons_device()
            if not device:
                raise HidppError("G502 not found. Is it plugged in, and has setup-root.sh been run?")
            device.grab()
            hidpp = Hidpp()
            Onboard(hidpp).activate(self.engine.config["report_rate"])
            hidpp.control_lighting(True)
        except (OSError, HidppError) as error:
            for opened in (device, hidpp):
                if opened:
                    opened.close()
            self._set_error(str(error))
            return
        self.device = device
        self.mouse.attach(hidpp)
        self.watch = GLib.io_add_watch(device.fd, GLib.PRIORITY_HIGH, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR,
                                       self._readable)
        self.engine.apply_hardware()
        self._set_error("")
        log("G502 connected")

    def _disconnect(self):
        if not self.device:
            return
        self.engine.stop_all()
        if self.watch:
            GLib.source_remove(self.watch)
        self.watch = None
        self.mouse.detach()
        try:
            self.device.close()
        except OSError:
            pass
        self.device = None

    def _keep_connected(self):
        if not self.device:
            self._connect()
        return True

    def _readable(self, _fd, condition):
        try:
            for event in self.device.read():
                if event.type == ecodes.EV_KEY and event.code in KEYCODES and event.value in (0, 1):
                    self._button(KEYCODES[event.code], event.value == 1)
        except BlockingIOError:
            pass
        except OSError as error:
            if error.errno != errno.ENODEV:
                log("Reading the mouse failed:", error)
            self.watch = None               # returning False removes it
            self._disconnect()
            self._set_error("G502 disconnected")
            return False
        return True

    def _button(self, button, down):
        try:
            if not down:
                self.engine.release(button)
            elif time.monotonic() < self.learn_until:
                self.ButtonPressed(button)
            else:
                self.engine.press(button)
        except Exception:                   # one bad action must not take the mouse buttons down
            traceback.print_exc()

    def _sleep(self, going_to_sleep):
        # Some computers cut USB power while asleep, which resets the mouse.
        if going_to_sleep:
            self._disconnect()

    # --- helpers for the engine ------------------------------------------------------
    def _run_command(self, command):
        # Its own systemd unit, so programs survive a restart of this service.
        try:
            subprocess.Popen(["systemd-run", "--user", "--collect", "--quiet", "--", "/bin/sh", "-c", command],
                             stdin=subprocess.DEVNULL)
        except OSError as error:
            log("Could not run command:", error)

    def _show_osd(self, kind, text):
        self.StateChanged()
        if self.engine.config["show_osd"]:
            self._call_async("org.kde.plasmashell", "/org/kde/osdService", "org.kde.osdService", "showText",
                             "input-mouse", text)

    def _call_async(self, name, path, interface, method, *args):
        try:
            dbus.Interface(self.bus.get_object(name, path, introspect=False), interface).get_dbus_method(method)(
                *args, reply_handler=lambda *_: None, error_handler=lambda e: log(f"{method}: {e}"))
        except dbus.DBusException as error:
            log(f"{method}: {error}")

    def _layout_index(self):
        try:
            layouts = self.bus.get_object("org.kde.keyboard", "/Layouts", introspect=False)
            return int(layouts.getLayout(dbus_interface="org.kde.KeyboardLayouts", timeout=0.3))
        except (dbus.DBusException, ValueError):
            return 0

    # --- KWin ------------------------------------------------------------------------
    def _kwin(self):
        return dbus.Interface(self.bus.get_object("org.kde.KWin", "/Scripting", introspect=False),
                              "org.kde.kwin.Scripting")

    def _kwin_owner(self, owner):
        if owner:
            GLib.timeout_add(500, self._load_tracker)

    def _load_tracker(self):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kwin_tracker.js")
        try:
            kwin = self._kwin()
            kwin.unloadScript(KWIN_PLUGIN)
            number = int(kwin.loadScript(script, KWIN_PLUGIN, signature="ss"))
            self._call_async("org.kde.KWin", f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")
        except dbus.DBusException as error:
            log("Per-app profiles are unavailable:", error)
        return False

    # --- state and D-Bus interface ------------------------------------------------------
    def _set_error(self, message):
        if message != self.error:
            self.error = message
            if message:
                log(message)
            self.StateChanged()

    def _load_config(self):
        try:
            config, self.config_error = cfg.load(), ""
        except (OSError, ValueError) as error:
            self.config_error = f"The settings file could not be read: {error}"
            log(self.config_error)
            config = self.engine.config or cfg.default_config()
        old_rate = self.engine.config["report_rate"] if self.engine.config else None
        self.engine.load(config)
        return old_rate is not None and old_rate != config["report_rate"]

    @dbus.service.method(NAME, in_signature="ss")
    def WindowActivated(self, window_class, caption):
        self.WindowSeen(window_class, caption)
        self.engine.set_window(str(window_class))
        self.StateChanged()

    @dbus.service.method(NAME, in_signature="ss")
    def WindowSeen(self, window_class, caption):
        if window_class:
            self.windows[str(window_class).lower()] = str(caption)

    @dbus.service.method(NAME)
    def Reload(self):
        if self._load_config():             # the polling rate lives on the mouse itself
            self._disconnect()
            self._connect()
        self.StateChanged()

    @dbus.service.method(NAME, in_signature="s")
    def ActivateProfile(self, profile_id):
        self.engine.set_profile(str(profile_id))
        self.StateChanged()

    @dbus.service.method(NAME)
    def Learn(self):
        """For a few seconds, report button presses instead of acting on them."""
        self.learn_until = time.monotonic() + LEARN_SECONDS

    @dbus.service.method(NAME)
    def StopLearning(self):
        self.learn_until = 0

    @dbus.service.method(NAME, out_signature="s")
    def GetState(self):
        return json.dumps({"connected": self.device is not None, "error": self.config_error or self.error,
                           "profile": self.engine.profile["id"], "dpi": self.engine.current_dpi(),
                           "window": self.engine.window, "windows": self.windows})

    @dbus.service.signal(NAME)
    def StateChanged(self):
        pass

    @dbus.service.signal(NAME, signature="s")
    def ButtonPressed(self, button):
        pass

    def quit(self):
        self._disconnect()
        try:
            self._kwin().unloadScript(KWIN_PLUGIN)
        except dbus.DBusException:
            pass
        self.loop.quit()
        return False


def restore():
    """Give the mouse back to its own onboard setup. Also run by systemd after a crash."""
    try:
        mouse = Hidpp()
        try:
            mouse.control_lighting(False)
            Onboard(mouse).release()
        finally:
            mouse.close()
    except (OSError, HidppError) as error:
        log("Could not restore the onboard profile:", error)


def undo():
    """Undo the change to the mouse's onboard memory. Used when uninstalling."""
    try:
        mouse = Hidpp()
        try:
            print(f"Slot {Onboard(mouse).undo()} of the mouse is back to how it was.")
        finally:
            mouse.close()
    except (OSError, HidppError) as error:
        raise SystemExit(f"Could not undo the onboard change: {error}")


def main():
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    loop = GLib.MainLoop()
    try:
        service = Service(loop)
    except dbus.exceptions.NameExistsException:
        raise SystemExit("The G502 service is already running.")
    for number in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, number, service.quit)
    try:
        loop.run()
    finally:
        restore()
