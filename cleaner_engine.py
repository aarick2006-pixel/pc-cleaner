"""
PC Cleaner engine: finds junk and removes it. No GUI code here.

Every cleanable thing is an Item. scan() measures it without deleting
anything. Cleaning happens in two ways:
  * root_commands(): shell commands run once, together, through pkexec
    (one password prompt for everything that needs root);
  * clean_user(): deletions inside your home / Steam libraries, run as you.
"""
import glob
import os
import re
import shlex
import shutil
import subprocess

HOME = os.path.expanduser("~")
XDG_CACHE = os.environ.get("XDG_CACHE_HOME", os.path.join(HOME, ".cache"))
XDG_DATA = os.environ.get("XDG_DATA_HOME", os.path.join(HOME, ".local", "share"))

MiB = 1024 ** 2
GiB = 1024 ** 3
UNITS = {"B": 1, "K": 1024, "KB": 1024, "KIB": 1024, "M": MiB, "MB": MiB, "MIB": MiB,
         "G": GiB, "GB": GiB, "GIB": GiB, "T": 1024 ** 4, "TB": 1024 ** 4, "TIB": 1024 ** 4}


# ───────────────────────── helpers ─────────────────────────

def human(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024


def parse_size(num, unit):
    return int(float(num) * UNITS.get(unit.upper().rstrip("."), 1))


def run(cmd, timeout=60):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                           timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, "LC_ALL": "C"})
        return r.returncode, r.stdout + r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def disk_size(path):
    """Bytes a file or folder really uses on disk. Never follows symlinks."""
    total = 0
    seen = set()
    try:
        st = os.lstat(path)
    except OSError:
        return 0
    if not os.path.isdir(path) or os.path.islink(path):
        return st.st_blocks * 512
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if st.st_nlink > 1 and not e.is_dir(follow_symlinks=False):
                        key = (st.st_dev, st.st_ino)
                        if key in seen:
                            continue
                        seen.add(key)
                    total += st.st_blocks * 512
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
        except OSError:
            continue
    return total


def children(path):
    try:
        return [os.path.join(path, n) for n in os.listdir(path)]
    except OSError:
        return []


def remove_path(path):
    """Delete a file or folder (symlinks are removed, never followed)."""
    try:
        if os.path.islink(path) or not os.path.isdir(path):
            os.remove(path)
        else:
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


def is_safe_user_path(path, extra_roots=()):
    """Only ever delete inside the home folder or a Steam library, never the root itself."""
    real = os.path.realpath(path)
    roots = [os.path.realpath(HOME)] + [os.path.realpath(r) for r in extra_roots]
    return any(real.startswith(r + os.sep) for r in roots)


def proc_running(names):
    code, out = run(["ps", "-eo", "comm="], timeout=5)
    running = set(out.split()) if code == 0 else set()
    return [n for n in names if n in running]


# ───────────────────────── which distro is this? ─────────────────────────

class Distro:
    def __init__(self):
        path = os.environ.get("PCC_OS_RELEASE", "/etc/os-release")
        info = {}
        try:
            with open(path, errors="replace") as f:
                for line in f:
                    if "=" in line and not line.startswith("#"):
                        k, v = line.rstrip("\n").split("=", 1)
                        info[k] = v.strip().strip('"')
        except OSError:
            pass
        self.id = info.get("ID", "").lower()
        self.like = set(info.get("ID_LIKE", "").lower().split())
        self.name = info.get("PRETTY_NAME") or info.get("NAME") or "Linux"
        # Read-only systems (SteamOS, Bazzite, Silverblue…): the package system isn't ours to touch.
        self.ostree = os.path.exists(os.environ.get("PCC_OSTREE", "/run/ostree-booted"))
        self.steamos = self.id in ("steamos", "holo")
        self.immutable = self.ostree or self.steamos

    def is_like(self, *names):
        return self.id in names or bool(self.like & set(names))


_DISTRO = None


def distro():
    global _DISTRO
    if _DISTRO is None:
        _DISTRO = Distro()
    return _DISTRO


