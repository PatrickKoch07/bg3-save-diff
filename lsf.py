"""
lsf.py - Pure-Python reader for Larian LSF binary resources (BG3), producing the same
XML tree LSLib writes as .lsx. Format follows Norbyte's LSLib (LSFReader.cs / LSFCommon.cs).
Needs: pip install lz4 zstandard
"""

from __future__ import annotations

import base64
import io
import struct
import uuid
import xml.etree.ElementTree as ET
import zlib

import lz4.block
import lz4.frame
import zstandard

TYPE_NAMES = {
    0: "None",
    1: "uint8",
    2: "int16",
    3: "uint16",
    4: "int32",
    5: "uint32",
    6: "float",
    7: "double",
    8: "ivec2",
    9: "ivec3",
    10: "ivec4",
    11: "fvec2",
    12: "fvec3",
    13: "fvec4",
    14: "mat2x2",
    15: "mat3x3",
    16: "mat3x4",
    17: "mat4x3",
    18: "mat4x4",
    19: "bool",
    20: "string",
    21: "path",
    22: "FixedString",
    23: "LSString",
    24: "uint64",
    25: "ScratchBuffer",
    26: "old_int64",
    27: "int8",
    28: "TranslatedString",
    29: "WString",
    30: "LSWString",
    31: "guid",
    32: "int64",
    33: "TranslatedFSString",
}
SCALARS = {
    1: "<B",
    2: "<h",
    3: "<H",
    4: "<i",
    5: "<I",
    6: "<f",
    7: "<d",
    24: "<Q",
    26: "<q",
    27: "<b",
    32: "<q",
}
VECTORS = {
    8: ("<2i", 2),
    9: ("<3i", 3),
    10: ("<4i", 4),
    11: ("<2f", 2),
    12: ("<3f", 3),
    13: ("<4f", 4),
    14: ("<4f", 4),
    15: ("<9f", 9),
    16: ("<12f", 12),
    17: ("<12f", 12),
    18: ("<16f", 16),
}
STRING_TYPES = {20, 21, 22, 23, 29, 30}

VER_CHUNKED = 2
VER_EXTENDED_NODES = 3
VER_BG3_EXT_HEADER = 5
VER_BG3_NODE_KEYS = 6
VER_BG3 = 4  # LSFVersion.VerBG3


def _decompress(data: bytes, flags: int, size: int, chunked: bool) -> bytes:
    method = flags & 0x0F
    if method == 0:
        return data
    if method == 1:
        return zlib.decompress(data)
    if method == 2:
        return (
            lz4.frame.decompress(data)
            if chunked
            else lz4.block.decompress(data, uncompressed_size=size)
        )
    if method == 3:
        return zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data)).read()
    raise ValueError(f"Unknown compression method {method}")


def _fmt_float(f: float) -> str:
    s = f"{f:.7g}"
    return s


def _guid(b: bytes) -> str:
    # .NET Guid byte order, then LSLib's BG3 "bswap_guids" swap of the last 8 bytes in pairs
    tail = bytearray(b[8:])
    for i in range(0, 8, 2):
        tail[i], tail[i + 1] = tail[i + 1], tail[i]
    return str(uuid.UUID(bytes_le=bytes(b[:8]) + bytes(tail)))


class _Reader:
    def __init__(self, buf: bytes):
        self.b, self.p = buf, 0

    def take(self, n: int) -> bytes:
        v = self.b[self.p : self.p + n]
        self.p += n
        return v

    def u(self, fmt: str):
        v = struct.unpack_from(fmt, self.b, self.p)
        self.p += struct.calcsize(fmt)
        return v[0] if len(v) == 1 else v

    def lstring(self, length: int) -> str:
        raw = self.take(length)
        return raw[:-1].rstrip(b"\0").decode("utf-8", "replace") if length else ""


