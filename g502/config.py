"""Configuration format: defaults, validation, loading and saving."""
import copy
import json
import os
import re
import tempfile
import uuid

from evdev import ecodes

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "g502-manager")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

BUTTON_NAMES = {
    "middle": "Wheel click", "tilt_left": "Wheel tilt left", "tilt_right": "Wheel tilt right",
    "forward": "G5 · Forward", "back": "G4 · Back", "sniper": "G6 · Sniper (thumb)",
    "dpi_up": "G8 · DPI up", "dpi_down": "G7 · DPI down", "g9": "G9 · Behind the wheel",
}
ZONES = {"primary": "DPI lights", "logo": "Logo"}
LIGHT_MODES = ("off", "solid", "breathing", "cycle")
REPEAT_MODES = ("once", "hold", "toggle")
MOUSE_BUTTONS = {"left": "BTN_LEFT", "right": "BTN_RIGHT", "middle": "BTN_MIDDLE",
                 "back": "BTN_SIDE", "forward": "BTN_EXTRA"}
WHEEL_DIRECTIONS = ("up", "down", "left", "right")
DPI_OPS = ("up", "down", "cycle", "shift", "set")
REPORT_RATES = (125, 250, 500, 1000)
DPI_MIN, DPI_MAX, DPI_STEP, MAX_STAGES = 50, 12000, 50, 8


def new_id():
    return uuid.uuid4().hex[:8]


def code_of(name):
    """evdev number for a KEY_/BTN_ name, or None."""
    value = ecodes.ecodes.get(name) if isinstance(name, str) and name.startswith(("KEY_", "BTN_")) else None
    return value if isinstance(value, int) else None


def default_buttons():
    """The mouse's factory behaviour."""
    return {
        "middle": {"type": "mouse", "button": "middle"},
        "back": {"type": "mouse", "button": "back"},
        "forward": {"type": "mouse", "button": "forward"},
        "sniper": {"type": "dpi", "op": "shift"},
        "dpi_down": {"type": "dpi", "op": "down"},
        "dpi_up": {"type": "dpi", "op": "up"},
        "g9": {"type": "profile_cycle"},
        "tilt_left": {"type": "wheel", "direction": "left"},
        "tilt_right": {"type": "wheel", "direction": "right"},
    }


def new_profile(name, apps=()):
    light = {"mode": "cycle", "color": "#00a0ff", "period": 11000, "brightness": 100}
    return {
        "id": new_id(), "name": name, "apps": list(apps),
        "dpi": {"stages": [800, 1600, 3200], "default": 1, "shift": 400},
        "lighting": {zone: dict(light) for zone in ZONES},
        "buttons": default_buttons(),
        "gshift": {button: {"type": "inherit"} for button in BUTTON_NAMES},
    }


def default_config():
    # Taken from what was stored on this mouse: slot 2 (in use) and slot 3 (an older setup).
    current = new_profile("Default")
    current["dpi"] = {"stages": [200, 800, 1600], "default": 2, "shift": 200}
    older = new_profile("Copy / paste (from slot 3)")
    older["dpi"] = {"stages": [2400], "default": 0, "shift": 800}
    for light in older["lighting"].values():
        light["period"] = 3000
    older["buttons"].update(
        sniper={"type": "gshift"},
        dpi_down={"type": "keys", "keys": ["KEY_LEFTCTRL", "KEY_C"]},
        dpi_up={"type": "keys", "keys": ["KEY_LEFTCTRL", "KEY_V"]})
    return {"version": 1, "report_rate": 1000, "show_osd": True,
            "default_profile": current["id"], "profiles": [current, older], "macros": []}


def _int(value, low, high, fallback):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    return max(low, min(high, int(value)))


def _dpi(value, fallback):
    return round(_int(value, DPI_MIN, DPI_MAX, fallback) / DPI_STEP) * DPI_STEP


def _action(raw, fallback, shifted):
    kind = raw.get("type") if isinstance(raw, dict) else None
    if kind in ("none", "gshift", "profile_cycle"):
        return {"type": kind}
    if kind == "inherit" and shifted:
        return {"type": kind}
    if kind == "mouse" and raw.get("button") in (*MOUSE_BUTTONS, "double"):
        return {"type": kind, "button": raw["button"]}
    if kind == "wheel" and raw.get("direction") in WHEEL_DIRECTIONS:
        return {"type": kind, "direction": raw["direction"]}
    if kind == "keys" and isinstance(raw.get("keys"), list):
        return {"type": kind, "keys": [k for k in raw["keys"] if code_of(k) is not None]}
    if kind == "macro":
        return {"type": kind, "macro": str(raw.get("macro", ""))}
    if kind == "text":
        return {"type": kind, "text": str(raw.get("text", ""))}
    if kind == "command":
        return {"type": kind, "command": str(raw.get("command", ""))}
    if kind == "dpi" and raw.get("op") in DPI_OPS:
        action = {"type": kind, "op": raw["op"]}
        if raw["op"] == "set":
            action["value"] = _dpi(raw.get("value"), 800)
        return action
    return copy.deepcopy(fallback)


