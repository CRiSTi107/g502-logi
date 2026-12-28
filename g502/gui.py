"""The G502 Manager window."""
import copy
import json
import os
import sys
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QColorDialog, QDialog,
                             QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
                             QPushButton, QRadioButton, QSlider, QSpinBox, QSplitter, QTableWidget,
                             QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from . import config as cfg
from .widgets import (WHEEL_LABELS, ActionEditor, KeyBox, MousePicture, combo, describe, dpi_spin, key_label,
                      name_of, select)

NAME = "io.github.G502Manager"
MODE_LABELS = {"off": "Off", "solid": "Solid colour", "breathing": "Breathing", "cycle": "Colour cycle"}
REPEAT_LABELS = {"once": "Play once", "hold": "Repeat while held", "toggle": "Press to start, press again to stop"}
STEP_LABELS = {"tap": "Press and release", "down": "Press", "up": "Release"}


class ServiceLink(QObject):
    def __init__(self, on_state, on_button):
        super().__init__()
        self.on_state, self.on_button = on_state, on_button
        self.bus = QDBusConnection.sessionBus()
        self.bus.connect(NAME, "/", NAME, "StateChanged", self._state_changed)
        self.bus.connect(NAME, "/", NAME, "ButtonPressed", self._button_pressed)
        self.interface = None

    def call(self, method, *args):
        if self.interface is None or not self.interface.isValid():
            self.interface = QDBusInterface(NAME, "/", NAME, self.bus)
            self.interface.setTimeout(3000)
        if not self.interface.isValid():
            return None
        reply = self.interface.call(method, *args)
        if reply.type() == QDBusMessage.MessageType.ErrorMessage:
            return None
        return reply.arguments()

    def state(self):
        reply = self.call("GetState")
        return json.loads(reply[0]) if reply else None

    @pyqtSlot()
    def _state_changed(self):
        self.on_state()

    @pyqtSlot(str)
    def _button_pressed(self, button):
        self.on_button(button)


class AppPicker(QDialog):
    """Choose a program from the ones that have been open."""

    def __init__(self, parent, windows):
        super().__init__(parent)
        self.setWindowTitle("Choose a program")
        self.resize(460, 380)
        self.list = QListWidget()
        for window_class, caption in sorted(windows.items()):
            item = QListWidgetItem(f"{window_class}   ({caption[:60]})" if caption else window_class)
            item.setData(Qt.ItemDataRole.UserRole, window_class)
            self.list.addItem(item)
        self.edit = QLineEdit(placeholderText="Window class, e.g. steam_app_570")
        self.list.currentItemChanged.connect(
            lambda item: item and self.edit.setText(item.data(Qt.ItemDataRole.UserRole)))
        self.list.itemDoubleClicked.connect(self.accept)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("If your game or program isn't listed, start it and open this again.", wordWrap=True))
        layout.addWidget(self.list)
        layout.addWidget(self.edit)
        layout.addWidget(buttons)


