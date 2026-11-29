# ABCs of Invocations

Alphabetically sorts the Warlock invocation lists (levels 1 to 15) by in-game display name.

Pre-built versions: Nexus Mods page coming soon.

## The Problem

BG3 does not sort invocations. The Eldritch Invocations screen shows a list in node order, and every `MergedInto` addition from a mod is appended at the end, in load order. With Warlock and Patrons DnD 5R PHB2024 by ChizFreak, the base game invocations come first, then each block added by the mod.

## The Solution

The tool rebuilds the final content of each invocation list the way the game does, sorts it, and writes a small mod that loads last:

- one node per target list, carrying the list's own UUID, in `Public/ABCs_of_Invocations/Lists/` (a node with the same UUID replaces the earlier one)
- one empty node per absorbed `MergedInto` contribution, so it is not appended a second time

It never writes under `Public/SharedDev/`: a file there replaces the whole vanilla file and breaks Resilient, Elemental Adept and Martial Adept.

## Features

- **Real load order**: reads `modsettings.lsx` (or a BG3MM `.tsv` export) and only the active mods
- **Reads `.pak` files directly**: LSPK v18 reader in pure Python (LZ4, zlib; zstd with Python 3.14+ or `zstandard`), no unpacking needed; an unpacked folder can be given as a fallback
- **Game override rules**: same virtual path replaces a file, same UUID replaces a node, last definition in load order wins; blocks made by other mods are honoured
- **Targets from selectors**: lists shown by a `SelectPassives`/`ReplacePassives` whose SelectorId matches "invocation", plus the six vanilla lists; contribution lists are never sorted targets
- **Display names**: Stats inheritance (`using`) and localization, sort language selectable
- **Presets**: fixed builds independent of your own load order, used for the Nexus files
- **Validation before writing**: commas in `Passives`, no duplicate UUID, no empty list, no vanilla output path
- **Diagnostic mode**: writes the lists in reverse order, to tell what this mod places from what something else places
- **GUI and CLI**, `.ini` path persistence

## Pre-built Versions (presets)

| Preset | Mods | Use it if |
|--------|------|-----------|
| `chizfreak` | Warlock and Patrons DnD 5R PHB2024 | You use ChizFreak's main file only |
| `chizfreak_5e` | + Warlock PHB2024 - 5e Spells And Expansion Patch | You also use the 5e Spells patch |

Presets keep passives that no scanned mod defines (third-party Pacts that ChizFreak lists in advance): the game hides an entry whose passive does not exist, so they appear, sorted, only for players who have those mods.

## Usage

### GUI
```bash
python abcs_of_invocations.py
```

Inputs: vanilla dump (Multitool "Game Files Unpacked", LSX), BG3 `Mods` folder, load order (`modsettings.lsx` after "Export to Game"), output folder. Build: "Your load order", a preset, or all presets.

### CLI
```bash
# Your load order (modsettings.lsx and Mods folder found automatically on Windows)
python abcs_of_invocations.py --vanilla "<Game Files Unpacked>" -o output

# Nexus builds
python abcs_of_invocations.py --vanilla "<Game Files Unpacked>" --all-presets -o output
```

Run with `--help` for all options. `REPORT.md` in the output lists every entry with the mod it comes from.

### Tests
```bash
python test_fixtures.py
```

Builds synthetic paks and load orders covering the override rules, blocks, inactive mods, zstd, path overrides and presets.

## Installation (generated mod)

1. Pack the output folder into a `.pak` with [Modder's Multitool](https://github.com/ShinyHobo/BG3-Modders-Multitool)
2. Place it in your BG3 Mods folder and load it **last**
3. Check in game: invocation lists sorted, Resilient still offers its ability choice

## Credits

Original problem: Warlock and Patrons DnD 5R PHB2024 by ChizFreak. Design & Development: Albator with Claude (Anthropic).
