import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from evdev import ecodes as e
from g502 import config as cfg
from g502.engine import Engine


class Out:
    def __init__(self): self.log, self.down = [], {}
    def key(self, code, down):
        self.log.append((code, down)); self.down[code] = self.down.get(code, 0) + (1 if down else -1)
    def wheel(self, d): self.log.append(("wheel", d))
    def release_all(self): pass
    def held(self): return {c for c, n in self.down.items() if n}


class Mouse:
    def __init__(self): self.dpi, self.light = None, None
    def set_dpi(self, v): self.dpi = v
    def set_lighting(self, v): self.light = v


class Timers:
    def __init__(self): self.now, self.items, self.n = 0, {}, 0
    def later(self, ms, cb):
        self.n += 1; self.items[self.n] = (self.now + ms, cb); return self.n
    def cancel(self, h): self.items.pop(h, None)
    def advance(self, ms):
        end = self.now + ms
        while due := [(t, h) for h, (t, _) in self.items.items() if t <= end]:
            t, h = min(due); self.now = t; self.items.pop(h)[1]()
        self.now = end


class Base(unittest.TestCase):
    def setUp(self):
        self.c = cfg.default_config()
        self.c["profiles"][0]["dpi"] = {"stages": [200, 800, 1600], "default": 2, "shift": 200}
        self.c["profiles"].append(cfg.new_profile("Second"))
        self.p = self.c["profiles"][0]
        self.commands, self.notes = [], []
        self.out, self.mouse, self.t = Out(), Mouse(), Timers()
        self.g = Engine(self.out, self.mouse, self.t, lambda s: [[e.ecodes["KEY_" + c.upper()]] for c in s],
                        self.commands.append, lambda k, t: self.notes.append(t))
    def load(self): self.c = cfg.normalize(self.c); self.g.load(self.c); self.p = self.c["profiles"][0]
    def macro(self, repeat, steps, delay=10):
        self.c["macros"] = [{"id": "m", "name": "m", "repeat": repeat, "step_delay": delay, "steps": steps}]
        self.p["buttons"]["g9"] = {"type": "macro", "macro": "m"}
        self.load()


