"""bg3_insights: pulling player-facing facts out of a save and comparing them."""

from collections import Counter

import bg3_diff
import bg3_insights
import fakes
from fakes import FIXED_STRING, node


def texts(insights) -> list[str]:
    return [i["text"] for i in insights]


# ---------------------------------------------------------------- extract


def test_party_and_save_info_from_saveinfo_json():
    info = fakes.save_info(
        "WLD_Main_A",
        [
            fakes.character("Shadowheart", "Half-Elf", 3, 2000, "Cleric", "Trickery"),
            fakes.character("Generic", "Human", 3, 2000, "Fighter"),
            fakes.character("Generic", "Elf", 2, 900, "Wizard"),
        ],
    )
    facts = bg3_insights.extract({"SaveInfo.json": bg3_diff.json_to_lsx(info)})
    assert facts["party"]["Shadowheart"] == {
        "origin": "Shadowheart",
        "race": "Half-Elf",
        "classes": "Cleric (Trickery)",
        "level": "3",
        "xp": "2000",
        "subregion": "",
    }
    # Several custom characters don't overwrite each other
    assert set(facts["party"]) == {"Shadowheart", "Generic", "Generic #2"}
    assert facts["party"]["Generic"]["classes"] == "Fighter"
    assert facts["save"]["Area"] == "WLD_Main_A"
    assert facts["save"]["Game version"] == "4.1.1.0"
    assert facts["save"]["Difficulty"] == "Balanced"


def test_party_leader_from_meta():
    facts = bg3_insights.extract({"meta.lsx": fakes.lsx(fakes.meta(1200, leader="Karlach"))})
    assert facts["save"]["Party leader"] == "Karlach"


def test_journal_quests_categories_dialogs_and_clock():
    tree = fakes.lsx(
        fakes.journal(
            1000,
            quests={"SHA_Quest": ["Step1", "Step2"]},
            categories={"SHA_Quest": "Companions"},
            dialogs=["SHA_Intro.lsj", "SHA_Intro.lsj"],
        )
    )
    facts = bg3_insights.extract({"Globals.lsx": tree})
    assert facts["save"]["In-game clock (s)"] == "1000"
    assert facts["quests"]["SHA_Quest"]["steps"] == {"Step1", "Step2"}
    assert facts["quest_categories"] == {"SHA_Quest": "Companions"}
    assert facts["dialogs"] == ["SHA_Intro", "SHA_Intro"]


def test_flags_per_character_item_and_global():
    tree = fakes.lsx(
        fakes.characters((fakes.SHADOWHEART, {fakes.FLAG_TALK: True})),
        fakes.global_flags({fakes.FLAG_CAMP: False}),
        node(
            "Items",
            children=[
                node("Item", [("Stats", FIXED_STRING, "OBJ_Key")], [fakes.flag_map({fakes.FLAG_LSX: True})])
            ],
        ),
    )
    facts = bg3_insights.extract({"Globals.lsx": tree})
    assert facts["flags"] == {
        ("character", fakes.SHADOWHEART): {fakes.FLAG_TALK: True},
        ("global", ""): {fakes.FLAG_CAMP: False},
        ("item", "OBJ_Key"): {fakes.FLAG_LSX: True},
    }


def test_characters_without_flags_are_not_listed():
    tree = fakes.lsx(fakes.characters((fakes.SHADOWHEART, None)))
    assert bg3_insights.extract({"Globals.lsx": tree})["flags"] == {}


def test_items_are_counted_from_globals_and_level_caches_only():
    facts = bg3_insights.extract(
        {
            "Globals.lsx": fakes.lsx(fakes.items("OBJ_Potion", "OBJ_Potion")),
            "LevelCache/WLD_Main_A.lsx": fakes.lsx(fakes.items("OBJ_Potion", "WPN_Sword")),
            "Other.lsx": fakes.lsx(fakes.items("IGNORED")),
        }
    )
    assert facts["items"] == Counter({"OBJ_Potion": 3, "WPN_Sword": 1})


def test_extract_accumulates_into_existing_facts():
    facts = bg3_insights.new_facts()
    bg3_insights.extract({"Globals.lsx": fakes.lsx(fakes.items("A"))}, facts)
    bg3_insights.extract({"LevelCache/X.lsx": fakes.lsx(fakes.items("A"))}, facts)
    assert facts["items"] == Counter({"A": 2})


# ---------------------------------------------------------------- compare


def facts(**fields) -> dict:
    f = bg3_insights.new_facts()
    f.update(fields)
    return f


def member(origin, race="Human", classes="Fighter", level="3", xp="2000", subregion=""):
    return {
        "origin": origin,
        "race": race,
        "classes": classes,
        "level": level,
        "xp": xp,
        "subregion": subregion,
    }


