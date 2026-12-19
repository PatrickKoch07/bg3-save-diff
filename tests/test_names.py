"""bg3_names: finding flag and template names in the game's .pak files."""

import os

import pytest

import bg3_names
import fakes


def test_build_reads_flags_and_templates(game_data):
    names = bg3_names.build(game_data, verbose=False)
    assert names["flags"] == fakes.GAME_FLAG_NAMES
    assert names["templates"] == fakes.GAME_TEMPLATE_NAMES


def test_build_reads_game_text(game_data):
    names = bg3_names.build(game_data, verbose=False)
    assert names["language"] == "English"
    assert names["flag_descriptions"] == fakes.GAME_FLAG_DESCRIPTIONS
    assert names["template_display"] == fakes.GAME_TEMPLATE_DISPLAY
    assert names["item_names"] == fakes.GAME_ITEM_NAMES
    assert names["quests"] == fakes.GAME_QUESTS
    assert names["objectives"] == fakes.GAME_OBJECTIVES


def test_character_instances_get_their_root_templates_display_name(game_data):
    """Shadowheart's own record (in Globals/) has no display name; it comes from the template it
    points at with TemplateName."""
    names = bg3_names.build(game_data, verbose=False)
    assert names["templates"][fakes.SHADOWHEART] == "S_Player_ShadowHeart"
    assert names["template_display"][fakes.SHADOWHEART] == "Shadowheart"


def test_other_languages(tmp_path):
    data = fakes.build_game_data(tmp_path / "Data", languages=("English", "French"))
    assert bg3_names.available_languages(data) == ["English", "French"]
    names = bg3_names.build(data, verbose=False, language="French")
    assert names["quests"]["SHA_Quest"]["title"] == f"French: {fakes.QUEST_TITLE}"


def test_missing_language_keeps_names_but_not_text(game_data, capsys):
    names = bg3_names.build(game_data, verbose=True, language="Klingon")
    assert names["flags"] == fakes.GAME_FLAG_NAMES
    assert names["quests"] == {}
    assert "no Klingon.pak" in capsys.readouterr().err


def test_available_languages_lists_english_first_and_skips_other_paks(tmp_path):
    for name in ["French.pak", "English.pak", "English_Animations.pak", "Voice.pak", "VoiceMeta.pak", "German.pak"]:
        fakes.touch(tmp_path / "Localization" / name)
    assert bg3_names.available_languages(tmp_path) == ["English", "French", "German"]
    assert bg3_names.available_languages(tmp_path / "nowhere") == []


def test_parse_loca():
    assert bg3_names.parse_loca(fakes.write_loca({"h1": "One", "h2": "Twö"})) == {"h1": "One", "h2": "Twö"}
    with pytest.raises(ValueError, match="not a .loca"):
        bg3_names.parse_loca(b"NOPE" + b"\0" * 8)


@pytest.mark.parametrize(
    "name, desc, useful",
    [
        ("GLO_Flag", "Something happened.", True),
        ("GLO_Flag", "", False),
        ("CAMP_Global_State_Night1Comment", "CAMP_Global_State_Night1Comdescription", False),
        ("9b693c09-49f2-8f76-b5a5-986e6570cfd8_B", "Bdescription", False),
        ("9b693c09-49f2-8f76-b5a5-986e6570cfd8_B", "A real sentence anyway.", False),
    ],
)
def test_useful_description(name, desc, useful):
    assert bg3_names._useful_description(name, desc) is useful


def test_item_name_prefers_the_template_named_like_the_stats():
    pick = bg3_names._item_name
    assert pick("OBJ_Bone", [("OBJ_Bone_Worg", "Worg Dung"), ("OBJ_Bone", "Bone")]) == "Bone"
    assert pick("WPN_Dagger", [("A", "Dagger"), ("B", "Dagger"), ("C", "Vampiric Dagger")]) == "Dagger"
    assert pick("WPN_Dagger", [("A", "Dagger"), ("B", "Vampiric Dagger")]) == ""  # no majority
    assert pick("X", [("X", "")]) == ""


