"""bg3_diff: loading saves and structurally diffing them."""

import pytest

import bg3_diff
import fakes
from fakes import FIXED_STRING, INT32, SCRATCH_BUFFER, lsx, node, write_lsf, write_pak


def diff(old_roots, new_roots, everything=False) -> list[dict]:
    out: list[dict] = []
    bg3_diff.diff_files(lsx(*old_roots), lsx(*new_roots), "Globals.lsx", out, everything)
    return out


def by_path(changes) -> dict[str, dict]:
    return {c["path"]: c for c in changes}


def item(stats, map_key=None, amount=None):
    attrs = [("Stats", FIXED_STRING, stats)]
    if map_key:
        attrs.append(("MapKey", FIXED_STRING, map_key))
    if amount is not None:
        attrs.append(("Amount", INT32, amount))
    return node("Item", attrs)


# ---------------------------------------------------------------- diff_files / diff_nodes


def test_identical_trees_have_no_changes():
    roots = [fakes.items("Potion", "Sword"), fakes.journal(10, quests={"Q": ["S"]})]
    assert diff(roots, roots) == []


def test_attribute_changed_added_and_removed():
    old = node("Party", [("Gold", INT32, 10), ("Old", FIXED_STRING, "x")])
    new = node("Party", [("Gold", INT32, 25), ("New", FIXED_STRING, "y")])
    assert by_path(diff([old], [new])) == {
        "Party/Party#0/@Gold": {
            "file": "Globals.lsx",
            "path": "Party/Party#0/@Gold",
            "kind": "changed",
            "type": "int32",
            "old": "10",
            "new": "25",
        },
        "Party/Party#0/@New": {
            "file": "Globals.lsx",
            "path": "Party/Party#0/@New",
            "kind": "added",
            "type": "FixedString",
            "new": "y",
        },
        "Party/Party#0/@Old": {
            "file": "Globals.lsx",
            "path": "Party/Party#0/@Old",
            "kind": "removed",
            "type": "FixedString",
            "old": "x",
        },
    }


def test_keyed_children_are_matched_by_identity_not_position():
    old = node("Items", children=[item("Potion", "a"), item("Sword", "b")])
    new = node("Items", children=[item("Sword", "b"), item("Arrow", "c")])  # reordered too
    changes = by_path(diff([old], [new]))
    assert set(changes) == {"Items/Items#0/Item[a]", "Items/Items#0/Item[c]"}
    assert changes["Items/Items#0/Item[a]"]["kind"] == "removed"
    assert changes["Items/Items#0/Item[a]"]["attrs"] == {"Stats": "Potion", "MapKey": "a"}
    assert changes["Items/Items#0/Item[c]"]["kind"] == "added"
    assert changes["Items/Items#0/Item[c]"]["node"] == "Item"


def test_reshuffled_unkeyed_children_are_not_changes():
    old = fakes.items("Potion", "Sword", "Potion")
    new = fakes.items("Sword", "Potion", "Potion")
    assert diff([old], [new]) == []


def test_one_inserted_unkeyed_child_is_one_change():
    old = fakes.items("Potion", "Sword", "Potion")
    new = fakes.items("Potion", "Arrow", "Sword", "Potion")
    [change] = diff([old], [new])
    assert change["kind"] == "added"
    assert change["path"] == "Items/Items#0/Item#new1"
    assert change["attrs"] == {"Stats": "Arrow"}


def test_changes_carry_readable_labels_of_their_parents():
    old = node("Items", children=[item("OBJ_Potion", "guid1", amount=1)])
    new = node("Items", children=[item("OBJ_Potion", "guid1", amount=2)])
    [change] = diff([old], [new])
    assert change["path"] == "Items/Items#0/Item[guid1]/@Amount"
    assert change["labels"] == {"Items/Items#0/Item[guid1]": "OBJ_Potion"}


def test_binary_blobs_are_summarised_not_copied():
    old = node("Data", [("Buf", SCRATCH_BUFFER, b"\x00\x01")])
    new = node("Data", [("Buf", SCRATCH_BUFFER, b"\x00\x01\x02\x03")])
    [change] = diff([old], [new])
    assert change["blob"] is True
    assert change["old"] == "<4 base64 chars>"
    assert change["new"] == "<8 base64 chars>"


