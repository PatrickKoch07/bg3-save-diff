"""
fakes.py - Build fake BG3 saves and a fake game Data folder for the tests.

The writers produce the same binary layouts the game uses and lsf.py / lspk.py read: LSF v7
(uncompressed, V2 tables) and LSPK v18. A tree is described once with node(); write_lsf() turns
it into LSF bytes and lsx() into the XML tree lsf.read_lsf would return, so unit tests can skip
the binary step.

build_game_data() and build_saves() set up the scenario the end-to-end tests check. The
constants below are what those tests expect to see.
"""

from __future__ import annotations

import base64
import json
import os
import struct
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

import lz4.block
import zstandard

import lsf

# LSF attribute type ids (see lsf.TYPE_NAMES)
INT32, BOOL, FIXED_STRING, LSSTRING, SCRATCH_BUFFER, TRANSLATED_STRING, GUID = 4, 19, 22, 23, 25, 28, 31
# LSPK compression methods (low nibble of a file entry's flags)
NONE, LZ4, ZSTD = 0, 2, 3

# GUIDs used by the fake game data and saves
FLAG_TALK = "1ab0ffbf-c758-4def-8a86-3b841c82a7c1"
FLAG_CAMP = "9216c98d-0000-4000-8000-000000000001"
FLAG_LSX = "5c4bf3a0-0000-4000-8000-000000000002"
FLAG_IN_TEXTURES = "77777777-0000-4000-8000-000000000003"  # only in a pak that must be skipped
FLAG_UNNAMED = "aaaaaaaa-0000-4000-8000-00000000000f"  # not defined in the game data
FLAG_CONVERSATION = "bbbbbbbb-0000-4000-8000-000000000010"  # local to one conversation
SHADOWHEART = "3ed74f06-3c60-42dc-83f6-f034cb47c679"  # her instance, in Globals/<level>/Characters
ORIGIN_SHADOWHEART = "2ac51f22-e357-4639-b81d-022d462c8c6a"  # the root template it's based on
LAEZEL = "58a69333-40bf-8358-1d17-fff240d7fb12"
POTION_TEMPLATE = "c1000000-0000-4000-8000-000000000001"
SWORD_TEMPLATES = ("c2000000-0000-4000-8000-000000000001", "c2000000-0000-4000-8000-000000000002")

# What bg3_names should read from build_game_data()
GAME_FLAG_NAMES = {
    FLAG_TALK: "ORI_Shadowheart_State_SharedNightOneTalk",
    FLAG_CAMP: "CAMP_FirstNight_Event_Started_v2",  # APatch.pak overrides Gustav.pak's name
    FLAG_LSX: "TUT_Flag_FromLsx",
    FLAG_CONVERSATION: "9b693c09-49f2-8f76-b5a5-986e6570cfd8_B",
}
GAME_FLAG_DESCRIPTIONS = {  # FLAG_CAMP's and FLAG_CONVERSATION's are placeholders, so left out
    FLAG_TALK: "Shadowheart talked about her night.",
    FLAG_LSX: "Set during the tutorial.",
}
GAME_TEMPLATE_NAMES = {
    SHADOWHEART: "S_Player_ShadowHeart",
    ORIGIN_SHADOWHEART: "ORIGIN_Shadowheart",
    LAEZEL: "S_Player_Laezel",
    POTION_TEMPLATE: "OBJ_Potion_Healing",
    SWORD_TEMPLATES[0]: "WPN_Longsword_Plus1",
    SWORD_TEMPLATES[1]: "WPN_Longsword_Justice",
}
GAME_TEMPLATE_DISPLAY = {
    SHADOWHEART: "Shadowheart",  # from ORIGIN_SHADOWHEART, through TemplateName
    ORIGIN_SHADOWHEART: "Shadowheart",
    LAEZEL: "Lae'zel",
    POTION_TEMPLATE: "Potion of Healing",
    SWORD_TEMPLATES[0]: "Longsword +1",
    SWORD_TEMPLATES[1]: "Sword of Justice",
}
GAME_ITEM_NAMES = {"OBJ_Potion_Healing": "Potion of Healing"}  # the two longswords disagree
QUEST_TITLE = "Find the Artefact"
GAME_QUESTS = {
    "SHA_Quest": {
        "title": QUEST_TITLE,
        "steps": {"Step1": "We crashed near some ruins.", "Step2": "We found a strange door."},
    }
}
GAME_OBJECTIVES = {"SHA_Quest_Investigate": "Investigate the ruins."}
# english.loca: handle -> text (the <LSTag> markup is stripped when read)
LOCA = {
    "hShadowheart": "Shadowheart",
    "hLaezel": "Lae'zel",
    "hPotion": "Potion of Healing",
    "hSwordPlus1": "Longsword +1",
    "hSwordJustice": "Sword of Justice",
    "hQuestTitle": QUEST_TITLE,
    "hStep1": "We crashed near some <LSTag Tooltip=\"Ruins\">ruins</LSTag>.",
    "hStep2": "We found a strange door.",
    "hObjective": "Investigate the ruins.",
}


