# G502 Manager

A G HUB-style app for the wired Logitech G502 Proteus Spectrum (`046d:c332`) on KDE Plasma / Wayland:
per-program profiles, a G-Shift layer, macros, DPI levels and lighting.

![Buttons tab](docs/buttons.png)

More: [DPI](docs/dpi.png) · [Lighting](docs/lighting.png) · [Macros](docs/macros.png)

## Requirements

- Logitech G502 Proteus Spectrum, USB ID `046d:c332` (check with `lsusb`)
- KDE Plasma 6 on Wayland, with systemd
- Debian 13 or a similar system. Without apt, install the Python packages yourself

## Install

    git clone https://github.com/CRiSTi107/g502-logi && cd g502-logi
    sudo sh system/setup-root.sh   # once: packages and device access
    sh install.sh                  # as yourself; run again to update

Then open **G502 Manager** from the application menu. Remove it with `sh uninstall.sh`.

## How it works

- One onboard slot is set up so the nine extra buttons send F13–F21 from the mouse's keyboard interface.
  A user service grabs only that interface and performs the configured actions through a virtual
  keyboard and mouse. Movement and left/right click are never intercepted.
- DPI and lighting changes are temporary commands, so switching profiles doesn't wear the mouse's
  flash memory. Flash is written only when the slot is first prepared or the polling rate changes.
- A small KWin script reports the focused window, for automatic profile switching.
- When the service stops, the mouse returns to the slot it was using before.

## What happens to the mouse's own memory

The app needs one of the three onboard slots. It takes an unused one if there is one, otherwise the last
one you aren't using. Before the first write it saves all slots to `~/.config/g502-manager/onboard-backup-*.json`.
`sh uninstall.sh` puts the slot back.

## Limits

- Tested only on one mouse, on Debian 13 with KDE Plasma 6.3. Other G502 models are not supported.
- Left and right click can't be remapped, to keep them free of software delay.
- The device rule lets any program running as the logged-in user create virtual input devices.
- Don't edit the app's onboard slot in Piper while using this.

## Troubleshooting

    systemctl --user status g502-manager
    journalctl --user -u g502-manager -e

Tests: `python3 -m unittest discover -s tests`

Working on the code with an AI agent? See [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE). PyQt6, which is installed separately, is licensed under the GPL.

This is an unofficial project, not affiliated with or endorsed by Logitech.
