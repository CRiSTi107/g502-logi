"""Turns button presses into actions. Knows nothing about real devices, so it can be tested alone.

Collaborators passed in:
  out       key(code, down), wheel(direction), release_all()
  mouse     set_dpi(value), set_lighting(lighting)
  timers    later(ms, callback) -> handle, cancel(handle)
  text_keys text -> list of key-code lists, one per character
  run       run(command)
  notify    notify(kind, text) for the on-screen display
"""
from collections import Counter

from .config import MOUSE_BUTTONS, code_of

WHEEL_FIRST_MS, WHEEL_REPEAT_MS = 300, 70
MIN_LOOP_MS = 10            # a repeating macro without delays must not freeze the desktop
TEXT_DELAY_MS = 6


class Player:
    """Plays one compiled macro and always releases what it pressed."""

    def __init__(self, engine, steps, repeat=False, on_done=None):
        self.engine, self.steps, self.repeat, self.on_done = engine, steps, repeat, on_done
        self.position, self.timer, self.held, self.running = 0, None, Counter(), True

    def start(self):
        self._advance()

    def _advance(self):
        self.timer = None
        while self.running:
            if self.position >= len(self.steps):
                if not self.repeat or not self.steps:
                    self.stop()
                    return
                self.position = 0
                self.timer = self.engine.timers.later(MIN_LOOP_MS, self._advance)
                return
            op, value = self.steps[self.position]
            self.position += 1
            if op == "delay":
                if value > 0:
                    self.timer = self.engine.timers.later(value, self._advance)
                    return
            elif op == "down":
                self.held[value] += 1
                self.engine.out.key(value, True)
            elif op == "up":
                if self.held[value] > 0:
                    self.held[value] -= 1
                    self.engine.out.key(value, False)
            elif op == "wheel":
                self.engine.out.wheel(value)

    def stop(self):
        if not self.running:
            return
        self.running = False
        if self.timer is not None:
            self.engine.timers.cancel(self.timer)
            self.timer = None
        for code in list(self.held.elements()):
            self.engine.out.key(code, False)
        self.held.clear()
        if self.on_done:
            self.on_done()


