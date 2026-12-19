"""
bg3_diff.py - Structurally diff two BG3 saves (.lsv) and return the changes as a dict.

Called by main.py. Saves are decoded with the built-in reader (lspk.py + lsf.py).

Result shape:
{
  "old": "...", "new": "...",
  "highlights": [...],          # from bg3_insights.compare
  "changes": [
    {"file": "meta.lsx", "path": "MetaData/SaveInfo/@Game Time", "kind": "changed",
     "type": "int32", "old": "1200", "new": "1500"},
    {"file": "Globals.lsx", "path": "Globals/.../Item[3f2a...]", "kind": "added",
     "node": "Item", "attrs": {"Name": "...", ...}},
    ...
  ]
}
kind is one of: changed, added, removed, file_added, file_removed.
"""

from __future__ import annotations

import json
import struct
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

# Attributes that usually identify a node uniquely among its siblings, in priority order.
IDENTITY_ATTRS = [
    "MapKey",
    "UUID",
    "GUID",
    "Guid",
    "Uuid",
    "ID",
    "Id",
    "Handle",
    "TemplateID",
    "Template",
    "Name",
    "Key",
    "Object",
    "Flag",
    "Entity",
]
# Regions that churn on every save and carry no player-meaningful info (use --everything to keep).
SKIP_REGIONS = {
    "AnubisFramework",
    "Stats",
    "VersionHash",
    "EntityManager",
    "GamePlanManager",
    "StoryActionIDGenerator",
    "EventsOrder",
    "EventStorages",
    "WaitToken",
    "Triggers",
}
# Attributes ignored when deciding whether two unkeyed nodes are "the same thing".
VOLATILE_ATTRS = {
    "Translate",
    "Rotate",
    "Scale",
    "Flags",
    "Level",
    "PreviousLevel",
    "Timer",
    "TimeStamp",
    "Time",
    "Index",
    "EntryIndex",
    "DataIndex",
    "Begin",
    "Count",
}
BLOB_TYPES = {"ScratchBuffer", "Buffer", "Blob"}  # opaque binary data, base64 in LSX
MAX_VALUE_LEN = 300  # truncate huge values in the JSON


# ---------------------------------------------------------------- loading


def json_to_lsx(obj, name="SaveInfo") -> ET.Element:
    """Wrap a JSON document in an LSX-shaped tree so it can be diffed the same way."""
    root = ET.Element("save")
    region = ET.SubElement(root, "region", id=name)

    def build(parent: ET.Element, nid: str, val):
        el = ET.SubElement(parent, "node", id=nid)
        if isinstance(val, dict):
            ch = None
            for k, v in val.items():
                if isinstance(v, (dict, list)):
                    ch = ch if ch is not None else ET.SubElement(el, "children")
                    build(ch, k, v)
                else:
                    el.insert(
                        0,
                        ET.Element(
                            "attribute",
                            id=k,
                            type="json",
                            value="" if v is None else str(v),
                        ),
                    )
        elif isinstance(val, list):
            ch = ET.SubElement(el, "children")
            for item in val:
                build(ch, nid.rstrip("s") or "item", item)
        else:
            ET.SubElement(el, "attribute", id="value", type="json", value=str(val))
        return el

    build(region, name, obj)
    return root


def load_lsv_builtin(p: Path) -> dict:
    """Read a .lsv with the built-in pure-Python decoder. Returns {name: (raw_bytes, loader)}."""
    import lspk
    import lsf

    out = {}
    with lspk.Package(p) as pkg:
        for f in pkg.files:
            low = f.name.lower()
            if low.endswith(".lsf"):
                raw = pkg.read(f)
                out[f.name[:-4] + ".lsx"] = (raw, lambda raw=raw: lsf.read_lsf(raw))
            elif low.endswith(".json"):
                raw = pkg.read(f)
                out[f.name] = (
                    raw,
                    lambda raw=raw, n=f.name: json_to_lsx(
                        json.loads(raw.decode("utf-8-sig")), Path(n).stem
                    ),
                )
    return out


