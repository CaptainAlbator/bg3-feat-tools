# Changelog — ABCs of Invocations

## 2.2.0 — 2026-11-29

- **Separate mod version**: the generated mod (`meta.lsx`, `info.json`) carries its own Nexus version (`MOD_VERSION`, starting at 1.0.0), independent from the tool version. Bump it on each Nexus upload.
- **Presets** (`presets/*.yaml`): fixed builds independent of your own load order, one per supported setup: `chizfreak` (main file) and `chizfreak_5e` (+ 5e Spells And Expansion Patch). GUI "Build" selector and CLI `--preset` / `--all-presets`.
- Presets keep passives defined by no scanned mod (third-party Pacts), with known display names; your-load-order builds still drop them.
- Report lists the mods of a preset and their declared requirements.

## 2.1.0 — 2026-11-23

- Reads active mods straight from their `.pak` files, following `modsettings.lsx`; unpacked folders become an optional fallback.
- Ignores base-game modules in dependency checks; zstd-compressed files reported instead of failing.
- Validated in game (2026-11-25): lists sorted at levels 1, 2 and 5, Resilient intact; 5 h endurance test, respecs OK.

## 2.0.0 — 2026-11

- Rewrite: game override rules (path, UUID, last wins), targets from selectors, output in the mod's own folder, validation before writing, diagnostic reverse mode.

## 1.0.x — 2026-08

- First versions. Builds 1.0.2 to 1.1.0 wrote `Public/SharedDev/Lists/PassiveLists.lsx` and are withdrawn: that path replaces the whole vanilla file (Resilient broken) and is processed before every mod.
