<h1 align="center">🧹 PC Cleaner</h1>

<p align="center">
  <b>Free up disk space on Arch Linux in one click, and see exactly what goes before it does.</b><br>
  Made for KDE Plasma. Knows about pacman, AUR helpers and Steam.
</p>

<p align="center">
  <img src="screenshots/scan.png" width="560" alt="PC Cleaner after a scan">
</p>

## Why another cleaner?

Most Linux cleaners are either dated (BleachBit), abandoned (Stacer) or only clear browser history (Sweeper). None of them know about the things that actually fill up an Arch gaming PC:

| | What it cleans | Safe? |
|---|---|---|
| **Packages** | Old pacman package versions (keeps the newest 2 so you can still downgrade), uninstalled packages' cache, yay/paru build cache | ✅ |
| | Orphaned packages (shown as a list first) | ⚠ off by default |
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

This installs `python-pyqt6`, `pacman-contrib` and `libnotify` if they're missing, adds **PC Cleaner** to your app menu and turns on the daily low-space check.

To remove it: `bash install.sh --uninstall`

Run without installing: `python3 pc_cleaner.py`. To run the space check by hand: `python3 pc_cleaner.py --check`

## Safety

- Nothing is deleted during a scan.
- It only ever deletes inside caches, your trash and Steam's leftover folders for uninstalled games. Your documents, photos, saves of installed games and game installs are never touched.
- Anything that isn't 100% safe is off by default and asks again before cleaning.
- System cleaning uses the standard tools (`paccache`, `journalctl --vacuum-size`, `pacman -Rns`) rather than deleting files by hand.

## License

[MIT](LICENSE)