def load_save(path: str) -> dict:
    """Return {relative_name: (raw_bytes, loader)} where loader() gives the parsed <save> root."""
    p = Path(path)
    if not p.is_file():
        sys.exit(f"Save not found: {path}")
    if p.suffix.lower() != ".lsv":
        sys.exit(f"Expected a .lsv save file: {path}")
    try:
        return load_lsv_builtin(p)
    except ImportError:
        sys.exit("The save decoder needs lz4 and zstandard: run `uv sync`")


def attr_value(el: ET.Element) -> tuple[str, str]:
    """Return (type, value) for an <attribute> element."""
    t = el.get("type", "")
    if "value" in el.attrib:
        v = el.get("value", "")
    elif "handle" in el.attrib:  # TranslatedString
        v = f"handle={el.get('handle')}" + (
            f";v{el.get('version')}" if el.get("version") else ""
        )
    else:
        v = json.dumps({k: v for k, v in el.attrib.items() if k not in ("id", "type")})
    return t, v


def node_attrs(node: ET.Element) -> dict[str, tuple[str, str]]:
    out = {}
    for a in node.findall("attribute"):
        out[a.get("id", "?")] = attr_value(a)
    return out


def node_children(node: ET.Element) -> list[ET.Element]:
    ch = node.find("children")
    return list(ch.findall("node")) if ch is not None else []


def identity(node: ET.Element, attrs: dict[str, tuple[str, str]]) -> str | None:
    key = node.get("key")  # LSLib writes key="..." for keyed nodes in BG3 files
    if key and key in attrs:
        return attrs[key][1]
    for k in IDENTITY_ATTRS:
        if k in attrs and attrs[k][1]:
            return attrs[k][1]
    return None


def signature(node: ET.Element) -> tuple:
    """Content fingerprint used to line up unkeyed siblings (positions etc. ignored)."""
    attrs = node_attrs(node)
    return (node.get("id"),) + tuple(
        sorted(
            (k, v)
            for k, (t, v) in attrs.items()
            if k not in VOLATILE_ATTRS and t not in BLOB_TYPES
        )
    )


def pair_children(a: ET.Element, b: ET.Element):
    """Yield (key, child_a or None, child_b or None).

    Children with an identity attribute are matched by it. The rest are lined up per node type
    with a sequence alignment on their content fingerprint, so one inserted item doesn't make
    every later item look changed."""

    def split(node):
        keyed, unkeyed = {}, defaultdict(list)
        for c in node_children(node):
            nid = c.get("id", "node")
            ident = identity(c, node_attrs(c))
            if ident is not None:
                k = f"{nid}[{ident}]"
                n = 1
                while k in keyed:
                    k = f"{nid}[{ident}]#{n}"
                    n += 1
                keyed[k] = c
            else:
                unkeyed[nid].append(c)
        return keyed, unkeyed

    ka, ua = split(a)
    kb, ub = split(b)
    for k in ka.keys() | kb.keys():
        yield k, ka.get(k), kb.get(k)
    for nid in ua.keys() | ub.keys():
        la, lb = ua.get(nid, []), ub.get(nid, [])
        if len(la) == len(lb) == 1:
            yield f"{nid}#0", la[0], lb[0]
            continue
        # Order-independent matching: the game often reshuffles these lists between saves.
        # Pass 1 pairs nodes with identical fingerprints, pass 2 pairs nodes of the same
        # template/stats; within a group, nodes are paired by position in the world.
        rest_a, rest_b = list(range(len(la))), list(range(len(lb)))
        for fp in (signature, loose_signature):
            groups_a, groups_b = defaultdict(list), defaultdict(list)
            for i in rest_a:
                groups_a[fp(la[i])].append(i)
            for j in rest_b:
                groups_b[fp(lb[j])].append(j)
            used_a, used_b = set(), set()
            for key in groups_a.keys() & groups_b.keys():
                ga = sorted(groups_a[key], key=lambda i: position(la[i]))
                gb = sorted(groups_b[key], key=lambda j: position(lb[j]))
                for i, j in zip(ga, gb):
                    used_a.add(i)
                    used_b.add(j)
                    yield f"{nid}#{i}", la[i], lb[j]
            rest_a = [i for i in rest_a if i not in used_a]
            rest_b = [j for j in rest_b if j not in used_b]
        for i in rest_a:
            yield f"{nid}#{i}", la[i], None
        for j in rest_b:
            yield f"{nid}#new{j}", None, lb[j]