class EngineTests(Base):
    def test_keys_held_until_release(self):
        self.p["buttons"]["g9"] = {"type": "keys", "keys": ["KEY_LEFTCTRL", "KEY_C"]}
        self.load(); self.g.press("g9")
        self.assertEqual(self.out.held(), {e.KEY_LEFTCTRL, e.KEY_C})
        self.g.release("g9"); self.assertEqual(self.out.held(), set())

    def test_gshift_layer_and_release_order(self):
        self.p["buttons"]["sniper"] = {"type": "gshift"}
        self.p["gshift"]["back"] = {"type": "keys", "keys": ["KEY_A"]}
        self.load()
        self.g.press("sniper"); self.g.press("back"); self.assertEqual(self.out.held(), {e.KEY_A})
        self.g.release("sniper"); self.assertEqual(self.out.held(), {e.KEY_A})
        self.g.release("back"); self.assertEqual(self.out.held(), set())
        self.g.press("back"); self.assertEqual(self.out.held(), {e.BTN_SIDE})

    def test_gshift_inherits(self):
        self.p["buttons"]["sniper"] = {"type": "gshift"}
        self.load(); self.g.press("sniper"); self.g.press("forward")
        self.assertEqual(self.out.held(), {e.BTN_EXTRA})

    def test_dpi(self):
        self.load(); self.assertEqual(self.mouse.dpi, 1600)
        self.g.press("dpi_up"); self.g.release("dpi_up"); self.assertEqual(self.mouse.dpi, 1600)
        self.g.press("dpi_down"); self.g.release("dpi_down"); self.assertEqual(self.mouse.dpi, 800)
        self.g.press("sniper"); self.assertEqual(self.mouse.dpi, 200)
        self.g.release("sniper"); self.assertEqual(self.mouse.dpi, 800)

    def test_app_switching(self):
        game = cfg.new_profile("Game", ["Steam_App_1"]); game["dpi"] = {"stages": [400], "default": 0, "shift": 100}
        self.c["profiles"].append(game); self.load()
        self.g.set_window("steam_app_1"); self.assertEqual(self.mouse.dpi, 400)
        self.g.set_window("kate"); self.assertEqual(self.mouse.dpi, 1600)

    def test_held_key_survives_app_switch(self):
        game = cfg.new_profile("Game", ["game"]); self.c["profiles"].append(game)
        self.p["buttons"]["back"] = {"type": "keys", "keys": ["KEY_A"]}; self.load()
        self.g.press("back"); self.g.set_window("game"); self.g.release("back")
        self.assertEqual(self.out.held(), set())

    def test_macro_once_finishes_after_release(self):
        self.macro("once", [{"do": "tap", "code": "KEY_A"}, {"do": "tap", "code": "KEY_B"}])
        self.g.press("g9"); self.g.release("g9"); self.t.advance(1000)
        self.assertEqual(self.out.log, [(e.KEY_A, True), (e.KEY_A, False), (e.KEY_B, True), (e.KEY_B, False)])

    def test_macro_hold_stops_and_releases(self):
        self.macro("hold", [{"do": "down", "code": "KEY_A"}, {"do": "delay", "ms": 50}, {"do": "up", "code": "KEY_A"}])
        self.g.press("g9"); self.t.advance(500); self.g.release("g9")
        self.assertEqual(self.out.held(), set()); n = len(self.out.log); self.assertGreater(n, 6)
        self.t.advance(500); self.assertEqual(len(self.out.log), n)

    def test_macro_toggle_and_stop_on_app_switch(self):
        self.macro("toggle", [{"do": "tap", "code": "BTN_LEFT"}])
        self.g.press("g9"); self.g.release("g9"); self.t.advance(200); n = len(self.out.log)
        self.t.advance(200); self.assertGreater(len(self.out.log), n)
        self.g.press("g9"); self.g.release("g9"); n = len(self.out.log)
        self.t.advance(200); self.assertEqual(len(self.out.log), n)
        self.g.press("g9"); self.g.release("g9"); self.g.set_profile(self.c["profiles"][1]["id"])
        self.assertEqual(self.t.items, {}); self.assertEqual(self.out.held(), set())

    def test_delayless_loop_cannot_hang(self):
        self.macro("hold", [{"do": "wheel", "direction": "up"}], delay=0)
        self.g.press("g9"); self.t.advance(100); self.g.release("g9")
        self.assertLessEqual(len(self.out.log), 12)

    def test_wheel_repeats_text_and_command(self):
        self.p["buttons"]["g9"] = {"type": "text", "text": "ab"}
        self.p["buttons"]["back"] = {"type": "command", "command": "true"}
        self.load()
        self.g.press("tilt_left"); self.t.advance(1000); self.g.release("tilt_left"); n = len(self.out.log)
        self.assertGreater(n, 5); self.t.advance(1000); self.assertEqual(len(self.out.log), n)
        self.g.press("g9"); self.t.advance(100); self.assertEqual(len(self.out.log), n + 4)
        self.g.press("back"); self.assertEqual(self.commands, ["true"])

    def test_reload_releases_everything(self):
        self.p["buttons"]["g9"] = {"type": "keys", "keys": ["KEY_A"]}; self.load()
        self.g.press("g9"); self.g.load(self.c); self.assertEqual(self.out.held(), set())
        self.g.release("g9"); self.assertEqual(self.out.held(), set())


class ConfigTests(unittest.TestCase):
    def test_default_is_valid_and_stable(self):
        c = cfg.default_config(); self.assertEqual(cfg.normalize(c), c)
    def test_garbage(self):
        for raw in (None, [], {}, {"profiles": [1, {"dpi": 3, "buttons": {"back": {"type": "mouse"}}}]},
                    {"profiles": [{"dpi": {"stages": ["x", 10**9, True]}, "lighting": {"logo": {"color": "red"}}}],
                     "macros": [{"steps": [None, {"do": "tap", "code": "KEY_NOPE"}]}]}):
            c = cfg.normalize(raw); self.assertEqual(cfg.normalize(c), c)
    def test_save_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x", "c.json"); c = cfg.default_config(); cfg.save(c, path)
            self.assertEqual(cfg.load(path), c); self.assertEqual(os.listdir(os.path.dirname(path)), ["c.json"])


if __name__ == "__main__":
    unittest.main()