FAMILIES = {
    "pacman": ("arch", "archlinux", "cachyos", "endeavouros", "manjaro", "garuda", "steamos", "holo"),
    "apt-get": ("debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin", "kali", "raspbian"),
    "dnf": ("fedora", "rhel", "centos", "rocky", "almalinux", "nobara", "bazzite"),
    "zypper": ("suse", "opensuse", "opensuse-leap", "opensuse-tumbleweed", "sles"),
}


def pkg_manager_blocked(tool):
    """None if package tool `tool` can be used, otherwise a ScanResult explaining why not.

    A tool is only used on its own distro family, so e.g. a stray `apt` on an Arch PC is ignored.
    If /etc/os-release can't be read we fall back to "is the tool installed".
    """
    d = distro()
    if not shutil.which(tool):
        return ScanResult(available=False, hidden=True, reason=f"{tool} isn't on this system")
    if (d.id or d.like) and not d.is_like(*FAMILIES.get(tool, ())):
        return ScanResult(available=False, hidden=True, reason=f"{tool} isn't used on {d.name}")
    if d.immutable:
        return ScanResult(available=False, hidden=True,
                          reason=f"{d.name} has a read-only system, packages aren't cleaned here")
    return None


SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._+:~-]*\Z")


def safe_names(names):
    return [n for n in names if SAFE_NAME.match(n)]


def sum_files(paths):
    return sum(disk_size(p) for p in paths)


# ───────────────────────── model ─────────────────────────

class ScanResult:
    def __init__(self, size=0, details=None, payload=None, available=True, reason="", note="", hidden=False):
        self.size = size              # bytes that cleaning would free
        self.details = details or []  # [(label, bytes)] shown when you expand the item
        self.payload = payload        # whatever clean needs (paths, package names…)
        self.available = available    # False = not on this system (e.g. no Steam)
        self.reason = reason          # why unavailable
        self.note = note              # short extra info ("Firefox is open, skipped")
        self.hidden = hidden          # True = doesn't apply to this PC, so don't show the row at all


class Item:
    id = ""
    name = ""
    note = ""              # one-line description
    default_on = True
    risky = ""             # warning text for items that aren't 100% safe
    needs_root = False
    location = HOME        # a path on the drive this frees space on

    def scan(self):
        raise NotImplementedError

    def root_commands(self, result):
        return []

    def clean_user(self, result):
        pass


# ───────────────────────── packages ─────────────────────────

class PacmanCache(Item):
    id = "pacman_cache"
    name = "Old package versions"
    note = "pacman cache · keeps the newest 2 of each, so you can still downgrade"
    needs_root = True
    location = "/var/cache/pacman/pkg"

    def scan(self):
        blocked = pkg_manager_blocked("pacman")
        if blocked:
            return blocked
        if not shutil.which("paccache"):
            return ScanResult(available=False, reason="Install pacman-contrib to enable this")
        def dry(args):
            _, out = run(["paccache", *args])
            m = re.search(r"disk space saved:\s*([\d.]+)\s*(\w+)", out)
            c = re.search(r"(\d+) candidate", out)
            return (parse_size(*m.groups()) if m else 0), (int(c.group(1)) if c else 0)
        old_all, n_old_all = dry(["-dk2"])        # old versions of every package
        old_un, n_old_un = dry(["-duk2"])         # …of which belong to uninstalled packages
        uninst, n_uninst = dry(["-duk0"])         # every cached file of uninstalled packages
        old_inst, n_old_inst = max(0, old_all - old_un), max(0, n_old_all - n_old_un)
        details = [(f"Older versions of installed packages (keeping 2) · {n_old_inst} files", old_inst),
                   (f"Packages you've uninstalled · {n_uninst} files", uninst)]
        return ScanResult(old_inst + uninst, details)

    def root_commands(self, result):
        return ["paccache -rk2", "paccache -ruk0"]


class AurCache(Item):
    id = "aur_cache"
    name = "AUR build cache"
    note = "yay / paru downloads and build files"
    location = XDG_CACHE

    def _dirs(self):
        return [d for d in (os.path.join(XDG_CACHE, "yay"), os.path.join(XDG_CACHE, "paru", "clone"))
                if os.path.isdir(d)]

    def scan(self):
        dirs = self._dirs()
        if not dirs:
            return ScanResult(available=False, hidden=True, reason="No yay or paru cache found")
        entries = [(p, disk_size(p)) for d in dirs for p in children(d)]
        entries.sort(key=lambda e: e[1], reverse=True)
        details = [(os.path.basename(p), s) for p, s in entries]
        return ScanResult(sum(s for _, s in entries), details, [p for p, _ in entries])

    def clean_user(self, result):
        for p in result.payload or []:
            if is_safe_user_path(p):
                remove_path(p)


