"""Reusable pieces of the window: the mouse picture, key picker and action editor."""
from evdev import ecodes
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                             QPlainTextEdit, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import config as cfg

MODIFIERS = {"KEY_LEFTCTRL": "Ctrl", "KEY_LEFTSHIFT": "Shift", "KEY_LEFTALT": "Alt", "KEY_LEFTMETA": "Meta"}
SPECIAL_NAMES = {
    "KEY_RIGHTALT": "AltGr", "KEY_RIGHTCTRL": "Right Ctrl", "KEY_RIGHTSHIFT": "Right Shift",
    "KEY_RIGHTMETA": "Right Meta", "KEY_ESC": "Escape", "KEY_SYSRQ": "Print Screen", "KEY_COMPOSE": "Menu",
    "KEY_PAGEUP": "Page Up", "KEY_PAGEDOWN": "Page Down", "KEY_CAPSLOCK": "Caps Lock",
    "KEY_VOLUMEUP": "Volume up", "KEY_VOLUMEDOWN": "Volume down", "KEY_MUTE": "Mute",
    "KEY_PLAYPAUSE": "Media: Play / pause", "KEY_NEXTSONG": "Media: Next track",
    "KEY_PREVIOUSSONG": "Media: Previous track", "KEY_STOPCD": "Media: Stop",
    "KEY_BRIGHTNESSUP": "Brightness up", "KEY_BRIGHTNESSDOWN": "Brightness down", "KEY_MICMUTE": "Mute microphone",
    "KEY_CALC": "Calculator", "KEY_HOMEPAGE": "Browser home", "KEY_MAIL": "Mail",
    "KEY_MINUS": "-", "KEY_EQUAL": "=", "KEY_LEFTBRACE": "[", "KEY_RIGHTBRACE": "]", "KEY_SEMICOLON": ";",
    "KEY_APOSTROPHE": "'", "KEY_GRAVE": "`", "KEY_BACKSLASH": "\\", "KEY_COMMA": ",", "KEY_DOT": ".",
    "KEY_SLASH": "/", "KEY_102ND": "Extra key (left of Z)", **MODIFIERS,
    "BTN_LEFT": "Left click", "BTN_RIGHT": "Right click", "BTN_MIDDLE": "Middle click",
    "BTN_SIDE": "Mouse back", "BTN_EXTRA": "Mouse forward",
}
ACTION_KINDS = [("keys", "Key or shortcut"), ("mouse", "Mouse button"), ("wheel", "Scroll"), ("macro", "Macro"),
                ("text", "Type text"), ("command", "Launch program / command"), ("dpi", "DPI"),
                ("gshift", "G-Shift (hold)"), ("profile_cycle", "Next profile"), ("none", "Do nothing")]
MOUSE_LABELS = {"left": "Left click", "right": "Right click", "middle": "Middle click", "back": "Back",
                "forward": "Forward", "double": "Double click"}
WHEEL_LABELS = {"up": "Scroll up", "down": "Scroll down", "left": "Scroll left", "right": "Scroll right"}
DPI_LABELS = {"up": "Next DPI level", "down": "Previous DPI level", "cycle": "Cycle through DPI levels",
              "shift": "DPI shift (while held)", "set": "Switch to exact DPI"}


def key_label(name):
    if name in SPECIAL_NAMES:
        return SPECIAL_NAMES[name]
    short = name.split("_", 1)[1]
    if short.startswith("KP") and len(short) > 2:
        return "Numpad " + short[2:].capitalize()
    return short if len(short) <= 3 else short.capitalize()


def name_of(code):
    """Canonical KEY_ name of an evdev code."""
    name = ecodes.KEY.get(code)
    return (name[0] if isinstance(name, (list, tuple)) else name) if name else None


