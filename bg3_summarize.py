"""
bg3_summarize.py - Turn the result of bg3_diff.diff_saves into human-readable Markdown bullets.

Called by main.py. Story flags and character templates are stored in saves as GUIDs;
load_names() reads their real names from the game's .pak folder via bg3_names.

To tune the output, edit NOISE_PATTERNS, SECTION_RULES and FRIENDLY below.
"""

from __future__ import annotations

import re
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path
from urllib.parse import quote_plus

# Paths matching these (regex, case-insensitive) are hidden unless summarize(show_all=True).
NOISE_PATTERNS = [
    r"/@(Translate|Rotate|Position|Orientation|Velocity|Scale)$",  # things moving around
    r"/@(TimeStamp|SaveTime|Seed|RandomSeed|Random|Tick|NetID)$",
    r"/@(CreationTime|LastUpdate|Timer|Time)$",
    r"Camera",
    r"/Position(/|#|$)",
    r"/@(Flags|TransactionId|HandleCounter)$",
    r"(Steering|Behaviour)State",
    r"LocalTemplateTraces",
    r"PreviousPosition",
    r"/Creators?[/#\[]",
    r"/@(TurnTimer|LifeTime|CurrentLifeTime)$",
    # Flag records appearing/disappearing (mostly "recorded as not set"). Flags that were actually
    # set or cleared are listed under Highlights › Story flags.
    r"/FlagMap[^/]*/(.*/)?Object\[[^\]/]*\](#\d+)?$",
]

WIKI_SEARCH = "https://bg3.wiki/w/index.php?search="

# First matching rule decides the section a change goes in: (section title, regex on "file|path").
SECTION_RULES = [
    ("Save info", r"^(meta\.lsx|SaveInfo\.json)\|"),
    ("Journal", r"^Globals\.lsx\|Journal"),
    ("Story flags & variables", r"(OsirisVariableHelper|FlagMap|VariableManager)"),
    ("World items", r"\|Items/"),
    ("Characters & NPCs", r"\|Characters/"),
    ("Party & characters", r"(Party|Character|Player|Companion|Origin)"),
    ("Quests & journal", r"(Quest|Journal|Objective)"),
    ("Approval & relationships", r"(Approval|Relationship|Romance|Dating)"),
    ("Inventory & items", r"(Inventor|Item|Equipment|Gold)"),
    ("Story flags & variables", r"(Flag|Story|Osiris|Variable|Goal|Dialog)"),
    ("World & levels", r"^LevelCache/"),
    ("Other global state", r"^Globals\.lsx\|"),
]

# Optional nicer wording for specific attribute names.
FRIENDLY = {
    "Game Time": "Play time",
    "LeaderName": "Party leader",
    "Leader Name": "Party leader",
    "Current Level": "Current area",
    "CurrentLevel": "Current area",
    "SaveName": "Save name",
    "Experience": "Experience",
    "Level": "Character level",
}

GUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


# ---------------------------------------------------------------- name lookup


def nameify(text: str, names: dict[str, str]) -> str:
    if not names:
        return text
    return GUID_RE.sub(lambda m: names.get(m.group(0).lower(), m.group(0)), text)


# ---------------------------------------------------------------- wording


def human_path(path: str, labels: dict[str, str] | None = None) -> str:
    """'Globals/Party#0/Character[abc]/@Level' -> 'Party › Character abc'."""
    labels = labels or {}
    segs = path.split("/")
    parts = [
        ("/".join(segs[: i + 1]), p)
        for i, p in enumerate(segs)
        if p and not p.startswith("@")
    ]
    nice = []
    for full, p in (
        parts[1:] if len(parts) > 1 else parts
    ):  # drop region name, it's usually redundant
        m = re.match(r"^(.*?)(?:\[(.*)\])?(?:#(\d+))?$", p)
        nid, ident, idx = m.group(1), m.group(2), m.group(3)
        if full in labels:
            ident = labels[full]
        if ident:
            nice.append(f"{nid} “{ident}”")
        elif idx and idx != "0":
            nice.append(f"{nid} #{int(idx) + 1}")
        else:
            nice.append(nid)
    # Drop generic wrapper nodes so the trail stays short
    nice = [n for n in nice if n.lower() not in {"root", "node", "children"}]
    return " › ".join(nice[-4:]) if nice else "(top level)"


def attr_name(path: str) -> str | None:
    last = path.rsplit("/", 1)[-1]
    return last[1:] if last.startswith("@") else None


def as_number(v: str):
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None