class Orphans(Item):
    id = "orphans"
    name = "Orphaned packages"
    note = "installed as dependencies but nothing needs them anymore"
    default_on = False
    risky = "Check the list first: optional extras you use can show up here."
    needs_root = True
    location = "/usr"

    def scan(self):
        blocked = pkg_manager_blocked("pacman")
        if blocked:
            return blocked
        code, out = run(["pacman", "-Qdtq"])
        names = [n for n in out.split() if re.fullmatch(r"[a-z0-9@._+-]+", n)] if code == 0 else []
        if not names:
            return ScanResult(0, [], [])
        _, info = run(["pacman", "-Qi", *names])
        details = []
        for block in info.split("\n\n"):
            nm = re.search(r"^Name\s*:\s*(\S+)", block, re.M)
            sz = re.search(r"^Installed Size\s*:\s*([\d.]+)\s*(\S+)", block, re.M)
            if nm:
                details.append((nm.group(1), parse_size(*sz.groups()) if sz else 0))
        details.sort(key=lambda d: d[1], reverse=True)
        return ScanResult(sum(s for _, s in details), details, names)

    def root_commands(self, result):
        if not result.payload:
            return []
        return ["pacman -Rns --noconfirm " + " ".join(shlex.quote(n) for n in result.payload)]


# ───────────────────────── logs ─────────────────────────

class Journal(Item):
    id = "journal"
    name = "System logs"
    note = "systemd journal · trims it down to the newest 200 MB"
    needs_root = True
    location = "/var/log"
    KEEP = 200 * MiB

    def scan(self):
        if not shutil.which("journalctl"):
            return ScanResult(available=False, hidden=True, reason="systemd journal not found")
        _, out = run(["journalctl", "--disk-usage"])
        m = re.search(r"take up\s+([\d.]+)\s*([KMGT]?)", out)
        reported = parse_size(m.group(1), m.group(2) or "B") if m else 0
        # Measure the files directly too: as a normal user journalctl may only count your own logs.
        archived = active = 0
        for d in children("/var/log/journal"):
            for f in children(d):
                n = disk_size(f)
                if "@" in os.path.basename(f):
                    archived += n      # rotated files: vacuum can remove these
                else:
                    active += n        # files in use: never removed
        used = max(reported, archived + active)
        freed = max(0, min(archived, used - self.KEEP))
        return ScanResult(freed, [("Journal size now", used), ("In use (always kept)", active),
                                  ("Kept (newest logs)", min(used, self.KEEP))])

    def root_commands(self, result):
        return ["journalctl --vacuum-size=200M"]


class CoreDumps(Item):
    id = "coredumps"
    name = "Crash dumps"
    note = "memory dumps saved when apps crash"
    needs_root = True
    location = "/var/lib/systemd/coredump"
    DIR = "/var/lib/systemd/coredump"

    def scan(self):
        if not os.path.isdir(self.DIR):
            return ScanResult(available=False, hidden=True, reason="No crash dump folder")
        files = [(os.path.basename(p), disk_size(p)) for p in children(self.DIR)]
        files.sort(key=lambda f: f[1], reverse=True)
        pretty = []
        for n, s in files:
            m = re.match(r"core\.([^.]+)\.", n)
            pretty.append((m.group(1) if m else n, s))
        return ScanResult(sum(s for _, s in files), pretty)

    def root_commands(self, result):
        return [f"find {self.DIR} -mindepth 1 -delete"] if result.size else []


# ───────────────────────── games ─────────────────────────

