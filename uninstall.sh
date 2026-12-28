#!/bin/sh
# Removes G502 Manager for the current user and undoes its change to the mouse's memory.
# Your settings and the memory backup in ~/.config/g502-manager are kept.
app="$HOME/.local/share/g502-manager"
systemctl --user disable --now g502-manager.service
[ -d "$app" ] && (cd "$app" && /usr/bin/python3 -m g502 undo-onboard)
rm -f "$HOME/.config/systemd/user/g502-manager.service" "$HOME/.local/share/applications/g502-manager.desktop"
rm -rf "$app"
systemctl --user daemon-reload
echo "Removed. To also remove the device rule:"
echo "  sudo rm /etc/udev/rules.d/70-g502-manager.rules /etc/modules-load.d/g502-manager.conf"
