"""bg3_summarize: turning diff results into Markdown."""

import bg3_summarize as s
import fakes

NAMES = {
    fakes.SHADOWHEART: "S_Player_ShadowHeart",
    fakes.FLAG_TALK: "ORI_Shadowheart_State_SharedNightOneTalk",
    fakes.FLAG_CAMP: "CAMP_FirstNight_Event_Started",
}


def change(path, kind="changed", file="Globals.lsx", **extra):
    return {"file": file, "path": path, "kind": kind, **extra}


# ---------------------------------------------------------------- wording


def test_human_path():
    assert s.human_path("Globals/Party#0/Character[abc]/@Level") == "Party › Character “abc”"
    assert s.human_path("Items/Items#0/Item#2") == "Items › Item #3"
    assert s.human_path("MetaData") == "MetaData"
    assert s.human_path("") == "(top level)"
    assert s.human_path("R/root#0/Thing#0") == "Thing"  # generic wrappers dropped


def test_human_path_uses_labels():
    labels = {"Items/Items#0/Item[guid]": "OBJ_Potion"}
    assert s.human_path("Items/Items#0/Item[guid]/@Amount", labels) == "Items › Item “OBJ_Potion”"


def test_attr_name():
    assert s.attr_name("a/b/@Gold") == "Gold"
    assert s.attr_name("a/b") is None


def test_fmt_seconds():
    assert s.fmt_seconds(75) == "1m 15s"
    assert s.fmt_seconds(3660) == "1h 01m"


def test_describe_value_change():
    assert s.describe_value_change("Lit", {"type": "bool", "old": "False", "new": "True"}) == "**Lit** turned on"
    assert s.describe_value_change("Gold", {"old": "10", "new": "25"}) == "**Gold**: 10 → 25 (+15)"
    assert s.describe_value_change("Gold", {"old": "25", "new": "10"}) == "**Gold**: 25 → 10 (-15)"
    assert s.describe_value_change("Weight", {"old": "1.5", "new": "2"}) == "**Weight**: 1.5 → 2 (+0.5)"
    assert s.describe_value_change("Area", {"old": "A", "new": "B"}) == "**Area**: “A” → “B”"
    assert (
        s.describe_value_change("Play time", {"old": "1200", "new": "4800"})
        == "**Play time**: 20m 00s → 1h 20m (+1h 00m)"
    )
    assert (
        s.describe_value_change("Buf", {"blob": True, "old": "<4 base64 chars>", "new": "<8 base64 chars>"})
        == "**Buf** (binary data) changed <4 base64 chars> → <8 base64 chars>"
    )


def test_describe_files():
    assert s.describe(change("", "file_added", file="New.lsx")) == "New file in save: `New.lsx`"
    assert s.describe(change("", "file_removed", file="Old.lsx")) == "File no longer in save: `Old.lsx`"


def test_describe_attributes_use_friendly_names():
    ch = change(
        "MetaData/MetaData#0/SaveInfo#0/@LeaderName",
        file="meta.lsx",
        type="FixedString",
        old="Tav",
        new="Karlach",
    )
    assert s.describe(ch) == "**Party leader**: “Tav” → “Karlach” — _MetaData › SaveInfo_"
    added = change("Party/Party#0/@Gold", "added", new="5")
    assert s.describe(added) == "New value **Gold** = “5” — _Party_"
    removed = change("Party/Party#0/@Gold", "removed", old="5")
    assert s.describe(removed) == "Value **Gold** removed (was “5”) — _Party_"


def test_describe_nodes():
    ch = change(
        "Items/Items#0/Item#new1",
        "added",
        node="Item",
        attrs={"Stats": "Arrow"},
        children={"Tag": 2},
    )
    assert s.describe(ch) == "Added Item “Arrow” (contains 2× Tag) — _under Items_"


# ---------------------------------------------------------------- grouping


def test_section_for():
    assert s.section_for(change("MetaData/x", file="meta.lsx")) == "Save info"
    assert s.section_for(change("Journal/Journal#0")) == "Journal"
    assert s.section_for(change("Items/Items#0/Item#0")) == "World items"
    assert s.section_for(change("Bar/Baz", file="Foo.lsx")) == "Other"


def test_is_noise():
    assert s.is_noise(change("Items/Items#0/Item#0/@Translate"))
    assert not s.is_noise(change("Items/Items#0/Item#0/@Amount"))


def test_nameify():
    text = f"Template {fakes.SHADOWHEART.upper()} and {fakes.FLAG_UNNAMED}"
    assert s.nameify(text, NAMES) == f"Template S_Player_ShadowHeart and {fakes.FLAG_UNNAMED}"
    assert s.nameify(text, {}) == text


