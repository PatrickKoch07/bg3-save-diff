"""
bg3_menu.py - The interactive menu `uv run main.py` shows when no paths are given.

It picks, in order: the save folder (if more than one was found), the adventure (if the folder
has saves from more than one), the older and newer save, the game Data folder (if more than
one was found) and the language (if more than one is installed). Nothing is remembered between runs.

Every function takes input_fn/out so tests can feed answers and capture what's printed.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable

import bg3_locate
import bg3_names

SAVES_SHOWN = 30  # newest saves listed before offering "show all"

Ask = Callable[[str], str]
Out = Callable[[str], None]


def fmt_time(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def columns(rows: list[tuple[str, str]]) -> list[str]:
    """Labels "<name>  (<details>)" with the names padded so every "(" lines up."""
    width = max((len(name) for name, _ in rows), default=0)
    return [f"{name:<{width}}  ({details})" for name, details in rows]


def ask_choice(title: str, labels: list[str], input_fn: Ask = input, out: Out = print) -> int:
    """Print a numbered list and return the 0-based index picked. q quits."""
    out(title)
    for i, label in enumerate(labels, 1):
        out(f"  {i:>2}. {label}")
    while True:
        ans = input_fn("Enter a number (q to quit): ").strip().lower()
        if ans in ("q", "quit", "exit"):
            raise SystemExit(0)
        if ans.isdigit() and 1 <= int(ans) <= len(labels):
            return int(ans) - 1
        out(f"Please enter a number from 1 to {len(labels)}.")


def ask_path(prompt: str, valid: Callable[[Path], bool], input_fn: Ask = input, out: Out = print) -> Path:
    """Ask for a folder until valid() accepts it. Quotes around a pasted path are fine."""
    while True:
        ans = input_fn(prompt).strip().strip("'\"")
        if ans.lower() in ("q", "quit", "exit"):
            raise SystemExit(0)
        p = Path(ans).expanduser()
        if ans and valid(p):
            return p
        out(f"That doesn't look right: {p}")


def choose_folder(kind: str, found: list[Path], valid: Callable[[Path], bool],
                  input_fn: Ask = input, out: Out = print) -> Path:  # fmt: skip
    """Use the one folder found, let the user pick between several, or ask for a path."""
    prompt = f"Paste the path to your {kind} folder (q to quit): "
    if not found:
        out(f"\nCouldn't find your {kind} folder automatically.")
        return ask_path(prompt, valid, input_fn, out)
    if len(found) == 1:
        out(f"\nUsing {kind} folder: {found[0]}  (updated {fmt_time(bg3_locate.last_modified(found[0]))})")
        return found[0]
    labels = columns([(str(p), f"updated {fmt_time(bg3_locate.last_modified(p))}") for p in found])
    labels.append("Somewhere else (type a path)")
    i = ask_choice(f"\nFound {len(found)} {kind} folders. Which one should this session use?",
                   labels, input_fn, out)  # fmt: skip
    return found[i] if i < len(found) else ask_path(prompt, valid, input_fn, out)


def _save_labels(saves: list[bg3_locate.Save]) -> list[str]:
    return columns([(s.lsv.name, fmt_time(s.modified)) for s in saves])


def choose_campaign(saves: list[bg3_locate.Save], input_fn: Ask = input, out: Out = print) -> str:
    """Pick the adventure (the <name> in <name>-<number>__<save name>) to compare saves within.
    saves is newest first, so adventures are listed by their latest save."""
    campaigns: dict[str, list[bg3_locate.Save]] = {}
    for s in saves:
        campaigns.setdefault(s.campaign, []).append(s)
    names = list(campaigns)
    if len(names) == 1:
        out(f"\nAdventure: {names[0] or '(unnamed)'}")
        return names[0]
    labels = columns([(n or "(unnamed)", f"{len(campaigns[n])} saves, latest {fmt_time(campaigns[n][0].modified)}")
                      for n in names])  # fmt: skip
    return names[ask_choice("\nWhich adventure?", labels, input_fn, out)]


def choose_save(title: str, saves: list[bg3_locate.Save], input_fn: Ask = input, out: Out = print) -> bg3_locate.Save:
    """Pick one save, newest first. Long lists show the newest SAVES_SHOWN plus "show all"."""
    shown = saves if len(saves) <= SAVES_SHOWN else saves[:SAVES_SHOWN]
    labels = _save_labels(shown)
    if len(shown) < len(saves):
        labels.append(f"Show all {len(saves)} saves")
    i = ask_choice(title, labels, input_fn, out)
    if i < len(shown):
        return shown[i]
    return saves[ask_choice(title, _save_labels(saves), input_fn, out)]


def choose_saves(save_root: Path, input_fn: Ask = input, out: Out = print) -> tuple[Path, Path]:
    """Pick the adventure, then its older and newer save. Picked the wrong way round, they're swapped."""
    out("Scanning files ...")  # every save folder is opened; slow on big folders and WSL's /mnt/c
    saves = bg3_locate.list_saves(save_root)
    if not saves:
        raise SystemExit(f"No saves found in {save_root}")
    campaign = choose_campaign(saves, input_fn, out)
    saves = [s for s in saves if s.campaign == campaign]
    if len(saves) < 2:
        raise SystemExit(f"Need at least two saves to compare, found {len(saves)} for {campaign or 'this adventure'}")
    old = choose_save("\nPick the OLDER save (newest listed first):", saves, input_fn, out)
    rest = [s for s in saves if s != old]
    new = choose_save("\nPick the NEWER save:", rest, input_fn, out)
    if old.modified > new.modified:
        out(f"Note: {new.lsv.name} is the older of the two, so it's used as the older save.")
        old, new = new, old
    return old.lsv, new.lsv


def choose_language(data_dir: Path, input_fn: Ask = input, out: Out = print) -> str:
    """Pick the game language for quest, character and item text. English is listed first."""
    languages = bg3_names.available_languages(data_dir)
    if not languages:
        out(f"\nNo language files in {Path(data_dir) / 'Localization'}: quest and item text will be missing.")
        return bg3_names.DEFAULT_LANGUAGE
    if len(languages) == 1:
        out(f"\nLanguage: {languages[0]}")
        return languages[0]
    return languages[ask_choice("\nWhich language should the summary use?", languages, input_fn, out)]


def pick_session(input_fn: Ask = input, out: Out = print, language: str | None = None) -> tuple[Path, Path, Path, str]:
    """Walk the user through choosing (old save, new save, game Data folder, language).
    A language given up front (--language) isn't asked for."""
    out("Looking for your BG3 saves and game files...")
    save_root = choose_folder("save", bg3_locate.find_save_roots(),
                              lambda p: bool(bg3_locate.list_saves(p)), input_fn, out)  # fmt: skip
    old, new = choose_saves(save_root, input_fn, out)
    data = choose_folder("game Data (.pak)", bg3_locate.find_game_data_dirs(),
                         bg3_locate.is_game_data, input_fn, out)  # fmt: skip
    return old, new, data, language or choose_language(data, input_fn, out)