def steam_info():
    """Every Steam library (native and Flatpak Steam).

    Returns (libraries that exist, libraries listed but missing, appids Steam lists as installed).
    The installed list comes from libraryfolders.vdf too, so games on a drive that isn't
    mounted right now still count as installed.
    """
    roots = [os.path.join(XDG_DATA, "Steam"), os.path.join(HOME, ".steam", "steam"),
             os.path.join(HOME, ".var", "app", "com.valvesoftware.Steam", ".local", "share", "Steam")]
    libs, missing, listed = [], [], set()
    for r in roots:
        if not os.path.isdir(os.path.join(r, "steamapps")):
            continue
        cands = [r]
        try:
            with open(os.path.join(r, "steamapps", "libraryfolders.vdf"), errors="replace") as f:
                vdf = f.read()
            cands += re.findall(r'"path"\s+"([^"]+)"', vdf)
            for block in re.findall(r'"apps"\s*\{([^}]*)\}', vdf):
                listed.update(re.findall(r'"(\d+)"\s+"\d+"', block))
        except OSError:
            pass
        for c in cands:
            c = c.replace("\\\\", "\\")
            if os.path.isdir(os.path.join(c, "steamapps")):
                real = os.path.realpath(c)
                if real not in libs:
                    libs.append(real)
            elif c not in missing:
                missing.append(c)
    return libs, missing, listed


def steam_libraries():
    return steam_info()[0]


def steam_names(libs):
    """appid -> game name, from the appmanifest files of installed games."""
    names = {}
    for lib in libs:
        for m in glob.glob(os.path.join(lib, "steamapps", "appmanifest_*.acf")):
            appid = re.search(r"appmanifest_(\d+)", m).group(1)
            try:
                with open(m, errors="replace") as f:
                    nm = re.search(r'"name"\s+"([^"]+)"', f.read())
                names[appid] = nm.group(1) if nm else appid
            except OSError:
                names[appid] = appid
    return names


class _SteamLeftovers(Item):
    subdir = ""
    default_location = os.path.join(XDG_DATA, "Steam")

    @property
    def location(self):
        libs = steam_libraries()
        return libs[0] if libs else self.default_location

    def scan(self):
        libs, missing, listed = steam_info()
        if not libs:
            return ScanResult(available=False, hidden=True, reason="Steam not found")
        if missing:
            # Can't tell which games live on a missing drive: refuse rather than guess.
            return ScanResult(available=False,
                              reason=f"Steam library not mounted: {missing[0]}. Mount it and scan again.")
        installed = set(steam_names(libs)) | listed
        found = []
        for lib in libs:
            base = os.path.join(lib, "steamapps", self.subdir)
            for p in children(base):
                appid = os.path.basename(p)
                # Skip installed games, Steam's own "0" folder and non-Steam shortcuts (huge ids).
                if not appid.isdigit() or appid in installed or appid == "0" or int(appid) >= 2 ** 31:
                    continue
                found.append((p, disk_size(p), lib))
        found.sort(key=lambda f: f[1], reverse=True)
        details = [(f"App {os.path.basename(p)}  ·  {pretty_lib(lib)}", s) for p, s, lib in found]
        return ScanResult(sum(s for _, s, _ in found), details, [(p, lib) for p, _, lib in found])

    def clean_user(self, result):
        for p, lib in result.payload or []:
            if is_safe_user_path(p, extra_roots=[lib]):
                remove_path(p)


def pretty_lib(lib):
    return "~" + lib[len(HOME):] if lib == HOME or lib.startswith(HOME + os.sep) else lib


class SteamShaderCache(_SteamLeftovers):
    id = "steam_shaders"
    name = "Shader cache of removed games"
    note = "Steam leftovers from games you've uninstalled"
    subdir = "shadercache"


class SteamPrefixes(_SteamLeftovers):
    id = "steam_prefixes"
    name = "Proton prefixes of removed games"
    note = "the Windows folders Proton made for games you've uninstalled"
    subdir = "compatdata"
    default_on = False
    risky = "Some games keep save files here. Only clean if you don't need old saves."


# ───────────────────────── app caches ─────────────────────────

class Thumbnails(Item):
    id = "thumbnails"
    name = "Thumbnails"
    note = "image and video previews · rebuilt when needed"
    location = XDG_CACHE

    def scan(self):
        d = os.path.join(XDG_CACHE, "thumbnails")
        if not os.path.isdir(d):
            return ScanResult(0, [])
        parts = [(os.path.basename(p), disk_size(p)) for p in children(d)]
        return ScanResult(sum(s for _, s in parts), parts, children(d))

    def clean_user(self, result):
        for p in result.payload or []:
            if is_safe_user_path(p):
                remove_path(p)