def _step(raw):
    do = raw.get("do") if isinstance(raw, dict) else None
    if do in ("down", "up", "tap") and code_of(raw.get("code")) is not None:
        return {"do": do, "code": raw["code"]}
    if do == "delay":
        return {"do": do, "ms": _int(raw.get("ms"), 0, 600000, 50)}
    if do == "text":
        return {"do": do, "text": str(raw.get("text", ""))}
    if do == "wheel" and raw.get("direction") in WHEEL_DIRECTIONS:
        return {"do": do, "direction": raw["direction"]}
    return None


def _profile(raw):
    base = new_profile(str(raw.get("name") or "Profile"))
    base["id"] = str(raw.get("id") or base["id"])
    apps = raw.get("apps") if isinstance(raw.get("apps"), list) else []
    base["apps"] = list(dict.fromkeys(str(a).strip().lower() for a in apps if str(a).strip()))
    dpi = raw.get("dpi") if isinstance(raw.get("dpi"), dict) else {}
    stages = dpi.get("stages") if isinstance(dpi.get("stages"), list) else []
    stages = [_dpi(s, 800) for s in stages][:MAX_STAGES] or base["dpi"]["stages"]
    base["dpi"] = {"stages": stages, "default": _int(dpi.get("default"), 0, len(stages) - 1, 0),
                   "shift": _dpi(dpi.get("shift"), 400)}
    lighting = raw.get("lighting") if isinstance(raw.get("lighting"), dict) else {}
    for zone, light in base["lighting"].items():
        given = lighting.get(zone) if isinstance(lighting.get(zone), dict) else {}
        if given.get("mode") in LIGHT_MODES:
            light["mode"] = given["mode"]
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(given.get("color", ""))):
            light["color"] = given["color"].lower()
        light["period"] = _int(given.get("period"), 1000, 20000, light["period"])
        light["brightness"] = _int(given.get("brightness"), 1, 100, light["brightness"])
    for layer in ("buttons", "gshift"):
        given = raw.get(layer) if isinstance(raw.get(layer), dict) else {}
        base[layer] = {b: _action(given.get(b), base[layer][b], layer == "gshift") for b in BUTTON_NAMES}
    return base


def normalize(raw):
    """Return a complete, valid configuration whatever `raw` contains."""
    if not isinstance(raw, dict):
        return default_config()
    profiles = raw.get("profiles") if isinstance(raw.get("profiles"), list) else []
    profiles = [_profile(p) for p in profiles if isinstance(p, dict)] or [new_profile("Default")]
    macros = []
    for m in raw.get("macros") if isinstance(raw.get("macros"), list) else []:
        if isinstance(m, dict):
            steps = m.get("steps") if isinstance(m.get("steps"), list) else []
            macros.append({"id": str(m.get("id") or new_id()), "name": str(m.get("name") or "Macro"),
                           "repeat": m.get("repeat") if m.get("repeat") in REPEAT_MODES else "once",
                           "step_delay": _int(m.get("step_delay"), 0, 10000, 20),
                           "steps": [s for s in map(_step, steps) if s]})
    ids = [p["id"] for p in profiles]
    default = raw.get("default_profile")
    return {"version": 1,
            "report_rate": raw.get("report_rate") if raw.get("report_rate") in REPORT_RATES else 1000,
            "show_osd": bool(raw.get("show_osd", True)),
            "default_profile": default if default in ids else ids[0],
            "profiles": profiles, "macros": macros}


def load(path=CONFIG_PATH):
    """Load the configuration, creating it on first use. A damaged file raises ValueError."""
    try:
        with open(path, encoding="utf-8") as f:
            return normalize(json.load(f))
    except FileNotFoundError:
        config = default_config()
        save(config, path)          # so the service and the window agree on the generated ids
        return config


def save(config, path=CONFIG_PATH):
    """Write atomically so a crash can never leave half a file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".config-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(normalize(config), f, indent=2, ensure_ascii=False)
        os.replace(temp, path)
    except BaseException:
        os.unlink(temp)
        raise