def _tables(data: bytes):
    """Decode an LSF file's header and tables. Returns (version info, nodes, attrs, read_value)."""
    if data[:4] != b"LSOF":
        raise ValueError("Not an LSF file")
    version = struct.unpack_from("<I", data, 4)[0]
    pos = 8
    if version >= VER_BG3_EXT_HEADER:
        engine = struct.unpack_from("<q", data, pos)[0]
        pos += 8
        major, minor, rev, build = (
            (engine >> 55) & 0x7F,
            (engine >> 47) & 0xFF,
            (engine >> 31) & 0xFFFF,
            engine & 0x7FFFFFFF,
        )
    else:
        engine = struct.unpack_from("<i", data, pos)[0]
        pos += 4
        major, minor, rev, build = (
            (engine >> 28) & 0xF,
            (engine >> 24) & 0xF,
            (engine >> 16) & 0xFF,
            engine & 0xFFFF,
        )

    if version >= VER_BG3_NODE_KEYS:
        (
            s_u,
            s_d,
            k_u,
            k_d,
            n_u,
            n_d,
            a_u,
            a_d,
            v_u,
            v_d,
            cflags,
            _u2,
            _u3,
            meta_fmt,
        ) = struct.unpack_from("<10IBBHI", data, pos)
        pos += struct.calcsize("<10IBBHI")
    else:
        (s_u, s_d, n_u, n_d, a_u, a_d, v_u, v_d, cflags, _u2, _u3, meta_fmt) = (
            struct.unpack_from("<8IBBHI", data, pos)
        )
        pos += struct.calcsize("<8IBBHI")
        k_u = k_d = 0

    def section(size_on_disk, uncompressed, allow_chunked):
        nonlocal pos
        if size_on_disk == 0 and uncompressed != 0:
            out = data[pos : pos + uncompressed]
            pos += uncompressed
            return out
        if size_on_disk == 0:
            return b""
        compressed = (cflags & 0x0F) != 0
        n = size_on_disk if compressed else uncompressed
        blob = data[pos : pos + n]
        pos += n
        return _decompress(
            blob, cflags, uncompressed, version >= VER_CHUNKED and allow_chunked
        )

    strings = section(s_d, s_u, False)
    nodes_raw = section(n_d, n_u, True)
    attrs_raw = section(a_d, a_u, True)
    values = section(v_d, v_u, True)
    keys_raw = section(k_d, k_u, True) if meta_fmt == 1 else b""

    # Names: hash table of string chains
    r = _Reader(strings)
    names = []
    for _ in range(r.u("<I")):
        chain = []
        for _ in range(r.u("<H")):
            chain.append(r.take(r.u("<H")).decode("utf-8", "replace"))
        names.append(chain)

    def name(h: int) -> str:
        return names[h >> 16][h & 0xFFFF]

    adjacency = version >= VER_EXTENDED_NODES and meta_fmt == 1

    # Nodes
    nodes = []  # (name, parent, first_attr)
    if adjacency:
        for h, parent, _sib, first in struct.iter_unpack("<Iiii", nodes_raw):
            nodes.append([name(h), parent, first, None])
    else:
        for h, first, parent in struct.iter_unpack("<Iii", nodes_raw):
            nodes.append([name(h), parent, first, None])

    # Attributes: (name, type, length, offset, next)
    attrs = []
    if adjacency:
        for h, tl, nxt, off in struct.iter_unpack("<IIiI", attrs_raw):
            attrs.append((name(h), tl & 0x3F, tl >> 6, off, nxt))
    else:
        last_for_node: dict[int, int] = {}
        off = 0
        tmp = []
        for i, (h, tl, node_idx) in enumerate(struct.iter_unpack("<IIi", attrs_raw)):
            tmp.append([name(h), tl & 0x3F, tl >> 6, off, -1])
            if node_idx + 1 in last_for_node:
                tmp[last_for_node[node_idx + 1]][4] = i
            last_for_node[node_idx + 1] = i
            off += tl >> 6
        attrs = [tuple(a) for a in tmp]

    for node_idx, key_h in struct.iter_unpack("<II", keys_raw):
        nodes[node_idx][3] = name(key_h)

    vr = _Reader(values)

    def read_value(t: int, length: int, offset: int) -> dict:
        vr.p = offset
        if t in STRING_TYPES:
            return {"value": vr.lstring(length)}
        if t in SCALARS:
            v = vr.u(SCALARS[t])
            return {"value": _fmt_float(v) if t in (6, 7) else str(v)}
        if t in VECTORS:
            fmt, _n = VECTORS[t]
            v = struct.unpack_from(fmt, values, offset)
            return {
                "value": " ".join(
                    _fmt_float(x) if isinstance(x, float) else str(x) for x in v
                )
            }
        if t == 19:
            return {"value": "True" if values[offset] else "False"}
        if t == 31:
            return {"value": _guid(values[offset : offset + 16])}
        if t == 25:
            return {
                "value": base64.b64encode(values[offset : offset + length]).decode()
            }
        if t == 28:
            ver = vr.u("<H") if version >= VER_BG3 else 0
            if version < VER_BG3:
                vr.lstring(vr.u("<i"))
            handle = vr.lstring(vr.u("<i"))
            return {"handle": handle, "version": str(ver)}
        if t == 33:
            return {"handle": _read_fs(vr, version), "arguments": "…"}
        if t == 0:
            return {"value": ""}
        return {"value": f"<unsupported type {t}>"}

    def _read_fs(rd: _Reader, ver: int) -> str:
        if ver >= VER_BG3:
            rd.u("<H")
        else:
            rd.lstring(rd.u("<i"))
        handle = rd.lstring(rd.u("<i"))
        for _ in range(rd.u("<i")):
            rd.lstring(rd.u("<i"))
            _read_fs(rd, ver)
            rd.lstring(rd.u("<i"))
        return handle

    return (major, minor, rev, build), nodes, attrs, read_value


