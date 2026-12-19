"""
bg3_insights.py - Pull game-meaningful facts out of a decoded BG3 save and compare them.

Facts come from:
  SaveInfo.json  -> party members (origin, race, classes, level, XP), area, difficulty
  meta.lsx       -> party leader, play/game time
  Globals.lsx    -> Journal: quest steps, quest categories, dialogue log; world item records
  LevelCache/*   -> item records in cached areas
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter


def _attrs(node: ET.Element) -> dict[str, str]:
    return {
        a.get("id"): (
            a.get("value") if a.get("value") is not None else a.get("handle", "")
        )
        for a in node.findall("attribute")
    }


def _region(root: ET.Element, rid: str) -> ET.Element | None:
    for r in root.findall("region"):
        if r.get("id") == rid:
            return r
    return None


def _party_from_saveinfo(root: ET.Element) -> dict:
    """SaveInfo.json was converted to an LSX-like tree by bg3_diff.json_to_lsx."""
    out = {}
    for ch in root.iter("node"):
        if ch.get("id") != "Character":
            continue
        a = _attrs(ch)
        classes = []
        for cl in ch.iter("node"):
            if cl.get("id") == "Classe":  # "Classes" list items
                ca = _attrs(cl)
                classes.append(
                    ca.get("Main", "") + (f" ({ca['Sub']})" if ca.get("Sub") else "")
                )
        origin = a.get("Origin", "?")
        key = origin
        n = 2
        while key in out:  # several "Generic" (custom) characters
            key = f"{origin} #{n}"
            n += 1
        out[key] = {
            "origin": origin,
            "race": a.get("Race", ""),
            "classes": " / ".join(classes),
            "level": a.get("Level", ""),
            "xp": a.get("Experience Points (Total)", ""),
            "subregion": a.get("Subregion", ""),
        }
    return out


def new_facts() -> dict:
    return {
        "party": {},
        "save": {},
        "quests": {},
        "quest_categories": {},
        "dialogs": [],
        "items": Counter(),
        "flags": {},
    }


def _flagmap(node: ET.Element) -> dict[str, bool]:
    """{flag GUID: value} from a node's own VariableManager/FlagMap (not its descendants')."""
    out = {}
    vm = node.find("children/node[@id='VariableManager']")
    if vm is None:
        return out
    for fm in vm.findall("children/node[@id='FlagMap']"):
        for obj in fm.iter("node"):
            if obj.get("id") != "Object":
                continue
            key = obj.find("attribute[@id='MapKey']")
            val = obj.find(".//attribute[@id='Flags']")
            if key is not None and val is not None:
                out[key.get("value", "").lower()] = val.get("value") == "True"
    return out


def _collect_flags(root: ET.Element, facts: dict) -> None:
    for rid, node_id, label_attr, kind in (
        ("Characters", "Character", "CurrentTemplate", "character"),
        ("Items", "Item", "Stats", "item"),
    ):
        reg = _region(root, rid)
        if reg is None:
            continue
        for n in reg.iter("node"):
            if n.get("id") != node_id:
                continue
            fl = _flagmap(n)
            if not fl:
                continue
            label = _attrs(n).get(label_attr, "?")
            facts["flags"].setdefault(
                (kind, label.lower() if kind == "character" else label), {}
            ).update(fl)
    reg = _region(root, "OsirisVariableHelper")
    if reg is not None:
        top = reg.find("node")
        if top is not None:
            fl = _flagmap(top)
            if fl:
                facts["flags"].setdefault(("global", ""), {}).update(fl)


def extract(files: dict[str, ET.Element], facts: dict | None = None) -> dict:
    """Add facts from the given decoded files (can be called one file at a time)."""
    facts = facts if facts is not None else new_facts()

    si = files.get("SaveInfo.json")
    if si is not None:
        facts["party"] = _party_from_saveinfo(si)
        top = si.find("region/node")
        if top is not None:
            a = _attrs(top)
            facts["save"]["Area"] = a.get("Current Level", "")
            facts["save"]["Save name"] = a.get("Save Name", "")
            facts["save"]["Game version"] = a.get("Game Version", "")
        for n in si.iter("node"):
            if n.get("id") == "Difficulty":
                vals = [
                    _attrs(c).get("value", "") for c in n.iter("node") if c is not n
                ]
                facts["save"]["Difficulty"] = ", ".join(v for v in vals if v)
                break

    meta = files.get("meta.lsx")
    if meta is not None:
        for n in meta.iter("node"):
            a = _attrs(n)
            if "LeaderName" in a:
                facts["save"]["Party leader"] = a["LeaderName"]
                facts["save"]["Sub-region"] = a.get("CurrentSubRegion", "")
                facts["save"]["Modded"] = a.get("Modded", "")
                break

    g = files.get("Globals.lsx")
    if g is not None:
        j = _region(g, "Journal")
        if j is not None:
            for n in j.iter("node"):
                a = _attrs(n)
                if n.get("id") == "Journal" and "CurrentGameTime" in a:
                    facts["save"]["In-game clock (s)"] = a["CurrentGameTime"]
                elif n.get("id") == "QuestCategory":
                    facts["quest_categories"][a.get("QuestID", "?")] = a.get(
                        "CategoryID", ""
                    )
                elif n.get("id") == "QuestsProgress":
                    q = {
                        "objective": "",
                        "steps": set(),
                        "unlocked": "",
                        "disabled": "",
                    }
                    for sub in n.iter("node"):
                        sa = _attrs(sub)
                        if sub.get("id") == "Quest":
                            q["objective"] = sa.get("ObjectiveID", "")
                            q["unlocked"] = sa.get("QuestUnlocked", "")
                            q["disabled"] = sa.get("QuestDisabled", "")
                        elif sub.get("id") in (
                            "QuestUnlockedSteps",
                            "QuestVisitedSteps",
                        ):
                            v = sa.get("QuestUnlockedSteps") or sa.get("Object")
                            if v:
                                q["steps"].add(v)
                    facts["quests"][a.get("MapKey", "?")] = q
                elif n.get("id") == "DialogLog":
                    facts["dialogs"].append(
                        a.get("DLOG_FileName", "").removesuffix(".lsj")
                    )

    for name, root in files.items():
        if name == "Globals.lsx" or name.startswith("LevelCache/"):
            _collect_flags(root, facts)
            reg = _region(root, "Items")
            if reg is None:
                continue
            for n in reg.iter("node"):
                if n.get("id") == "Item":
                    stats = _attrs(n).get("Stats")
                    if stats:
                        facts["items"][stats] += 1
    return facts


def compare(old: dict, new: dict) -> list[dict]:
    """Return a list of insight dicts: {"section", "text"} (plain text, Markdown allowed).
    Quest and item insights also carry "kind" plus the IDs involved, so the summarizer can
    swap in the game's own text when it has it."""
    out: list[dict] = []

    def add(section, text, **extra):
        out.append({"section": section, "text": text, **extra})

    # Save info
    for k in sorted(set(old["save"]) | set(new["save"])):
        a, b = old["save"].get(k), new["save"].get(k)
        if a != b and k not in ("Save name",):
            if k == "In-game clock (s)" and a and b:
                d = int(b) - int(a)
                add(
                    "Save info",
                    f"In-game clock advanced {d // 3600}h {d % 3600 // 60:02d}m",
                )
            else:
                add("Save info", f"**{k}**: {a or '—'} → {b or '—'}")

    # Party
    po, pn = old["party"], new["party"]
    for k in pn.keys() - po.keys():
        c = pn[k]
        add(
            "Party",
            f"**Joined the party:** {c['origin']} — {c['race']} {c['classes'] or ''}, level {c['level']}".rstrip(),
        )
    for k in po.keys() - pn.keys():
        c = po[k]
        add(
            "Party",
            f"**Left the party:** {c['origin']}"
            + (
                f" ({c['race']} {c['classes']})".replace(" )", ")")
                if c["classes"]
                else ""
            ),
        )
    for k in sorted(po.keys() & pn.keys()):
        a, b = po[k], pn[k]
        who = (
            a["origin"]
            if a["origin"] != "Generic"
            else f"Custom character ({a['race']})"
        )
        if a["level"] != b["level"]:
            add("Party", f"**{who}** levelled up: {a['level']} → {b['level']}")
        if a["classes"] != b["classes"]:
            add(
                "Party",
                f"**{who}** classes: {a['classes'] or '—'} → {b['classes'] or '—'}",
            )
        if a["xp"] != b["xp"]:
            try:
                d = int(b["xp"]) - int(a["xp"])
                add("Party", f"**{who}** gained {d:+} XP (total {b['xp']})")
            except ValueError:
                pass
        if a["subregion"] != b["subregion"] and b["subregion"]:
            add("Party", f"**{who}** moved: {a['subregion'] or '—'} → {b['subregion']}")

    # Quests
    qo, qn = old["quests"], new["quests"]
    for k in sorted(qn.keys() - qo.keys()):
        steps = sorted(qn[k]["steps"])
        add("Quests", f"**New quest/journal entry:** {k} (steps: {', '.join(steps) or '—'})",
            kind="quest_new", quest=k, steps=steps)  # fmt: skip
    for k in sorted(qo.keys() - qn.keys()):
        add("Quests", f"**Quest entry removed:** {k}", kind="quest_removed", quest=k)
    for k in sorted(qo.keys() & qn.keys()):
        new_steps = sorted(qn[k]["steps"] - qo[k]["steps"])
        if new_steps:
            add("Quests", f"**{k}** progressed: {', '.join(new_steps)}",
                kind="quest_progress", quest=k, steps=new_steps)  # fmt: skip
        if qo[k]["objective"] != qn[k]["objective"]:
            add(
                "Quests",
                f"**{k}** objective: {qo[k]['objective'] or '—'} → {qn[k]['objective'] or '—'}",
                kind="quest_objective", quest=k, old=qo[k]["objective"], new=qn[k]["objective"],
            )  # fmt: skip
        if qo[k]["disabled"] != qn[k]["disabled"] and qn[k]["disabled"] == "True":
            add("Quests", f"**{k}** was closed/disabled", kind="quest_closed", quest=k)
    co, cn = old["quest_categories"], new["quest_categories"]
    for k in sorted(set(co) | set(cn)):
        if co.get(k) != cn.get(k):
            add(
                "Quests",
                f"**{k}** moved to {cn.get(k) or '(none)'}"
                + (f" (was {co[k]})" if co.get(k) else ""),
                kind="quest_category", quest=k, old=co.get(k) or "", new=cn.get(k) or "",
            )  # fmt: skip

    # Dialogues
    do, dn = Counter(old["dialogs"]), Counter(new["dialogs"])
    new_dialogs = dn - do
    if new_dialogs:
        for d in dict.fromkeys(
            old_new for old_new in new["dialogs"] if old_new in new_dialogs
        ):
            n = new_dialogs[d]
            add("Conversations", f"New conversation: {d}" + (f" ×{n}" if n > 1 else ""))

    # Story flags (structured; the summarizer resolves GUIDs to names)
    fo, fn = old["flags"], new["flags"]
    order = {"character": 0, "global": 1, "item": 2}
    for owner in sorted(
        fo.keys() | fn.keys(), key=lambda k: (order.get(k[0], 9), k[1])
    ):
        a, b = fo.get(owner, {}), fn.get(owner, {})
        set_ = sorted(g for g, v in b.items() if v and not a.get(g, False))
        cleared = sorted(g for g, v in a.items() if v and not b.get(g, False))
        recorded_unset = sum(1 for g, v in b.items() if not v and g not in a)
        if set_ or cleared:
            kind, label = owner
            who = {"global": "Global", "character": label, "item": f"Item {label}"}[
                kind
            ]
            out.append(
                {
                    "section": "Story flags",
                    "kind": "flags",
                    "owner_kind": kind,
                    "owner": label,
                    "set": set_,
                    "cleared": cleared,
                    "recorded_unset": recorded_unset,
                    "text": f"**{who}**: {len(set_)} flags set, {len(cleared)} cleared",
                }
            )

    # Items
    io_, in_ = old["items"], new["items"]
    gained, lost = in_ - io_, io_ - in_
    for label, kind, counts in (("Item records added", "items_gained", gained),
                                ("Item records gone", "items_lost", lost)):  # fmt: skip
        if counts:
            items = counts.most_common()
            add(
                "World items",
                f"{label}: " + ", ".join(f"{n}× {s}" if n > 1 else s for s, n in items),
                kind=kind, items=[[s, n] for s, n in items],
            )  # fmt: skip
    return out
