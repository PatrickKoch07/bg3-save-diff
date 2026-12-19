"""bg3_menu: the interactive picker, driven with scripted answers."""

from pathlib import Path

import pytest

import bg3_locate
import bg3_menu
from fakes import save_folder, touch


class Console:
    """Feeds scripted answers to input_fn and records everything printed."""

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.lines: list[str] = []

    def input(self, prompt: str) -> str:
        assert self.answers, f"menu asked for more input than scripted: {prompt!r}"
        return self.answers.pop(0)

    def out(self, line: str = "") -> None:
        self.lines.append(line)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def fake_story(tmp_path) -> tuple[Path, dict[str, Path]]:
    """A save folder with saves A (oldest), B and C (newest)."""
    story = tmp_path / "Story"
    lsvs = {name: save_folder(story, f"Tav-{t}__{name}", name, t) for name, t in (("A", 1000), ("B", 2000), ("C", 3000))}
    return story, lsvs


# ---------------------------------------------------------------- prompts


def test_ask_choice_retries_until_valid():
    c = Console("0", "x", "2")
    assert bg3_menu.ask_choice("Pick:", ["one", "two", "three"], c.input, c.out) == 1
    assert c.lines[:4] == ["Pick:", "   1. one", "   2. two", "   3. three"]
    assert c.lines.count("Please enter a number from 1 to 3.") == 2


def test_ask_choice_q_quits():
    c = Console("q")
    with pytest.raises(SystemExit) as exc:
        bg3_menu.ask_choice("Pick:", ["one"], c.input, c.out)
    assert exc.value.code == 0


def test_ask_path_strips_quotes_and_retries(tmp_path):
    c = Console(str(tmp_path / "nope"), f'"{tmp_path}"')
    assert bg3_menu.ask_path("Path: ", lambda p: p == tmp_path, c.input, c.out) == tmp_path
    assert "That doesn't look right" in c.text


# ---------------------------------------------------------------- folders


def test_choose_folder_asks_for_a_path_when_nothing_was_found(tmp_path):
    c = Console(str(tmp_path))
    assert bg3_menu.choose_folder("save", [], lambda p: True, c.input, c.out) == tmp_path
    assert "Couldn't find your save folder automatically." in c.text


def test_choose_folder_uses_the_only_folder_found_without_asking(tmp_path):
    c = Console()  # no answers: asking anything fails the test
    assert bg3_menu.choose_folder("save", [tmp_path], lambda p: True, c.input, c.out) == tmp_path
    assert f"Using save folder: {tmp_path}" in c.text