BROWSERS = [
    # (name, process names, cache globs)
    ("Firefox", ["firefox", "firefox-bin"], [os.path.join(XDG_CACHE, "mozilla", "firefox", "*", "cache2")]),
    ("LibreWolf", ["librewolf"], [os.path.join(XDG_CACHE, "librewolf", "*", "cache2")]),
    ("Zen", ["zen", "zen-bin"], [os.path.join(XDG_CACHE, "zen", "*", "cache2")]),
    ("Chrome", ["chrome"], [os.path.join(XDG_CACHE, "google-chrome", "*", c) for c in ("Cache", "Code Cache")]),
    ("Chromium", ["chromium"], [os.path.join(XDG_CACHE, "chromium", "*", c) for c in ("Cache", "Code Cache")]),
    ("Brave", ["brave"], [os.path.join(XDG_CACHE, "BraveSoftware", "Brave-Browser", "*", c) for c in ("Cache", "Code Cache")]),
    ("Vivaldi", ["vivaldi-bin"], [os.path.join(XDG_CACHE, "vivaldi", "*", c) for c in ("Cache", "Code Cache")]),
    ("Edge", ["msedge"], [os.path.join(XDG_CACHE, "microsoft-edge", "*", c) for c in ("Cache", "Code Cache")]),
]


class BrowserCache(Item):
    id = "browsers"
    name = "Browser cache"
    note = "saved copies of websites · logins and history are kept"
    location = XDG_CACHE

    def scan(self):
        details, paths, skipped = [], [], []
        for name, procs, globs in BROWSERS:
            dirs = [d for g in globs for d in glob.glob(g) if os.path.isdir(d)]
            if not dirs:
                continue
            size = sum(disk_size(d) for d in dirs)
            if proc_running(procs):
                skipped.append(name)
                details.append((f"{name} (open, skipped)", 0))
                continue
            details.append((name, size))
            paths += dirs
        if not details:
            return ScanResult(available=False, hidden=True, reason="No browser cache found")
        note = f"Close {', '.join(skipped)} to clean {'it' if len(skipped) == 1 else 'them'}" if skipped else ""
        return ScanResult(sum(s for _, s in details), details, paths, note=note)

    def clean_user(self, result):
        for d in result.payload or []:
            for p in children(d):
                if is_safe_user_path(p):
                    remove_path(p)


class DevCaches(Item):
    id = "dev_caches"
    name = "Developer caches"
    note = "pip, npm and Go download caches · downloaded again if needed"
    location = XDG_CACHE
    DIRS = [("pip", os.path.join(XDG_CACHE, "pip")),
            ("npm", os.path.join(HOME, ".npm", "_cacache")),
            ("Go builds", os.path.join(XDG_CACHE, "go-build"))]

    def scan(self):
        found = [(label, d, disk_size(d)) for label, d in self.DIRS if os.path.isdir(d)]
        if not found:
            return ScanResult(available=False, hidden=True, reason="No developer caches found")
        return ScanResult(sum(s for *_, s in found), [(l, s) for l, _, s in found], [d for _, d, _ in found])

    def clean_user(self, result):
        for d in result.payload or []:
            for p in children(d):
                if is_safe_user_path(p):
                    remove_path(p)


# ───────────────────────── trash ─────────────────────────

class Trash(Item):
    id = "trash"
    name = "Trash"
    note = "files you deleted · emptying it can't be undone"
    default_on = False
    risky = "Emptying the trash is permanent."
    location = XDG_DATA

    def scan(self):
        base = os.path.join(XDG_DATA, "Trash")
        files = children(os.path.join(base, "files"))
        entries = [(os.path.basename(p), disk_size(p)) for p in files]
        entries.sort(key=lambda e: e[1], reverse=True)
        return ScanResult(sum(s for _, s in entries), entries, [base])

    def clean_user(self, result):
        base = os.path.join(XDG_DATA, "Trash")
        for sub in ("files", "info", "expunged"):
            for p in children(os.path.join(base, sub)):
                if is_safe_user_path(p):
                    remove_path(p)
        try:
            os.remove(os.path.join(base, "directorysizes"))
        except OSError:
            pass



# ───────────────────────── Debian, Ubuntu, Mint, Pop!_OS (apt) ─────────────────────────

