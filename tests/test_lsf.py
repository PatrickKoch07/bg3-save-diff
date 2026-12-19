import pytest

import lsf
from fakes import (
    BOOL,
    FIXED_STRING,
    GUID,
    INT32,
    LSSTRING,
    SCRATCH_BUFFER,
    guid_bytes,
    node,
    write_lsf,
)

G = "3ed74f06-3c60-42dc-83f6-f034cb47c679"


def sample() -> bytes:
    return write_lsf(
        node(
            "Root",
            [("Name", FIXED_STRING, "root"), ("Count", INT32, -5)],
            [
                node("Child", [("Enabled", BOOL, True), ("Id", GUID, G)]),
                node("Child", [("Enabled", BOOL, False), ("Text", LSSTRING, "héllo")]),
            ],
        ),
        node("Other", [("Blob", SCRATCH_BUFFER, b"\x00\x01\x02")]),
    )


def attrs(el):
    return {a.get("id"): (a.get("type"), a.get("value")) for a in el.findall("attribute")}


def test_each_root_node_becomes_a_region():
    root = lsf.read_lsf(sample())
    assert root.tag == "save"
    assert root.find("version").get("major") == "4"
    assert [r.get("id") for r in root.findall("region")] == ["Root", "Other"]
    top = root.find("region[@id='Root']/node")
    assert top.get("id") == "Root"
    assert [c.get("id") for c in top.findall("children/node")] == ["Child", "Child"]


def test_attribute_types_and_values():
    root = lsf.read_lsf(sample())
    top = root.find("region[@id='Root']/node")
    assert attrs(top) == {"Name": ("FixedString", "root"), "Count": ("int32", "-5")}
    first, second = top.findall("children/node")
    assert attrs(first) == {"Enabled": ("bool", "True"), "Id": ("guid", G)}
    assert attrs(second) == {"Enabled": ("bool", "False"), "Text": ("LSString", "héllo")}
    other = root.find("region[@id='Other']/node")
    assert attrs(other) == {"Blob": ("ScratchBuffer", "AAEC")}  # base64 of 00 01 02


def test_attributes_come_before_children():
    top = lsf.read_lsf(sample()).find("region[@id='Root']/node")
    assert [e.tag for e in top] == ["attribute", "attribute", "children"]


def test_guid_byte_order_round_trips():
    assert lsf._guid(guid_bytes(G)) == G


def test_scan_objects_returns_only_requested_nodes_and_attributes():
    found = list(lsf.scan_objects(sample(), {"Child"}, {"Id", "Text"}))
    assert found == [{"Id": G}, {"Text": "héllo"}]


def test_lsf_to_lsx_bytes_writes_xml():
    out = lsf.lsf_to_lsx_bytes(sample())
    assert out.startswith(b"<?xml")
    assert b'<region id="Root">' in out


def test_rejects_data_that_is_not_lsf():
    with pytest.raises(ValueError, match="Not an LSF file"):
        lsf.read_lsf(b"XXXX" + b"\0" * 64)