def fmt_seconds(s: float) -> str:
    s = int(s)
    h, m = divmod(s // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {s % 60:02d}s"


def describe_value_change(name: str, ch: dict) -> str:
    old, new, t = ch.get("old"), ch.get("new"), ch.get("type", "")
    if ch.get("blob"):
        return f"**{name}** (binary data) changed {old} → {new}"
    if t == "bool" or {old, new} <= {"True", "False"}:
        state = "turned on" if new == "True" else "turned off"
        return f"**{name}** {state}"
    o, n = as_number(old), as_number(new)
    if o is not None and n is not None:
        delta = n - o
        sign = "+" if delta > 0 else ""
        if name.lower() in {"game time", "gametime", "play time"}:
            return f"**{name}**: {fmt_seconds(o)} → {fmt_seconds(n)} ({sign}{fmt_seconds(abs(delta)) if delta >= 0 else '-' + fmt_seconds(-delta)})"
        d = f"{sign}{delta:g}" if isinstance(delta, float) else f"{sign}{delta}"
        return f"**{name}**: {old} → {new} ({d})"
    return f"**{name}**: “{old}” → “{new}”"


def describe_node(ch: dict) -> str:
    attrs = ch.get("attrs", {})
    label_keys = [
        "DisplayName",
        "Name",
        "Stats",
        "Template",
        "TemplateID",
        "UUID",
        "MapKey",
    ]
    label = next((f"“{attrs[k]}”" for k in label_keys if attrs.get(k)), "")
    extra = ""
    kids = ch.get("children") or {}
    if kids:
        extra = (
            " (contains "
            + ", ".join(f"{n}× {k}" for k, n in sorted(kids.items()))
            + ")"
        )
    return f"{ch.get('node', 'entry')} {label}".strip() + extra


def describe(ch: dict) -> str:
    kind, where = ch["kind"], human_path(ch["path"], ch.get("labels"))
    if kind == "file_added":
        return f"New file in save: `{ch['file']}`"
    if kind == "file_removed":
        return f"File no longer in save: `{ch['file']}`"
    a = attr_name(ch["path"])
    if a:
        name = FRIENDLY.get(a, a)
        if kind == "changed":
            return f"{describe_value_change(name, ch)} — _{where}_"
        if kind == "added":
            return f"New value **{name}** = “{ch.get('new')}” — _{where}_"
        return f"Value **{name}** removed (was “{ch.get('old')}”) — _{where}_"
    verb = "Added" if kind == "added" else "Removed"
    parent = human_path(ch["path"].rsplit("/", 1)[0], ch.get("labels"))
    return f"{verb} {describe_node(ch)} — _under {parent}_"


# ---------------------------------------------------------------- grouping


def section_for(ch: dict) -> str:
    key = f"{ch['file']}|{ch['path']}"
    for title, rx in SECTION_RULES:
        if re.search(rx, key, re.IGNORECASE):
            return title
    return "Other"


def is_noise(ch: dict) -> bool:
    return any(re.search(rx, ch["path"], re.IGNORECASE) for rx in NOISE_PATTERNS)


CONVERSATION_FLAG_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_", re.I
)  # "<dialog GUID>_<label>": flags local to one conversation, no readable name


def render_flags(h: dict, names: dict[str, str], max_items: int, text: dict | None = None) -> list[str]:
    descriptions = (text or {}).get("flag_descriptions", {})
    kind, owner = h.get("owner_kind"), h.get("owner", "")
    if kind == "character":
        who = names.get(owner.lower(), f"Character (template {owner[:8]}…)")
    elif kind == "global":
        who = "Global story state"
    else:
        who = f"Item {(text or {}).get('item_names', {}).get(owner, owner)}"
    lines = [f"- **{who}**"]
    for verb, guids in (("Set", h.get("set", [])), ("Cleared", h.get("cleared", []))):
        if not guids:
            continue
        named = sorted((names[g], g) for g in guids if g in names and not CONVERSATION_FLAG_RE.match(names[g]))
        conversation = [g for g in guids if g in names and CONVERSATION_FLAG_RE.match(names[g])]
        unnamed = [g for g in guids if g not in names]
        lines.append(f"  - {verb} ({len(guids)}):")
        for name, g in named[:max_items]:
            desc = descriptions.get(g)
            lines.append(f"    - `{name}`" + (f" — {desc}" if desc else ""))
        if len(named) > max_items:
            lines.append(f"    - …{len(named) - max_items} more")
        if conversation:
            lines.append(f"    - {len(conversation)} conversation-only flag{'s' if len(conversation) > 1 else ''}"
                         " (no readable name)")  # fmt: skip
        if unnamed:
            lines.append(f"    - {len(unnamed)} unnamed ({', '.join(g[:8] + '…' for g in unnamed[:3])})")
    if h.get("recorded_unset"):
        lines.append(
            f"  - _also {h['recorded_unset']} flags newly recorded as not set_"
        )
    return lines


def wiki_link(title: str) -> str:
    return f"[{title}]({WIKI_SEARCH}{quote_plus(title)})"


