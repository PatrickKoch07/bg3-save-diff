"""
bg3_locate.py - Find BG3 save folders and game Data folders in their usual places.

Saves:  <AppData/Local or Documents>/Larian Studios/Baldur's Gate 3/PlayerProfiles/<profile>/Savegames/Story
        Each save is a folder holding <name>.lsv and a <name>.WebP screenshot.
Game:   <Steam library>/steamapps/common/Baldurs Gate 3/Data (libraries listed in Steam's
        libraryfolders.vdf), plus common GOG install folders.

Works on Windows, WSL (Windows drives under /mnt/<letter>), Linux (Steam/Proton) and macOS.
Every finder takes the folders to search as optional arguments so tests can point it at fakes.
"""

from __future__ import annotations

import os
import re
import string
from dataclasses import dataclass
from pathlib import Path

PROFILES = Path("Larian Studios") / "Baldur's Gate 3" / "PlayerProfiles"
BG3_STEAM_APP_ID = "1086940"
PROTON_APPDATA = (
    Path("steamapps") / "compatdata" / BG3_STEAM_APP_ID / "pfx" / "drive_c" / "users" / "steamuser"
    / "AppData" / "Local"
)  # fmt: skip
# Where Steam itself (and so libraryfolders.vdf) is usually installed
STEAM_ON_DRIVE = ["Program Files (x86)/Steam", "Program Files/Steam", "Steam", "SteamLibrary",
                  "Games/Steam", "Games/SteamLibrary"]  # fmt: skip
STEAM_IN_HOME = [".steam/steam", ".local/share/Steam", ".var/app/com.valvesoftware.Steam/.local/share/Steam",
                 "Library/Application Support/Steam"]  # fmt: skip
GOG_ON_DRIVE = ["GOG Games/Baldurs Gate 3", "Program Files (x86)/GOG Galaxy/Games/Baldurs Gate 3",
                "Games/Baldurs Gate 3"]  # fmt: skip
# Data folder inside an install (Windows/Linux, then the macOS app bundle)
DATA_IN_INSTALL = ["Data", "Baldur's Gate 3.app/Contents/Data"]


@dataclass(frozen=True)
class Save:
    folder: Path  # e.g. .../Story/Mayheim-211212621112__Dank Crypt - 3h 23m
    lsv: Path  # e.g. .../Dank Crypt - 3h 23m.lsv
    modified: float

    @property
    def campaign(self) -> str:
        """The playthrough name the game puts in front of the folder name ("Mayheim")."""
        if "__" not in self.folder.name:
            return ""
        return self.folder.name.split("__", 1)[0].rsplit("-", 1)[0]


# ---------------------------------------------------------------- small helpers


def _subdirs(path: Path) -> list[Path]:
    try:
        return [Path(e.path) for e in os.scandir(path) if e.is_dir()]
    except OSError:
        return []


def _unique(paths) -> list[Path]:
    seen, out = set(), []
    for p in paths:
        try:
            key = os.path.normcase(str(Path(p).resolve()))
        except OSError:
            key = str(p)
        if key not in seen:
            seen.add(key)
            out.append(Path(p))
    return out


def last_modified(path: Path) -> float:
    """Newest modification time of path itself or anything directly inside it."""
    times = [path.stat().st_mtime]
    try:
        for e in os.scandir(path):
            try:
                times.append(e.stat().st_mtime)
            except OSError:
                pass
    except OSError:
        pass
    return max(times)


def _newest_first(paths: list[Path]) -> list[Path]:
    return sorted(paths, key=last_modified, reverse=True)


def local_path(path: str) -> Path:
    """Turn a Windows path from a Steam config ("E:\\SteamLibrary") into one this OS can open.
    On WSL that's /mnt/e/SteamLibrary; on Windows and for non-drive paths it's unchanged."""
    m = re.match(r"^([A-Za-z]):[\\/]*(.*)$", path)
    if os.name == "nt" or not m:
        return Path(path)
    rest = [p for p in re.split(r"[\\/]+", m.group(2)) if p]
    return Path("/mnt", m.group(1).lower(), *rest)


