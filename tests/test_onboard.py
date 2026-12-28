import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from g502.hidpp import HidppError, crc_ccitt, sector_is_valid
from g502.onboard import Onboard, has_our_buttons, is_enabled


def sealed(data):
    data = bytes(data).ljust(254, b"\xff")
    return data + crc_ccitt(data).to_bytes(2, "big")


def directory(*enabled):
    return sealed(b"".join(bytes([0, n, e, 0]) for n, e in enumerate(enabled, 1)))


class FakeMouse:
    def __init__(self, enabled, active):
        self.sectors = {0: directory(*enabled)}
        for n in (1, 2, 3):
            self.sectors[n] = sealed(bytes([1, n]) + bytes(150))
            self.sectors[0x100 | n] = bytes([1, 0x40 + n]) + bytes(254)     # factory copies have no checksum
        self.active, self.writes = active, []
    def memory_info(self): return 3, 11, 256
    def read_sector(self, n): return self.sectors[n]
    def write_sector(self, n, data): self.writes.append(n); self.sectors[n] = sealed(data[:-2])
    def get_slot(self): return self.active
    def set_slot(self, n): self.active = n


class OnboardTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(); self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "onboard.json")
    def run_on(self, mouse, method, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return getattr(Onboard(mouse, self.path), method)(*args)

    def test_keeps_slot_in_use_and_undoes_exactly(self):
        for enabled, active, expected in (((1, 0, 0), 1, 2), ((0, 1, 0), 2, 1), ((1, 1, 1), 3, 2), ((1, 1, 1), 1, 3)):
            with self.subTest(enabled=enabled, active=active):
                if os.path.exists(self.path): os.unlink(self.path)
                mouse = FakeMouse(enabled, active); before = dict(mouse.sectors)
                self.run_on(mouse, "activate", 1000)
                self.assertEqual(mouse.active, expected)
                self.assertTrue(has_our_buttons(mouse.sectors[expected]))
                self.assertTrue(is_enabled(mouse.sectors[0], expected))
                self.assertTrue(set(mouse.writes) <= {0, expected})
                self.run_on(mouse, "release"); self.assertEqual(mouse.active, active)
                self.run_on(mouse, "activate", 1000); self.run_on(mouse, "undo")
                self.assertEqual(mouse.sectors, before); self.assertEqual(mouse.active, active)
                for f in os.listdir(self.folder.name): os.unlink(os.path.join(self.folder.name, f))

    def test_second_start_writes_nothing(self):
        mouse = FakeMouse((0, 1, 0), 2); self.run_on(mouse, "activate", 1000); mouse.writes.clear()
        self.run_on(mouse, "activate", 1000); self.assertEqual(mouse.writes, [])
        os.unlink(self.path); self.run_on(mouse, "activate", 1000); self.assertEqual(mouse.writes, [])
        self.run_on(mouse, "release"); self.assertEqual(mouse.active, 2)

    def test_polling_rate_change_makes_no_new_backup(self):
        mouse = FakeMouse((0, 1, 0), 2); self.run_on(mouse, "activate", 1000); files = os.listdir(self.folder.name)
        self.run_on(mouse, "activate", 125); self.assertEqual(mouse.sectors[1][0], 8)
        self.assertEqual(os.listdir(self.folder.name), files)

    def test_blank_slot_uses_factory_copy(self):
        mouse = FakeMouse((0, 1, 0), 2); mouse.sectors[1] = b"\xff" * 256
        self.run_on(mouse, "activate", 1000); self.assertEqual(mouse.sectors[1][1], 0x41)
        self.assertTrue(sector_is_valid(mouse.sectors[1]))

    def test_interrupted_write_keeps_the_good_backup(self):
        mouse = FakeMouse((0, 1, 0), 2); before = dict(mouse.sectors); write = mouse.write_sector
        def broken(n, data):
            mouse.sectors[n] = data[:100] + b"\0" * 156
            raise HidppError("unplugged")
        mouse.write_sector = broken
        with self.assertRaises(HidppError): self.run_on(mouse, "activate", 1000)
        mouse.write_sector = write; self.run_on(mouse, "activate", 1000)
        self.assertTrue(has_our_buttons(mouse.sectors[1])); self.run_on(mouse, "undo")
        self.assertEqual(mouse.sectors, before)

    def test_brand_new_mouse(self):
        mouse = FakeMouse((1, 1, 1), 0x101)
        for n in range(4): mouse.sectors[n] = b"\xff" * 256
        self.run_on(mouse, "activate", 1000); self.assertEqual(mouse.active, 3)
        for n in range(4): self.assertTrue(sector_is_valid(mouse.sectors[n]))
        for n in (1, 2, 3): self.assertTrue(is_enabled(mouse.sectors[0], n))
        self.assertFalse(has_our_buttons(mouse.sectors[1]))
        self.run_on(mouse, "undo"); self.assertEqual(mouse.active, 1)
        self.assertFalse(has_our_buttons(mouse.sectors[3])); self.assertEqual(mouse.sectors[3][1], 0x43)

    def test_damaged_directory_is_left_alone(self):
        mouse = FakeMouse((0, 1, 0), 2); mouse.sectors[0] = b"\0" * 256
        with self.assertRaises(HidppError): self.run_on(mouse, "activate", 1000)
        self.assertEqual(mouse.writes, [])


if __name__ == "__main__":
    unittest.main()