def test_compare_identical_facts_has_nothing_to_say():
    f = facts(save={"Area": "A"}, party={"Gale": member("Gale")})
    assert bg3_insights.compare(f, f) == []


def test_compare_save_info():
    old = facts(save={"Area": "A", "Save name": "one", "In-game clock (s)": "1000"})
    new = facts(save={"Area": "B", "Save name": "two", "In-game clock (s)": "8200"})
    assert bg3_insights.compare(old, new) == [
        {"section": "Save info", "text": "**Area**: A → B"},
        {"section": "Save info", "text": "In-game clock advanced 2h 00m"},
    ]  # the save name is ignored


def test_compare_party():
    old = facts(
        party={
            "Shadowheart": member("Shadowheart", "Half-Elf", "Cleric", "3", "2000"),
            "Gale": member("Gale", "Human", "Wizard"),
            "Generic": member("Generic", "Elf", "Bard", "3", "1000"),
        }
    )
    new = facts(
        party={
            "Shadowheart": member("Shadowheart", "Half-Elf", "Cleric / Wizard", "4", "3000", "Camp"),
            "Astarion": member("Astarion", "High Elf", "Rogue (Thief)", "4"),
            "Generic": member("Generic", "Elf", "Bard", "4", "1000"),
        }
    )
    assert set(texts(bg3_insights.compare(old, new))) == {
        "**Joined the party:** Astarion — High Elf Rogue (Thief), level 4",
        "**Left the party:** Gale (Human Wizard)",
        "**Shadowheart** levelled up: 3 → 4",
        "**Shadowheart** classes: Cleric → Cleric / Wizard",
        "**Shadowheart** gained +1000 XP (total 3000)",
        "**Shadowheart** moved: — → Camp",
        "**Custom character (Elf)** levelled up: 3 → 4",
    }


def quest(steps=(), objective="", disabled=""):
    return {"objective": objective, "steps": set(steps), "unlocked": "", "disabled": disabled}


def test_compare_quests():
    old = facts(
        quests={
            "Progressing": quest(["S1"], objective="O1"),
            "Removed": quest(),
            "Closing": quest(disabled="False"),
        },
        quest_categories={"Progressing": "Act1"},
    )
    new = facts(
        quests={
            "Progressing": quest(["S1", "S2", "S3"], objective="O2"),
            "Started": quest(["Begin"]),
            "Closing": quest(disabled="True"),
        },
        quest_categories={"Progressing": "Act2", "Started": "Companions"},
    )
    assert texts(bg3_insights.compare(old, new)) == [
        "**New quest/journal entry:** Started (steps: Begin)",
        "**Quest entry removed:** Removed",
        "**Closing** was closed/disabled",
        "**Progressing** progressed: S2, S3",
        "**Progressing** objective: O1 → O2",
        "**Progressing** moved to Act2 (was Act1)",
        "**Started** moved to Companions",
    ]


def test_compare_new_conversations_are_counted():
    old = facts(dialogs=["A"])
    new = facts(dialogs=["A", "B", "C", "B"])
    assert texts(bg3_insights.compare(old, new)) == [
        "New conversation: B ×2",
        "New conversation: C",
    ]


def test_compare_flags():
    owner = ("character", fakes.SHADOWHEART)
    old = facts(flags={owner: {fakes.FLAG_TALK: False, fakes.FLAG_CAMP: True}})
    new = facts(
        flags={owner: {fakes.FLAG_TALK: True, fakes.FLAG_CAMP: False, fakes.FLAG_UNNAMED: False}}
    )
    [insight] = bg3_insights.compare(old, new)
    assert insight == {
        "section": "Story flags",
        "kind": "flags",
        "owner_kind": "character",
        "owner": fakes.SHADOWHEART,
        "set": [fakes.FLAG_TALK],
        "cleared": [fakes.FLAG_CAMP],
        "recorded_unset": 1,
        "text": f"**{fakes.SHADOWHEART}**: 1 flags set, 1 cleared",
    }


def test_compare_flags_recorded_as_unset_alone_are_not_reported():
    old = facts(flags={("global", ""): {}})
    new = facts(flags={("global", ""): {fakes.FLAG_TALK: False}})
    assert bg3_insights.compare(old, new) == []


def test_compare_items():
    old = facts(items=Counter({"Potion": 3, "Arrow": 1}))
    new = facts(items=Counter({"Potion": 1, "Sword": 1}))
    assert texts(bg3_insights.compare(old, new)) == [
        "Item records added: Sword",
        "Item records gone: 2× Potion, Arrow",
    ]