def drive_roots() -> list[Path]:
    """C:\\, D:\\ ... on Windows; /mnt/c, /mnt/d ... on WSL; nothing elsewhere."""
    if os.name == "nt":
        return [Path(f"{c}:\\") for c in string.ascii_uppercase if os.path.isdir(f"{c}:\\")]
    return sorted(p for p in _subdirs(Path("/mnt")) if len(p.name) == 1)


def home_dirs(drives: list[Path] | None = None) -> list[Path]:
    """This user's home plus the Windows user folders on each drive (which is how WSL sees them)."""
    drives = drive_roots() if drives is None else drives
    homes = [Path.home()]
    for d in drives:
        homes += _subdirs(d / "Users")
    return _unique(homes)


# ---------------------------------------------------------------- saves


def list_saves(save_root: Path) -> list[Save]:
    """Save folders in save_root that hold a .lsv, newest first."""
    saves = []
    for folder in _subdirs(save_root):
        lsvs = sorted(folder.glob("*.lsv"))
        if lsvs:
            saves.append(Save(folder, lsvs[0], lsvs[0].stat().st_mtime))
    return sorted(saves, key=lambda s: s.modified, reverse=True)


def find_save_roots(homes: list[Path] | None = None, steam_libraries: list[Path] | None = None) -> list[Path]:
    """Every Savegames/Story folder that holds at least one save, most recently used first."""
    homes = home_dirs() if homes is None else homes
    steam_libraries = find_steam_libraries(homes=homes) if steam_libraries is None else steam_libraries
    bases = []
    if os.environ.get("LOCALAPPDATA"):
        bases.append(Path(os.environ["LOCALAPPDATA"]))
    for h in homes:
        bases += [h / "AppData" / "Local", h / "Documents"]  # Windows, macOS
    bases += [lib / PROTON_APPDATA for lib in steam_libraries]  # Linux / Steam Deck
    roots = []
    for base in bases:
        for profile in _subdirs(base / PROFILES):
            story = profile / "Savegames" / "Story"
            if list_saves(story):
                roots.append(story)
    return _newest_first(_unique(roots))


# ---------------------------------------------------------------- game data


def parse_library_folders(text: str) -> list[str]:
    """The "path" entries of Steam's libraryfolders.vdf."""
    return [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"((?:[^"\\]|\\.)*)"', text)]


def find_steam_libraries(drives: list[Path] | None = None, homes: list[Path] | None = None) -> list[Path]:
    """Steam library folders (each holds a steamapps folder)."""
    drives = drive_roots() if drives is None else drives
    homes = home_dirs(drives) if homes is None else homes
    candidates = [d / s for d in drives for s in STEAM_ON_DRIVE] + [h / s for h in homes for s in STEAM_IN_HOME]
    libraries = []
    for c in candidates:
        if (c / "steamapps").is_dir():
            libraries.append(c)
        vdf = c / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            try:
                text = vdf.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            libraries += [local_path(p) for p in parse_library_folders(text)]
    return [lib for lib in _unique(libraries) if (lib / "steamapps").is_dir()]


def is_game_data(path: Path) -> bool:
    """True for a folder holding the game's .pak files."""
    try:
        return path.is_dir() and any(path.glob("*.pak"))
    except OSError:
        return False


def find_game_data_dirs(drives: list[Path] | None = None, homes: list[Path] | None = None,
                        steam_libraries: list[Path] | None = None) -> list[Path]:  # fmt: skip
    """Every BG3 Data folder found (Steam libraries and GOG), most recently updated first."""
    drives = drive_roots() if drives is None else drives
    if steam_libraries is None:
        steam_libraries = find_steam_libraries(drives, homes)
    installs = [lib / "steamapps" / "common" / "Baldurs Gate 3" for lib in steam_libraries]
    installs += [d / g for d in drives for g in GOG_ON_DRIVE]
    data_dirs = [i / d for i in installs for d in DATA_IN_INSTALL]
    return _newest_first([d for d in _unique(data_dirs) if is_game_data(d)])