def test_choose_folder_lists_several_with_paths(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    c = Console("2")
    assert bg3_menu.choose_folder("save", [a, b], lambda p: True, c.input, c.out) == b
    assert "Found 2 save folders" in c.text
    assert str(a) in c.text and str(b) in c.text
    assert "(updated " in c.text


def test_choose_folder_somewhere_else(tmp_path):
    a, b, typed = tmp_path / "a", tmp_path / "b", tmp_path / "typed"
    for p in (a, b, typed):
        p.mkdir()
    c = Console("3", str(typed))
    assert bg3_menu.choose_folder("save", [a, b], lambda p: True, c.input, c.out) == typed


# ---------------------------------------------------------------- saves


def test_choose_saves(tmp_path):
    story, lsvs = fake_story(tmp_path)
    c = Console("3", "1")  # older: A (3rd, newest first); newer: C (1st of the remaining C, B)
    assert bg3_menu.choose_saves(story, c.input, c.out) == (lsvs["A"], lsvs["C"])
    assert "Adventure: Tav" in c.text  # only one adventure, so not asked


def test_choose_saves_picks_the_adventure_first(tmp_path):
    story = tmp_path / "Story"
    save_folder(story, "Mayheim-1__Refectory", "Refectory", 1000)
    save_folder(story, "Karlach-2__Camp", "Camp", 1500)
    save_folder(story, "Mayheim-3__Dank Crypt", "Dank Crypt", 2000)
    karlach_only = save_folder(story, "Karlach-4__Grove", "Grove", 500)
    c = Console("1", "2", "1")  # Mayheim (latest save first), older: Refectory, newer: Dank Crypt
    old, new = bg3_menu.choose_saves(story, c.input, c.out)
    assert (old.name, new.name) == ("Refectory.lsv", "Dank Crypt.lsv")
    assert "   1. Mayheim  (2 saves, latest " in c.text
    assert "   2. Karlach  (2 saves, latest " in c.text
    assert karlach_only.name not in c.text  # other adventures' saves aren't offered


def test_choose_saves_needs_two_saves_in_the_adventure(tmp_path):
    story = tmp_path / "Story"
    save_folder(story, "Mayheim-1__One", "One", 1000)
    save_folder(story, "Karlach-1__Two", "Two", 2000)
    c = Console("1")  # Karlach, which has one save
    with pytest.raises(SystemExit, match="at least two saves.*Karlach"):
        bg3_menu.choose_saves(story, c.input, c.out)


def test_choose_saves_swaps_when_picked_backwards(tmp_path):
    story, lsvs = fake_story(tmp_path)
    c = Console("1", "2")  # "older": C; "newer": A (2nd of the remaining B, A)
    assert bg3_menu.choose_saves(story, c.input, c.out) == (lsvs["A"], lsvs["C"])
    assert "A.lsv is the older of the two" in c.text


def test_choose_saves_needs_two_saves(tmp_path):
    story = tmp_path / "Story"
    save_folder(story, "Tav-1__Only", "Only", 1000)
    with pytest.raises(SystemExit, match="at least two saves"):
        bg3_menu.choose_saves(story, Console().input, Console().out)


def test_long_save_lists_offer_show_all(monkeypatch):
    monkeypatch.setattr(bg3_menu, "SAVES_SHOWN", 2)
    saves = [bg3_locate.Save(Path(f"F{i}"), Path(f"S{i}.lsv"), 3000 - i) for i in range(3)]
    c = Console("3", "3")  # "Show all 3 saves", then the 3rd
    assert bg3_menu.choose_save("Pick:", saves, c.input, c.out) == saves[2]
    assert "Show all 3 saves" in c.text


# ---------------------------------------------------------------- whole session


def fake_data(tmp_path, *languages) -> Path:
    data = tmp_path / "Data"
    touch(data / "Gustav.pak")
    for language in languages:
        touch(data / "Localization" / f"{language}.pak")
    touch(data / "Localization" / "English_Animations.pak")  # never offered as a language
    return data


def test_pick_session(tmp_path, monkeypatch):
    story, lsvs = fake_story(tmp_path)
    data = fake_data(tmp_path, "English")
    monkeypatch.setattr(bg3_locate, "find_save_roots", lambda: [story])
    monkeypatch.setattr(bg3_locate, "find_game_data_dirs", lambda: [data])
    c = Console("2", "1")  # older: B; newer: C
    assert bg3_menu.pick_session(c.input, c.out) == (lsvs["B"], lsvs["C"], data, "English")
    assert f"Using save folder: {story}" in c.text
    assert c.text.index(f"Using save folder: {story}") < c.text.index("Scanning files ...") < c.text.index("Pick the OLDER")
    assert f"Using game Data (.pak) folder: {data}" in c.text
    assert "Language: English" in c.text


def test_pick_session_with_a_language_given_does_not_ask(tmp_path, monkeypatch):
    story, lsvs = fake_story(tmp_path)
    data = fake_data(tmp_path, "English", "French")
    monkeypatch.setattr(bg3_locate, "find_save_roots", lambda: [story])
    monkeypatch.setattr(bg3_locate, "find_game_data_dirs", lambda: [data])
    c = Console("2", "1")
    assert bg3_menu.pick_session(c.input, c.out, language="French")[3] == "French"


# ---------------------------------------------------------------- aligned labels


def test_columns_line_up_the_details():
    assert bg3_menu.columns([("Short.lsv", "2026-01-01 10:00"), ("Much longer name.lsv", "2026-01-02 11:00")]) == [
        "Short.lsv             (2026-01-01 10:00)",
        "Much longer name.lsv  (2026-01-02 11:00)",
    ]
    assert bg3_menu.columns([]) == []


def test_save_list_dates_start_in_the_same_column(tmp_path):
    story = tmp_path / "Story"
    save_folder(story, "Tav-1__Camp", "Camp", 1_000)
    save_folder(story, "Tav-2__The Blighted Village", "The Blighted Village", 2_000)
    c = Console("1")
    bg3_menu.choose_save("Pick:", bg3_locate.list_saves(story), c.input, c.out)
    rows = [line for line in c.lines if ".lsv" in line]
    assert len(rows) == 2
    assert len({row.index("(") for row in rows}) == 1


# ---------------------------------------------------------------- language


def test_choose_language_lists_installed_languages_english_first(tmp_path):
    data = fake_data(tmp_path, "French", "English", "German")
    c = Console("2")
    assert bg3_menu.choose_language(data, c.input, c.out) == "French"
    assert c.lines[1:4] == ["   1. English", "   2. French", "   3. German"]


def test_choose_language_uses_the_only_one_without_asking(tmp_path):
    c = Console()
    assert bg3_menu.choose_language(fake_data(tmp_path, "German"), c.input, c.out) == "German"


def test_choose_language_without_language_files_defaults_to_english(tmp_path):
    c = Console()
    assert bg3_menu.choose_language(fake_data(tmp_path), c.input, c.out) == "English"
    assert "quest and item text will be missing" in c.text