class AptCache(Item):
    id = "apt_cache"
    name = "Downloaded package files"
    note = "apt cache · .deb files that were already installed"
    needs_root = True
    location = "/var/cache/apt"
    DIR = "/var/cache/apt/archives"

    def scan(self):
        blocked = pkg_manager_blocked("apt-get")
        if blocked:
            return blocked
        debs = glob.glob(os.path.join(self.DIR, "*.deb")) + glob.glob(os.path.join(self.DIR, "partial", "*"))
        details = sorted(((os.path.basename(p), disk_size(p)) for p in debs), key=lambda d: d[1], reverse=True)
        return ScanResult(sum(s for _, s in details), details)

    def root_commands(self, result):
        return ["DEBIAN_FRONTEND=noninteractive apt-get clean"]


class AptUnused(Item):
    id = "apt_unused"
    name = "Unused packages and old kernels"
    note = "installed only to support software you've since removed"
    default_on = False
    risky = "Check the list first, and keep a kernel you know boots."
    needs_root = True
    location = "/usr"

    def scan(self):
        blocked = pkg_manager_blocked("apt-get")
        if blocked:
            return blocked
        _, out = run(["apt-get", "-s", "-o", "Debug::NoLocking=1", "autoremove", "--purge"], timeout=90)
        names = safe_names(re.findall(r"^(?:Remv|Purg) (\S+)", out, re.M))
        names = list(dict.fromkeys(names))
        if not names:
            return ScanResult(0, [], [])
        _, sizes = run(["dpkg-query", "-W", "-f", "${Package} ${Installed-Size}\n", *names])
        size_of = {}
        for line in sizes.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                size_of[parts[0].split(":")[0]] = int(parts[1]) * 1024
        details = []
        for n in names:
            label = n + ("  (old kernel)" if re.match(r"linux-(image|headers|modules)", n) else "")
            details.append((label, size_of.get(n.split(":")[0], 0)))
        details.sort(key=lambda d: d[1], reverse=True)
        return ScanResult(sum(s for _, s in details), details, names)

    def root_commands(self, result):
        if not result.payload:
            return []
        return ["DEBIAN_FRONTEND=noninteractive apt-get -y purge " + " ".join(shlex.quote(n) for n in result.payload)]


# ───────────────────────── Fedora, Nobara (dnf) ─────────────────────────

class DnfCache(Item):
    id = "dnf_cache"
    name = "Downloaded package data"
    note = "dnf cache · repository metadata and downloaded packages"
    needs_root = True
    location = "/var/cache"
    DIRS = ["/var/cache/libdnf5", "/var/cache/dnf"]

    def scan(self):
        blocked = pkg_manager_blocked("dnf")
        if blocked:
            return blocked
        details = [(d, disk_size(d)) for d in self.DIRS if os.path.isdir(d)]
        return ScanResult(sum(s for _, s in details), details)

    def root_commands(self, result):
        return ["dnf clean all"]


class DnfUnused(Item):
    id = "dnf_unused"
    name = "Unused packages"
    note = "installed only to support software you've since removed"
    default_on = False
    risky = "Check the list first: optional extras you use can show up here."
    needs_root = True
    location = "/usr"

    def scan(self):
        blocked = pkg_manager_blocked("dnf")
        if blocked:
            return blocked
        _, out = run(["dnf", "repoquery", "--unneeded", "-q", "--queryformat", "%{name}\n"], timeout=120)
        names = [n for n in safe_names(out.split()) if not n.startswith("kernel")]
        names = list(dict.fromkeys(names))
        if not names:
            return ScanResult(0, [], [])
        _, sizes = run(["rpm", "-q", "--qf", "%{NAME} %{SIZE}\n", *names])
        details = []
        for line in sizes.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                details.append((parts[0], int(parts[1])))
        details.sort(key=lambda d: d[1], reverse=True)
        return ScanResult(sum(s for _, s in details), details, [n for n, _ in details])

    def root_commands(self, result):
        if not result.payload:
            return []
        return ["dnf remove -y " + " ".join(shlex.quote(n) for n in result.payload)]


# ───────────────────────── openSUSE (zypper) ─────────────────────────

