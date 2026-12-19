"""bg3_locate: finding save folders and game Data folders."""

import os
from pathlib import Path

import pytest

import bg3_locate as loc
from fakes import save_folder, set_mtime, touch


@pytest.fixture(autouse=True)
def no_localappdata(monkeypatch):
    """Don't let the real LOCALAPPDATA (on Windows) leak into the results."""
    monkeypatch.delenv("LOCALAPPDATA", raising=False)


def story_dir(base: Path, profile="Public") -> Path:
    return base / loc.PROFILES / profile / "Savegames" / "Story"


# ---------------------------------------------------------------- saves


def test_list_saves_newest_first_and_skips_folders_without_a_save(tmp_path):
    story = tmp_path / "Story"
    save_folder(story, "Mayheim-492512631053__Refectory - 2h 49m", "Refectory - 2h 49m", 1000)
    save_folder(story, "Mayheim-211212621112__Dank Crypt - 3h 23m", "Dank Crypt - 3h 23m", 2000)
    (story / "Empty").mkdir()
    saves = loc.list_saves(story)
    assert [s.lsv.name for s in saves] == ["Dank Crypt - 3h 23m.lsv", "Refectory - 2h 49m.lsv"]
    assert saves[0].folder.name == "Mayheim-211212621112__Dank Crypt - 3h 23m"
    assert saves[0].modified == 2000
    assert saves[0].campaign == "Mayheim"


def test_campaign_is_empty_for_unusual_folder_names():
    assert loc.Save(Path("Plain"), Path("Plain/x.lsv"), 0).campaign == ""


def test_list_saves_of_a_missing_folder_is_empty(tmp_path):
    assert loc.list_saves(tmp_path / "missing") == []


def test_find_save_roots_across_profiles_newest_first(tmp_path):
    home = tmp_path / "Users" / "Tav"
    public = story_dir(home / "AppData" / "Local", "Public")
    early_access = story_dir(home / "AppData" / "Local", "PK_11132022_EA")
    save_folder(public, "A-1__One", "One", 1000)
    save_folder(early_access, "B-1__Two", "Two", 3000)
    story_dir(home / "AppData" / "Local", "NoSaves").mkdir(parents=True)
    set_mtime(public, 1000)
    set_mtime(early_access, 3000)
    assert loc.find_save_roots(homes=[home], steam_libraries=[]) == [early_access, public]


def test_find_save_roots_on_macos_and_proton(tmp_path):
    home = tmp_path / "home"
    mac = story_dir(home / "Documents")
    library = tmp_path / "SteamLibrary"
    proton = story_dir(library / loc.PROTON_APPDATA)
    save_folder(mac, "A-1__Mac", "Mac", 1000)
    save_folder(proton, "A-1__Deck", "Deck", 1000)
    roots = loc.find_save_roots(homes=[home], steam_libraries=[library])
    assert set(roots) == {mac, proton}


def test_find_save_roots_uses_localappdata(tmp_path, monkeypatch):
    local = tmp_path / "Local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    save_folder(story_dir(local), "A-1__One", "One", 1000)
    assert loc.find_save_roots(homes=[], steam_libraries=[]) == [story_dir(local)]


def test_home_dirs_include_windows_users_on_each_drive(tmp_path):
    drive = tmp_path / "c"
    (drive / "Users" / "PatrickKoch").mkdir(parents=True)
    (drive / "Users" / "Public").mkdir()
    homes = loc.home_dirs([drive])
    assert Path.home() in homes
    assert drive / "Users" / "PatrickKoch" in homes


# ---------------------------------------------------------------- steam and game data

VDF = r"""
"libraryfolders"
{
	"0"
	{
		"path"		"C:\\Program Files (x86)\\Steam"
		"label"		""
	}
	"1"
	{
		"path"		"E:\\SteamLibrary"
	}
}
"""


def test_parse_library_folders():
    assert loc.parse_library_folders(VDF) == ["C:\\Program Files (x86)\\Steam", "E:\\SteamLibrary"]


@pytest.mark.skipif(os.name == "nt", reason="drive letters are only translated on WSL/Linux")
def test_local_path_maps_windows_drives_to_wsl_mounts():
    assert loc.local_path("E:\\SteamLibrary") == Path("/mnt/e/SteamLibrary")
    assert loc.local_path("C:\\Program Files (x86)\\Steam") == Path("/mnt/c/Program Files (x86)/Steam")
    assert loc.local_path("D:\\") == Path("/mnt/d")
    assert loc.local_path("/home/tav/SteamLibrary") == Path("/home/tav/SteamLibrary")


def _vdf_for(*paths: Path) -> str:
    entries = "".join(f'\t"{i}"\n\t{{\n\t\t"path"\t\t"{str(p).replace(chr(92), chr(92) * 2)}"\n\t}}\n'
                      for i, p in enumerate(paths))  # fmt: skip
    return f'"libraryfolders"\n{{\n{entries}}}\n'


def test_find_steam_libraries_reads_libraryfolders_vdf(tmp_path):
    drive = tmp_path / "c"
    steam = drive / "Program Files (x86)" / "Steam"
    other = tmp_path / "elsewhere" / "SteamLibrary"
    (other / "steamapps").mkdir(parents=True)
    vdf = touch(steam / "steamapps" / "libraryfolders.vdf")
    vdf.write_text(_vdf_for(steam, other, tmp_path / "unplugged_drive"), encoding="utf-8")
    assert loc.find_steam_libraries(drives=[drive], homes=[]) == [steam, other]


def test_find_steam_libraries_in_linux_home(tmp_path):
    home = tmp_path / "home"
    (home / ".local" / "share" / "Steam" / "steamapps").mkdir(parents=True)
    assert loc.find_steam_libraries(drives=[], homes=[home]) == [home / ".local" / "share" / "Steam"]


def bg3_data(install: Path, mtime: float, pak="Gustav.pak") -> Path:
    data = install / "Data"
    touch(data / pak, mtime)
    return set_mtime(data, mtime)


def test_find_game_data_dirs_in_steam_and_gog_newest_first(tmp_path):
    drive = tmp_path / "e"
    steam_lib = tmp_path / "SteamLibrary"
    steam_data = bg3_data(steam_lib / "steamapps" / "common" / "Baldurs Gate 3", 1000)
    gog_data = bg3_data(drive / "GOG Games" / "Baldurs Gate 3", 3000)
    no_paks = tmp_path / "Uninstalled"
    (no_paks / "steamapps" / "common" / "Baldurs Gate 3" / "Data").mkdir(parents=True)
    found = loc.find_game_data_dirs(drives=[drive], homes=[], steam_libraries=[steam_lib, no_paks])
    assert found == [gog_data, steam_data]


def test_find_game_data_dirs_in_macos_app_bundle(tmp_path):
    lib = tmp_path / "Steam"
    data = lib / "steamapps" / "common" / "Baldurs Gate 3" / "Baldur's Gate 3.app" / "Contents" / "Data"
    touch(data / "Gustav.pak")
    assert loc.find_game_data_dirs(drives=[], homes=[], steam_libraries=[lib]) == [data]


def test_is_game_data(tmp_path):
    assert not loc.is_game_data(tmp_path / "missing")
    assert not loc.is_game_data(tmp_path)
    touch(tmp_path / "Gustav.pak")
    assert loc.is_game_data(tmp_path)


def test_last_modified_looks_inside_the_folder(tmp_path):
    touch(tmp_path / "new.pak", 5000)
    set_mtime(tmp_path, 1000)
    assert loc.last_modified(tmp_path) == 5000