def test_load_rebuilds_for_another_language(tmp_path, monkeypatch):
    data = fakes.build_game_data(tmp_path / "Data", languages=("English", "French"))
    bg3_names.load(data, verbose=False)
    calls = _count_builds(monkeypatch)
    french = bg3_names.load(data, verbose=False, language="French")
    assert calls == [data]
    assert french["language"] == "French"


def test_higher_priority_pak_overrides_names(game_data):
    names = bg3_names.build(game_data, verbose=False)
    assert names["flags"][fakes.FLAG_CAMP] == "CAMP_FirstNight_Event_Started_v2"


def test_asset_paks_are_not_scanned(game_data):
    names = bg3_names.build(game_data, verbose=False)
    assert fakes.FLAG_IN_TEXTURES not in names["flags"]


def test_bad_paks_and_files_are_reported_but_not_fatal(game_data, capsys):
    bg3_names.build(game_data, verbose=True)
    err = capsys.readouterr().err
    assert "skipping Broken.pak" in err
    assert "could not read Public/Gustav/Flags/Broken.lsf" in err


def test_pak_list_skips_extra_parts_and_asset_paks(tmp_path):
    for name in [
        "Gustav.pak",
        "Gustav_1.pak",  # second part of Gustav.pak
        "Gustav_2.pak",
        "Lonely_1.pak",  # no Lonely.pak, so not a part
        "Patch2_Hotfix.pak",
        "Shared.pak",
        "Textures.pak",
        "VirtualTextures_3.pak",
    ]:
        (tmp_path / name).write_bytes(b"")
    assert [p.name for p in bg3_names._pak_list(tmp_path)] == [
        "Gustav.pak",
        "Lonely_1.pak",
        "Patch2_Hotfix.pak",
        "Shared.pak",
    ]


def test_load_writes_cache_and_reuses_it(game_data, monkeypatch):
    first = bg3_names.load(game_data, verbose=False)
    assert bg3_names.CACHE_FILE.exists()
    monkeypatch.setattr(bg3_names, "build", lambda *a, **k: pytest.fail("cache was not used"))
    second = bg3_names.load(game_data, verbose=False)
    assert second["flags"] == first["flags"]
    assert second["templates"] == first["templates"]


def _count_builds(monkeypatch) -> list:
    calls = []
    real_build = bg3_names.build
    monkeypatch.setattr(
        bg3_names,
        "build",
        lambda d, verbose=True, language="English": calls.append(d) or real_build(d, verbose, language),
    )
    return calls


def test_load_rebuilds_when_a_pak_changes(game_data, monkeypatch):
    bg3_names.load(game_data, verbose=False)
    pak = game_data / "Gustav.pak"
    st = pak.stat()
    os.utime(pak, (st.st_atime, st.st_mtime + 10))  # looks like a game patch
    calls = _count_builds(monkeypatch)
    bg3_names.load(game_data, verbose=False)
    assert calls == [game_data]


def test_load_rebuilds_when_asked(game_data, monkeypatch):
    bg3_names.load(game_data, verbose=False)
    calls = _count_builds(monkeypatch)
    bg3_names.load(game_data, rebuild=True, verbose=False)
    assert calls == [game_data]


def test_load_ignores_a_corrupt_cache(game_data):
    bg3_names.CACHE_FILE.write_text("{not json", encoding="utf-8")
    assert bg3_names.load(game_data, verbose=False)["flags"] == fakes.GAME_FLAG_NAMES


def test_load_needs_an_existing_folder(tmp_path):
    with pytest.raises(FileNotFoundError, match="Game data folder not found"):
        bg3_names.load(tmp_path / "missing", verbose=False)


def test_build_needs_pak_files(tmp_path):
    with pytest.raises(FileNotFoundError, match="No .pak files"):
        bg3_names.build(tmp_path, verbose=False)