LOOSE_ATTRS = (
    "CurrentTemplate",
    "Stats",
    "TemplateID",
    "Template",
    "ItemName",
    "Name",
    "MapKey",
    "Object",
)


def loose_signature(node: ET.Element) -> tuple:
    attrs = node_attrs(node)
    return (node.get("id"),) + tuple(
        attrs[k][1] if k in attrs else None for k in LOOSE_ATTRS
    )


def position(node: ET.Element) -> tuple:
    for a in node.findall("attribute"):
        if a.get("id") == "Translate":
            try:
                return tuple(float(x) for x in a.get("value", "").split())
            except ValueError:
                break
    return ()


def short(v: str) -> str:
    return (
        v
        if len(v) <= MAX_VALUE_LEN
        else v[:MAX_VALUE_LEN] + f"...(+{len(v) - MAX_VALUE_LEN} chars)"
    )


def summarize_node(node: ET.Element) -> dict:
    """Compact description of a whole added/removed node."""
    attrs = {
        k: short(v) for k, (t, v) in node_attrs(node).items() if t not in BLOB_TYPES
    }
    kids = defaultdict(int)
    for c in node_children(node):
        kids[c.get("id", "node")] += 1
    return {"node": node.get("id", "node"), "attrs": attrs, "children": dict(kids)}


# ---------------------------------------------------------------- diffing

LABEL_ATTRS = [
    "DisplayName",
    "Name",
    "Stats",
    "Template",
    "TemplateName",
    "CharacterName",
    "CurrentTemplate",
]


def node_label(attrs: dict[str, tuple[str, str]]) -> str | None:
    for k in LABEL_ATTRS:
        if k in attrs and attrs[k][1] and attrs[k][0] not in BLOB_TYPES:
            return attrs[k][1]
    return None


def diff_nodes(
    a: ET.Element,
    b: ET.Element,
    path: str,
    file: str,
    out: list,
    labels: dict[str, str] | None = None,
) -> None:
    """labels maps path segments to readable names (e.g. Item[guid] -> 'OBJ_Potion_Healing')."""
    labels = dict(labels or {})
    start = len(out)
    aa, ba = node_attrs(a), node_attrs(b)
    for k in sorted(set(aa) | set(ba)):
        p = f"{path}/@{k}"
        if k not in ba:
            out.append(
                {
                    "file": file,
                    "path": p,
                    "kind": "removed",
                    "type": aa[k][0],
                    "old": short(aa[k][1]),
                }
            )
        elif k not in aa:
            out.append(
                {
                    "file": file,
                    "path": p,
                    "kind": "added",
                    "type": ba[k][0],
                    "new": short(ba[k][1]),
                }
            )
        elif aa[k][1] != ba[k][1]:
            t = ba[k][0]
            if t in BLOB_TYPES:
                out.append(
                    {
                        "file": file,
                        "path": p,
                        "kind": "changed",
                        "type": t,
                        "blob": True,
                        "old": f"<{len(aa[k][1])} base64 chars>",
                        "new": f"<{len(ba[k][1])} base64 chars>",
                    }
                )
            else:
                out.append(
                    {
                        "file": file,
                        "path": p,
                        "kind": "changed",
                        "type": t,
                        "old": short(aa[k][1]),
                        "new": short(ba[k][1]),
                    }
                )

    for k, ca, cb in pair_children(a, b):
        if cb is None:
            out.append(
                {
                    "file": file,
                    "path": f"{path}/{k}",
                    "kind": "removed",
                    **summarize_node(ca),
                }
            )
        elif ca is None:
            out.append(
                {
                    "file": file,
                    "path": f"{path}/{k}",
                    "kind": "added",
                    **summarize_node(cb),
                }
            )
        else:
            child_labels = labels
            lbl = node_label(node_attrs(cb)) or node_label(node_attrs(ca))
            if lbl:
                child_labels = {**labels, f"{path}/{k}": lbl}
            diff_nodes(ca, cb, f"{path}/{k}", file, out, child_labels)
    if labels:
        for ch in out[start:]:
            ch.setdefault("labels", {}).update(
                {p: l for p, l in labels.items() if ch["path"].startswith(p)}
            )


