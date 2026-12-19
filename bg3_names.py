"""
bg3_names.py - Read names and game text from your installed BG3 game data, so summaries can
show "Explore the Ruins" and "Shadowheart" instead of CHA_Chapel and raw GUIDs.

It opens the .pak files directly in the game's Data folder (only their file lists, then just the
handful of files it needs) plus Localization/<Language>.pak for the text (English by default), and reads:
  * story flags      Public/<module>/Flags/*.lsf                  UUID -> Name, Description
  * templates        Public/<module>/RootTemplates/*.lsf,         MapKey -> Name, display name
                     Mods/<module>/Levels/<level>/Characters/*,
                     Mods/<module>/Globals/<level>/Characters/*
  * quests           Mods/<module>/Story/Journal/quest_prototypes.lsx      quest title, journal text per step
  * objectives       Mods/<module>/Story/Journal/objective_prototypes.lsx  objective text
  * text             Localization/<Language>.pak -> <language>.loca  (turns the handles above into text)

The result is cached in bg3_names_cache.json next to this script and only rebuilt when the
.pak files change (game patch), the folder changes, or load(..., rebuild=True) is called.
Called by bg3_summarize.load_game_text with main.py's --pak_dir.
"""

from __future__ import annotations

import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

CACHE_FILE = Path(__file__).with_name("bg3_names_cache.json")
CACHE_VERSION = 2

FLAG_RE = re.compile(r"/Flags/[^/]+\.ls[fx]$", re.I)
TEMPLATE_RE = re.compile(
    r"(/RootTemplates/[^/]+\.ls[fx]$|/(Levels|Globals)/[^/]+/Characters/[^/]+\.ls[fx]$)", re.I
)
QUESTS_RE = re.compile(r"/Story/Journal/quest_prototypes\.lsx$", re.I)
OBJECTIVES_RE = re.compile(r"/Story/Journal/objective_prototypes\.lsx$", re.I)
PART_RE = re.compile(r"_\d+$")
# Paks that never contain flags or templates; skipping them saves time.
SKIP_PAKS = re.compile(
    r"(Textures|Video|Sound|VirtualTextures|Effects|Icons|Engine|Low|Materials|Models|Assets)",
    re.I,
)
DEFAULT_LANGUAGE = "English"
# Data/Localization/<Language>.pak holds Localization/<Language>/<language>.loca. Paks there that
# aren't a language's text:
NOT_LANGUAGE_PAK = re.compile(r"(_|^Voice|^VoiceMeta$)", re.I)
# Flags local to one conversation are named "<dialog GUID>_<label>" and have no useful description.
CONVERSATION_FLAG_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_", re.I)
TEMPLATE_ATTRS = {"MapKey", "Name", "DisplayName", "TemplateName", "ParentTemplateId", "Stats", "Type"}


def _pak_list(data_dir: Path) -> list[Path]:
    paks = []
    for p in sorted(data_dir.glob("*.pak")):
        if (
            PART_RE.search(p.stem)
            and p.with_name(PART_RE.sub("", p.stem) + ".pak").exists()
        ):
            continue  # extra part of a multi-part pak; opened through its first part
        if SKIP_PAKS.search(p.stem):
            continue
        paks.append(p)
    return paks


def language_pak(data_dir: Path, language: str) -> Path:
    return Path(data_dir) / "Localization" / f"{language}.pak"


def available_languages(data_dir: str | Path) -> list[str]:
    """Languages whose text is installed, e.g. ["English"], English first."""
    found = sorted(p.stem for p in (Path(data_dir) / "Localization").glob("*.pak")
                   if not NOT_LANGUAGE_PAK.search(p.stem))  # fmt: skip
    return sorted(found, key=lambda lang: lang != DEFAULT_LANGUAGE)


def _fingerprint(data_dir: Path, paks: list[Path], language: str) -> dict:
    files = paks + [p for p in [language_pak(data_dir, language)] if p.is_file()]
    return {p.name: [p.stat().st_size, int(p.stat().st_mtime)] for p in files}


def _attr_text(a: ET.Element) -> str:
    """An LSX attribute's value, or its handle for translated strings."""
    return a.get("value") if a.get("value") is not None else a.get("handle", "")


def _lsx_nodes(data: bytes, node: str):
    for n in ET.fromstring(data).iter("node"):
        if n.get("id") == node:
            yield n, {a.get("id"): _attr_text(a) for a in n.findall("attribute")}