def all_keys():
    common = [f"KEY_{c}" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890"] + [f"KEY_F{n}" for n in range(1, 13)]
    common += ["KEY_ENTER", "KEY_SPACE", "KEY_TAB", "KEY_ESC", "KEY_BACKSPACE", "KEY_DELETE", "KEY_INSERT",
               "KEY_HOME", "KEY_END", "KEY_PAGEUP", "KEY_PAGEDOWN", "KEY_UP", "KEY_DOWN", "KEY_LEFT", "KEY_RIGHT"]
    named = [k for k in SPECIAL_NAMES if k.startswith("KEY_")]
    rest = [name_of(c) for c in sorted(ecodes.KEY) if 0 < c < 248]
    return [k for k in dict.fromkeys(common + named + rest) if k and k.startswith("KEY_")]


def describe(action, macros=()):
    kind = action["type"]
    if kind == "inherit":
        return "Same as normal"
    if kind == "keys":
        return " + ".join(map(key_label, action["keys"])) or "No key chosen"
    if kind == "mouse":
        return MOUSE_LABELS[action["button"]]
    if kind == "wheel":
        return WHEEL_LABELS[action["direction"]]
    if kind == "macro":
        return "Macro: " + next((m["name"] for m in macros if m["id"] == action["macro"]), "none chosen")
    if kind == "text":
        return "Type: " + (action["text"].replace("\n", " ⏎ ")[:30] or "(empty)")
    if kind == "command":
        return "Run: " + (action["command"][:30] or "(empty)")
    if kind == "dpi":
        return f"DPI {action['value']}" if action["op"] == "set" else DPI_LABELS[action["op"]]
    return dict(ACTION_KINDS)[kind]


def combo(items, on_change=None):
    box = QComboBox()
    for value, label in items:
        box.addItem(label, value)
    if on_change:
        box.currentIndexChanged.connect(on_change)
    return box


def select(box, value):
    box.setCurrentIndex(max(0, box.findData(value)))


class KeyBox(QComboBox):
    """Searchable list of every key."""

    def __init__(self, extra=()):
        super().__init__()
        for name in (*extra, *all_keys()):
            self.addItem(key_label(name), name)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.lineEdit().editingFinished.connect(lambda: self.setEditText(self.itemText(self.currentIndex())))


class KeyRecorder(QPushButton):
    """Click, then press a key combination."""
    recorded = pyqtSignal(list)

    def __init__(self):
        super().__init__("Record…")
        self.setCheckable(True)
        self.toggled.connect(self._toggled)
        self.keys = []

    def _toggled(self, on):
        self.setText("Press keys now…" if on else "Record…")
        self.keys = []
        self.grabKeyboard() if on else self.releaseKeyboard()

    def event(self, event):
        # Tab and shortcuts must reach us instead of moving focus.
        if self.isChecked() and event.type() == event.Type.KeyPress:
            self.keyPressEvent(event)
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if not self.isChecked():
            return super().keyPressEvent(event)
        name = name_of(event.nativeScanCode() - 8)      # Qt reports evdev code + 8
        if name and not event.isAutoRepeat() and name not in self.keys:
            self.keys.append(name)

    def keyReleaseEvent(self, event):
        if not self.isChecked():
            return super().keyReleaseEvent(event)
        if self.keys and not event.isAutoRepeat():
            keys = self.keys
            self.setChecked(False)
            self.recorded.emit(keys)

    def focusOutEvent(self, event):
        self.setChecked(False)
        super().focusOutEvent(event)


class ActionEditor(QWidget):
    changed = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.loading, self.shifted = False, None
        self.kind = combo([], self._kind_changed)
        self.pages, self.page_index = QStackedWidget(), {}

        self.modifiers = {name: QCheckBox(label) for name, label in MODIFIERS.items()}
        self.key = KeyBox()
        self.key.insertItem(0, "(none)", None)
        self.extra_keys = []
        recorder = KeyRecorder()
        recorder.recorded.connect(self._recorded)
        modifiers = QHBoxLayout()
        for box in self.modifiers.values():
            modifiers.addWidget(box)
            box.toggled.connect(self._emit)
        modifiers.addStretch()
        key_row = QHBoxLayout()
        key_row.addWidget(self.key, 1)
        key_row.addWidget(recorder)
        self.key.currentIndexChanged.connect(self._key_picked)
        self._page("keys", modifiers, key_row,
                   self._hint("Held for as long as you hold the mouse button. Shortcuts KDE uses itself, such as "
                              "Meta+D, can't be recorded; tick Meta and pick the key instead."))

        self.button = combo(MOUSE_LABELS.items(), self._emit)
        self._page("mouse", self.button)
        self.wheel = combo(WHEEL_LABELS.items(), self._emit)
        self._page("wheel", self.wheel)
        self.macro = combo([], self._emit)
        self._page("macro", self.macro, self._hint("Create macros in the Macros tab."))
        self.text = QPlainTextEdit()
        self.text.textChanged.connect(self._emit)
        self._page("text", self.text, self._hint("Typed using your current keyboard layout. Stored unencrypted, so "
                                                 "don't put passwords here."))
        self.command = QLineEdit(placeholderText="for example: konsole   or   gtk-launch firefox-esr")
        self.command.textChanged.connect(self._emit)
        self._page("command", self.command)
        self.dpi_op = combo(DPI_LABELS.items(), self._dpi_changed)
        self.dpi_value = dpi_spin()
        self.dpi_value.valueChanged.connect(self._emit)
        self._page("dpi", self.dpi_op, self.dpi_value)
        self._page("gshift", self._hint("While you hold this button, the other buttons use their G-Shift actions."))
        self._page("profile_cycle", self._hint("Switches to the next profile until you change to another window."))
        self._page("empty")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.kind)
        layout.addWidget(self.pages, 1)

    @staticmethod
    def _hint(text):
        label = QLabel(text, wordWrap=True)
        label.setEnabled(False)
        return label

    def _page(self, kind, *items):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        for item in items:
            layout.addWidget(item) if isinstance(item, QWidget) else layout.addLayout(item)
        layout.addStretch()
        self.page_index[kind] = self.pages.addWidget(page)

    def _show_page(self, kind):
        self.pages.setCurrentIndex(self.page_index.get(kind, self.page_index["empty"]))

    def load(self, action, macros, shifted):
        self.loading = True
        if shifted != self.shifted:
            self.shifted = shifted
            self.kind.clear()
            for value, label in ([("inherit", "Same as normal")] if shifted else []) + ACTION_KINDS:
                self.kind.addItem(label, value)
        self.macro.clear()
        for macro in macros:
            self.macro.addItem(macro["name"], macro["id"])
        kind = action["type"]
        select(self.kind, kind)
        keys = action.get("keys", [])
        for name, box in self.modifiers.items():
            box.setChecked(name in keys)
        others = [k for k in keys if k not in MODIFIERS]
        select(self.key, others[0] if others else None)
        self.extra_keys = others[1:]
        select(self.button, action.get("button"))
        select(self.wheel, action.get("direction"))
        select(self.macro, action.get("macro"))
        self.text.setPlainText(action.get("text", ""))
        self.command.setText(action.get("command", ""))
        select(self.dpi_op, action.get("op"))
        self.dpi_value.setValue(action.get("value", 800))
        self.dpi_value.setVisible(action.get("op") == "set")
        self._show_page(kind)
        self.loading = False

    def _recorded(self, keys):
        self.loading = True
        for name, box in self.modifiers.items():
            box.setChecked(name in keys)
        others = [k for k in keys if k not in MODIFIERS]
        select(self.key, others[0] if others else None)
        self.extra_keys = others[1:]
        self.loading = False
        self._emit()

    def _key_picked(self):
        if not self.loading:
            self.extra_keys = []
            self._emit()

    def _kind_changed(self):
        if not self.loading:
            self._show_page(self.kind.currentData())
            self._emit()

    def _dpi_changed(self):
        self.dpi_value.setVisible(self.dpi_op.currentData() == "set")
        self._emit()

    def _emit(self, *_):
        if self.loading:
            return
        kind = self.kind.currentData()
        action = {"type": kind}
        if kind == "keys":
            action["keys"] = [n for n, b in self.modifiers.items() if b.isChecked()]
            action["keys"] += [k for k in (self.key.currentData(), *self.extra_keys) if k]
        elif kind == "mouse":
            action["button"] = self.button.currentData()
        elif kind == "wheel":
            action["direction"] = self.wheel.currentData()
        elif kind == "macro":
            action["macro"] = self.macro.currentData() or ""
        elif kind == "text":
            action["text"] = self.text.toPlainText()
        elif kind == "command":
            action["command"] = self.command.text()
        elif kind == "dpi":
            action["op"] = self.dpi_op.currentData()
            if action["op"] == "set":
                action["value"] = self.dpi_value.value()
        self.changed.emit(action)