# ---------------------------------------------------------------- trees


def node(name: str, attrs=(), children=()):
    """One node: attrs is a list of (attribute name, LSF type id, value)."""
    return (name, list(attrs), list(children))


def _lsx_value(t: int, v) -> str:
    if t == BOOL:
        return "True" if v else "False"
    if t == SCRATCH_BUFFER:
        return base64.b64encode(bytes(v)).decode()
    return str(v)


def lsx(*roots) -> ET.Element:
    """The <save> tree lsf.read_lsf would return for these roots. Each root becomes a region."""
    save = ET.Element("save")

    def build(parent: ET.Element, n) -> None:
        name, attrs, children = n
        el = ET.SubElement(parent, "node", id=name)
        for an, t, v in attrs:
            if t == TRANSLATED_STRING:  # LSX stores these as a handle, not a value
                ET.SubElement(el, "attribute", id=an, type=lsf.TYPE_NAMES[t], handle=v, version="1")
            else:
                ET.SubElement(el, "attribute", id=an, type=lsf.TYPE_NAMES[t], value=_lsx_value(t, v))
        if children:
            ch = ET.SubElement(el, "children")
            for c in children:
                build(ch, c)

    for r in roots:
        build(ET.SubElement(save, "region", id=r[0]), r)
    return save


# ---------------------------------------------------------------- binary writers


def guid_bytes(s: str) -> bytes:
    """Inverse of lsf._guid: .NET Guid byte order plus BG3's pairwise swap of the last 8 bytes."""
    b = uuid.UUID(s).bytes_le
    tail = bytearray(b[8:])
    for i in range(0, 8, 2):
        tail[i], tail[i + 1] = tail[i + 1], tail[i]
    return b[:8] + bytes(tail)


def _encode(t: int, v) -> bytes:
    if t in (FIXED_STRING, LSSTRING):
        return v.encode() + b"\0"
    if t == GUID:
        return guid_bytes(v)
    if t == BOOL:
        return b"\1" if v else b"\0"
    if t == INT32:
        return struct.pack("<i", v)
    if t == SCRATCH_BUFFER:
        return bytes(v)
    if t == TRANSLATED_STRING:  # uint16 version, then the handle as a length-prefixed string
        return struct.pack("<Hi", 1, len(v) + 1) + v.encode() + b"\0"
    raise ValueError(f"fakes.write_lsf can't encode LSF type {t}")


def write_lsf(*roots) -> bytes:
    """Encode node trees as an uncompressed LSF v7 file. Each root becomes a region."""
    flat = []  # (name, parent index, attrs), parents before children

    def walk(n, parent: int) -> None:
        flat.append((n[0], parent, n[1]))
        idx = len(flat) - 1
        for c in n[2]:
            walk(c, idx)

    for r in roots:
        walk(r, -1)

    names: list[str] = []

    def name_hash(s: str) -> int:
        if s not in names:
            names.append(s)
        return names.index(s) << 16  # one name per hash chain

    node_tab = attr_tab = values = b""
    for i, (name, parent, attrs) in enumerate(flat):
        first = -1
        for an, t, v in attrs:
            if first == -1:
                first = len(attr_tab) // 12
            raw = _encode(t, v)
            attr_tab += struct.pack("<IIi", name_hash(an), t | (len(raw) << 6), i)
            values += raw
        node_tab += struct.pack("<Iii", name_hash(name), first, parent)
    strings = struct.pack("<I", len(names)) + b"".join(
        struct.pack("<HH", 1, len(s.encode())) + s.encode() for s in names
    )
    header = b"LSOF" + struct.pack("<I", 7) + struct.pack("<q", 4 << 55)
    sizes = struct.pack(
        "<10IBBHI",
        len(strings), 0,  # strings: uncompressed size, size on disk (0 = stored)
        0, 0,  # keys
        len(node_tab), 0,
        len(attr_tab), 0,
        len(values), 0,
        0, 0, 0, 0,  # compression flags, unknown, unknown, metadata format
    )  # fmt: skip
    return header + sizes + strings + node_tab + attr_tab + values