def _objects(name: str, data: bytes, node: str, attrs: set[str]):
    if name.lower().endswith(".lsx"):
        for _n, a in _lsx_nodes(data, node):
            yield {k: v for k, v in a.items() if k in attrs}
    else:
        import lsf

        yield from lsf.scan_objects(data, {node}, attrs)


def parse_loca(data: bytes) -> dict[str, str]:
    """english.loca: header (LOCA, entry count, text offset), 70-byte entries (64-byte handle,
    uint16 version, uint32 length), then the UTF-8 texts back to back."""
    magic, count, texts = struct.unpack_from("<4sII", data)
    if magic != b"LOCA":
        raise ValueError("not a .loca file")
    out, pos, off = {}, 12, texts
    for _ in range(count):
        key, _version, length = struct.unpack_from("<64sHI", data, pos)
        pos += 70
        out[key.split(b"\0", 1)[0].decode("utf-8", "replace")] = (
            data[off : off + length].rstrip(b"\0").decode("utf-8", "replace")
        )
        off += length
    return out


def _read_loca(data_dir: Path, language: str, verbose: bool) -> dict[str, str]:
    import lspk

    pak = language_pak(data_dir, language)
    if not pak.is_file():
        if verbose:
            print(f"  no {pak.name} in {pak.parent}: quest and item text will be missing", file=sys.stderr)
        return {}
    wanted = f"localization/{language}/{language}.loca".lower()
    try:
        with lspk.Package(pak) as pkg:
            f = next((f for f in pkg.files if f.name.lower() == wanted), None)
            return parse_loca(pkg.read(f)) if f else {}
    except (ValueError, OSError, struct.error) as e:
        if verbose:
            print(f"  could not read {pak.name}: {e}", file=sys.stderr)
        return {}


def build(data_dir: str | Path, verbose: bool = True, language: str = DEFAULT_LANGUAGE) -> dict:
    import lspk

    data_dir = Path(data_dir)
    paks = _pak_list(data_dir)
    if not paks:
        raise FileNotFoundError(f"No .pak files found in {data_dir}")
    flags: dict[str, str] = {}
    flag_descriptions: dict[str, str] = {}
    templates: dict[str, str] = {}
    template_handle: dict[str, str] = {}  # MapKey -> DisplayName handle
    template_parent: dict[str, str] = {}  # MapKey -> the template it's based on
    item_handles: dict[str, list[tuple[str, str]]] = {}  # Stats -> [(template Name, DisplayName handle)]
    quests: dict[str, dict] = {}  # QuestID -> {"title": handle, "steps": {step ID: handle}}
    objectives: dict[str, str] = {}  # ObjectiveID -> handle
    opened = []
    for p in paks:
        try:
            pkg = lspk.Package(p)
        except (ValueError, OSError) as e:
            if verbose:
                print(f"  skipping {p.name}: {e}", file=sys.stderr)
            continue
        opened.append(pkg)
    # Lower priority first so patches (higher priority) override older definitions.
    opened.sort(key=lambda k: k.priority)
    for pkg in opened:
        n_f = n_t = 0
        for f in pkg.files:
            path = "/" + f.name.replace("\\", "/")
            try:
                if FLAG_RE.search(path):
                    for o in _objects(f.name, pkg.read(f), "Flags", {"UUID", "Name", "Description"}):
                        if o.get("UUID") and o.get("Name"):
                            uuid, name, desc = o["UUID"].lower(), o["Name"], o.get("Description", "")
                            flags[uuid] = name
                            n_f += 1
                            if _useful_description(name, desc):
                                flag_descriptions[uuid] = desc
                elif TEMPLATE_RE.search(path):
                    for o in _objects(f.name, pkg.read(f), "GameObjects", TEMPLATE_ATTRS):
                        key = o.get("MapKey", "").lower()
                        if not key:
                            continue
                        if o.get("Name"):
                            templates[key] = o["Name"]
                            n_t += 1
                        if o.get("DisplayName"):
                            template_handle[key] = o["DisplayName"]
                        parent = o.get("TemplateName") or o.get("ParentTemplateId")
                        if parent:
                            template_parent[key] = parent.lower()
                        if o.get("Type") == "item" and o.get("Stats") and o.get("DisplayName"):
                            item_handles.setdefault(o["Stats"], []).append((o.get("Name", ""), o["DisplayName"]))
                elif QUESTS_RE.search(path):
                    for q, a in _lsx_nodes(pkg.read(f), "Quest"):
                        if a.get("QuestID"):
                            steps = {_attrs(s).get("ID"): _attrs(s).get("Description", "")
                                     for s in q.iter("node") if s.get("id") == "QuestStep"}  # fmt: skip
                            steps.pop(None, None)
                            quests[a["QuestID"]] = {"title": a.get("QuestTitle", ""), "steps": steps}
                elif OBJECTIVES_RE.search(path):
                    for _o, a in _lsx_nodes(pkg.read(f), "Objective"):
                        if a.get("ObjectiveID"):
                            objectives[a["ObjectiveID"]] = a.get("Description", "")
            except Exception as e:  # one bad file shouldn't stop the scan
                if verbose:
                    print(f"  could not read {f.name}: {e}", file=sys.stderr)
        if verbose and (n_f or n_t):
            print(f"  {pkg.path.name}: {n_f} flags, {n_t} templates", file=sys.stderr)
        pkg.close()

    loca = _read_loca(data_dir, language, verbose)

    def text(handle: str | None) -> str:
        return re.sub(r"<[^>]+>", "", loca.get(handle or "", "")).strip()

    def display(key: str) -> str:
        for _ in range(5):  # follow instance -> root template -> parent template
            if not key:
                break
            t = text(template_handle.get(key))
            if t:
                return t
            key = template_parent.get(key, "")
        return ""

    template_display = {k: d for k in templates.keys() | template_handle.keys() if (d := display(k))}
    item_names = {}
    for stats, candidates in item_handles.items():
        name = _item_name(stats, [(n, text(h)) for n, h in candidates])
        if name:
            item_names[stats] = name
    return {
        "version": CACHE_VERSION,
        "data_dir": str(data_dir),
        "language": language,
        "source": _fingerprint(data_dir, paks, language),
        "flags": flags,
        "flag_descriptions": flag_descriptions,
        "templates": templates,
        "template_display": template_display,
        "item_names": item_names,
        "quests": {  # quests without a title in this language are left out
            qid: {"title": title, "steps": {s: t for s, h in q["steps"].items() if (t := text(h))}}
            for qid, q in quests.items()
            if (title := text(q["title"]))
        },
        "objectives": {oid: t for oid, h in objectives.items() if (t := text(h))},
    }


