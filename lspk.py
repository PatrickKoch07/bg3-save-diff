"""
lspk.py - Pure-Python reader for Larian LSPK packages (.lsv saves, .pak game data), version 15/16/18.
Format follows Norbyte's LSLib (PackageFormat.cs / PackageReader.cs).
Files are read on demand, so multi-GB game paks (Gustav.pak etc.) don't get loaded into memory.
Needs: pip install lz4 zstandard
"""

from __future__ import annotations

import io
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

import lz4.block
import zstandard

ENTRY18 = struct.Struct(
    "<256sIHBBII"
)  # name, offset lo, offset hi, archive part, flags, size on disk, uncompressed
ENTRY15 = struct.Struct(
    "<256sQQQIIII"
)  # v15/16: name, offset, size on disk, uncompressed, part, flags, crc, unknown
HEADER = struct.Struct("<IQIBB16sH")  # after the "LSPK" magic (v15+)


@dataclass
class PackedFile:
    name: str
    offset: int
    part: int
    flags: int
    size_on_disk: int
    uncompressed_size: int


def decompress(data: bytes, flags: int, size: int) -> bytes:
    method = flags & 0x0F
    if method == 0:
        return data
    if method == 1:
        return zlib.decompress(data)
    if method == 2:
        return lz4.block.decompress(data, uncompressed_size=size)
    if method == 3:
        return zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data)).read()
    raise ValueError(f"Unknown compression method {method}")


class Package:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._handles: dict[int, object] = {}
        f = self._part(0)
        f.seek(0)
        head = f.read(4 + HEADER.size)
        if head[:4] != b"LSPK":
            raise ValueError(
                f"{self.path.name}: not an LSPK package (older v7-v13 paks aren't supported)"
            )
        (
            version,
            list_off,
            _list_size,
            self.pkg_flags,
            self.priority,
            _md5,
            self.num_parts,
        ) = HEADER.unpack_from(head, 4)
        if version not in (16, 18):
            raise ValueError(f"{self.path.name}: unsupported LSPK version {version}")
        self.version = version
        entry = ENTRY18 if version == 18 else ENTRY15
        f.seek(list_off)
        num_files, comp_size = struct.unpack("<ii", f.read(8))
        raw = lz4.block.decompress(
            f.read(comp_size), uncompressed_size=entry.size * num_files
        )
        self.files: list[PackedFile] = []
        for i in range(num_files):
            if version == 18:
                name, lo, hi, part, flags, sod, usz = entry.unpack_from(
                    raw, i * entry.size
                )
                off = lo | (hi << 32)
            else:
                name, off, sod, usz, part, flags, _crc, _u = entry.unpack_from(
                    raw, i * entry.size
                )
            self.files.append(
                PackedFile(
                    name.split(b"\0", 1)[0].decode("utf-8", "replace"),
                    off,
                    part,
                    flags,
                    sod,
                    usz,
                )
            )
        if self.pkg_flags & 0x04:
            raise ValueError(f"{self.path.name}: solid packages are not supported")

    def _part(self, n: int):
        if n not in self._handles:
            p = (
                self.path
                if n == 0
                else self.path.with_name(f"{self.path.stem}_{n}{self.path.suffix}")
            )
            self._handles[n] = open(p, "rb")
        return self._handles[n]

    def read(self, f: PackedFile) -> bytes:
        if f.size_on_disk == 0 and f.uncompressed_size == 0:
            return b""
        h = self._part(f.part)
        h.seek(f.offset)
        stored = (
            f.size_on_disk
            if (f.flags & 0x0F)
            else (f.size_on_disk or f.uncompressed_size)
        )
        return decompress(h.read(stored), f.flags, f.uncompressed_size)

    def extract_all(self) -> dict[str, bytes]:
        return {f.name: self.read(f) for f in self.files}

    def close(self):
        for h in self._handles.values():
            h.close()
        self._handles.clear()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
