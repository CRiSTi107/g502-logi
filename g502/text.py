"""Find which keys type a character in the user's keyboard layout, using libxkbcommon."""
import configparser
import ctypes
import os

SHIFT, ALTGR = 42, 100
COMBOS = ([], [SHIFT], [ALTGR], [SHIFT, ALTGR])


class _RuleNames(ctypes.Structure):
    _fields_ = [(n, ctypes.c_char_p) for n in ("rules", "model", "layout", "variant", "options")]


def _library():
    lib = ctypes.CDLL("libxkbcommon.so.0")
    p, u, i = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
    for name, result, args in (
            ("xkb_context_new", p, [i]), ("xkb_context_unref", None, [p]),
            ("xkb_keymap_new_from_names", p, [p, ctypes.POINTER(_RuleNames), i]),
            ("xkb_keymap_unref", None, [p]), ("xkb_state_new", p, [p]), ("xkb_state_unref", None, [p]),
            ("xkb_state_update_key", i, [p, u, i]), ("xkb_state_key_get_utf32", u, [p, u])):
        getattr(lib, name).restype, getattr(lib, name).argtypes = result, args
    return lib


def current_layout(index=0):
    """(layout, variant) from KDE's settings, else the system default."""
    kde = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        kde.read(os.path.expanduser("~/.config/kxkbrc"))
        section = kde["Layout"] if kde.has_section("Layout") else {}
    except configparser.Error:
        section = {}
    layouts = [x.strip() for x in section.get("layoutlist", "").split(",")]
    if section.get("use", "").lower() == "true" and index < len(layouts) and layouts[index]:
        variants = section.get("variantlist", "").split(",")
        return layouts[index], variants[index].strip() if index < len(variants) else ""
    values = {}
    try:
        with open("/etc/default/keyboard") as f:
            for line in f:
                key, _, value = line.strip().partition("=")
                values[key] = value.strip('"')
    except OSError:
        pass
    return (values.get("XKBLAYOUT") or "us").split(",")[0], (values.get("XKBVARIANT") or "").split(",")[0]


def build_map(layout, variant=""):
    """character -> key codes to hold together. Prefers the fewest modifiers."""
    lib = _library()
    context = lib.xkb_context_new(0)
    names = _RuleNames(b"evdev", b"pc105", layout.encode(), variant.encode(), b"")
    keymap = lib.xkb_keymap_new_from_names(context, ctypes.byref(names), 0)
    if not keymap:
        lib.xkb_context_unref(context)
        raise ValueError(f"unknown keyboard layout {layout} {variant}")
    result = {"\n": [28], "\t": [15]}
    for combo in COMBOS:
        state = lib.xkb_state_new(keymap)
        for modifier in combo:
            lib.xkb_state_update_key(state, modifier + 8, 1)
        for code in (*range(2, 14), *range(16, 28), *range(30, 42), *range(43, 54), 57, 86):
            point = lib.xkb_state_key_get_utf32(state, code + 8)
            if point >= 32 and point != 127:
                result.setdefault(chr(point), [*combo, code])
        lib.xkb_state_unref(state)
    lib.xkb_keymap_unref(keymap)
    lib.xkb_context_unref(context)
    return result


class Typist:
    def __init__(self, layout_index=lambda: 0):
        self.layout_index, self.cache = layout_index, {}

    def keys(self, text):
        layout = current_layout(self.layout_index())
        if layout not in self.cache:
            self.cache[layout] = build_map(*layout)
        table = self.cache[layout]
        missing = sorted({c for c in text if c not in table and c != "\r"})
        if missing:
            print("Not on the current keyboard layout, skipped:", " ".join(missing), flush=True)
        return [table[c] for c in text if c in table]
