# BG3 save diff

Compare two Baldur's Gate 3 saves and get a Markdown summary of what changed.

!!! AI Disclaimer !!!
This free tool was built, by AI, and only for the enjoyment and QoL of others.

# How to run
Pick whichever option suits you. All three make the same summary:
- **Option 1** is for everyone: download, double-click, answer a few questions.
- **Option 2** is for people who already use a terminal.
- **Option 3** is for scripts and LLM agents.

The summary is printed for you and also saved as `summary_<older save name>_<newer save name>.md` in the project folder. It has two parts:
- **Highlights**:
  - party changes (joined/left, levels, XP, classes)
  - quest steps, with the quest's title, journal text and a bg3.wiki link
  - new conversations
  - **story flags set or cleared** (per character, global and per item), with the game's description of each flag when it has one
  - items added to or removed from the world
  - Game data such as area, difficulty and game version.
- **Detailed changes**: All other changes detected, incase you (or whoever you show these results to) might know what they mean!

### Note on first setup: What the launcher downloads
The first run takes a minute or so and needs an internet connection. The launcher downloads
[uv](https://docs.astral.sh/uv/), a small tool that sets up Python. uv then downloads Python itself
and the few packages this tool needs. Everything goes into a hidden `.tools` folder inside the
project folder. Nothing is installed anywhere else on your computer, so deleting the project folder
removes all of it. Later runs start right away without internet.

If uv is already installed on your computer, the launcher uses that instead.

## Option 1. One click menu
First, download the project: on the GitHub page click the green **Code** button, then **Download ZIP**.
Then follow the steps for your system.

### Windows
1. Find the downloaded `.zip` (usually in Downloads), right-click it and choose **Extract All...**.
   The launcher won't work from inside the zip.
2. Open the extracted folder and double-click **`Start (Windows).bat`**.
3. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway**.
   Windows shows this for files downloaded from the internet that aren't signed by a known company.
4. A black text window opens. Answer the menu's questions by typing a number and pressing Enter
   (see [The menu](#the-menu) below).

> **What is a `.bat` file?** A "batch file": a plain text list of commands that Windows runs one
> after another in a text window. You can right-click it and choose **Edit** (or open it in Notepad)
> to read exactly what it does before running it.
>
> **Why a `.bat` and not an `.exe`?** An `.exe` is a compiled program, so you can't see what's
> inside, and unsigned ones often get blocked or flagged by antivirus software. A `.bat` is readable
> text that just sets things up and starts the tool, which is written in Python. That's also why a
> text window opens instead of a normal app window: the menu runs inside it.

### macOS (Untested!!)
1. Find the downloaded `.zip` in Downloads and double-click it to extract it (Safari may already have done this).
2. Open the extracted folder and double-click **`start.command`**.
3. The first time, macOS says it can't check the file for malicious software, because it doesn't
   come from an identified developer. To allow it:
   - Right-click (or Control-click) `start.command`, choose **Open**, then **Open** again; or
   - on newer macOS versions: open **System Settings → Privacy & Security**, scroll down and click **Open Anyway**.
4. A Terminal window opens with the menu (see [The menu](#the-menu) below).

If macOS says you "don't have appropriate access privileges", open **Terminal**, type `bash `
(with a space), drag `start.command` into the window, and press Enter.

> **What is a `.command` file?** A plain text script that Finder opens in Terminal. You can open it
> in TextEdit to see what it does. It just runs `start.sh`, which sets things up and starts the tool.

### Linux and Steam Deck (Untested!!)
On a Steam Deck, switch to **Desktop Mode** first (hold the power button, then choose Switch to Desktop).
1. Extract the downloaded `.zip` (right-click it, then **Extract** or **Extract archive here**).
2. In the extracted folder, right-click **`start.sh`** and choose **Run in Konsole**, **Run as a
   Program** or similar. You can also open a terminal in that folder and type `bash start.sh`.
3. The menu opens in the terminal window (see [The menu](#the-menu) below).

> **What is a `.sh` file?** A "shell script": a plain text list of commands that Linux runs in a
> terminal. Open it in any text editor to see what it does.

### The menu
The tool finds your saves and game install by itself, then asks you to:
1. [Conditional] Pick which save folder, if more than one found (for example one per BG3 profile)
2. [Conditional] Pick which adventure, if the folder has saves from more than one. Save folders are named
   `<adventure>-<number>__<save name>`, and only saves from the same adventure are compared
3. Pick the older save, then pick the newer save (sorted by modified time)
4. [Conditional] Pick the game's `Data` folder, if it found more than one BG3 install
5. [Conditional] Pick the language to convert some IDs into quest, character and item text, if more than one is installed (English is defaulted)

If it can't find a folder, it asks you to paste its path. Type `q` at any question to quit.

## Option 2. Menu through the entry point
For people comfortable with a terminal. This is the same menu as Option 1, started by hand.
1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/):
   ```
   # Linux / macOS / WSL
   curl -LsSf https://astral.sh/uv/install.sh | sh
   # Windows (PowerShell)
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
2. Create the environment (installs Python 3.13 if needed, plus `lz4`, `zstandard` and `pytest`):
   ```
   uv sync
   ```
3. In the project folder, run the entry point with no arguments:
   ```
   uv run main.py
   ```
   Then answer the questions as in [The menu](#the-menu).

## Option 3. Menu-less
For scripts and LLM agents. Do the setup from Option 2, then pass everything as arguments:
```
uv run main.py --old_file OLDER.lsv --new_file NEWER.lsv --pak_dir "<BG3 install>/Data"
```
| Argument | What it is |
|---|---|
| `--old_file` | The older save (`.lsv`) |
| `--new_file` | The newer save (`.lsv`) |
| `--pak_dir` | The game's `Data` folder that holds the `.pak` files, e.g. `C:\Program Files (x86)\Steam\steamapps\common\Baldurs Gate 3\Data` |
| `--language` | Optional. Game language for quest, character and item text (default `English`). Read from `<pak_dir>/Localization/<language>.pak`. With the menu, giving it skips the language question |
| `--output` | Optional. Where to write the summary (default `summary_<older>_<newer>.md`) |

Give all three paths or none. With none and no terminal to show the menu in, it exits with a hint instead of waiting for input.

The launchers from Option 1 pass arguments through too, e.g. `bash start.sh --old_file ...`.

# How it's structured
`main.py` gets the paths and language from the arguments or from `bg3_menu.pick_session()`. It then calls
`bg3_diff.diff_saves()` to decode and compare the saves, `bg3_summarize.load_game_text()` to get names and
text from the game files, and `bg3_summarize.summarize()` to turn the result into Markdown.

| File | What it does |
|---|---|
| `Start (Windows).bat`, `start.command`, `start.sh` | One-click launchers (Option 1): download uv into `.tools/` if needed, then `uv run main.py` |
| `main.py` | Entry point: arguments or menu, output file name, printed overview (styled with [Rich](https://github.com/Textualize/rich) in a terminal, plain Markdown when piped) |
| `bg3_menu.py` | The interactive menu (numbered lists, typed paths) |
| `bg3_locate.py` | Finds save folders, saves, Steam libraries and game `Data` folders. No prompts |
| `lspk.py` | Reads LSPK v18 packages (`.lsv` saves and `.pak` game files) |
| `lsf.py` | Decodes LSF v1–7 binary resources into an LSX-style XML tree |
| `bg3_diff.py` | Structural diff of two saves, plus the highlights from `bg3_insights` |
| `bg3_insights.py` | Extracts the facts that matter to a player and compares them |
| `bg3_summarize.py` | Turns the diff result into Markdown bullets |
| `bg3_names.py` | Reads names, quest/journal text, flag descriptions and item names from the game's `.pak` files and the language pak, and caches them |

## Where things are looked for
- **Saves**: `Larian Studios\Baldur's Gate 3\PlayerProfiles\<profile>\Savegames\Story` under `%LOCALAPPDATA%`, every Windows user's `AppData\Local` (also through `/mnt/<drive>` on WSL), `~/Documents` (macOS) and the Proton prefix in each Steam library (Linux, Steam Deck). Each save is a folder holding a `.lsv` and a `.WebP` screenshot.
- **Game data**: `steamapps\common\Baldurs Gate 3\Data` in every Steam library listed in Steam's `libraryfolders.vdf`, plus common GOG install folders.

## Game text
Saves store story flags, characters, quests and items as IDs (`CHA_Chapel`, GUIDs). `--pak_dir` is
used to turn them into the game's own words:
- **Quests**: the quest title, linked to a bg3.wiki search, plus the journal entry for each new step.
  For example `CHA_Chapel` / `WeirdDoor` becomes "Explore the Ruins: We found a locked door, but it doesn't have a keyhole…"
- **Characters**: in-game names ("Shadowheart" instead of `S_Player_ShadowHeart` or a GUID)
- **Story flags**: the flag's name plus the game's description of it, when it has a real one
- **Items**: the in-game name, when every item of that type shares one

This reads the `.pak` files directly in `Data` (only their file lists plus about 20 small files) and
`Data/Localization/<language>.pak`. The first run takes about 15 seconds. The results are cached in
`bg3_names_cache.json`, and later runs reuse the cache until a game patch changes those files or
another language is picked.

## Where to edit things
- **What counts as noise or which section a change lands in**: `NOISE_PATTERNS`, `SECTION_RULES` and `FRIENDLY` in `bg3_summarize.py`. `summarize(show_all=True)` shows hidden minor changes, and `max_per_section` sets the number of bullets per section.
- **Regions skipped because they change on every save** (AI state, loot tables, triggers…): `SKIP_REGIONS` in `bg3_diff.py`. `diff_saves(everything=True)` keeps them.
- **How sibling nodes are matched between saves**: `IDENTITY_ATTRS`, `VOLATILE_ATTRS` and `pair_children` in `bg3_diff.py`.
- **Player-facing facts (party, quests, flags, items)**: `bg3_insights.py`.
- **Which game files are scanned for names and text**: `FLAG_RE`, `TEMPLATE_RE`, `QUESTS_RE`, `OBJECTIVES_RE` and `SKIP_PAKS` in `bg3_names.py`.
- **How quests, items and flags are worded in Highlights** (wiki links, journal text): `render_highlight` and `render_flags` in `bg3_summarize.py`.
- **Where saves and installs are looked for**: the constants at the top of `bg3_locate.py`.
- **How many saves the menu lists before "show all"**: `SAVES_SHOWN` in `bg3_menu.py`.
- **The uv version the launchers download**: `UV_VERSION` in `Start (Windows).bat` and `start.sh`.

## Tests
Run them with `uv run pytest`. They build fake saves and a fake game Data folder in the real binary formats, so they need no game install.

| File | What it covers |
|---|---|
| `tests/fakes.py` | Not tests: writers for LSF/LSPK/`.loca` plus the fake saves and Data folder (quests, text, languages) the tests use |
| `tests/conftest.py` | Shared fixtures; keeps the name cache out of the project folder |
| `tests/test_lspk.py` | Package reading, compression methods, bad files |
| `tests/test_lsf.py` | Decoding nodes, attribute types, GUIDs, `scan_objects` |
| `tests/test_names.py` | `.pak` scanning, patch priority, skipped paks, quest/flag/item text, languages, `.loca` reading, the cache |
| `tests/test_insights.py` | Fact extraction (party, quests, flags, items) and comparison |
| `tests/test_diff.py` | Loading saves and the structural diff |
| `tests/test_summarize.py` | Markdown wording, grouping, noise filtering, flag names and descriptions, quest text and wiki links |
| `tests/test_locate.py` | Finding saves, profiles, Steam libraries (`libraryfolders.vdf`), WSL drive paths, game `Data` folders |
| `tests/test_menu.py` | The menu, driven with scripted answers |
| `tests/test_main.py` | End to end: two saves and a Data folder in, summary file out. Also menu vs. arguments, file name, printed overview |

The launchers aren't covered by the tests; try them by hand on each system after changing them.

## Limits
- Ability scores, inventory ownership, gold totals and approval live in the `NewAge` binary blob. That blob isn't publicly documented, so the tool only reports *that* it changed.
- Story flags in `StorySave.bin` (the Osiris story database) aren't decoded. The flags covered here are the ones the save keeps in Globals (per character, per item and global).
- About a quarter of story flags belong to a single conversation and are named `<conversation GUID>_<letter>`. Naming them would mean reading all ~9,000 conversation files, so they're counted as "conversation-only flags" instead.
- Sub-areas such as `CHA_UpperFloor_SUB` have no in-game name in the files that are read, so they're shown as-is.
- Item types shared by different items (every dagger is `WPN_Dagger`) keep their ID unless most of those items share one name.
- "Item records added/gone" counts item entries in the saved world. It doesn't record who owns them. Something can drop off the list because it was used up, destroyed, or because an area's cache was reset.

Format details follow Norbyte's LSLib (https://github.com/Norbyte/lslib). Many thanks to their efforts :)