def diff_files(
    ra: ET.Element, rb: ET.Element, name: str, out: list, everything: bool = False
) -> None:
    regions_a = {r.get("id"): r for r in ra.findall("region")}
    regions_b = {r.get("id"): r for r in rb.findall("region")}
    for rid in sorted(set(regions_a) | set(regions_b), key=str):
        if not everything and rid in SKIP_REGIONS:
            continue
        if rid not in regions_b:
            out.append(
                {
                    "file": name,
                    "path": rid,
                    "kind": "removed",
                    "node": "region",
                    "attrs": {},
                    "children": {},
                }
            )
            continue
        if rid not in regions_a:
            out.append(
                {
                    "file": name,
                    "path": rid,
                    "kind": "added",
                    "node": "region",
                    "attrs": {},
                    "children": {},
                }
            )
            continue
        # A region holds root node(s); wrap them so diff_nodes can treat the region like a node.
        wa, wb = ET.Element("node", id=rid), ET.Element("node", id=rid)
        ca, cb = ET.SubElement(wa, "children"), ET.SubElement(wb, "children")
        ca.extend(regions_a[rid].findall("node"))
        cb.extend(regions_b[rid].findall("node"))
        diff_nodes(wa, wb, rid, name, out)


def diff_saves(old: str, new: str, everything: bool = False) -> dict:
    """everything=True also diffs SKIP_REGIONS (internal state that changes on every save)."""
    import bg3_insights

    facts_a, facts_b = bg3_insights.new_facts(), bg3_insights.new_facts()
    fa = load_save(old)
    fb = load_save(new)
    changes: list[dict] = []
    for name in sorted(fa.keys() - fb.keys()):
        changes.append({"file": name, "path": "", "kind": "file_removed"})
        bg3_insights.extract({name: fa[name][1]()}, facts_a)
    for name in sorted(fb.keys() - fa.keys()):
        changes.append({"file": name, "path": "", "kind": "file_added"})
        bg3_insights.extract({name: fb[name][1]()}, facts_b)
    for name in sorted(fa.keys() & fb.keys()):
        (raw_a, load_a), (raw_b, load_b) = fa[name], fb[name]
        print(f"  reading {name} ...", file=sys.stderr)
        try:
            ra, rb = load_a(), load_b()
        except (ET.ParseError, ValueError, KeyError, IndexError, struct.error) as e:
            changes.append(
                {
                    "file": name,
                    "path": "",
                    "kind": "changed",
                    "type": "unparsed",
                    "old": "",
                    "new": f"could not decode: {e}",
                }
            )
            continue
        bg3_insights.extract({name: ra}, facts_a)
        bg3_insights.extract({name: rb}, facts_b)
        if raw_a != raw_b:
            diff_files(ra, rb, name, changes, everything)
        del ra, rb
    return {
        "old": old,
        "new": new,
        "highlights": bg3_insights.compare(facts_a, facts_b),
        "changes": changes,
    }