def dpi_spin(value=800):
    box = QSpinBox(minimum=cfg.DPI_MIN, maximum=cfg.DPI_MAX, singleStep=cfg.DPI_STEP, suffix=" DPI")
    box.setValue(value)
    box.setKeyboardTracking(False)
    return box


class MousePicture(QWidget):
    """A drawing of the G502 whose buttons can be clicked."""
    picked = pyqtSignal(str)
    SIZE = (300.0, 460.0)

    def __init__(self):
        super().__init__()
        self.selected = "middle"
        self.setMinimumSize(240, 368)
        self.setMouseTracking(True)
        self.zones = {
            "middle": self._box(153, 62, 24, 62, 10),
            "tilt_left": self._poly((147, 78), (147, 108), (130, 93)),
            "tilt_right": self._poly((183, 78), (183, 108), (200, 93)),
            "g9": self._box(150, 160, 30, 22, 6),
            "dpi_up": self._poly((62, 50), (80, 44), (76, 88), (57, 92)),
            "dpi_down": self._poly((56, 97), (75, 93), (71, 138), (51, 142)),
            "forward": self._poly((50, 168), (72, 162), (68, 212), (46, 214)),
            "back": self._poly((46, 219), (68, 217), (69, 268), (48, 268)),
            "sniper": self._poly((14, 178), (40, 172), (37, 222), (12, 222)),
        }
        self.badges = {"middle": "", "tilt_left": "", "tilt_right": "", "g9": "9", "dpi_up": "8",
                       "dpi_down": "7", "forward": "5", "back": "4", "sniper": "6"}

    @staticmethod
    def _box(x, y, w, h, r):
        path = QPainterPath()
        path.addRoundedRect(QRectF(x, y, w, h), r, r)
        return path

    @staticmethod
    def _poly(*points):
        path = QPainterPath(QPointF(*points[0]))
        for point in points[1:]:
            path.lineTo(QPointF(*point))
        path.closeSubpath()
        return path

    def _scale(self):
        scale = min(self.width() / self.SIZE[0], self.height() / self.SIZE[1])
        return scale, (self.width() - self.SIZE[0] * scale) / 2, (self.height() - self.SIZE[1] * scale) / 2

    def _zone_at(self, position):
        scale, dx, dy = self._scale()
        point = QPointF((position.x() - dx) / scale, (position.y() - dy) / scale)
        return next((n for n, z in self.zones.items() if z.contains(point)), None)

    def mousePressEvent(self, event):
        if zone := self._zone_at(event.position()):
            self.picked.emit(zone)

    def mouseMoveEvent(self, event):
        zone = self._zone_at(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if zone else Qt.CursorShape.ArrowCursor)
        self.setToolTip(cfg.BUTTON_NAMES.get(zone, ""))

    def set_selected(self, button):
        self.selected = button
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale, dx, dy = self._scale()
        painter.translate(dx, dy)
        painter.scale(scale, scale)
        palette = self.palette()
        line = QColor(palette.color(QPalette.ColorRole.WindowText))
        line.setAlpha(110)
        body = QPainterPath(QPointF(90, 34))
        body.cubicTo(130, 8, 200, 8, 240, 34)
        body.cubicTo(262, 110, 264, 180, 268, 260)
        body.cubicTo(278, 380, 230, 446, 168, 446)
        body.cubicTo(100, 446, 66, 390, 66, 310)
        body.cubicTo(24, 300, 4, 262, 8, 214)
        body.cubicTo(8, 170, 40, 160, 48, 150)
        body.cubicTo(52, 100, 58, 60, 90, 34)
        painter.setPen(QPen(line, 1.6))
        painter.setBrush(palette.color(QPalette.ColorRole.Base))
        painter.drawPath(body)
        painter.drawLine(QPointF(165, 15), QPointF(165, 56))
        painter.drawLine(QPointF(165, 128), QPointF(165, 156))
        seam = QPainterPath(QPointF(80, 190))
        seam.cubicTo(110, 205, 220, 205, 262, 190)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(seam)
        for name, zone in self.zones.items():
            chosen = name == self.selected
            painter.setPen(QPen(line, 1.4))
            painter.setBrush(palette.color(QPalette.ColorRole.Highlight if chosen else QPalette.ColorRole.Button))
            painter.drawPath(zone)
            painter.setPen(palette.color(QPalette.ColorRole.HighlightedText if chosen
                                         else QPalette.ColorRole.ButtonText))
            painter.drawText(zone.boundingRect(), Qt.AlignmentFlag.AlignCenter, self.badges[name])