class ZypperCache(Item):
    id = "zypper_cache"
    name = "Downloaded package files"
    note = "zypper cache · repository data and downloaded packages"
    needs_root = True
    location = "/var/cache/zypp"
    DIR = "/var/cache/zypp"

    def scan(self):
        blocked = pkg_manager_blocked("zypper")
        if blocked:
            return blocked
        parts = [(os.path.basename(p), disk_size(p)) for p in children(self.DIR)]
        parts.sort(key=lambda d: d[1], reverse=True)
        return ScanResult(sum(s for _, s in parts), parts)

    def root_commands(self, result):
        return ["zypper --non-interactive clean --all"]


# ───────────────────────── Bazzite, Silverblue and other rpm-ostree systems ─────────────────────────

class RpmOstreeCache(Item):
    id = "rpm_ostree"
    name = "System update cache"
    note = "rpm-ostree · cached repository data (your installed system is untouched)"
    needs_root = True
    location = "/var/cache/rpm-ostree"
    DIR = "/var/cache/rpm-ostree"

    def scan(self):
        if not shutil.which("rpm-ostree") or not distro().ostree:
            return ScanResult(available=False, hidden=True, reason="Not an rpm-ostree system")
        return ScanResult(disk_size(self.DIR), [("Repository metadata", disk_size(self.DIR))])

    def root_commands(self, result):
        return ["rpm-ostree cleanup --repomd"]


# ───────────────────────── Flatpak and Snap (any distro) ─────────────────────────

class _FlatpakUnused(Item):
    scope = "user"
    base = ""

    def _unused(self):
        _, out = run(["flatpak", "uninstall", f"--{self.scope}", "--unused", "--assumeno"], timeout=90)
        refs = []
        for m in re.finditer(r"^\s*\d+\.\s+(?:\[.\]\s+)?(\S+)\s+(\S+)", out, re.M):
            ref_id, branch = m.groups()
            if SAFE_NAME.match(ref_id) and SAFE_NAME.match(branch) and "." in ref_id:
                refs.append((ref_id, branch))
        return refs

    def scan(self):
        if not shutil.which("flatpak"):
            return ScanResult(available=False, hidden=True, reason="Flatpak isn't installed")
        details = []
        for ref_id, branch in self._unused():
            paths = glob.glob(os.path.join(self.base, ref_id, "*", branch)) or \
                glob.glob(os.path.join(self.base, "..", "app", ref_id, "*", branch))
            details.append((f"{ref_id}  ({branch})", sum_files(paths)))
        details.sort(key=lambda d: d[1], reverse=True)
        return ScanResult(sum(s for _, s in details), details, [d for d, _ in details])


class FlatpakUserUnused(_FlatpakUnused):
    id = "flatpak_user"
    name = "Unused Flatpak runtimes (your apps)"
    note = "leftovers from Flatpak apps you've removed · installed for your account"
    scope = "user"
    base = os.path.join(XDG_DATA, "flatpak", "runtime")
    location = XDG_DATA

    def clean_user(self, result):
        if result.payload:
            run(["flatpak", "uninstall", "--user", "--unused", "-y", "--noninteractive"], timeout=900)


class FlatpakSystemUnused(_FlatpakUnused):
    id = "flatpak_system"
    name = "Unused Flatpak runtimes (system-wide)"
    note = "leftovers from Flatpak apps you've removed · installed for everyone"
    scope = "system"
    base = "/var/lib/flatpak/runtime"
    needs_root = True
    location = "/var/lib/flatpak"

    def root_commands(self, result):
        return ["flatpak uninstall --system --unused -y --noninteractive"] if result.payload else []


class SnapOldVersions(Item):
    id = "snap_old"
    name = "Old Snap versions"
    note = "snapd keeps earlier revisions of each app that are no longer used"
    needs_root = True
    location = "/var/lib/snapd"

    def scan(self):
        if not shutil.which("snap"):
            return ScanResult(available=False, hidden=True, reason="Snap isn't installed")
        _, out = run(["snap", "list", "--all"])
        old = []
        for line in out.splitlines()[1:]:
            cols = line.split()
            if len(cols) >= 4 and "disabled" in cols[-1] and SAFE_NAME.match(cols[0]) and cols[2].isdigit():
                old.append((cols[0], cols[2]))
        details = []
        for name, rev in old:
            details.append((f"{name}  (revision {rev})",
                            disk_size(f"/var/lib/snapd/snaps/{name}_{rev}.snap")))
        details.sort(key=lambda d: d[1], reverse=True)
        return ScanResult(sum(s for _, s in details), details, old)

    def root_commands(self, result):
        return [f"snap remove {shlex.quote(n)} --revision={shlex.quote(r)}" for n, r in (result.payload or [])]


