# G502 Manager

A G HUB-style app for the wired Logitech G502 Proteus Spectrum (`046d:c332`) on KDE Plasma / Wayland:
per-program profiles, a G-Shift layer, macros, DPI levels and lighting.

## Install

    sudo sh system/setup-root.sh   # once: packages and device access
    sh install.sh                  # as yourself; run again to update

Then open **G502 Manager** from the application menu. Remove it with `sh uninstall.sh`.

## How it works

- Onboard slot 1 is set up so the nine extra buttons send F13–F21 from the mouse's keyboard interface.
  A user service grabs only that interface and performs the configured actions through a virtual
  keyboard and mouse. Movement and left/right click are never intercepted.
- DPI and lighting changes are temporary commands, so switching profiles doesn't wear the mouse's
  flash memory. Flash is written only when slot 1 is first prepared or the polling rate changes.
- A small KWin script reports the focused window, for automatic profile switching.
- When the service stops, the mouse returns to onboard slot 2. Slots 2 and 3 are never written.

## Limits

- Left and right click can't be remapped, to keep them free of software delay.
- The device rule lets any program running as the logged-in user create virtual input devices.
- Don't edit slot 1 in Piper while using this.

## Troubleshooting

    systemctl --user status g502-manager
    journalctl --user -u g502-manager -e

Tests: `python3 -m unittest discover -s tests`. Original onboard settings: `backup/original-onboard.json`.
