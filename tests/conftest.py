import pytest

import bg3_names
import fakes


@pytest.fixture(autouse=True)
def name_cache_in_tmp(tmp_path, monkeypatch):
    """Keep bg3_names from writing its cache into the project folder."""
    monkeypatch.setattr(bg3_names, "CACHE_FILE", tmp_path / "bg3_names_cache.json")


@pytest.fixture
def game_data(tmp_path):
    """A fake BG3 Data folder (see fakes.build_game_data)."""
    return fakes.build_game_data(tmp_path / "Data")


@pytest.fixture
def saves(tmp_path):
    """(old.lsv, new.lsv) from fakes.build_saves."""
    return fakes.build_saves(tmp_path / "saves")
