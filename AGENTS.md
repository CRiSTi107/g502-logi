# Guide for coding agents

G502 Manager customizes a wired Logitech G502 Proteus Spectrum (`046d:c332`) on KDE Plasma / Wayland.
Python 3 with system packages only (evdev, dbus, gi, PyQt6); no virtualenv, no build step.
See [README.md](README.md) for the user's view.

## Commands

    python3 -m unittest discover -s tests   # no mouse needed
    sh install.sh                           # copy to ~/.local/share/g502-manager and restart the service
    journalctl --user -u g502-manager -e    # service log
    python3 -m g502 gui                     # run the window from the source tree

The service runs the **installed copy**, not the source tree: run `install.sh` after changing it.
Only one service instance can run. `system/setup-root.sh` needs sudo, so ask the user to run it.

## Layout

| File | Purpose |
| --- | --- |
| `g502/config.py` | JSON format, defaults, `normalize()` validation, atomic save |
| `g502/engine.py` | Pure logic: layers, macros, DPI, profile choice. No device access |
| `g502/daemon.py` | Service: evdev input, uinput output, D-Bus `io.github.G502Manager`, KWin, systemd |
| `g502/hidpp.py` | HID++ 2.0: temporary DPI and lighting, active slot, memory sectors |
| `g502/onboard.py` | Picks, backs up, prepares and restores one onboard slot |
| `g502/text.py` | Character to key codes, via libxkbcommon |
| `g502/kwin_tracker.js` | KWin script reporting the focused window |
| `g502/gui.py`, `g502/widgets.py` | PyQt6 window |
| `docs/` | Website, published by GitHub Pages from `main`; one static page without dependencies |

Flow: button -> F13-F21 from the mouse's keyboard interface -> `daemon` -> `engine` -> virtual devices.
The window saves the config file, then calls `Reload` on the service.

## Rules

- Write only the slot chosen by `Onboard` (and the directory), and only after `backup()`. The one exception is
  a brand-new mouse, whose blank slots are filled from their factory copies.
- Don't write flash on profile switches. Use the temporary HID++ commands; `Onboard.activate()` writes
  only when the slot differs from what is needed.
- Never grab the mouse's pointer interface. Movement and left/right click must stay native.
- Every key pressed must be released, including on profile switch, reload, unplug and exit.
- A repeating macro must always yield to the main loop (`MIN_LOOP_MS`).
- Keep `engine.py` free of device, D-Bus and Qt imports, and add a test for each behaviour change.
- New action or step types need changes in `config.py` (validation), `engine.py` and `widgets.py`/`gui.py`.
- `normalize()` must accept any input, and normalizing twice must give the same result.
- Don't commit a user's config, serial numbers or home paths.

## Hardware facts (read from a real c332)

- 16 sectors of 256 bytes: sector 0 is the directory, 1-3 are the profile slots, the rest is for macros.
- Factory copies are read-only at sector 0x100 + slot, without a valid checksum. All slots ship enabled.
- Sectors end in a CRC-CCITT checksum. Slots count from 1 over HID++ and from 0 in ratbagd.
- We don't use ratbagd: 0.18 reported the wrong active slot, hides the onboard G-Shift layer (byte 96 of a
  profile, 4 bytes per button) and left stray modifier bytes in key mappings.
- `evdev.UInput` waits 2 s per device looking for a node we can't read; `WriteOnlyUInput` avoids that.

## Known gaps

- Only USB ID `046d:c332` is supported. Automatic profile switching supports only KWin.
- `setup-root.sh` installs packages only with apt.
- The brand-new (blank memory) path is tested only against a fake mouse.
