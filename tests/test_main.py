"""main.py end to end: two fake saves plus fake game data in, Markdown summary out.
Also the menu/CLI switch, the output file name and the printed overview."""

import io
import sys
from pathlib import Path

import pytest

import fakes
import main

EXPECTED_LINES = [
    "- **Older:** `old.lsv`",
    "- **Newer:** `new.lsv`",
    # Highlights
    "- **Area**: WLD_Main_A → WLD_Crash_C",
    "- In-game clock advanced 2h 00m",
    "- **Joined the party:** Astarion — High Elf Rogue (Thief), level 4",
    "- **Shadowheart** levelled up: 3 → 4",
    "- **Shadowheart** gained +1000 XP (total 3000)",
    # quest title, wiki link and journal text from the game data
    "- **[Find the Artefact](https://bg3.wiki/w/index.php?search=Find+the+Artefact)** (`SHA_Quest`) progressed:",
    "  - We found a strange door. _(Step2)_",
    "- New conversation: SHA_Talk",
    "- **Shadowheart**",  # flag owner: Globals instance -> root template's in-game name
    "  - Set (2):",
    "    - `ORI_Shadowheart_State_SharedNightOneTalk` — Shadowheart talked about her night.",
    "    - 1 conversation-only flag (no readable name)",
    "  - Cleared (1):",
    "    - `CAMP_FirstNight_Event_Started_v2`",  # name from the patch pak; placeholder description dropped
    "  - _also 1 flags newly recorded as not set_",
    "- Item records added: WPN_Longsword",  # two longsword templates disagree, so no name
    "- Item records gone: Potion of Healing",
    # Detailed changes
    "- **Play time**: 20m 00s → 1h 20m (+1h 00m) — _MetaData › SaveInfo_",
]


def test_run_writes_summary(tmp_path, saves, game_data):
    old, new = saves
    out = main.run(str(old), str(new), str(game_data), str(tmp_path / "summary.md"))
    lines = out.read_text(encoding="utf-8").splitlines()
    missing = [line for line in EXPECTED_LINES if line not in lines]
    assert not missing, "missing from summary.md:\n" + "\n".join(missing)


def test_run_without_game_data_still_writes_summary(tmp_path, saves):
    old, new = saves
    out = main.run(str(old), str(new), str(tmp_path / "no-data"), str(tmp_path / "summary.md"))
    md = out.read_text(encoding="utf-8")
    assert "- **Area**: WLD_Main_A → WLD_Crash_C" in md
    assert "_Flag names need game data (check --pak_dir)._" in md


def test_run_in_another_language(tmp_path, saves):
    old, new = saves
    data = fakes.build_game_data(tmp_path / "Data", languages=("English", "French"))
    out = main.run(str(old), str(new), str(data), str(tmp_path / "summary.md"), language="French")
    md = out.read_text(encoding="utf-8")
    assert "[French: Find the Artefact]" in md
    assert "- **French: Shadowheart**" in md


def test_run_with_missing_save_exits(tmp_path, saves, game_data):
    _old, new = saves
    with pytest.raises(SystemExit, match="Save not found"):
        main.run(str(tmp_path / "nope.lsv"), str(new), str(game_data), str(tmp_path / "o.md"))


def test_main_command_line(tmp_path, saves, game_data, monkeypatch, capsys):
    old, new = saves
    out = tmp_path / "out.md"
    monkeypatch.setattr(
        sys,
        "argv",
        ["main.py", "--old_file", str(old), "--new_file", str(new),
         "--pak_dir", str(game_data), "--output", str(out)],
    )  # fmt: skip
    main.main()
    assert out.exists()
    assert f"written to {out}" in capsys.readouterr().out


def test_default_output_name_uses_both_save_names():
    name = main.default_output_name(
        "/saves/Mayheim-492512631053__Refectory - 2h 49m/Refectory - 2h 49m.lsv",
        "/saves/Mayheim-211212621112__Dank Crypt - 3h 23m/Dank Crypt - 3h 23m.lsv",
    )
    assert name == "summary_Refectory - 2h 49m_Dank Crypt - 3h 23m.md"


