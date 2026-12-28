"""Dump every onboard setting ratbagd can read (read-only)."""
import dbus, json, sys
B = "org.freedesktop.ratbag1"
bus = dbus.SystemBus()
def plain(v):
    if isinstance(v, dbus.Boolean): return bool(v)
    if isinstance(v, (dbus.Array, dbus.Struct, tuple, list)): return [plain(x) for x in v]
    if isinstance(v, dbus.String): return str(v)
    if isinstance(v, int): return int(v)
    return str(v)
def props(path, iface):
    p = dbus.Interface(bus.get_object(B, path), "org.freedesktop.DBus.Properties")
    return {str(k): plain(v) for k, v in p.GetAll(f"{B}.{iface}").items()}
out = []
for dev in props("/org/freedesktop/ratbag1", "Manager")["Devices"]:
    d = props(dev, "Device")
    d["Profiles"] = [props(p, "Profile") for p in d["Profiles"]]
    for p in d["Profiles"]:
        p["Buttons"] = [props(x, "Button") for x in p["Buttons"]]
        p["Leds"] = [props(x, "Led") for x in p["Leds"]]
        p["Resolutions"] = [props(x, "Resolution") for x in p["Resolutions"]]
        for r in p["Resolutions"]: r.pop("Resolutions", None)
    out.append(d)
json.dump(out, sys.stdout, indent=1)