def render_highlight(h: dict, names: dict[str, str], text: dict, max_items: int) -> list[str]:
    """One highlight as Markdown lines, using the game's own text when it's known."""
    kind = h.get("kind")
    if kind == "flags":
        return render_flags(h, names, max_items, text)
    quest = text.get("quests", {}).get(h.get("quest") or "")
    if quest and quest.get("title"):
        title = f"**{wiki_link(quest['title'])}** (`{h['quest']}`)"
        steps = quest.get("steps", {})
        objectives = text.get("objectives", {})

        def step_lines(ids):
            return [f"  - {steps[s]} _({s})_" if steps.get(s) else f"  - {s}" for s in ids]

        if kind == "quest_new":
            return [f"- **New quest:** {title}"] + step_lines(h.get("steps", []))
        if kind == "quest_progress":
            return [f"- {title} progressed:"] + step_lines(h.get("steps", []))
        if kind == "quest_objective":
            old = objectives.get(h.get("old"), h.get("old")) or "—"
            new = objectives.get(h.get("new"), h.get("new")) or "—"
            return [f"- {title} objective: {old} → {new}"]
        if kind == "quest_closed":
            return [f"- {title} was closed"]
        if kind == "quest_removed":
            return [f"- {title} removed from the journal"]
        if kind == "quest_category":
            was = f" (was {h['old']})" if h.get("old") else ""
            return [f"- {title} moved to {h.get('new') or '(none)'}{was}"]
    item_names = text.get("item_names", {})
    if kind in ("items_gained", "items_lost") and item_names:
        label = "Item records added" if kind == "items_gained" else "Item records gone"
        parts = [f"{n}× {item_names.get(s, s)}" if n > 1 else item_names.get(s, s) for s, n in h["items"]]
        return [f"- {label}: " + ", ".join(parts)]
    return [f"- {nameify(h['text'], names)}"]


def summarize(data: dict, show_all=False, names=None, max_per_section=40, text=None) -> str:
    """names: GUID -> name. text: game text from load_game_text (quests, objectives, flag
    descriptions, item names); without it highlights fall back to the IDs."""
    names = names or {}
    text = text or {}
    changes = data["changes"]
    hidden = 0
    sections: "OrderedDict[str, list[str]]" = OrderedDict(
        (t, []) for t, _ in SECTION_RULES
    )
    sections["Other"] = []
    for ch in changes:
        if not show_all and is_noise(ch):
            hidden += 1
            continue
        sections[section_for(ch)].append(nameify(describe(ch), names))

    lines = [
        f"# What changed between saves",
        "",
        f"- **Older:** `{Path(data.get('old', '?')).name}`",
        f"- **Newer:** `{Path(data.get('new', '?')).name}`",
        "",
    ]

    highlights = data.get("highlights") or []
    if highlights:
        lines.append("## Highlights")
        current = None
        for h in highlights:
            if h["section"] != current:
                current = h["section"]
                lines.append(f"### {current}")
                if current == "Story flags" and not names:
                    lines.append("_Flag names need game data (check --pak_dir)._")
            lines.extend(render_highlight(h, names, text, max_per_section))
        lines.append("")

    lines.append(f"## Detailed changes")
    lines.append(
        f"_{len(changes)} low-level changes"
        + (f"; {hidden} minor ones hidden (positions, timers…)" if hidden else "")
        + "_"
    )
    lines.append("")
    for title, items in sections.items():
        if not items:
            continue
        # Collapse identical lines ("Added Item “Potion” ×3")
        counts = defaultdict(int)
        for it in items:
            counts[it] += 1
        uniq = [f"{t} ×{n}" if n > 1 else t for t, n in counts.items()]
        lines.append(f"### {title} ({len(items)})")
        for it in uniq[:max_per_section]:
            lines.append(f"- {it}")
        if len(uniq) > max_per_section:
            lines.append(f"- …and {len(uniq) - max_per_section} more")
        lines.append("")
    if not any(sections.values()) and not highlights:
        lines.append("_No meaningful differences found._")
    return "\n".join(lines)


TEXT_KEYS = ("flag_descriptions", "quests", "objectives", "item_names")


def load_game_text(pak_dir: str, language: str = "English") -> tuple[dict[str, str], dict]:
    """(names, text) from the game's .pak folder. names maps GUIDs of flags and characters to
    readable names (a character's in-game name when known); text holds TEXT_KEYS, in language."""
    import bg3_names

    try:
        n = bg3_names.load(pak_dir, language=language)
    except FileNotFoundError as e:
        print(
            f"Note: {e} — GUIDs will be shown as-is. Check --pak_dir points at your BG3 Data folder.",
            file=sys.stderr,
        )
        return {}, {}
    names = {**n["templates"], **n.get("template_display", {}), **n["flags"]}
    text = {k: n.get(k, {}) for k in TEXT_KEYS}
    print(
        f"Using {len(n['flags'])} flag and {len(n['templates'])} template names"
        f" and {len(text['quests'])} quests' text from game data",
        file=sys.stderr,
    )
    return names, text


def load_names(pak_dir: str) -> dict[str, str]:
    """Just the names half of load_game_text."""
    return load_game_text(pak_dir)[0]