class Engine:
    def __init__(self, out, mouse, timers, text_keys, run, notify):
        self.out, self.mouse, self.timers = out, mouse, timers
        self.text_keys, self.run, self.notify = text_keys, run, notify
        self.config, self.profiles, self.macros, self.profile = None, {}, {}, None
        self.window = ""
        self.active = {}            # button -> function that ends its action
        self.players = {}           # key -> Player for "once" and "toggle" playback
        self.gshift_buttons, self.shift_buttons = set(), set()
        self.stage, self.fixed_dpi = {}, {}

    # --- configuration and profiles ---------------------------------------
    def load(self, config):
        self.stop_all()
        previous = self.profile["id"] if self.profile else None
        old_dpi = {i: p["dpi"] for i, p in self.profiles.items()}
        self.config = config
        self.profiles = {p["id"]: p for p in config["profiles"]}
        self.macros = {m["id"]: m for m in config["macros"]}
        for pid, profile in self.profiles.items():
            if old_dpi.get(pid) != profile["dpi"]:
                self.stage[pid] = profile["dpi"]["default"]
                self.fixed_dpi.pop(pid, None)
        self.profile = None
        wanted = self._for_window()
        if wanted == config["default_profile"] and previous in self.profiles and \
                not self.profiles[previous]["apps"]:
            wanted = previous       # keep a manually chosen profile while editing
        self.set_profile(wanted)

    def _for_window(self):
        for profile in self.config["profiles"]:
            if self.window and self.window in profile["apps"]:
                return profile["id"]
        return self.config["default_profile"]

    def set_window(self, window_class):
        window_class = window_class.strip().lower()
        if window_class == self.window:
            return
        self.window = window_class
        self.set_profile(self._for_window())

    def set_profile(self, profile_id, announce=False):
        if profile_id not in self.profiles or (self.profile and self.profile["id"] == profile_id):
            return
        for player in list(self.players.values()):
            player.stop()           # e.g. an auto-clicker must not follow you into another app
        self.profile = self.profiles[profile_id]
        self.apply_hardware()
        if announce:
            self.notify("profile", self.profile["name"])

    def apply_hardware(self):
        if self.profile:
            self.mouse.set_lighting(self.profile["lighting"])
            self._apply_dpi()

    def stop_all(self):
        for player in list(self.players.values()):
            player.stop()
        for end in list(self.active.values()):
            end()
        self.active.clear()
        self.gshift_buttons.clear()
        self.shift_buttons.clear()
        self.out.release_all()

    # --- DPI ---------------------------------------------------------------
    def current_dpi(self):
        pid, dpi = self.profile["id"], self.profile["dpi"]
        if self.shift_buttons:
            return dpi["shift"]
        return self.fixed_dpi.get(pid) or dpi["stages"][self.stage[pid]]

    def _apply_dpi(self, announce=False):
        value = self.current_dpi()
        self.mouse.set_dpi(value)
        if announce:
            self.notify("dpi", f"{value} DPI")

    def _change_dpi(self, action):
        pid, last = self.profile["id"], len(self.profile["dpi"]["stages"]) - 1
        if action["op"] == "set":
            self.fixed_dpi[pid] = action["value"]
        else:
            was_fixed = self.fixed_dpi.pop(pid, None)
            stage = self.stage[pid]
            if action["op"] == "up":
                self.stage[pid] = min(last, stage + 1)
            elif action["op"] == "down":
                self.stage[pid] = max(0, stage - 1)
            elif not was_fixed:
                self.stage[pid] = 0 if stage >= last else stage + 1
        self._apply_dpi(announce=True)

    # --- buttons -------------------------------------------------------------
    def press(self, button):
        if button in self.active or not self.profile:
            return
        action = self.profile["buttons"][button]
        if self.gshift_buttons:
            shifted = self.profile["gshift"][button]
            if shifted["type"] != "inherit":
                action = shifted
        self.active[button] = self._begin(button, action) or (lambda: None)

    def release(self, button):
        # The ending was fixed at press time, so changing layer or app in between is safe.
        end = self.active.pop(button, None)
        if end:
            end()

    def _begin(self, button, action):
        kind = action["type"]
        if kind == "keys":
            return self._hold([code_of(k) for k in action["keys"]])
        if kind == "mouse":
            if action["button"] == "double":
                left = code_of("BTN_LEFT")
                click = [("down", left), ("delay", 20), ("up", left), ("delay", 40)]
                return self._play_once(button, click * 2)
            return self._hold([code_of(MOUSE_BUTTONS[action["button"]])])
        if kind == "wheel":
            return self._hold_wheel(action["direction"])
        if kind == "macro":
            return self._macro(self.macros.get(action["macro"]))
        if kind == "text":
            return self._play_once(button, self._compile([{"do": "text", "text": action["text"]}], 0))
        if kind == "command":
            if action["command"].strip():
                self.run(action["command"])
        elif kind == "gshift":
            self.gshift_buttons.add(button)
            return lambda: self.gshift_buttons.discard(button)
        elif kind == "dpi":
            if action["op"] != "shift":
                self._change_dpi(action)
                return None
            self.shift_buttons.add(button)
            self._apply_dpi()

            def end_shift():
                self.shift_buttons.discard(button)
                self._apply_dpi()
            return end_shift
        elif kind == "profile_cycle":
            ids = list(self.profiles)
            self.set_profile(ids[(ids.index(self.profile["id"]) + 1) % len(ids)], announce=True)
        return None

    def _hold(self, codes):
        for code in codes:
            self.out.key(code, True)

        def end():
            for code in reversed(codes):
                self.out.key(code, False)
        return end

    def _hold_wheel(self, direction):
        state = {}

        def tick():
            self.out.wheel(direction)
            state["timer"] = self.timers.later(WHEEL_REPEAT_MS, tick)
        self.out.wheel(direction)
        state["timer"] = self.timers.later(WHEEL_FIRST_MS, tick)
        return lambda: self.timers.cancel(state["timer"])

    # --- macros ----------------------------------------------------------------
    def _compile(self, steps, delay):
        result = []
        for step in steps:
            do = step["do"]
            if do == "delay":
                result.append(("delay", step["ms"]))
            elif do == "text":
                for codes in self.text_keys(step["text"]):
                    result += [("down", c) for c in codes] + [("delay", TEXT_DELAY_MS)]
                    result += [("up", c) for c in reversed(codes)] + [("delay", TEXT_DELAY_MS)]
            elif do == "wheel":
                result += [("wheel", step["direction"]), ("delay", delay)]
            elif do == "tap":
                code = code_of(step["code"])
                result += [("down", code), ("delay", max(delay, 10)), ("up", code), ("delay", delay)]
            else:
                result += [(do, code_of(step["code"])), ("delay", delay)]
        return result

    def _play_once(self, key, steps):
        if key not in self.players:
            player = Player(self, steps, on_done=lambda: self.players.pop(key, None))
            self.players[key] = player
            player.start()

    def _macro(self, macro):
        if not macro:
            return None
        key, steps = ("macro", macro["id"]), self._compile(macro["steps"], macro["step_delay"])
        if macro["repeat"] == "once":
            return self._play_once(key, steps)
        if macro["repeat"] == "hold":
            player = Player(self, steps, repeat=True)
            player.start()
            return player.stop
        if key in self.players:
            self.players[key].stop()
        else:
            player = Player(self, steps, repeat=True, on_done=lambda: self.players.pop(key, None))
            self.players[key] = player
            player.start()
        return None
