#!/bin/sh
# The only part of G502 Manager that needs admin rights. Run with: sudo sh system/setup-root.sh
set -e
[ "$(id -u)" = 0 ] || { echo "Please run with sudo."; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
if command -v apt-get >/dev/null; then
    apt-get install -y python3-evdev python3-dbus python3-gi python3-pyqt6 python3-pyqt6.qtsvg
else
    echo "No apt here. Install these for the system Python yourself: evdev, dbus-python, PyGObject, PyQt6."
fi
install -m 644 "$here/70-g502-manager.rules" /etc/udev/rules.d/70-g502-manager.rules
echo uinput > /etc/modules-load.d/g502-manager.conf
modprobe uinput
udevadm control --reload
udevadm trigger --action=change --subsystem-match=input --subsystem-match=hidraw --subsystem-match=misc
udevadm settle
echo "Done: device access is set up."
