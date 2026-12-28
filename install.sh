#!/bin/sh
# Installs (or updates) G502 Manager for the current user. Run WITHOUT sudo.
set -e
[ "$(id -u)" != 0 ] || { echo "Run this without sudo."; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
if [ ! -e /etc/udev/rules.d/70-g502-manager.rules ]; then
    echo "First run: sudo sh $here/system/setup-root.sh"; exit 1
fi
app="$HOME/.local/share/g502-manager"
mkdir -p "$app/g502" "$HOME/.config/systemd/user" "$HOME/.local/share/applications"
install -m 644 "$here"/g502/*.py "$here"/g502/*.js "$app/g502/"
install -m 644 "$here/system/g502-manager.service" "$HOME/.config/systemd/user/"
sed "s|@APPDIR@|$app|" "$here/system/g502-manager.desktop" > "$HOME/.local/share/applications/g502-manager.desktop"
systemctl --user daemon-reload
systemctl --user enable g502-manager.service
systemctl --user restart g502-manager.service
echo "Installed. Open 'G502 Manager' from the application menu."