def write_pak(path, files: dict[str, bytes], priority=0, compression=ZSTD, version=18) -> Path:
    """Write an LSPK v18 package (.pak or .lsv) holding files."""
    header = struct.Struct("<IQIBB16sH")
    data = bytearray(4 + header.size)
    entries = []
    for name, content in files.items():
        if compression == ZSTD:
            stored = zstandard.ZstdCompressor().compress(content)
        elif compression == LZ4:
            stored = lz4.block.compress(content, store_size=False)
        else:
            stored = content
        entries.append((name, len(data), len(stored), len(content)))
        data += stored
    flags = (compression | 0x20) if compression else 0
    table = b"".join(
        struct.pack("<256sIHBBII", n.encode(), off & 0xFFFFFFFF, off >> 32, 0, flags, sod, usz)
        for n, off, sod, usz in entries
    )
    packed = lz4.block.compress(table, store_size=False)
    list_off = len(data)
    data += struct.pack("<ii", len(entries), len(packed)) + packed
    data[0:4] = b"LSPK"
    data[4 : 4 + header.size] = header.pack(
        version, list_off, 8 + len(packed), 0, priority, b"\0" * 16, 1
    )
    Path(path).write_bytes(bytes(data))
    return Path(path)


def write_loca(texts: dict[str, str]) -> bytes:
    """A .loca file: header, 70-byte entries (64-byte handle, version, length), then the texts."""
    blobs = [t.encode() + b"\0" for t in texts.values()]
    header_size = 12 + 70 * len(texts)
    entries = b"".join(
        struct.pack("<64sHI", h.encode(), 1, len(b)) for h, b in zip(texts, blobs)
    )
    return struct.pack("<4sII", b"LOCA", len(texts), header_size) + entries + b"".join(blobs)


# ---------------------------------------------------------------- save contents


def character(origin, race, level, xp, main_class, subclass=""):
    """One party member as SaveInfo.json stores it."""
    return {
        "Origin": origin,
        "Race": race,
        "Level": level,
        "Experience Points (Total)": xp,
        "Subregion": "",
        "Classes": [{"Main": main_class, "Sub": subclass}],
    }


def save_info(area: str, party: list[dict]) -> dict:
    return {
        "Current Level": area,
        "Save Name": "Test save",
        "Game Version": "4.1.1.0",
        "Difficulty": ["Balanced"],
        "Active Party": {"Characters": party},
    }


def meta(game_time: int, leader: str = "Tav"):
    return node(
        "MetaData",
        children=[
            node("SaveInfo", [("LeaderName", FIXED_STRING, leader), ("Game Time", INT32, game_time)])
        ],
    )


def journal(clock: int, quests=None, dialogs=(), categories=None):
    """quests: {quest id: [step, ...]}, categories: {quest id: category id}."""
    children = []
    for qid, steps in (quests or {}).items():
        children.append(
            node(
                "QuestsProgress",
                [("MapKey", FIXED_STRING, qid)],
                [node("Quest", [("ObjectiveID", FIXED_STRING, "")])]
                + [node("QuestUnlockedSteps", [("Object", FIXED_STRING, s)]) for s in steps],
            )
        )
    for qid, cat in (categories or {}).items():
        children.append(
            node("QuestCategory", [("QuestID", FIXED_STRING, qid), ("CategoryID", FIXED_STRING, cat)])
        )
    for d in dialogs:
        children.append(node("DialogLog", [("DLOG_FileName", LSSTRING, d)]))
    return node("Journal", [("CurrentGameTime", INT32, clock)], children)


def flag_map(flags: dict[str, bool]):
    """A VariableManager node holding {flag GUID: set?}."""
    objects = [
        node("Object", [("MapKey", FIXED_STRING, g), ("Flags", BOOL, v)]) for g, v in flags.items()
    ]
    return node("VariableManager", children=[node("FlagMap", children=objects)])


def characters(*chars):
    """chars: (template GUID, {flag GUID: set?} or None)."""
    return node(
        "Characters",
        children=[
            node("Character", [("CurrentTemplate", FIXED_STRING, t)], [flag_map(f)] if f else [])
            for t, f in chars
        ],
    )


def global_flags(flags: dict[str, bool]):
    return node("OsirisVariableHelper", children=[flag_map(flags)])


def items(*stats):
    return node("Items", children=[node("Item", [("Stats", FIXED_STRING, s)]) for s in stats])