def test_noisy_regions_are_skipped_unless_everything():
    old = node("Stats", [("Seed", INT32, 1)])
    new = node("Stats", [("Seed", INT32, 2)])
    assert diff([old], [new]) == []
    assert len(diff([old], [new], everything=True)) == 1


def test_regions_added_and_removed():
    changes = by_path(diff([node("Gone")], [node("Fresh")]))
    assert changes["Gone"]["kind"] == "removed"
    assert changes["Fresh"]["kind"] == "added"
    assert changes["Fresh"]["node"] == "region"


def test_long_values_are_truncated():
    assert bg3_diff.short("abc") == "abc"
    long = "x" * (bg3_diff.MAX_VALUE_LEN + 5)
    assert bg3_diff.short(long) == "x" * bg3_diff.MAX_VALUE_LEN + "...(+5 chars)"


# ---------------------------------------------------------------- loading


def test_json_to_lsx_shapes_json_like_lsx():
    root = bg3_diff.json_to_lsx({"Name": "Tav", "Stats": {"Level": 3}, "Tags": ["a", "b"]})
    top = root.find("region[@id='SaveInfo']/node[@id='SaveInfo']")
    assert top.find("attribute[@id='Name']").get("value") == "Tav"
    stats = top.find("children/node[@id='Stats']")
    assert stats.find("attribute[@id='Level']").get("value") == "3"
    tags = top.findall("children/node[@id='Tags']/children/node[@id='Tag']")
    assert [t.find("attribute[@id='value']").get("value") for t in tags] == ["a", "b"]


def test_load_save_decodes_lsf_and_json_and_ignores_other_files(tmp_path):
    path = write_pak(
        tmp_path / "save.lsv",
        {
            "meta.lsf": write_lsf(fakes.meta(1200)),
            "SaveInfo.json": b'{"Current Level": "WLD_Main_A"}',
            "WorldMap.webp": b"image bytes",
        },
    )
    files = bg3_diff.load_save(str(path))
    assert set(files) == {"meta.lsx", "SaveInfo.json"}
    raw, load = files["meta.lsx"]
    assert raw.startswith(b"LSOF")
    assert load().find("region").get("id") == "MetaData"
    info = files["SaveInfo.json"][1]()
    assert info.find("region/node/attribute").get("value") == "WLD_Main_A"


def test_load_save_missing_file(tmp_path):
    with pytest.raises(SystemExit, match="Save not found"):
        bg3_diff.load_save(str(tmp_path / "nope.lsv"))


def test_load_save_wrong_file_type(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hi")
    with pytest.raises(SystemExit, match="Expected a .lsv save file"):
        bg3_diff.load_save(str(path))


# ---------------------------------------------------------------- diff_saves


def test_same_save_twice_has_no_changes(tmp_path, saves):
    old, _new = saves
    copy = tmp_path / "copy.lsv"
    copy.write_bytes(old.read_bytes())
    result = bg3_diff.diff_saves(str(old), str(copy))
    assert result["changes"] == []
    assert result["highlights"] == []


def test_files_added_removed_and_undecodable(tmp_path):
    meta = write_lsf(fakes.meta(1200))
    old = write_pak(
        tmp_path / "old.lsv", {"meta.lsf": meta, "Gone.lsf": meta, "Bad.lsf": b"junk one"}
    )
    new = write_pak(
        tmp_path / "new.lsv", {"meta.lsf": meta, "Fresh.lsf": meta, "Bad.lsf": b"junk two"}
    )
    changes = {c["file"]: c for c in bg3_diff.diff_saves(str(old), str(new))["changes"]}
    assert changes["Gone.lsx"]["kind"] == "file_removed"
    assert changes["Fresh.lsx"]["kind"] == "file_added"
    assert changes["Bad.lsx"]["type"] == "unparsed"
    assert "could not decode" in changes["Bad.lsx"]["new"]
    assert "meta.lsx" not in changes


def test_diff_saves_finds_changes_and_highlights(saves):
    old, new = saves
    result = bg3_diff.diff_saves(str(old), str(new))
    assert result["old"] == str(old)
    assert result["new"] == str(new)
    play_time = by_path(result["changes"])["MetaData/MetaData#0/SaveInfo#0/@Game Time"]
    assert (play_time["old"], play_time["new"]) == ("1200", "4800")
    assert {"section": "Save info", "text": "**Area**: WLD_Main_A → WLD_Crash_C"} in result["highlights"]
