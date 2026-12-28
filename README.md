# G502 Manager: a Logitech G HUB alternative for the G502 on Linux

Customize a wired **Logitech G502 Proteus Spectrum** gaming mouse (`046d:c332`) on **Linux with KDE Plasma 6
and Wayland**. Remap buttons, record macros, set DPI and RGB lighting, and switch profiles automatically
for each game or program.

![G502 Manager window on Linux: Logitech G502 button remapping with a profile for a game](docs/buttons.png)

## Features

- **Per-program profiles:** buttons, DPI and lighting change when you focus a game or program
- **Button remapping:** keys, shortcuts, mouse buttons, scrolling, typed text, or launching a program
- **G-Shift:** hold one button to give the others a second action
- **Macros:** record or build them; play once, repeat while held, or toggle on and off
- **DPI:** up to 8 levels per profile, plus a DPI shift (sniper) button
- **RGB lighting:** solid, breathing or colour cycle, separately for the logo and the DPI lights
- **No added delay** to movement and left/right click, which never pass through the software

Website: https://cristi107.github.io/g502-logi/

Screenshots: [macro editor](docs/macros.png) · [DPI levels](docs/dpi.png) · [RGB lighting](docs/lighting.png)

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

## Questions

**Does Logitech G HUB run on Linux?**
Logitech doesn't offer a Linux version. This app covers the main G HUB features for one mouse, the G502
Proteus Spectrum.

**How is this different from Piper?**
[Piper](https://github.com/libratbag/piper) supports many mice and saves settings on the mouse itself, so they
work without any software running. G502 Manager supports one mouse and runs in the background, which allows
per-program profiles, launching programs, typing text and macros that toggle.

**Does it work with the G502 HERO, LIGHTSPEED, G502 X or Proteus Core?**
Not at the moment. Run `lsusb`: only `046d:c332` is supported.

**Does it work on GNOME, or on X11?**
It is only tested on KDE Plasma with Wayland. Automatic profile switching needs KDE's window manager, KWin.

**Do my settings work on another computer?**
No. Profiles live in `~/.config/g502-manager/config.json` and need the app running.

## Troubleshooting

    systemctl --user status g502-manager
    journalctl --user -u g502-manager -e

Tests: `python3 -m unittest discover -s tests`

Working on the code with an AI agent? See [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE). PyQt6, which is installed separately, is licensed under the GPL.

This is an unofficial project, not affiliated with or endorsed by Logitech.
