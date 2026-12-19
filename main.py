"""
main.py - Compare two Baldur's Gate 3 saves and write a Markdown summary of what changed.

Usage:
    uv run main.py                     # interactive: finds your saves and game files, you pick
    uv run main.py --old_file OLDER.lsv --new_file NEWER.lsv --pak_dir "<BG3 install>/Data" [--language English]

The summary is written to summary_<older save>_<newer save>.md (or --output), and everything
before the detailed changes is printed (styled in a terminal, plain Markdown otherwise).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import TextIO

import bg3_diff
import bg3_menu
import bg3_names
import bg3_summarize

DETAILS_HEADING = "\n## Detailed changes"


def default_output_name(old_file: str | Path, new_file: str | Path) -> str:
    """summary_<old save name>_<new save name>.md, minus characters Windows won't allow."""

    def clean(p) -> str:
        return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", Path(p).stem).strip() or "save"

    return f"summary_{clean(old_file)}_{clean(new_file)}.md"


def overview(md: str) -> str:
    """The part of a summary before the detailed changes."""
    return md.split(DETAILS_HEADING, 1)[0].rstrip()


def print_markdown(md: str, file: TextIO | None = None) -> None:
    """Print Markdown styled with Rich in a terminal. Anywhere else (piped, scripts, LLM agents)
    print it as plain Markdown, which is easiest for them to read."""
    file = file or sys.stdout
    if not file.isatty():
        print(md, file=file)
        return
    from rich.console import Console
    from rich.markdown import Markdown

    Console(file=file).print(Markdown(md, hyperlinks=True))


def run(old_file: str, new_file: str, pak_dir: str, output: str | None = None,
        language: str = bg3_names.DEFAULT_LANGUAGE) -> Path:  # fmt: skip
    """Diff two saves, summarize them with names and text from pak_dir, and write Markdown to output."""
    result = bg3_diff.diff_saves(str(old_file), str(new_file))
    names, text = bg3_summarize.load_game_text(str(pak_dir), language)
    md = bg3_summarize.summarize(result, names=names, text=text)
    out = Path(output or default_output_name(old_file, new_file))
    out.write_text(md, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old_file", help="Older save (.lsv)")
    ap.add_argument("--new_file", help="Newer save (.lsv)")
    ap.add_argument("--pak_dir", help="BG3 Data folder holding the game's .pak files (used to name flags and characters)")
    ap.add_argument("--language", help="Game language for quest, character and item text, i.e. "
                    "Data/Localization/<language>.pak (default English; the menu asks if several are installed)")
    ap.add_argument("--output", help="Where to write the summary (default summary_<older>_<newer>.md)")
    a = ap.parse_args(argv)

    paths = [a.old_file, a.new_file, a.pak_dir]
    if any(paths) and not all(paths):
        ap.error("give all of --old_file, --new_file and --pak_dir, or none of them for the menu")
    if all(paths):
        old, new, pak_dir = paths
        language = a.language or bg3_names.DEFAULT_LANGUAGE
    elif sys.stdin.isatty():
        old, new, pak_dir, language = bg3_menu.pick_session(language=a.language)
    else:
        ap.error("no terminal for the menu: pass --old_file, --new_file and --pak_dir")

    print("\nComparing saves ...", flush=True)  # decoding the saves takes a few seconds
    out = run(old, new, pak_dir, a.output, language)
    print()
    print_markdown(overview(out.read_text(encoding="utf-8")))
    print(f"\nFull summary, including the detailed changes, written to {out}")


if __name__ == "__main__":
    main()
