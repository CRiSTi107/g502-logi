"""Prepare one onboard slot of the mouse, and give the mouse back afterwards.

In our slot the nine remappable buttons send F13..F21 from the mouse's own
keyboard interface. The service grabs only that interface, so movement and
left/right click never pass through software.

The whole onboard memory is backed up before the first write, an unused slot is
preferred, and the slot that was active before is remembered and restored.
"""
import json
import os
import time

from .config import CONFIG_DIR
from .hidpp import HidppError, sector_is_valid

STATE_PATH = os.path.join(CONFIG_DIR, "onboard.json")
KEY_F13, USAGE_F13 = 183, 0x68      # evdev code and HID usage; both run on consecutively
BUTTONS_OFFSET, BUTTON_SIZE = 32, 4
FACTORY = 0x100                     # read-only factory copy of each sector
DIRECTORY = 0

# onboard button index -> id used in the configuration
BUTTONS = {2: "middle", 3: "back", 4: "forward", 5: "sniper", 6: "dpi_down",
           7: "dpi_up", 8: "g9", 9: "tilt_right", 10: "tilt_left"}
KEYCODES = {KEY_F13 + n: name for n, name in enumerate(BUTTONS.values())}


def _button_position(index):
    start = BUTTONS_OFFSET + index * BUTTON_SIZE
    return slice(start, start + BUTTON_SIZE)


def has_our_buttons(sector):
    return all(sector[_button_position(index)] == bytes([0x80, 0x02, 0, USAGE_F13 + n])
               for n, index in enumerate(BUTTONS))


def with_our_buttons(sector, report_rate):
    data = bytearray(sector)
    data[0] = 1000 // report_rate
    for n, index in enumerate(BUTTONS):
        data[_button_position(index)] = bytes([0x80, 0x02, 0, USAGE_F13 + n])
    return bytes(data)


def _entry(directory, slot):
    """Position of a slot's enabled flag. Entries are: sector (2 bytes), enabled, unused."""
    for start in range(0, 64, 4):
        sector = int.from_bytes(directory[start:start + 2], "big")
        if sector == 0xFFFF:
            break
        if sector == slot:
            return start + 2
    raise HidppError(f"slot {slot} is missing from the mouse's directory")


def is_enabled(directory, slot):
    return directory[_entry(directory, slot)] == 1


def with_enabled(directory, slot, enabled):
    data = bytearray(directory)
    data[_entry(directory, slot)] = int(enabled)
    return bytes(data)


def is_blank(sector):
    return set(sector) == {0xFF}


def factory_directory(slots, size):
    """A directory with every slot enabled, which is how the mouse is shipped."""
    entries = b"".join(bytes([0, slot, 1, 0]) for slot in slots) + bytes([0xFF, 0xFF, 0, 0])
    return entries.ljust(size, b"\xff")


class Onboard:
    def __init__(self, mouse, state_path=STATE_PATH):
        self.mouse, self.state_path = mouse, state_path
        try:
            with open(state_path, encoding="utf-8") as f:
                self.state = json.load(f)
        except (FileNotFoundError, ValueError):
            self.state = {}

    def _save_state(self):
        os.makedirs(os.path.dirname(self.state_path), exist_ok=True)
        temp = self.state_path + ".new"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=2)
        os.replace(temp, self.state_path)

    def _choose_slot(self, slots, directory, active):
        saved = self.state.get("slot")
        if saved in slots:
            return saved
        for slot in slots:                              # e.g. the state file was deleted
            if has_our_buttons(self.mouse.read_sector(slot)):
                return slot
        unused = [s for s in slots if not is_enabled(directory, s) and s != active]
        if unused:
            return unused[0]
        return [s for s in slots if s != active][-1]    # all in use: the backup covers it

    def backup(self, slots):
        """Save every profile slot and the directory to a new file. Returns its path."""
        folder = os.path.dirname(self.state_path)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"onboard-backup-{time.strftime('%Y%m%d-%H%M%S')}.json")
        sectors = {str(n): self.mouse.read_sector(n).hex() for n in (DIRECTORY, *slots)}
        with open(path, "x", encoding="utf-8") as f:
            json.dump({"sectors": sectors}, f, indent=2)
        return path

    def activate(self, report_rate):
        """Switch the mouse to our slot, writing flash only if the slot isn't right yet."""
        slots = list(range(1, self.mouse.memory_info()[0] + 1))
        directory = self.mouse.read_sector(DIRECTORY)
        brand_new = is_blank(directory)
        if brand_new:                                   # still running from its factory copies
            directory = factory_directory(slots, len(directory))
        elif not sector_is_valid(directory):
            raise HidppError("the mouse's profile directory is damaged; not touching it")
        active = self.mouse.get_slot() & 0xFF           # 0x0101 means the factory copy of slot 1
        slot = self._choose_slot(slots, directory, active)
        if active != slot and active in slots:
            self.state["previous"] = active
        current = self.mouse.read_sector(slot)
        # Keep the first backup of a slot: after an interrupted write its content is no longer the original.
        if not has_our_buttons(current) and not (self.state.get("slot") == slot and self.state.get("backup")):
            self.state["backup"] = self.backup(slots)
            print(f"Onboard memory saved to {self.state['backup']}; using slot {slot}", flush=True)
        self.state["slot"] = slot
        self._save_state()

        if brand_new:                                   # the directory needs every slot to be usable
            for other in slots:
                if other != slot and not sector_is_valid(self.mouse.read_sector(other)):
                    self.mouse.write_sector(other, self.mouse.read_sector(FACTORY | other))
        usable = sector_is_valid(current)
        wanted = with_our_buttons(current if usable else self.mouse.read_sector(FACTORY | slot), report_rate)
        if not usable or wanted[:-2] != current[:-2]:
            self.mouse.write_sector(slot, wanted)
        if brand_new or not is_enabled(directory, slot):
            self.mouse.write_sector(DIRECTORY, with_enabled(directory, slot, True))
        self.mouse.set_slot(slot)

    def release(self):
        """Return to the slot that was active before we took over."""
        slot = self.state.get("slot")
        previous = self.state.get("previous")
        if previous is None and slot:
            directory = self.mouse.read_sector(DIRECTORY)
            others = [s for s in range(1, self.mouse.memory_info()[0] + 1)
                      if s != slot and is_enabled(directory, s)]
            previous = others[0] if others else None
        if previous:
            self.mouse.set_slot(previous)

    def undo(self):
        """Put our slot back exactly as it was in the backup. Other slots are left alone."""
        slot, path = self.state.get("slot"), self.state.get("backup")
        if not slot or not path:
            raise HidppError("there is no backup to restore")
        with open(path, encoding="utf-8") as f:
            saved = {int(n): bytes.fromhex(data) for n, data in json.load(f)["sectors"].items()}
        self.release()
        usable = sector_is_valid(saved[slot])
        self.mouse.write_sector(slot, saved[slot] if usable else self.mouse.read_sector(FACTORY | slot))
        directory = self.mouse.read_sector(DIRECTORY)
        was_enabled = is_blank(saved[DIRECTORY]) or is_enabled(saved[DIRECTORY], slot)
        wanted = with_enabled(directory, slot, was_enabled)
        if wanted != directory:
            self.mouse.write_sector(DIRECTORY, wanted)
        self.state = {"backup": path}
        self._save_state()
        return slot