def write_save(path, *, area, party, game_time, globals_roots) -> Path:
    """Write a .lsv holding SaveInfo.json, meta.lsf and Globals.lsf."""
    return write_pak(
        path,
        {
            "SaveInfo.json": json.dumps(save_info(area, party)).encode(),
            "meta.lsf": write_lsf(meta(game_time)),
            "Globals.lsf": write_lsf(*globals_roots),
        },
        compression=LZ4,
    )


# ---------------------------------------------------------------- folders on disk


def set_mtime(path, t: float) -> Path:
    os.utime(path, (t, t))
    return Path(path)


def touch(path, mtime: float | None = None, data: bytes = b"") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if mtime is not None:
        set_mtime(path, mtime)
    return path


def save_folder(story, folder: str, name: str, mtime: float) -> Path:
    """A save folder the way the game writes one: <folder>/<name>.lsv plus <name>.WebP.
    The files are empty; only names and times matter to bg3_locate. Returns the .lsv path."""
    lsv = touch(Path(story) / folder / f"{name}.lsv", mtime)
    touch(Path(story) / folder / f"{name}.WebP", mtime)
    set_mtime(Path(story) / folder, mtime)
    return lsv


# ---------------------------------------------------------------- scenarios


def build_saves(folder) -> tuple[Path, Path]:
    """Two saves: between them Astarion joins, Shadowheart levels up, a quest progresses, a new
    conversation happens, Shadowheart's flags change (one set, one cleared, one conversation
    flag set, one recorded as not set), a potion is used, a sword is found, the area changes
    and an hour of play time passes."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    old = write_save(
        folder / "old.lsv",
        area="WLD_Main_A",
        party=[character("Shadowheart", "Half-Elf", 3, 2000, "Cleric", "Trickery")],
        game_time=1200,
        globals_roots=[
            journal(1000, quests={"SHA_Quest": ["Step1"]}, dialogs=["SHA_Intro.lsj"]),
            characters((SHADOWHEART, {FLAG_TALK: False, FLAG_CAMP: True})),
            items("OBJ_Potion_Healing", "OBJ_Potion_Healing"),
        ],
    )
    new = write_save(
        folder / "new.lsv",
        area="WLD_Crash_C",
        party=[
            character("Shadowheart", "Half-Elf", 4, 3000, "Cleric", "Trickery"),
            character("Astarion", "High Elf", 4, 3000, "Rogue", "Thief"),
        ],
        game_time=4800,
        globals_roots=[
            journal(
                8200,
                quests={"SHA_Quest": ["Step1", "Step2"]},
                dialogs=["SHA_Intro.lsj", "SHA_Talk.lsj"],
            ),
            characters((SHADOWHEART, {FLAG_TALK: True, FLAG_CAMP: False, FLAG_UNNAMED: False,
                                      FLAG_CONVERSATION: True})),  # fmt: skip
            items("OBJ_Potion_Healing", "WPN_Longsword"),
        ],
    )
    return old, new


def _flag_lsf(guid: str, name: str, description: str = "") -> bytes:
    return write_lsf(
        node("Flags", [("UUID", GUID, guid), ("Name", FIXED_STRING, name), ("Description", LSSTRING, description)])
    )


def _template(key: str, name: str, display_handle: str = "", template_name: str = "", stats: str = "",
              type_: str = "character"):  # fmt: skip
    attrs = [("MapKey", FIXED_STRING, key), ("Name", LSSTRING, name), ("Type", FIXED_STRING, type_)]
    if display_handle:
        attrs.append(("DisplayName", TRANSLATED_STRING, display_handle))
    if template_name:
        attrs.append(("TemplateName", FIXED_STRING, template_name))
    if stats:
        attrs.append(("Stats", FIXED_STRING, stats))
    return node("GameObjects", attrs)


def _templates_lsf(*templates) -> bytes:
    return write_lsf(node("Templates", children=list(templates)))


def _xml(tree) -> bytes:
    return ET.tostring(tree, encoding="utf-8", xml_declaration=True)


def build_game_data(data_dir, languages=("English",)) -> Path:
    """A fake BG3 Data folder holding everything in the GAME_* constants. Also: a patch pak that
    overrides a flag name, a texture pak and a second pak part that must be skipped, a pak that
    isn't a pak, a flag file that isn't LSF, placeholder flag descriptions, two item templates
    that disagree on a name, and Localization/<language>.pak for each of languages (the texts
    are LOCA, with the language's name in front for anything but English)."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    lsx_flag = _xml(lsx(node("Flags", [("UUID", GUID, FLAG_LSX), ("Name", FIXED_STRING, GAME_FLAG_NAMES[FLAG_LSX]),
                                        ("Description", LSSTRING, GAME_FLAG_DESCRIPTIONS[FLAG_LSX])])))  # fmt: skip
    quest_prototypes = _xml(lsx(node("root", children=[
        node("Quest", [("QuestID", FIXED_STRING, "SHA_Quest"), ("QuestTitle", TRANSLATED_STRING, "hQuestTitle")], [
            node("QuestStep", [("ID", FIXED_STRING, "Step1"), ("Description", TRANSLATED_STRING, "hStep1")]),
            node("QuestStep", [("ID", FIXED_STRING, "Step2"), ("Description", TRANSLATED_STRING, "hStep2")]),
        ]),
    ])))  # fmt: skip
    objective_prototypes = _xml(lsx(node("root", children=[
        node("Objective", [("ObjectiveID", FIXED_STRING, "SHA_Quest_Investigate"),
                           ("Description", TRANSLATED_STRING, "hObjective")]),
    ])))  # fmt: skip
    write_pak(
        data_dir / "Gustav.pak",
        {
            "Public/Gustav/Flags/TalkFlag.lsf": _flag_lsf(
                FLAG_TALK, GAME_FLAG_NAMES[FLAG_TALK], GAME_FLAG_DESCRIPTIONS[FLAG_TALK]
            ),
            "Public/Gustav/Flags/CampFlag.lsf": _flag_lsf(FLAG_CAMP, "CAMP_FirstNight_Event_Started"),
            "Public/Gustav/Flags/LsxFlag.lsx": lsx_flag,
            "Public/Gustav/Flags/Conversation.lsf": _flag_lsf(
                FLAG_CONVERSATION, GAME_FLAG_NAMES[FLAG_CONVERSATION], "Bdescription"
            ),
            "Public/Gustav/Flags/Broken.lsf": b"not an lsf file",
            "Public/Gustav/RootTemplates/_merged.lsf": _templates_lsf(
                _template(ORIGIN_SHADOWHEART, "ORIGIN_Shadowheart", "hShadowheart"),
                _template(POTION_TEMPLATE, "OBJ_Potion_Healing", "hPotion", stats="OBJ_Potion_Healing", type_="item"),
                _template(SWORD_TEMPLATES[0], "WPN_Longsword_Plus1", "hSwordPlus1", stats="WPN_Longsword", type_="item"),
                _template(SWORD_TEMPLATES[1], "WPN_Longsword_Justice", "hSwordJustice", stats="WPN_Longsword",
                          type_="item"),
            ),  # fmt: skip
            "Mods/Gustav/Globals/WLD_Main_A/Characters/_merged.lsf": _templates_lsf(
                _template(SHADOWHEART, "S_Player_ShadowHeart", template_name=ORIGIN_SHADOWHEART)
            ),
            "Mods/Gustav/Levels/WLD_Main_A/Characters/_merged.lsf": _templates_lsf(
                _template(LAEZEL, "S_Player_Laezel", "hLaezel")
            ),
            "Mods/GustavDev/Story/Journal/quest_prototypes.lsx": quest_prototypes,
            "Mods/GustavDev/Story/Journal/objective_prototypes.lsx": objective_prototypes,
            "Public/Gustav/Stats/Generated/Data/Armor.txt": b"not scanned",
        },
    )
    loc = data_dir / "Localization"
    loc.mkdir(exist_ok=True)
    for language in languages:
        prefix = "" if language == "English" else f"{language}: "
        write_pak(loc / f"{language}.pak", {
            f"Localization/{language}/{language.lower()}.loca": write_loca({h: prefix + t for h, t in LOCA.items()}),
        })  # fmt: skip
    write_pak(loc / "English_Animations.pak", {"Mods/Gustav/Localization/English/Animation/x.gr2": b"x"})
    write_pak(loc / "Voice.pak", {"Mods/Gustav/Localization/English/Soundbanks/x.wem": b"x"})
    # Sorts before Gustav.pak by name, so only its higher priority makes its name win.
    write_pak(
        data_dir / "APatch.pak",
        {"Public/GustavX/Flags/CampFlag.lsf": _flag_lsf(FLAG_CAMP, GAME_FLAG_NAMES[FLAG_CAMP])},
        priority=30,
    )
    write_pak(
        data_dir / "Gustav_Textures.pak",
        {"Public/Gustav/Flags/Hidden.lsf": _flag_lsf(FLAG_IN_TEXTURES, "SHOULD_NOT_BE_READ")},
    )
    (data_dir / "Gustav_1.pak").write_bytes(b"second part of Gustav.pak")
    (data_dir / "Broken.pak").write_bytes(b"this is not a pak file")
    return data_dir