def _useful_description(name: str, desc: str) -> bool:
    """Skip empty descriptions, conversation flags (their descriptions are placeholders) and
    placeholders like "CAMP_Global_State_Night1Comdescription"."""
    if not desc or CONVERSATION_FLAG_RE.match(name):
        return False
    return not (" " not in desc.strip() and desc.lower().endswith("description"))


def _item_name(stats: str, candidates: list[tuple[str, str]]) -> str:
    """Name for an item stats ID. Many items share one stats ID (every dagger is WPN_Dagger), so
    use the template named like the stats ID, else a name most of them share, else nothing."""
    named = [(n, t) for n, t in candidates if t]
    for template_name, t in named:
        if template_name == stats:
            return t
    if not named:
        return ""
    counts = Counter(t for _n, t in named)
    best, n = counts.most_common(1)[0]
    return best if n * 2 > len(named) else ""


def _attrs(n: ET.Element) -> dict[str, str]:
    return {a.get("id"): _attr_text(a) for a in n.findall("attribute")}


def load(data_dir: str | Path, rebuild: bool = False, verbose: bool = True,
         language: str = DEFAULT_LANGUAGE) -> dict:  # fmt: skip
    """Return the cache dict (flags, templates, quests, ... see build), using the cache when valid."""
    data_dir = Path(data_dir)
    if not data_dir.is_dir():
        raise FileNotFoundError(f"Game data folder not found: {data_dir}")
    paks = _pak_list(data_dir)
    if not rebuild and CACHE_FILE.exists():
        try:
            cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if (
                cache.get("version") == CACHE_VERSION
                and cache.get("data_dir") == str(data_dir)
                and cache.get("language") == language
                and cache.get("source") == _fingerprint(data_dir, paks, language)
            ):
                return cache
        except (OSError, json.JSONDecodeError):
            pass
    if verbose:
        print(
            f"Reading names from game data in {data_dir} (first run takes about 15 seconds)...",
            file=sys.stderr,
        )
    cache = build(data_dir, verbose, language)
    try:
        CACHE_FILE.write_text(json.dumps(cache), encoding="utf-8")
    except OSError:
        pass
    return cache