def flags_insight(**overrides):
    h = {
        "section": "Story flags",
        "kind": "flags",
        "owner_kind": "character",
        "owner": fakes.SHADOWHEART,
        "set": [fakes.FLAG_TALK, fakes.FLAG_UNNAMED],
        "cleared": [fakes.FLAG_CAMP],
        "recorded_unset": 2,
        "text": "…",
    }
    h.update(overrides)
    return h


TEXT = {
    "flag_descriptions": {fakes.FLAG_TALK: "Shadowheart talked about her night."},
    "quests": fakes.GAME_QUESTS,
    "objectives": fakes.GAME_OBJECTIVES,
    "item_names": {"OBJ_Potion_Healing": "Potion of Healing", "OBJ_Key": "Rusty Key"},
}
QUEST_LINK = "**[Find the Artefact](https://bg3.wiki/w/index.php?search=Find+the+Artefact)** (`SHA_Quest`)"


def test_render_flags_with_names_and_descriptions():
    names = {**NAMES, fakes.FLAG_CONVERSATION: "9b693c09-49f2-8f76-b5a5-986e6570cfd8_B"}
    h = flags_insight(set=[fakes.FLAG_TALK, fakes.FLAG_UNNAMED, fakes.FLAG_CONVERSATION])
    assert s.render_flags(h, names, max_items=40, text=TEXT) == [
        "- **S_Player_ShadowHeart**",
        "  - Set (3):",
        "    - `ORI_Shadowheart_State_SharedNightOneTalk` — Shadowheart talked about her night.",
        "    - 1 conversation-only flag (no readable name)",
        "    - 1 unnamed (aaaaaaaa…)",
        "  - Cleared (1):",
        "    - `CAMP_FirstNight_Event_Started`",
        "  - _also 2 flags newly recorded as not set_",
    ]


def test_render_flags_owner_without_names():
    assert s.render_flags(flags_insight(), {}, 40)[0] == "- **Character (template 3ed74f06…)**"
    assert s.render_flags(flags_insight(owner_kind="global", owner=""), {}, 40)[0] == "- **Global story state**"
    assert s.render_flags(flags_insight(owner_kind="item", owner="OBJ_Key"), {}, 40)[0] == "- **Item OBJ_Key**"
    assert s.render_flags(flags_insight(owner_kind="item", owner="OBJ_Key"), {}, 40, TEXT)[0] == "- **Item Rusty Key**"


def test_render_flags_limits_named_flags():
    lines = s.render_flags(flags_insight(set=[fakes.FLAG_TALK, fakes.FLAG_CAMP], cleared=[]), NAMES, max_items=1)
    assert lines[1:4] == ["  - Set (2):", "    - `CAMP_FirstNight_Event_Started`", "    - …1 more"]


# ---------------------------------------------------------------- highlights with game text


def quest_insight(kind, **extra):
    return {"section": "Quests", "text": f"fallback for {kind}", "kind": kind, "quest": "SHA_Quest", **extra}


def test_quest_highlights_use_titles_journal_text_and_wiki_links():
    def render(h):
        return s.render_highlight(h, {}, TEXT, 40)

    assert render(quest_insight("quest_progress", steps=["Step2", "Unknown"])) == [
        f"- {QUEST_LINK} progressed:",
        "  - We found a strange door. _(Step2)_",
        "  - Unknown",
    ]
    assert render(quest_insight("quest_new", steps=["Step1"])) == [
        f"- **New quest:** {QUEST_LINK}",
        "  - We crashed near some ruins. _(Step1)_",
    ]
    assert render(quest_insight("quest_objective", old="", new="SHA_Quest_Investigate")) == [
        f"- {QUEST_LINK} objective: — → Investigate the ruins."
    ]
    assert render(quest_insight("quest_closed")) == [f"- {QUEST_LINK} was closed"]
    assert render(quest_insight("quest_removed")) == [f"- {QUEST_LINK} removed from the journal"]
    assert render(quest_insight("quest_category", old="Act1", new="Act2")) == [
        f"- {QUEST_LINK} moved to Act2 (was Act1)"
    ]


def test_quest_highlights_fall_back_to_the_ids():
    h = quest_insight("quest_progress", steps=["Step2"])
    assert s.render_highlight(h, {}, {}, 40) == ["- fallback for quest_progress"]
    assert s.render_highlight({**h, "quest": "OTHER_Quest"}, {}, TEXT, 40) == ["- fallback for quest_progress"]


