#!/usr/bin/env bash
# PC Cleaner installer (current user only). Works on Arch, Debian/Ubuntu/Mint,
# Fedora, openSUSE and read-only systems like SteamOS and Bazzite.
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

# ---- which system is this? ----
ID=""; ID_LIKE=""
[ -r /etc/os-release ] && . /etc/os-release
FAMILY="$ID $ID_LIKE"
READONLY=0
if [ -e /run/ostree-booted ] || [ "$ID" = "steamos" ]; then READONLY=1; fi
echo "==> Detected: ${PRETTY_NAME:-Linux}$([ $READONLY = 1 ] && echo ' (read-only system)')"

have_qt() { python3 -c "import PyQt6.QtWidgets" 2>/dev/null; }

# ---- system packages (skipped on read-only systems; they use a private copy of PyQt6 below) ----
if [ $READONLY = 0 ]; then
    echo "==> Installing dependencies (you may be asked for your password)…"
    case " $FAMILY " in
        *" arch "*|*" archlinux "*|*" cachyos "*|*" endeavouros "*|*" manjaro "*)
            sudo pacman -S --needed --noconfirm python-pyqt6 pacman-contrib libnotify polkit || \
                echo "   Couldn't install everything. If this keeps failing, run: sudo pacman -Syu" ;;
        *" debian "*|*" ubuntu "*|*" linuxmint "*)
            sudo apt-get update -qq || true
            sudo apt-get install -y python3-pyqt6 python3-venv libnotify-bin libxcb-cursor0 || true
            command -v pkexec >/dev/null || sudo apt-get install -y pkexec || sudo apt-get install -y policykit-1 || true ;;
        *" fedora "*|*" rhel "*|*" centos "*|*" nobara "*)
            sudo dnf install -y python3-pyqt6 libnotify polkit || true ;;
        *" suse "*|*" opensuse "*|*" opensuse-leap "*|*" opensuse-tumbleweed "*)
            sudo zypper --non-interactive install python3-qt6 python3-PyQt6 libnotify-tools polkit 2>/dev/null || \
                sudo zypper --non-interactive install python3-PyQt6 libnotify-tools polkit || true ;;
        *)
            echo "   Unknown distro: install PyQt6 for Python 3 yourself (the installer will try pip next)." ;;
    esac
else
    echo "==> Read-only system: not touching system packages."
fi

# ---- PyQt6: use the system one if it works, otherwise a private copy in the app folder ----
mkdir -p "$LIB"
if have_qt; then
    echo "==> PyQt6 found."
else
    echo "==> Setting up a private copy of PyQt6 (one-time download)…"
    python3 -m venv --system-site-packages "$LIB/venv" 2>/dev/null || python3 -m venv "$LIB/venv" || {
        echo "Couldn't create a Python environment. Install python3-venv (Debian/Ubuntu) and try again."; exit 1; }
    "$LIB/venv/bin/pip" install --quiet PyQt6 || { echo "Couldn't download PyQt6. Check your internet connection and try again."; exit 1; }
fi

echo "==> Copying the app…"
install -Dm644 cleaner_engine.py "$LIB/cleaner_engine.py"
install -Dm755 pc_cleaner.py "$LIB/pc_cleaner.py"
mkdir -p "$(dirname "$BIN")"
cat > "$BIN" <<EOF
#!/bin/sh
PY=python3
[ -x "$LIB/venv/bin/python" ] && PY="$LIB/venv/bin/python"
exec "\$PY" "$LIB/pc_cleaner.py" "\$@"
EOF
chmod +x "$BIN"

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
Keywords=clean;junk;cache;disk;space;
EOF

echo "==> Setting up the daily low-space warning…"
mkdir -p "$UNITS"
cat > "$UNITS/pc-cleaner-check.service" <<EOF
[Unit]
Description=PC Cleaner low disk space check

[Service]
Type=oneshot
ExecStart=/usr/bin/env python3 "$LIB/pc_cleaner.py" --check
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

command -v pkexec >/dev/null || echo "Note: 'pkexec' (polkit) wasn't found. Cleaning system items needs it; user items work without."
update-desktop-database "$(dirname "$APPS")" 2>/dev/null || true
echo "==> Done! Open 'PC Cleaner' from your app menu."
