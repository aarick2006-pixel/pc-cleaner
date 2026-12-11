<h1 align="center">🧹 PC Cleaner</h1>

<p align="center">
  <b>Free up disk space on Linux in one click, and see exactly what goes before it does.</b><br>
  Works on Arch, Debian/Ubuntu/Mint, Fedora, openSUSE, SteamOS and Bazzite. Knows about your package manager, Flatpak, Snap and Steam.
</p>

<p align="center">
  <img src="screenshots/scan.png" width="560" alt="PC Cleaner after a scan">
</p>

## Why another cleaner?

Most Linux cleaners are either dated (BleachBit), abandoned (Stacer) or only clear browser history (Sweeper). None of them know about the things that actually fill up a gaming PC, and none of them adapt to your distro. PC Cleaner detects what you run and only shows what applies.

## Works on

| Distro family | Examples | Package cleaning |
|---|---|---|
| **Arch** | Arch, CachyOS, EndeavourOS, Manjaro | pacman cache (keeps the newest 2 versions), AUR build cache, orphans |
| **Debian / Ubuntu** | Debian, Ubuntu, Linux Mint, Pop!_OS | apt cache, unused packages and old kernels |
| **Fedora** | Fedora, Nobara | dnf cache, unused packages |
| **openSUSE** | Tumbleweed, Leap | zypper cache |
| **Read-only systems** | SteamOS, Bazzite, Silverblue | rpm-ostree update cache (Bazzite); the system itself is never touched |
| **Any distro** | all of the above | Flatpak unused runtimes, Snap old versions, logs, Steam, browser caches, trash |

Rows that don't apply to your PC aren't shown, so an Ubuntu user never sees pacman.

## What it cleans

| | What | Safe? |
|---|---|---|
| **Packages** | Package manager caches (see above) | ✅ |
| | Unused packages / orphans, old kernels (shown as a list first) | ⚠ off by default |
| **Flatpak and Snap** | Unused Flatpak runtimes, old Snap revisions | ✅ |
| **Logs and crashes** | systemd journal trimmed to the newest 200 MB, crash dumps | ✅ |
| **Games** | Steam shader cache of games you've uninstalled (every library, including other drives) | ✅ |
| | Proton prefixes of uninstalled games | ⚠ off by default, may hold saves |
| **App caches** | Browser caches (skipped while the browser is open), thumbnails, pip/npm/Go caches | ✅ |
| **Trash** | Your trash bin | ⚠ off by default, permanent |

## Features

- **One screen, one button.** Scan, check, clean.
- **See before you delete.** Every category opens up to show each item, what's inside it and how much space it takes.
- **Toggle anything off.** Your choices are remembered.
- **Knows your drives.** Gauges for / and /home that animate down as you clean, and each category says which drive it frees space on.
- **Before and after report.** "System: 92% → 79% full · free space 2.6 GB → 6.6 GB."
- **One password prompt** for all the system-level cleaning (through polkit), never more.
- **Big file finder.** See what's eating your space and move it to the trash (restorable).
- **Low-space warning.** A daily background check sends a notification if a drive goes over 85%.
- **Follows your theme.** Light or dark, using your KDE accent colour.

<p align="center">
  <img src="screenshots/done.png" width="440" alt="Before and after report">
  <img src="screenshots/light.png" width="440" alt="Light theme">
</p>

## Install

```bash
git clone https://github.com/aarick2006-pixel/pc-cleaner.git
cd pc-cleaner
bash install.sh
```

The installer detects your distro, installs PyQt6 (and the few small helpers it needs) with your package manager, adds **PC Cleaner** to your app menu and turns on the daily low-space check. On read-only systems like SteamOS and Bazzite it doesn't touch the system at all: it keeps a private copy of PyQt6 in `~/.local/share/pc-cleaner`.

To remove it: `bash install.sh --uninstall`

Run without installing: `python3 pc_cleaner.py`. To run the space check by hand: `python3 pc_cleaner.py --check`

## Safety

- Nothing is deleted during a scan.
- It only ever deletes inside caches, your trash and Steam's leftover folders for uninstalled games. If a Steam library drive isn't mounted, the Steam items are turned off instead of guessing which games are installed. Your documents, photos, saves of installed games and game installs are never touched.
- Anything that isn't 100% safe is off by default and asks again before cleaning.
- System cleaning uses your distro's own tools (`paccache`, `apt-get clean`, `dnf clean`, `zypper clean`, `journalctl --vacuum-size`, `flatpak uninstall --unused`…) rather than deleting files by hand.
- After cleaning, every item is measured again, so the report shows what was really freed. Anything that failed is marked as failed.