def test_item_highlights_use_item_names():
    h = {"section": "World items", "text": "fallback", "kind": "items_lost",
         "items": [["OBJ_Potion_Healing", 2], ["OBJ_Mystery", 1]]}  # fmt: skip
    assert s.render_highlight(h, {}, TEXT, 40) == ["- Item records gone: 2× Potion of Healing, OBJ_Mystery"]
    assert s.render_highlight(h, {}, {}, 40) == ["- fallback"]


def test_wiki_link_escapes_the_title():
    assert s.wiki_link("Rescue the Grand Duke") == (
        "[Rescue the Grand Duke](https://bg3.wiki/w/index.php?search=Rescue+the+Grand+Duke)"
    )


def test_flag_record_additions_are_noise():
    path = "Characters/Characters#0/Character#0/VariableManager#0/FlagMap#0/FlagContainerMap#0/Object[abc]"
    assert s.is_noise(change(path, "added"))
    assert s.is_noise(change(path + "#1", "removed"))
    assert not s.is_noise(change("Characters/Characters#0/Character#0/@Level"))


# ---------------------------------------------------------------- summarize


def data(changes=(), highlights=()):
    return {"old": "/saves/old.lsv", "new": "/saves/new.lsv", "changes": list(changes), "highlights": list(highlights)}


def test_summary_header_and_empty_result():
    md = s.summarize(data())
    assert "- **Older:** `old.lsv`" in md
    assert "- **Newer:** `new.lsv`" in md
    assert "_No meaningful differences found._" in md


def test_noise_is_hidden_unless_show_all():
    changes = [
        change("Items/Items#0/Item#0/@Translate", type="fvec3", old="0 0 0", new="1 0 0"),
        change("Items/Items#0/Item#0/@Amount", type="int32", old="1", new="2"),
    ]
    md = s.summarize(data(changes))
    assert "_2 low-level changes; 1 minor ones hidden (positions, timers…)_" in md
    assert "Translate" not in md
    assert "**Amount**: 1 → 2 (+1)" in md
    assert "Translate" in s.summarize(data(changes), show_all=True)


def test_identical_lines_are_collapsed():
    added = change("Items/Items#0/Item#new1", "added", node="Item", attrs={"Stats": "Arrow"}, children={})
    md = s.summarize(data([added, dict(added)]))
    assert "### World items (2)" in md
    assert "- Added Item “Arrow” — _under Items_ ×2" in md


def test_sections_are_capped():
    changes = [change(f"Items/Items#0/Item#0/@A{i}", type="int32", old="1", new="2") for i in range(3)]
    md = s.summarize(data(changes), max_per_section=2)
    assert "- …and 1 more" in md


def test_highlights_are_grouped_by_section_and_named():
    highlights = [
        {"section": "Party", "text": f"**{fakes.SHADOWHEART}** levelled up: 3 → 4"},
        flags_insight(),
    ]
    md = s.summarize(data(highlights=highlights), names=NAMES)
    assert "## Highlights\n### Party\n- **S_Player_ShadowHeart** levelled up: 3 → 4\n### Story flags\n" in md
    assert "_Flag names need game data" not in md
    assert "_Flag names need game data (check --pak_dir)._" in s.summarize(data(highlights=highlights))


# ---------------------------------------------------------------- load_names


def test_summarize_uses_game_text_in_highlights():
    highlights = [quest_insight("quest_progress", steps=["Step2"])]
    md = s.summarize(data(highlights=highlights), text=TEXT)
    assert f"### Quests\n- {QUEST_LINK} progressed:\n  - We found a strange door. _(Step2)_\n" in md


def test_load_game_text(game_data):
    names, text = s.load_game_text(str(game_data))
    assert names[fakes.FLAG_TALK] == fakes.GAME_FLAG_NAMES[fakes.FLAG_TALK]
    assert names[fakes.SHADOWHEART] == "Shadowheart"  # in-game name wins over S_Player_ShadowHeart
    assert names[fakes.LAEZEL] == "Lae'zel"
    assert text == {
        "flag_descriptions": fakes.GAME_FLAG_DESCRIPTIONS,
        "quests": fakes.GAME_QUESTS,
        "objectives": fakes.GAME_OBJECTIVES,
        "item_names": fakes.GAME_ITEM_NAMES,
    }


def test_load_names_is_the_names_half(game_data):
    assert s.load_names(str(game_data)) == s.load_game_text(str(game_data))[0]


def test_load_game_text_without_game_data_warns_and_continues(tmp_path, capsys):
    assert s.load_game_text(str(tmp_path / "missing")) == ({}, {})
    assert "Check --pak_dir" in capsys.readouterr().err
