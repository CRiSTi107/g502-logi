#!/bin/sh
# Removes G502 Manager for the current user. Your settings in ~/.config/g502-manager are kept.
systemctl --user disable --now g502-manager.service
rm -f "$HOME/.config/systemd/user/g502-manager.service" "$HOME/.local/share/applications/g502-manager.desktop"
rm -rf "$HOME/.local/share/g502-manager"
systemctl --user daemon-reload
echo "Removed. To also remove the device rule:"
echo "  sudo rm /etc/udev/rules.d/70-g502-manager.rules /etc/modules-load.d/g502-manager.conf"