def read_lsf(data: bytes) -> ET.Element:
    """Parse LSF bytes and return an LSX-style <save> element."""
    (major, minor, rev, build), nodes, attrs, read_value = _tables(data)
    # Build tree
    root = ET.Element("save")
    ET.SubElement(
        root,
        "version",
        major=str(major),
        minor=str(minor),
        revision=str(rev),
        build=str(build),
    )
    elements: list[ET.Element] = []
    children_of: dict[int, ET.Element] = {}
    for i, (nname, parent, first, key) in enumerate(nodes):
        if parent == -1:
            region = ET.SubElement(root, "region", id=nname)
            el = ET.SubElement(region, "node", id=nname)
        else:
            ch = children_of.get(parent)
            if ch is None:
                ch = children_of[parent] = ET.SubElement(elements[parent], "children")
            el = ET.SubElement(ch, "node", id=nname)
        if key:
            el.set("key", key)
        a = first
        while a != -1:
            aname, t, length, off, nxt = attrs[a]
            attr_el = ET.Element("attribute", id=aname, type=TYPE_NAMES.get(t, str(t)))
            for k, v in read_value(t, length, off).items():
                attr_el.set(k, v)
            # attributes go before <children>
            ch = children_of.get(i)
            if ch is not None:
                el.insert(list(el).index(ch), attr_el)
            else:
                el.append(attr_el)
            a = nxt
        elements.append(el)
    return root


def scan_objects(data: bytes, node_names: set[str], attr_names: set[str]):
    """Fast path for big game-data files: yield {attr: value} for every node whose name is in
    node_names, decoding only the attributes in attr_names (no XML tree is built)."""
    _ver, nodes, attrs, read_value = _tables(data)
    for nname, _parent, first, _key in nodes:
        if nname not in node_names:
            continue
        out = {}
        a = first
        while a != -1:
            aname, t, length, off, nxt = attrs[a]
            if aname in attr_names:
                v = read_value(t, length, off)
                out[aname] = v.get("value", v.get("handle", ""))
            a = nxt
        yield out


def lsf_to_lsx_bytes(data: bytes) -> bytes:
    root = read_lsf(data)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