class MacroRecorder(QDialog):
    """Records key presses and mouse clicks, with optional timing."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Record macro")
        self.resize(420, 200)
        self.steps, self.last = [], None
        self.timing = QCheckBox("Record the pauses between presses", checked=True)
        self.timing.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.label = QLabel("Type now, or click in this area.\nPress Stop when you're done.",
                            alignment=Qt.AlignmentFlag.AlignCenter)
        stop = QPushButton("Stop")
        stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        stop.clicked.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addWidget(self.timing)
        layout.addWidget(self.label, 1)
        layout.addWidget(stop)

    def _add(self, do, code):
        now = time.monotonic()
        if self.timing.isChecked() and self.last is not None:
            self.steps.append({"do": "delay", "ms": int((now - self.last) * 1000)})
        self.last = now
        self.steps.append({"do": do, "code": code})
        presses = [key_label(s["code"]) for s in self.steps if s["do"] == "down"]
        self.label.setText("Recorded: " + "  ".join(presses[-12:]))

    def event(self, event):
        # Catch every key here, including Tab, Enter and Escape.
        if event.type() in (event.Type.KeyPress, event.Type.KeyRelease):
            name = name_of(event.nativeScanCode() - 8)
            if name and not event.isAutoRepeat():
                self._add("down" if event.type() == event.Type.KeyPress else "up", name)
            return True
        return super().event(event)

    def _mouse(self, do, event):
        code = {Qt.MouseButton.LeftButton: "BTN_LEFT", Qt.MouseButton.RightButton: "BTN_RIGHT",
                Qt.MouseButton.MiddleButton: "BTN_MIDDLE"}.get(event.button())
        if code:
            self._add(do, code)

    def mousePressEvent(self, event):
        self._mouse("down", event)

    def mouseDoubleClickEvent(self, event):
        self._mouse("down", event)

    def mouseReleaseEvent(self, event):
        self._mouse("up", event)

    def result_steps(self):
        """Drop releases whose press happened before recording, and release anything left held."""
        held, steps = [], []
        for step in self.steps:
            if step["do"] == "up":
                if step["code"] not in held:
                    continue
                held.remove(step["code"])
            elif step["do"] == "down":
                held.append(step["code"])
            steps.append(step)
        return steps + [{"do": "up", "code": code} for code in reversed(held)]


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("G502 Manager")
        self.resize(1080, 700)
        self.config = self._load()
        self.profile = self.config["profiles"][0]
        self.layer, self.button, self.macro, self.loading = "buttons", "middle", None, False
        self.service = ServiceLink(self.refresh_state, self._physical_press)
        self.state = None

        self.save_timer = QTimer(self, singleShot=True, interval=400)
        self.save_timer.timeout.connect(self._save)
        learn = QTimer(self, interval=1500)
        learn.timeout.connect(self._learn)
        learn.start()

        self.tabs = QTabWidget()
        self.tabs.addTab(self._buttons_tab(), "Buttons")
        self.tabs.addTab(self._dpi_tab(), "DPI")
        self.tabs.addTab(self._lighting_tab(), "Lighting")
        self.tabs.addTab(self._macros_tab(), "Macros")
        self.tabs.addTab(self._settings_tab(), "Settings")
        self.tabs.currentChanged.connect(self._tab_changed)
        splitter = QSplitter()
        splitter.addWidget(self._sidebar())
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([250, 830])
        self.setCentralWidget(splitter)
        self.status = QLabel()
        self.statusBar().addWidget(self.status, 1)
        self._fill_profiles()
        self._show_macros()
        self.refresh_state()

    # --- loading and saving ----------------------------------------------------
    def _load(self):
        try:
            return cfg.load()
        except (OSError, ValueError) as error:
            backup = f"{cfg.CONFIG_PATH}.broken-{int(time.time())}"
            os.rename(cfg.CONFIG_PATH, backup)
            QMessageBox.warning(None, "G502 Manager", f"Your settings file could not be read ({error}).\n\n"
                                f"It was kept as {backup}, and default settings are used instead.")
            return cfg.load()

    def changed(self):
        self.save_timer.start()

    def _save(self):
        self.save_timer.stop()
        try:
            cfg.save(self.config)
        except OSError as error:
            QMessageBox.critical(self, "G502 Manager", f"Could not save your settings: {error}")
            return
        self.service.call("Reload")

    def closeEvent(self, event):
        if self.save_timer.isActive():
            self._save()
        self.service.call("StopLearning")
        super().closeEvent(event)

    # --- status --------------------------------------------------------------------
    def refresh_state(self):
        self.state = self.service.state()
        if not self.state:
            self.status.setText("⚠ The background service isn't running. "
                                "Start it with: systemctl --user start g502-manager")
        elif self.state["error"]:
            self.status.setText("⚠ " + self.state["error"])
        else:
            name = next((p["name"] for p in self.config["profiles"] if p["id"] == self.state["profile"]), "?")
            self.status.setText(f"Connected  ·  active profile: {name}  ·  {self.state['dpi']} DPI")

    def _tab_changed(self):
        self._show_button()             # macro names may have changed
        self._learn()

    def _learn(self):
        if self.isActiveWindow() and self.tabs.currentIndex() == 0 and self.press_to_select.isChecked():
            self.service.call("Learn")
        elif self.isActiveWindow():
            self.service.call("StopLearning")

    def _physical_press(self, button):
        if button in cfg.BUTTON_NAMES:
            self.select_button(button)

    # --- profiles ----------------------------------------------------------------------
    def _sidebar(self):
        self.profile_list = QListWidget()
        self.profile_list.currentRowChanged.connect(self._profile_selected)
        self.app_list = QListWidget()
        self.app_list.setMaximumHeight(130)
        side = QWidget()
        layout = QVBoxLayout(side)
        layout.addWidget(QLabel("<b>Profiles</b>"))
        layout.addWidget(self.profile_list, 1)
        layout.addLayout(self._row(("Add", self._add_profile), ("Copy", self._copy_profile)))
        layout.addLayout(self._row(("Rename", self._rename_profile), ("Delete", self._delete_profile)))
        self.default_button = QPushButton("Use as default")
        self.default_button.clicked.connect(self._make_default)
        layout.addWidget(self.default_button)
        layout.addWidget(QLabel("<b>Switch to it automatically for</b>"))
        layout.addWidget(self.app_list)
        layout.addLayout(self._row(("Add program…", self._add_app), ("Remove", self._remove_app)))
        return side

    @staticmethod
    def _row(*buttons):
        row = QHBoxLayout()
        for text, slot in buttons:
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, s=slot: s())
            row.addWidget(button)
        return row

    def _fill_profiles(self):
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for profile in self.config["profiles"]:
            star = "  (default)" if profile["id"] == self.config["default_profile"] else ""
            self.profile_list.addItem(profile["name"] + star)
        self.profile_list.setCurrentRow(self.config["profiles"].index(self.profile))
        self.profile_list.blockSignals(False)
        self._show_profile()

    def _profile_selected(self, row):
        if row >= 0:
            self.profile = self.config["profiles"][row]
            self._show_profile()

    def _show_profile(self):
        self.app_list.clear()
        self.app_list.addItems(self.profile["apps"])
        self.default_button.setEnabled(self.profile["id"] != self.config["default_profile"])
        self._fill_buttons()
        self._show_dpi()
        self._show_lighting()

    def _insert_profile(self, profile):
        self.config["profiles"].append(profile)
        self.profile = profile
        self._fill_profiles()
        self.changed()

    def _add_profile(self):
        name, ok = QInputDialog.getText(self, "New profile", "Name:")
        if ok and name.strip():
            self._insert_profile(cfg.new_profile(name.strip()))

    def _copy_profile(self):
        profile = copy.deepcopy(self.profile)
        profile.update(id=cfg.new_id(), name=profile["name"] + " copy", apps=[])
        self._insert_profile(profile)

    def _rename_profile(self):
        name, ok = QInputDialog.getText(self, "Rename profile", "Name:", text=self.profile["name"])
        if ok and name.strip():
            self.profile["name"] = name.strip()
            self._fill_profiles()
            self.changed()

    def _delete_profile(self):
        if len(self.config["profiles"]) == 1:
            QMessageBox.information(self, "G502 Manager", "You need at least one profile.")
            return
        if QMessageBox.question(self, "Delete profile", f"Delete “{self.profile['name']}”?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.config["profiles"].remove(self.profile)
        if self.profile["id"] == self.config["default_profile"]:
            self.config["default_profile"] = self.config["profiles"][0]["id"]
        self.profile = self.config["profiles"][0]
        self._fill_profiles()
        self.changed()

    def _make_default(self):
        self.config["default_profile"] = self.profile["id"]
        self._fill_profiles()
        self.changed()

    def _add_app(self):
        self.refresh_state()
        dialog = AppPicker(self, self.state["windows"] if self.state else {})
        name = dialog.edit.text().strip().lower() if dialog.exec() else ""
        if not name:
            return
        for profile in self.config["profiles"]:         # a program belongs to one profile only
            if name in profile["apps"]:
                profile["apps"].remove(name)
        self.profile["apps"].append(name)
        self._show_profile()
        self.changed()

    def _remove_app(self):
        if (row := self.app_list.currentRow()) >= 0:
            del self.profile["apps"][row]
            self._show_profile()
            self.changed()

    # --- buttons tab ---------------------------------------------------------------------
    def _buttons_tab(self):
        self.picture = MousePicture()
        self.picture.picked.connect(self.select_button)
        normal, shifted = QRadioButton("Normal", checked=True), QRadioButton("With G-Shift held")
        self.layer_group = QButtonGroup(self)
        self.layer_group.addButton(normal, 0)
        self.layer_group.addButton(shifted, 1)
        self.layer_group.idToggled.connect(self._layer_changed)
        self.shift_hint = QLabel("No button is set to G-Shift yet. Give one the “G-Shift (hold)” action first.",
                                 wordWrap=True)
        self.press_to_select = QCheckBox("Press a button on the mouse to select it here", checked=True)
        self.press_to_select.setToolTip("While this is on and this tab is in front, the buttons don't do their actions.")
        self.press_to_select.toggled.connect(self._learn)
        self.table = QTableWidget(len(cfg.BUTTON_NAMES), 2)
        self.table.setHorizontalHeaderLabels(["Button", "Action"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.currentCellChanged.connect(
            lambda row, *_: row >= 0 and self.select_button(list(cfg.BUTTON_NAMES)[row]))
        self.editor = ActionEditor()
        self.editor.changed.connect(self._action_changed)
        self.editor_box = QGroupBox()
        QVBoxLayout(self.editor_box).addWidget(self.editor)

        left, right, layers = QVBoxLayout(), QVBoxLayout(), QHBoxLayout()
        layers.addWidget(normal)
        layers.addWidget(shifted)
        layers.addStretch()
        left.addLayout(layers)
        left.addWidget(self.picture, 1)
        left.addWidget(self.press_to_select)
        right.addWidget(self.shift_hint)
        right.addWidget(self.table, 3)
        right.addWidget(self.editor_box, 2)
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.addLayout(left, 2)
        layout.addLayout(right, 3)
        return tab

    def _layer_changed(self, index, on):
        if on:
            self.layer = "gshift" if index else "buttons"
            self._fill_buttons()

    def _fill_buttons(self):
        for row, (button, label) in enumerate(cfg.BUTTON_NAMES.items()):
            text = describe(self.profile[self.layer][button], self.config["macros"])
            for column, value in enumerate((label, text)):
                self.table.setItem(row, column, QTableWidgetItem(value))
        has_shift = any(a["type"] == "gshift" for a in self.profile["buttons"].values())
        self.shift_hint.setVisible(self.layer == "gshift" and not has_shift)
        self._show_button()

    def select_button(self, button):
        self.button = button
        self._show_button()

    def _show_button(self):
        self.picture.set_selected(self.button)
        self.table.blockSignals(True)
        self.table.selectRow(list(cfg.BUTTON_NAMES).index(self.button))
        self.table.blockSignals(False)
        self.editor_box.setTitle(cfg.BUTTON_NAMES[self.button])
        self.editor.load(self.profile[self.layer][self.button], self.config["macros"], self.layer == "gshift")

    def _action_changed(self, action):
        self.profile[self.layer][self.button] = action
        row = list(cfg.BUTTON_NAMES).index(self.button)
        self.table.item(row, 1).setText(describe(action, self.config["macros"]))
        self.changed()

    # --- DPI tab ------------------------------------------------------------------------------
    def _dpi_tab(self):
        self.dpi_count = QSpinBox(minimum=1, maximum=cfg.MAX_STAGES)
        self.dpi_count.valueChanged.connect(self._dpi_count_changed)
        self.dpi_rows, self.dpi_default = [], QButtonGroup(self)
        form = QFormLayout()
        form.addRow("Number of levels", self.dpi_count)
        for index in range(cfg.MAX_STAGES):
            slider = QSlider(Qt.Orientation.Horizontal, minimum=1, maximum=cfg.DPI_MAX // cfg.DPI_STEP)
            box, radio, holder = dpi_spin(), QRadioButton("Start here"), QWidget()
            slider.valueChanged.connect(lambda v, b=box: b.setValue(v * cfg.DPI_STEP))
            box.valueChanged.connect(lambda v, s=slider: self._dpi_value_changed(s, v))
            self.dpi_default.addButton(radio, index)
            radio.toggled.connect(self._dpi_edited)
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(slider, 1)
            row.addWidget(box)
            row.addWidget(radio)
            form.addRow(f"Level {index + 1}", holder)
            self.dpi_rows.append((holder, box))
        self.dpi_shift = dpi_spin()
        self.dpi_shift.valueChanged.connect(self._dpi_edited)
        form.addRow("DPI shift (while held)", self.dpi_shift)
        self.dpi_form = form
        tab = QWidget()
        tab.setLayout(form)
        return tab

    def _show_dpi(self):
        self.loading = True
        dpi = self.profile["dpi"]
        self.dpi_count.setValue(len(dpi["stages"]))
        for index, (holder, box) in enumerate(self.dpi_rows):
            self.dpi_form.setRowVisible(holder, index < len(dpi["stages"]))
            if index < len(dpi["stages"]):
                box.setValue(dpi["stages"][index])
        self.dpi_default.button(dpi["default"]).setChecked(True)
        self.dpi_shift.setValue(dpi["shift"])
        self.loading = False

    def _dpi_value_changed(self, slider, value):
        slider.blockSignals(True)
        slider.setValue(round(value / cfg.DPI_STEP))
        slider.blockSignals(False)
        self._dpi_edited()

    def _dpi_count_changed(self, count):
        if self.loading:
            return
        dpi = self.profile["dpi"]
        while len(dpi["stages"]) < count:
            dpi["stages"].append(min(cfg.DPI_MAX, dpi["stages"][-1] + 800))
        del dpi["stages"][count:]
        dpi["default"] = min(dpi["default"], count - 1)
        self._show_dpi()
        self.changed()

    def _dpi_edited(self, *_):
        if self.loading:
            return
        dpi = self.profile["dpi"]
        dpi["stages"] = [box.value() for _, box in self.dpi_rows[:len(dpi["stages"])]]
        dpi["default"] = max(0, self.dpi_default.checkedId())
        dpi["shift"] = self.dpi_shift.value()
        self.changed()

    # --- lighting tab ----------------------------------------------------------------------------
    def _lighting_tab(self):
        self.lights = {}
        tab = QWidget()
        layout = QVBoxLayout(tab)
        for zone, label in cfg.ZONES.items():
            mode = combo(MODE_LABELS.items(), self._light_edited)
            color = QPushButton()
            color.clicked.connect(lambda _=False, z=zone: self._pick_color(z))
            period = QSlider(Qt.Orientation.Horizontal, minimum=1000, maximum=20000, singleStep=500)
            period.setInvertedAppearance(True)
            brightness = QSlider(Qt.Orientation.Horizontal, minimum=1, maximum=100)
            for slider in (period, brightness):
                slider.valueChanged.connect(self._light_edited)
            box = QGroupBox(label)
            form = QFormLayout(box)
            form.addRow("Effect", mode)
            form.addRow("Colour", color)
            form.addRow("Speed", period)
            form.addRow("Brightness", brightness)
            other = next(z for z in cfg.ZONES if z != zone)
            same = QPushButton(f"Use the same for: {cfg.ZONES[other]}")
            same.clicked.connect(lambda _=False, a=zone, b=other: self._copy_light(a, b))
            form.addRow("", same)
            layout.addWidget(box)
            self.lights[zone] = (form, mode, color, period, brightness)
        layout.addStretch()
        return tab

    def _show_lighting(self):
        self.loading = True
        for zone, (form, mode, color, period, brightness) in self.lights.items():
            light = self.profile["lighting"][zone]
            select(mode, light["mode"])
            text = "black" if QColor(light["color"]).lightness() > 128 else "white"
            color.setText(light["color"])
            color.setStyleSheet(f"background-color: {light['color']}; color: {text}; padding: 5px;")
            period.setValue(light["period"])
            brightness.setValue(light["brightness"])
            form.setRowVisible(color, light["mode"] in ("solid", "breathing"))
            form.setRowVisible(period, light["mode"] in ("breathing", "cycle"))
            form.setRowVisible(brightness, light["mode"] != "off")
        self.loading = False

    def _light_edited(self, *_):
        if self.loading:
            return
        for zone, (_form, mode, _color, period, brightness) in self.lights.items():
            self.profile["lighting"][zone].update(mode=mode.currentData(), period=period.value(),
                                                  brightness=brightness.value())
        self._show_lighting()
        self.changed()

    def _pick_color(self, zone):
        light = self.profile["lighting"][zone]
        color = QColorDialog.getColor(QColor(light["color"]), self, "Choose a colour")
        if color.isValid():
            light["color"] = color.name()
            self._show_lighting()
            self.changed()

    def _copy_light(self, source, target):
        self.profile["lighting"][target] = dict(self.profile["lighting"][source])
        self._show_lighting()
        self.changed()

    # --- macros tab -----------------------------------------------------------------------------------
    def _macros_tab(self):
        self.macro_list = QListWidget()
        self.macro_list.currentRowChanged.connect(self._macro_selected)
        self.macro_name = QLineEdit()
        self.macro_name.textEdited.connect(self._macro_edited)
        self.macro_repeat = combo(REPEAT_LABELS.items(), self._macro_edited)
        self.macro_delay = QSpinBox(minimum=0, maximum=10000, suffix=" ms")
        self.macro_delay.setToolTip("Added after every key press, click and scroll step.")
        self.macro_delay.valueChanged.connect(self._macro_edited)
        self.step_list = QListWidget()
        self.step_list.itemDoubleClicked.connect(lambda _: self._edit_step())
        add = QPushButton("Add step")
        menu = QMenu(add)
        for label, slot in (("Key or mouse button…", self._add_key), ("Pause…", self._add_delay),
                            ("Text…", self._add_text), ("Scroll…", self._add_wheel)):
            menu.addAction(label, slot)
        add.setMenu(menu)

        left = QVBoxLayout()
        left.addWidget(self.macro_list)
        left.addLayout(self._row(("New", self._new_macro), ("Delete", self._delete_macro)))
        self.macro_panel = QWidget()
        right = QVBoxLayout(self.macro_panel)
        right.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.addRow("Name", self.macro_name)
        form.addRow("When pressed", self.macro_repeat)
        form.addRow("Pause between steps", self.macro_delay)
        right.addLayout(form)
        right.addWidget(self.step_list, 1)
        tools = self._row(("Record…", self._record), ("Edit", self._edit_step), ("Up", lambda: self._move_step(-1)),
                          ("Down", lambda: self._move_step(1)), ("Remove", self._remove_step))
        tools.insertWidget(1, add)
        right.addLayout(tools)
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.addLayout(left, 1)
        layout.addWidget(self.macro_panel, 3)
        return tab

    def _show_macros(self):
        self.macro_list.blockSignals(True)
        self.macro_list.clear()
        self.macro_list.addItems([m["name"] for m in self.config["macros"]])
        if self.macro is None and self.config["macros"]:
            self.macro = self.config["macros"][0]
        if self.macro:
            self.macro_list.setCurrentRow(self.config["macros"].index(self.macro))
        self.macro_list.blockSignals(False)
        self._show_macro()

    def _macro_selected(self, row):
        if row >= 0:
            self.macro = self.config["macros"][row]
            self._show_macro()

    @staticmethod
    def _describe_step(step):
        do = step["do"]
        if do == "delay":
            return f"Pause {step['ms']} ms"
        if do == "text":
            return "Type: " + step["text"].replace("\n", " ⏎ ")
        if do == "wheel":
            return WHEEL_LABELS[step["direction"]]
        return f"{STEP_LABELS[do]}: {key_label(step['code'])}"

    def _show_macro(self, row=None):
        self.macro_panel.setEnabled(self.macro is not None)
        self.loading = True
        macro = self.macro or {"name": "", "repeat": "once", "step_delay": 20, "steps": []}
        if self.macro_name.text() != macro["name"]:
            self.macro_name.setText(macro["name"])
        select(self.macro_repeat, macro["repeat"])
        self.macro_delay.setValue(macro["step_delay"])
        self.step_list.clear()
        self.step_list.addItems([self._describe_step(s) for s in macro["steps"]])
        if row is not None:
            self.step_list.setCurrentRow(row)
        self.loading = False

    def _macro_edited(self, *_):
        if self.loading or not self.macro:
            return
        self.macro.update(name=self.macro_name.text(), repeat=self.macro_repeat.currentData(),
                          step_delay=self.macro_delay.value())
        self.macro_list.currentItem().setText(self.macro["name"])
        self._fill_buttons()
        self.changed()

    def _new_macro(self):
        self.macro = {"id": cfg.new_id(), "name": f"Macro {len(self.config['macros']) + 1}", "repeat": "once",
                      "step_delay": 20, "steps": []}
        self.config["macros"].append(self.macro)
        self._show_macros()
        self.changed()

    def _delete_macro(self):
        if self.macro and QMessageBox.question(self, "Delete macro", f"Delete “{self.macro['name']}”?") \
                == QMessageBox.StandardButton.Yes:
            self.config["macros"].remove(self.macro)
            self.macro = None
            self._show_macros()
            self._fill_buttons()
            self.changed()

    def _insert_steps(self, steps):
        row = self.step_list.currentRow()
        position = row + 1 if row >= 0 else len(self.macro["steps"])
        self.macro["steps"][position:position] = steps
        self._show_macro(position + len(steps) - 1 if steps else None)
        self.changed()

    def _record(self):
        dialog = MacroRecorder(self)
        dialog.exec()
        steps = dialog.result_steps()
        if steps:
            if any(s["do"] == "delay" for s in steps):
                self.macro["step_delay"] = 0        # the recorded pauses already hold the timing
            self._insert_steps(steps)

    def _ask_key(self, step=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Key or mouse button")
        do = combo(STEP_LABELS.items())
        key = KeyBox(extra=list(cfg.MOUSE_BUTTONS.values()))
        if step:
            select(do, step["do"])
            select(key, step["code"])
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form = QFormLayout(dialog)
        form.addRow("Action", do)
        form.addRow("Key", key)
        form.addRow(buttons)
        return {"do": do.currentData(), "code": key.currentData()} if dialog.exec() else None

    def _ask_delay(self, step=None):
        ms, ok = QInputDialog.getInt(self, "Pause", "Milliseconds:", step["ms"] if step else 100, 0, 600000, 10)
        return {"do": "delay", "ms": ms} if ok else None

    def _ask_text(self, step=None):
        text, ok = QInputDialog.getMultiLineText(self, "Text", "Text to type:", step["text"] if step else "")
        return {"do": "text", "text": text} if ok and text else None

    def _ask_wheel(self, step=None):
        labels = list(WHEEL_LABELS.values())
        current = list(WHEEL_LABELS).index(step["direction"]) if step else 0
        label, ok = QInputDialog.getItem(self, "Scroll", "Direction:", labels, current, False)
        return {"do": "wheel", "direction": list(WHEEL_LABELS)[labels.index(label)]} if ok else None

    def _add(self, ask):
        if step := ask():
            self._insert_steps([step])

    def _add_key(self):
        self._add(self._ask_key)

    def _add_delay(self):
        self._add(self._ask_delay)

    def _add_text(self):
        self._add(self._ask_text)

    def _add_wheel(self):
        self._add(self._ask_wheel)

    def _edit_step(self):
        row = self.step_list.currentRow()
        if row < 0:
            return
        step = self.macro["steps"][row]
        ask = {"delay": self._ask_delay, "text": self._ask_text, "wheel": self._ask_wheel}.get(step["do"], self._ask_key)
        if new := ask(step):
            self.macro["steps"][row] = new
            self._show_macro(row)
            self.changed()

    def _move_step(self, offset):
        row, steps = self.step_list.currentRow(), self.macro["steps"]
        if row >= 0 and 0 <= row + offset < len(steps):
            steps[row], steps[row + offset] = steps[row + offset], steps[row]
            self._show_macro(row + offset)
            self.changed()

    def _remove_step(self):
        row = self.step_list.currentRow()
        if row >= 0:
            del self.macro["steps"][row]
            self._show_macro(min(row, len(self.macro["steps"]) - 1))
            self.changed()

    # --- settings tab -----------------------------------------------------------------------------------
    def _settings_tab(self):
        self.rate = combo([(r, f"{r} Hz") for r in reversed(cfg.REPORT_RATES)])
        select(self.rate, self.config["report_rate"])
        self.rate.currentIndexChanged.connect(self._settings_edited)
        self.osd = QCheckBox("Show a popup when a mouse button changes the DPI or profile")
        self.osd.setChecked(self.config["show_osd"])
        self.osd.toggled.connect(self._settings_edited)
        tab = QWidget()
        form = QFormLayout(tab)
        form.addRow("Polling rate (all profiles)", self.rate)
        form.addRow("", self.osd)
        note = QLabel(f"Settings are saved automatically in {cfg.CONFIG_PATH}", wordWrap=True)
        note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(note)
        return tab

    def _settings_edited(self, *_):
        self.config.update(report_rate=self.rate.currentData(), show_osd=self.osd.isChecked())
        self.changed()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("G502 Manager")
    app.setDesktopFileName("g502-manager")
    app.setWindowIcon(QIcon.fromTheme("input-mouse"))
    window = Window()
    window.show()
    sys.exit(app.exec())
