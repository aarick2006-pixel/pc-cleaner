#!/usr/bin/env bash
# PC Cleaner installer (current user only).
# Usage: bash install.sh             install
#        bash install.sh --uninstall remove
set -e
cd "$(dirname "$0")"

LIB="$HOME/.local/share/pc-cleaner"
BIN="$HOME/.local/bin/pc-cleaner"
APPS="$HOME/.local/share/applications/pc-cleaner.desktop"
UNITS="$HOME/.config/systemd/user"

if [ "$1" = "--uninstall" ]; then
    systemctl --user disable --now pc-cleaner-check.timer 2>/dev/null || true
    rm -rf "$LIB" "$BIN" "$APPS" "$UNITS/pc-cleaner-check.service" "$UNITS/pc-cleaner-check.timer"
    systemctl --user daemon-reload 2>/dev/null || true
    echo "PC Cleaner removed."
    exit 0
fi

echo "==> Installing dependencies…"
if command -v pacman >/dev/null; then
    # pacman-contrib gives paccache (safe package cache trimming), libnotify gives notifications
    sudo pacman -S --needed --noconfirm python-pyqt6 pacman-contrib libnotify polkit || {
        echo "Couldn't install the dependencies. Update your system first (sudo pacman -Syu) and run this again."
        exit 1
    }
else
    echo "Note: PC Cleaner is made for Arch-based systems. Package-cache cleaning will be unavailable."
fi

echo "==> Copying the app…"
install -Dm644 cleaner_engine.py "$LIB/cleaner_engine.py"
install -Dm755 pc_cleaner.py "$LIB/pc_cleaner.py"
mkdir -p "$(dirname "$BIN")"
ln -sf "$LIB/pc_cleaner.py" "$BIN"

echo "==> Adding it to the app menu…"
mkdir -p "$(dirname "$APPS")"
cat > "$APPS" <<EOF
[Desktop Entry]
Type=Application
Name=PC Cleaner
GenericName=System Cleaner
Comment=Free up disk space in one click
Exec="$BIN"
Icon=edit-clear-all
Terminal=false
Categories=Utility;System;Qt;
Keywords=clean;junk;cache;disk;space;pacman;
EOF

echo "==> Setting up the daily low-space warning…"
mkdir -p "$UNITS"
cat > "$UNITS/pc-cleaner-check.service" <<EOF
[Unit]
Description=PC Cleaner low disk space check

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 "$LIB/pc_cleaner.py" --check
EOF
cat > "$UNITS/pc-cleaner-check.timer" <<EOF
[Unit]
Description=Check disk space every day

[Timer]
OnBootSec=10min
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload 2>/dev/null || true
systemctl --user enable --now pc-cleaner-check.timer 2>/dev/null || echo "   (couldn't enable the timer, skipping)"

update-desktop-database "$(dirname "$APPS")" 2>/dev/null || true
echo "==> Done! Open 'PC Cleaner' from your app menu."