# ───────────────────────── catalogue ─────────────────────────

CATEGORIES = [
    ("packages", "Packages", "package-x-generic",
     [PacmanCache(), AurCache(), Orphans(),
      AptCache(), AptUnused(), DnfCache(), DnfUnused(), ZypperCache(), RpmOstreeCache()]),
    ("bundles", "Flatpak and Snap", "flatpak-discover",
     [FlatpakUserUnused(), FlatpakSystemUnused(), SnapOldVersions()]),
    ("logs", "Logs and crashes", "utilities-log-viewer", [Journal(), CoreDumps()]),
    ("games", "Games", "applications-games", [SteamShaderCache(), SteamPrefixes()]),
    ("apps", "App caches", "preferences-web-browser-cache", [BrowserCache(), Thumbnails(), DevCaches()]),
    ("trash", "Trash", "user-trash-full", [Trash()]),
]


def root_script(jobs):
    """One script for everything that needs root, so you get a single password prompt.

    jobs: [(item_id, [commands])]. Prints '@@OK id' or '@@FAIL id' for each item.
    """
    lines = ["set -u"]
    for iid, cmds in jobs:
        body = " && ".join(f"( {c} )" for c in cmds) or "true"
        lines.append(f"if {body}; then echo '@@OK {iid}'; else echo '@@FAIL {iid}'; fi")
    return "\n".join(lines)


def parse_root_output(text):
    return {m.group(2): m.group(1) == "OK" for m in re.finditer(r"^@@(OK|FAIL) (\S+)$", text, re.M)}


# ───────────────────────── drives ─────────────────────────

def mount_point(path):
    path = os.path.realpath(path)
    while not os.path.ismount(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def drive_usage(path):
    try:
        u = shutil.disk_usage(path)
        return u.used, u.total
    except OSError:
        return 0, 0


def low_space_check(threshold=85):
    """For the background timer: warn with a desktop notification if a drive is nearly full."""
    warned = []
    for label, path in (("System drive (/)", "/"), ("Home", HOME)):
        mp = mount_point(path)
        if label == "Home" and mp == mount_point("/"):
            continue
        used, total = drive_usage(mp)
        if total and used / total * 100 >= threshold:
            pct = round(used / total * 100)
            warned.append(f"{label} is {pct}% full ({human(total - used)} free)")
    if warned and shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "PC Cleaner", "-i", "edit-clear-all",
                        "Running low on space", "\n".join(warned) + "\nOpen PC Cleaner to free some up."])
    return warned


# ───────────────────────── big files ─────────────────────────

SKIP_DIRS = {".cache", ".git", "node_modules", "proc", ".local/share/Trash"}
STEAM_SKIP = {"common", "compatdata", "shadercache"}  # game installs and their data: never offered


def find_big_files(roots, min_size=300 * MiB, limit=60, stop=lambda: False):
    found = []
    for root in roots:
        for dirpath, dirs, files in os.walk(root):
            if stop():
                return found
            rel = os.path.relpath(dirpath, HOME)
            in_steamapps = os.path.basename(dirpath) == "steamapps"
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and os.path.join(rel, d) not in SKIP_DIRS
                       and not (in_steamapps and d in STEAM_SKIP)
                       and not os.path.islink(os.path.join(dirpath, d))]
            for f in files:
                p = os.path.join(dirpath, f)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if st.st_size >= min_size and not os.path.islink(p):
                    found.append((p, st.st_size, st.st_mtime))
    found.sort(key=lambda f: f[1], reverse=True)
    return found[:limit]


def move_to_trash(path):
    for cmd in (["gio", "trash", path], ["kioclient6", "move", path, "trash:/"],
                ["kioclient5", "move", path, "trash:/"]):
        if shutil.which(cmd[0]) and run(cmd, timeout=30)[0] == 0:
            return True
    return False
