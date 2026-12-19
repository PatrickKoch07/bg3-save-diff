import pytest

import lspk
from fakes import LZ4, NONE, ZSTD, write_pak

FILES = {
    "meta.lsf": b"meta bytes",
    "Sub/Dir/data.json": b'{"a": 1}' * 50,
}


@pytest.mark.parametrize("compression", [NONE, LZ4, ZSTD], ids=["none", "lz4", "zstd"])
def test_reads_every_file_back(tmp_path, compression):
    path = write_pak(tmp_path / "save.lsv", FILES, compression=compression)
    with lspk.Package(path) as pkg:
        assert [f.name for f in pkg.files] == list(FILES)
        assert pkg.extract_all() == FILES


def test_header_fields(tmp_path):
    path = write_pak(tmp_path / "Patch.pak", FILES, priority=30)
    with lspk.Package(path) as pkg:
        assert pkg.version == 18
        assert pkg.priority == 30
        assert pkg.num_parts == 1


def test_empty_file_reads_as_empty_bytes(tmp_path):
    path = write_pak(tmp_path / "save.lsv", {"empty.txt": b""}, compression=NONE)
    with lspk.Package(path) as pkg:
        assert pkg.read(pkg.files[0]) == b""


def test_rejects_files_that_are_not_packages(tmp_path):
    path = tmp_path / "save.lsv"
    path.write_bytes(b"PK\x03\x04 this is a zip, not a Larian package")
    with pytest.raises(ValueError, match="not an LSPK package"):
        lspk.Package(path)


def test_rejects_unsupported_versions(tmp_path):
    path = write_pak(tmp_path / "old.pak", FILES, version=13)
    with pytest.raises(ValueError, match="unsupported LSPK version 13"):
        lspk.Package(path)


def test_decompress_rejects_unknown_methods():
    with pytest.raises(ValueError, match="Unknown compression method 7"):
        lspk.decompress(b"", 0x07, 0)


def test_close_releases_file_handles(tmp_path):
    pkg = lspk.Package(write_pak(tmp_path / "save.lsv", FILES))
    pkg.read(pkg.files[0])
    assert pkg._handles
    pkg.close()
    assert pkg._handles == {}