def test_default_output_name_drops_characters_windows_forbids():
    assert main.default_output_name("a<b?.lsv", "c*d.lsv") == "summary_ab_cd.md"


def test_run_names_the_file_after_the_saves(tmp_path, saves, game_data, monkeypatch):
    old, new = saves
    monkeypatch.chdir(tmp_path)
    out = main.run(str(old), str(new), str(game_data))
    assert out == Path("summary_old_new.md")
    assert (tmp_path / "summary_old_new.md").exists()


def test_overview_stops_before_the_detailed_changes():
    md = "# What changed\n\n## Highlights\n- a\n\n## Detailed changes\n- b"
    assert main.overview(md) == "# What changed\n\n## Highlights\n- a"


class FakeTerminal(io.StringIO):
    def isatty(self) -> bool:
        return True


PREVIEW = "# What changed\n\n## Highlights\n- **Shadowheart** levelled up\n- `SHA_Quest` progressed"


def test_print_markdown_is_plain_when_not_a_terminal():
    out = io.StringIO()  # piped output, scripts, LLM agents
    main.print_markdown(PREVIEW, out)
    assert out.getvalue() == PREVIEW + "\n"


def test_print_markdown_is_styled_in_a_terminal(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)  # either would turn Rich's colours off
    monkeypatch.setenv("TERM", "xterm-256color")
    out = FakeTerminal()
    main.print_markdown(PREVIEW, out)
    printed = out.getvalue()
    assert "\x1b[" in printed  # terminal colour codes
    assert "Shadowheart" in printed and "SHA_Quest" in printed
    assert "**" not in printed and "`" not in printed  # Markdown marks are rendered, not shown


def test_no_arguments_opens_the_menu_and_prints_the_overview(tmp_path, saves, game_data, monkeypatch, capsys):
    old, new = saves
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", FakeTerminal())
    monkeypatch.setattr(main.bg3_menu, "pick_session", lambda language=None: (old, new, game_data, "English"))
    main.main([])
    printed = capsys.readouterr().out
    assert printed.index("Comparing saves ...") < printed.index("- **Area**")
    assert "- **Area**: WLD_Main_A → WLD_Crash_C" in printed
    assert "## Detailed changes" not in printed
    assert "written to summary_old_new.md" in printed
    assert "## Detailed changes" in (tmp_path / "summary_old_new.md").read_text(encoding="utf-8")


def test_language_argument_is_passed_to_the_menu(tmp_path, saves, game_data, monkeypatch):
    old, new = saves
    asked = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", FakeTerminal())
    monkeypatch.setattr(main.bg3_menu, "pick_session",
                        lambda language=None: asked.append(language) or (old, new, game_data, language))  # fmt: skip
    main.main(["--language", "French"])
    assert asked == ["French"]


def test_language_argument_with_paths(tmp_path, saves, monkeypatch):
    old, new = saves
    data = fakes.build_game_data(tmp_path / "Data", languages=("English", "French"))
    out = tmp_path / "out.md"
    main.main(["--old_file", str(old), "--new_file", str(new), "--pak_dir", str(data),
               "--output", str(out), "--language", "French"])  # fmt: skip
    assert "[French: Find the Artefact]" in out.read_text(encoding="utf-8")


def test_no_arguments_without_a_terminal_explains_the_options(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO())  # e.g. run by a script or an LLM agent
    with pytest.raises(SystemExit) as exc:
        main.main([])
    assert exc.value.code == 2
    assert "--old_file" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv",
    [
        ["--new_file", "b.lsv", "--pak_dir", "Data"],
        ["--old_file", "a.lsv", "--pak_dir", "Data"],
        ["--old_file", "a.lsv", "--new_file", "b.lsv"],
    ],
    ids=["no old_file", "no new_file", "no pak_dir"],
)
def test_main_requires_all_three_paths(monkeypatch, argv):
    monkeypatch.setattr(sys, "argv", ["main.py", *argv])
    with pytest.raises(SystemExit) as exc:
        main.main()
    assert exc.value.code == 2  # argparse usage error
