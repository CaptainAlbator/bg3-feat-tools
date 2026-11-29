#!/usr/bin/env python3
"""
ABCs of Invocations - Alphabetical Invocation Sorter for Baldur's Gate 3
=========================================================================

Sorts Warlock invocation lists alphabetically by in-game display name.

BG3 does NOT sort invocations: the selection UI shows a PassiveList in node
order, with every MergedInto contribution appended in load order. Mods that
add invocations (e.g. Warlock and Patrons DnD 5R PHB2024 by ChizFreak)
therefore produce an unsorted list.

How it works
------------
1. Reads the REAL load order (modsettings.lsx, or a BG3MM .tsv export).
2. Reads the active mods straight from their .pak files in the BG3 Mods
   folder (LSPK v18, pure Python, no extra package). Nothing to unpack, and
   every active mod is seen, not only the ones unpacked by hand. An unpacked
   folder can still be given as a fallback for paks this reader cannot open.
3. Reads the vanilla dump layer by layer (Shared < SharedDev < Gustav <
   GustavDev < patches). Vanilla Warlock lists live in SharedDev, which
   overrides Shared.
4. Applies the game's override rules: a file at the same virtual path
   replaces the earlier file; a node with the same UUID replaces the earlier
   node; the last definition in load order wins. A later mod blocking a
   contribution is therefore honoured, not re-injected.
5. Targets = lists referenced by SelectPassives/ReplacePassives selectors
   whose SelectorId matches "invocation", plus the known vanilla invocation
   lists. A list that is itself a MergedInto contribution is never a target.
6. Resolves display names through Stats inheritance and localization, sorts,
   and drops passives defined in no active mod (the engine drops them too).
7. Writes one node per target list, carrying the target's UUID, into
   Public/<ModFolder>/Lists/PassiveLists.lsx, plus an empty blocker node for
   every absorbed contribution. NEVER into Public/SharedDev/: a file there
   replaces the whole vanilla file (Resilient, Elemental Adept, Martial Adept
   break) and is processed before every mod, so its blockers do nothing.
8. Validates the output before writing it.

Two build modes
---------------
- Your load order (default): the build matches exactly what you have
  installed and active.
- Preset (presets/*.yaml): a fixed list of mods, independent of your own
  load order. Used to produce the pre-built Nexus files, one per supported
  setup (ChizFreak alone, ChizFreak + 5e Spells and Expansion Patch).
  Presets keep passives that no scanned mod defines (third-party Pacts that
  ChizFreak lists in advance): the game simply hides an entry whose passive
  does not exist, so they appear, sorted, for players who have those mods.

Load order: this mod must load LAST, after every invocation mod and patch.

Author: Albator & Claude (Anthropic)
Version: 2.2.0
"""

from __future__ import annotations

import argparse
import configparser
import json
import os
import re
import struct
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, scrolledtext
    TK_AVAILABLE = True
except ImportError:  # headless / CLI use
    TK_AVAILABLE = False

# =============================================================================
# CONSTANTS
# =============================================================================

VERSION = "2.2.0"       # version of this tool (GitHub)
# Version of the generated mod (meta.lsx, info.json), as published on Nexus.
# Independent from the tool version: bump it on each new Nexus upload.
MOD_VERSION = "1.0.0"
MOD_NAME = "ABCs of Invocations"
MOD_FOLDER = "ABCs_of_Invocations"
MOD_AUTHOR = "Albator"
MOD_DESCRIPTION = "Warlock invocations sorted alphabetically"
# Fixed UUID: mod managers recognise updates, and the tool excludes its own
# previous builds from its sources.
MOD_UUID = "d5e6f7a8-9012-3456-abcd-ef7890123456"

# BG3 separates PassiveList entries with a COMMA. A semicolon makes the game
# read the whole string as one unknown passive (counter shows -1/-1).
PASSIVE_SEPARATOR = ","

# Vanilla layers in load order (later wins), and vanilla pak folders in the
# order the game mounts them (tie-breaker when two paks carry the same layer).
VANILLA_LAYERS = ["Shared", "SharedDev", "Gustav", "GustavDev", "Honour", "HonourX"]
VANILLA_PAKS = ["Shared", "SharedDev", "Gustav", "GustavDev", "Patch"]
FORBIDDEN_OUTPUT_LAYERS = set(VANILLA_LAYERS)
# Sub-folders of Public/<Layer>/ worth reading in a vanilla dump. Globbing a
# full dump takes minutes; these hold everything the tool needs.
VANILLA_SUBDIRS = ["Lists", "Progressions", "Feats", "Stats/Generated/Data"]

VANILLA_INVOCATION_LISTS = {
    "333fb1b0-9398-4ca8-953e-6c0f9a59bbed": "Warlock invocations L2",
    "8adab8f9-e360-4f79-851b-2c7e050ca23d": "Warlock invocations L5",
    "39efef92-9987-46e2-8c43-54052c1be535": "Warlock invocations L7",
    "a2d72748-0792-4f1e-a798-713a66d648eb": "Warlock invocations L9",
    "ab56f79f-95ec-48e5-bd83-e80ba9afc844": "Warlock invocations L12",
    "be21d8e3-9295-470a-aedc-6468760b48d4": "Warlock invocations L15",
}

# Lists that must never be rebuilt. Metamagic lists belong to Metamagic Merged.
DEFAULT_EXCLUDE_LISTS = {
    "49704931-e47b-4ce6-abc6-dfa7ba640752",  # Metamagic - Sorcerer L2
    "c3506532-36eb-4d18-823e-497a537a9619",  # Metamagic - Metamagic Adept feat
}
DEFAULT_SELECTOR_PATTERNS = [r"invocation"]
# Visual dividers: meaningless once the list is sorted.
DEFAULT_EXCLUDE_PASSIVES = {"CHIZ_Dummy_Invocation"}

# Base-game display names, used when no localization resolves (vanilla .loca
# is not in the dump). Affects SORT POSITION only.
VANILLA_DISPLAY_NAMES = {
    "AgonizingBlast": "Agonising Blast",
    "ArmorOfShadows": "Armour of Shadows",
    "AscendantStep": "Ascendant Step",
    "BeastSpeech": "Beast Speech",
    "BeguilingInfluence": "Beguiling Influence",
    "BookOfAncientSecrets": "Book of Ancient Secrets",
    "ChainsOfCarceri": "Chains of Carceri",
    "DevilsSight": "Devil's Sight",
    "DreadfulWord": "Dreadful Word",
    "EldritchSight": "Eldritch Sight",
    "EldritchSpear": "Eldritch Spear",
    "FiendishVigor": "Fiendish Vigour",
    "GiftOfTheEverLivingOnes": "Gift of the Ever-Living Ones",
    "Lifedrinker": "Lifedrinker",
    "MaskOfManyFaces": "Mask of Many Faces",
    "MasterOfMyriadForms": "Master of Myriad Forms",
    "MinionsOfChaos": "Minions of Chaos",
    "MireTheMind": "Mire the Mind",
    "MistyVisions": "Misty Visions",
    "OneWithShadows": "One with Shadows",
    "OtherworldlyLeap": "Otherworldly Leap",
    "PactOfTheBlade": "Pact of the Blade",
    "PactOfTheChain": "Pact of the Chain",
    "PactOfTheTome": "Pact of the Tome",
    "RepellingBlast": "Repelling Blast",
    "SculptorOfFlesh": "Sculptor of Flesh",
    "ShroudOfShadow": "Shroud of Shadow",
    "SignOfIllOmen": "Sign of Ill Omen",
    "ThiefOfFiveFates": "Thief of Five Fates",
    "ThirstingBlade": "Thirsting Blade",
    "VisionsOfDistantRealms": "Visions of Distant Realms",
    "WhispersOfTheGrave": "Whispers of the Grave",
    "WitchSight": "Witch Sight",
}

# Third-party passives that ChizFreak lists in advance (Pact mods). Their
# defining mods are usually absent from the scan, so names are given here.
KNOWN_THIRD_PARTY_NAMES = {
    "PactOfTheShroud": "Pact of the Shroud",
    "PactOfTheTalisman": "Pact of the Talisman",
    "PactOfTheWarden": "Pact of the Warden",
    "SMRHeart_PactOfTheHeart": "Pact of the Heart",
    "GiftOfTheSpider": "Gift of the Spider",
}

PRESETS_DIR = "presets"
LOAD_ORDER_MODE = "Your load order"
ALL_PRESETS_MODE = "All presets"

LANGUAGES = ["English", "French", "German", "Spanish", "LatinSpanish", "Italian",
             "Polish", "Russian", "Portuguese", "BrazilianPortuguese", "Turkish",
             "Chinese", "ChineseTraditional", "Japanese", "Korean", "Ukrainian"]

# Base-game modules listed as dependencies by many meta.lsx: never in the
# load order, always present.
BASE_MODULE_RE = re.compile(r"^(Gustav|GustavDev|GustavX|Shared|SharedDev|MainUI|ModBrowser|"
                            r"PhotoMode|CrossplayUI|Honour|HonourX|DiceSet_\d+)$")

GUID_RE = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
SELECTOR_RE = re.compile(
    r"(SelectPassives|ReplacePassives)\(\s*(" + GUID_RE + r")\s*,\s*[^,);]*(?:,\s*([^,);]*))?")


# =============================================================================
# PAK READER (LSPK v18, read-only)
# =============================================================================

def _zstd_decompressor():
    """Zstd is optional: Python 3.14+ stdlib, or the 'zstandard' package."""
    try:
        from compression import zstd  # Python 3.14+
        return lambda data, size: zstd.decompress(data)
    except ImportError:
        pass
    try:
        import zstandard
        return lambda data, size: zstandard.ZstdDecompressor().decompress(data, max_output_size=size)
    except ImportError:
        return None


ZSTD = _zstd_decompressor()


class UnsupportedCompression(ValueError):
    pass


def lz4_block(src: bytes) -> bytes:
    """Pure-Python LZ4 block decompressor (enough for pak metadata and files)."""
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        tok = src[i]; i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]; i += 1; lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]; i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8); i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]; i += 1; ml += b
                if b != 255:
                    break
        ml += 4
        start = len(dst) - off
        if off >= ml:
            dst += dst[start:start + ml]
        else:  # overlapping match: repeat the pattern
            chunk = bytes(dst[start:start + off])
            dst += (chunk * (ml // off + 1))[:ml]
    return bytes(dst)


class Pak:
    ENTRY = 272  # FileEntry18: name[256], off32, off16, part, flags, size, usize

    def __init__(self, path: Path):
        self.path = path
        with open(path, "rb") as f:
            hdr = f.read(40)
            if hdr[:4] != b"LSPK":
                raise ValueError("not an LSPK archive")
            self.version = struct.unpack_from("<I", hdr, 4)[0]
            if self.version != 18:
                raise ValueError(f"LSPK v{self.version} not supported")
            off = struct.unpack_from("<Q", hdr, 8)[0]
            f.seek(off)
            nfiles, csize = struct.unpack("<II", f.read(8))
            raw = lz4_block(f.read(csize))
        self.files = {}
        for k in range(nfiles):
            e = raw[k * self.ENTRY:(k + 1) * self.ENTRY]
            name = e[:256].split(b"\0", 1)[0].decode("utf-8", "replace")
            o1, o2, part, flags, sod, usz = struct.unpack_from("<IHBBII", e, 256)
            self.files[name] = (o1 | (o2 << 32), part, flags, sod, usz)

    def read(self, name: str) -> bytes:
        off, part, flags, sod, usz = self.files[name]
        path = self.path if part == 0 else \
            self.path.with_name(f"{self.path.stem}_{part}{self.path.suffix}")
        with open(path, "rb") as f:
            f.seek(off)
            data = f.read(sod)
        method = flags & 0x0F
        if method == 0 or usz == 0:
            return data
        if method == 1:
            return zlib.decompress(data)
        if method == 2:
            return lz4_block(data)
        if method == 3 and ZSTD is not None:
            return ZSTD(data, usz)
        raise UnsupportedCompression("zstd" if method == 3 else f"method {method}")


def read_loca_binary(data: bytes) -> dict:
    """Binary .loca: 'LOCA', count, text offset, then 70-byte entries."""
    if data[:4] != b"LOCA":
        return {}
    n, toff = struct.unpack_from("<II", data, 4)
    out, p, t = {}, 12, toff
    for _ in range(n):
        key = data[p:p + 64].split(b"\0", 1)[0].decode("utf-8", "replace")
        _ver, ln = struct.unpack_from("<HI", data, p + 64)
        p += 70
        out[key] = data[t:t + ln].split(b"\0", 1)[0].decode("utf-8", "replace")
        t += ln
    return out


# =============================================================================
# DATA STRUCTURES
# =============================================================================

@dataclass
class Source:
    """A layer of data: a vanilla dump layer, a mod pak or an unpacked mod."""
    key: str
    rank: int
    kind: str                     # "vanilla", "pak", "dir"
    uuid: str = ""
    folder: str = ""
    root: Path | None = None      # dir / vanilla
    pak: Pak | None = None
    vanilla_files: list = field(default_factory=list)  # [(vpath, Path)]
    dependencies: list = field(default_factory=list)   # [(uuid, name)]

    def files(self):
        """Yields (virtual path, loader) for every relevant file."""
        if self.kind == "pak":
            for name in self.pak.files:
                if is_relevant(name):
                    yield name, (lambda n=name: self.pak.read(n))
        elif self.kind == "vanilla":
            for vpath, p in self.vanilla_files:
                yield vpath, (lambda p=p: p.read_bytes())
        else:
            for p in sorted(self.root.rglob("*")):
                if p.is_file():
                    vpath = p.relative_to(self.root).as_posix()
                    if is_relevant(vpath):
                        yield vpath, (lambda p=p: p.read_bytes())


@dataclass
class ListNode:
    uuid: str
    name: str
    passives: list
    merged_into: str
    source: Source
    order: int
    vpath: str


@dataclass
class PassiveDef:
    name: str
    display_handle: str
    using: str
    source: Source
    order: int


@dataclass
class Config:
    """Optional YAML overrides. Everything has a sensible default."""
    name_overrides: dict = field(default_factory=dict)
    exclude_passives: set = field(default_factory=lambda: set(DEFAULT_EXCLUDE_PASSIVES))
    exclude_lists: set = field(default_factory=lambda: set(DEFAULT_EXCLUDE_LISTS))
    only_lists: set = field(default_factory=set)
    selector_patterns: list = field(default_factory=lambda: list(DEFAULT_SELECTOR_PATTERNS))
    keep_unknown_passives: bool = False
    # Preset only: fixed list of mods (load order), variant label and the
    # sub-folder the build is written to.
    mods: list = field(default_factory=list)
    variant: str = ""
    variant_folder: str = ""

    @property
    def is_preset(self) -> bool:
        return bool(self.mods)

    @classmethod
    def from_yaml(cls, path: Path) -> "Config":
        with open(path, "r", encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        low = lambda xs: {str(x).lower() for x in xs or []}
        mods = []
        for m in d.get("mods") or []:
            if isinstance(m, str):
                mods.append(("", m, ""))
            else:
                mods.append((str(m.get("uuid", "")).lower(), str(m.get("name", "")),
                             str(m.get("folder", ""))))
        return cls(
            mods=mods,
            variant=str(d.get("variant", "")),
            variant_folder=str(d.get("folder", "") or path.stem),
            name_overrides=d.get("name_overrides") or {},
            exclude_passives=set(d.get("exclude_passives") or []) | DEFAULT_EXCLUDE_PASSIVES,
            exclude_lists=low(d.get("exclude_lists")) | DEFAULT_EXCLUDE_LISTS,
            only_lists=low(d.get("only_lists")),
            selector_patterns=d.get("selector_patterns") or list(DEFAULT_SELECTOR_PATTERNS),
            # Presets keep unknown passives by default (see module docstring)
            keep_unknown_passives=bool(d.get("keep_unknown_passives", bool(mods))),
        )


@dataclass
class RunOptions:
    vanilla_dir: Path | None
    paks_dir: Path | None
    load_order: Path | None
    output_dir: Path
    unpacked_dir: Path | None = None
    language: str = "English"
    reverse: bool = False  # diagnostic mode


# =============================================================================
# HELPERS
# =============================================================================

def is_relevant(vpath: str) -> bool:
    low = vpath.lower()
    name = low.rsplit("/", 1)[-1]
    if name in ("passivelists.lsx", "passivelists.lsf", "progressions.lsx",
                "progressions.lsf", "feats.lsx", "feats.lsf", "meta.lsx"):
        return True
    if "/stats/" in "/" + low and name.endswith(".txt"):
        return True
    if "/localization/" in "/" + low and (name.endswith(".xml") or name.endswith(".loca")):
        return True
    return False


def attrs_of(node) -> dict:
    return {a.get("id"): a.get("value", "") for a in node.findall("attribute")}


def split_passives(raw: str) -> list:
    # Tolerant on read (some files use ';'), strict on write (',').
    return [p.strip() for p in re.split(r"[,;]", raw or "") if p.strip()]


def version64(version: str) -> int:
    parts = [int(x) for x in (version.split(".") + ["0"] * 4)[:4]]
    return (parts[0] << 55) + (parts[1] << 47) + (parts[2] << 31) + parts[3]


def sort_key(name: str) -> str:
    n = unicodedata.normalize("NFKD", name.casefold())
    return n.encode("ascii", "ignore").decode("ascii")


def is_text_xml(data: bytes) -> bool:
    return data.lstrip(b"\xef\xbb\xbf \t\r\n")[:1] == b"<"


def bg3_appdata() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    return Path(base) / "Larian Studios" / "Baldur's Gate 3" if base else None


def default_modsettings() -> Path | None:
    b = bg3_appdata()
    p = b / "PlayerProfiles" / "Public" / "modsettings.lsx" if b else None
    return p if p and p.exists() else None


def default_paks_dir() -> Path | None:
    b = bg3_appdata()
    p = b / "Mods" if b else None
    return p if p and p.exists() else None


def parse_meta(data: bytes):
    """Returns (uuid, name, folder, dependencies) from meta.lsx bytes."""
    root = ET.fromstring(data)
    info, deps = {}, []
    for n in root.iter("node"):
        if n.get("id") == "ModuleInfo":
            info = attrs_of(n)
        elif n.get("id") == "ModuleShortDesc":
            a = attrs_of(n)
            deps.append((a.get("UUID", "").lower(), a.get("Name", "")))
    return (info.get("UUID", "").lower(), info.get("Name", ""),
            info.get("Folder", ""), deps)


# =============================================================================
# LOAD ORDER
# =============================================================================

def read_load_order(path: Path, log) -> list:
    """Active mods in load order: [(uuid, name, folder)]."""
    if path.suffix.lower() == ".tsv":
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        header = [h.strip() for h in lines[0].split("\t")] if lines else []
        col = {h: i for i, h in enumerate(header)}
        rows = []
        for line in lines[1:]:
            cells = line.split("\t")
            if "Name" not in col or len(cells) <= col["Name"]:
                continue
            fname = cells[col["FileName"]].strip() if "FileName" in col and len(cells) > col["FileName"] else ""
            m = re.search(GUID_RE, fname)
            rows.append((m.group(0).lower() if m else "", cells[col["Name"]].strip(),
                         Path(fname).stem if fname else ""))
        log(f"[ORDER] {len(rows)} mods read from TSV")
        return rows
    root = ET.parse(path).getroot()
    rows = []
    for n in root.iter("node"):
        if n.get("id") == "Mods":
            for m in n.iter("node"):
                if m.get("id") == "ModuleShortDesc":
                    a = attrs_of(m)
                    rows.append((a.get("UUID", "").lower(), a.get("Name", ""), a.get("Folder", "")))
            break
    rows = [r for r in rows if r[2] not in ("GustavDev", "GustavX", "Gustav")]
    log(f"[ORDER] {len(rows)} active mods read from {path.name}")
    return rows


# =============================================================================
# CORE
# =============================================================================

class InvocationSorter:
    def __init__(self, config: Config, log=print):
        self.config = config
        self.log = log
        self.sources: list = []
        self.nodes: list = []
        self.passive_defs: dict = {}
        self.loca: dict = {}
        self.loca_en: dict = {}
        self.selector_refs: dict = {}      # list uuid -> {(selector id, source key)}
        self.warnings: list = []
        self.missing_mods: list = []
        self.unresolved: set = set()
        self.unknown_dropped: dict = {}
        self.provenance: dict = {}
        self.target_reasons: dict = {}
        self.active_uuids: set | None = None
        self.own_position: int | None = None
        self.unknown_kept: dict = {}       # list uuid -> [passive] (presets)
        self.requirements: dict = {}       # preset: mod key -> [dependency names]
        self.file_owner: dict = {}         # vpath -> source key (last wins)
        self.unreadable_files: dict = {}   # source key -> {vpath (reason)}

    def warn(self, msg: str):
        self.warnings.append(msg)
        self.log(f"[WARN] {msg}")

    # ------------------------------------------------------------- vanilla
    def discover_vanilla(self, vanilla_dir: Path):
        """
        Only paths shaped .../Public/<Layer>/... reflect what the game loads;
        Multitool dumps also hold non-virtual copies that must be ignored.
        Public folders are searched two levels deep at most, and only the
        sub-folders the tool needs are read.
        """
        publics = []
        for cand in [vanilla_dir] + [d for d in sorted(vanilla_dir.iterdir()) if d.is_dir()]:
            for p in [cand / "Public"] + ([d / "Public" for d in sorted(cand.iterdir())
                                           if d.is_dir()] if cand != vanilla_dir else []):
                if p.is_dir() and p not in publics:
                    publics.append(p)
        layers = {}
        for pub in publics:
            pak_name = pub.relative_to(vanilla_dir).parts[0] if pub != vanilla_dir / "Public" else ""
            for layer_dir in sorted(pub.iterdir()):
                if not layer_dir.is_dir():
                    continue
                files = []
                for sub in VANILLA_SUBDIRS:
                    d = layer_dir / sub
                    if d.is_dir():
                        for f in sorted(d.iterdir()):
                            if f.is_file():
                                vpath = f"Public/{layer_dir.name}/{sub}/{f.name}"
                                if is_relevant(vpath):
                                    files.append((vpath, f))
                if files:
                    layers.setdefault(layer_dir.name, []).append((pak_name, files))
        known = [l for l in VANILLA_LAYERS if l in layers]
        unknown = sorted(l for l in layers if l not in VANILLA_LAYERS)
        for l in unknown:
            self.warn(f"Unknown vanilla layer '{l}', ranked after {VANILLA_LAYERS[-1]}")
        pak_rank = lambda name: VANILLA_PAKS.index(name) if name in VANILLA_PAKS else len(VANILLA_PAKS)
        rank = -10000
        for layer in known + unknown:
            for pak_name, files in sorted(layers[layer], key=lambda x: pak_rank(x[0])):
                self.sources.append(Source(key=f"vanilla:{layer}", rank=rank, kind="vanilla",
                                           folder=layer, vanilla_files=files))
                rank += 1
        self.log(f"[VANILLA] layers: {', '.join(known + unknown) or 'none found'}")

    # ---------------------------------------------------------------- mods
    def discover_mods(self, load_order: list | None, paks_dir: Path | None,
                      unpacked_dir: Path | None):
        # Index paks by their meta folder (from the file list, no decompression)
        by_folder = {}
        unreadable = []
        if paks_dir:
            for f in sorted(paks_dir.glob("*.pak")):
                if re.search(r"_\d+\.pak$", f.name):  # extra parts of a multi-part pak
                    continue
                try:
                    pak = Pak(f)
                except (ValueError, OSError, struct.error, IndexError) as e:
                    unreadable.append(f"{f.name} ({e})")
                    continue
                for name in pak.files:
                    m = re.match(r"Mods/([^/]+)/meta\.lsx$", name)
                    if m:
                        by_folder.setdefault(m.group(1), []).append(pak)
            self.log(f"[PAKS] {sum(len(v) for v in by_folder.values())} pak(s) indexed"
                     + (f", {len(unreadable)} unreadable" if unreadable else ""))
        # Index unpacked mods (fallback) by meta UUID and folder
        unpacked = {}
        if unpacked_dir:
            for meta in unpacked_dir.glob("*/Mods/*/meta.lsx"):
                try:
                    uuid, name, folder, deps = parse_meta(meta.read_bytes())
                except ET.ParseError:
                    continue
                entry = (meta.parent.parent.parent, uuid, name, folder, deps)
                unpacked[uuid] = entry
                unpacked.setdefault(folder, entry)

        meta_index = {}

        def lookup_meta(uuid, name):
            """Slow path (preset written with a name only): read every meta."""
            if not meta_index:
                for fo, paks in by_folder.items():
                    for pak in paks:
                        try:
                            u, n, f2, _d = parse_meta(pak.read(f"Mods/{fo}/meta.lsx"))
                        except (ET.ParseError, ValueError, KeyError):
                            continue
                        meta_index.setdefault(u, (u, n, f2))
                        meta_index.setdefault(n.lower(), (u, n, f2))
            return meta_index.get(uuid) or meta_index.get(name.lower())

        def pak_for(uuid, folder):
            cands = by_folder.get(folder, [])
            unreadable_meta = []
            for pak in cands:
                try:
                    if parse_meta(pak.read(f"Mods/{folder}/meta.lsx"))[0] == uuid:
                        return pak
                except (ET.ParseError, ValueError, KeyError):
                    unreadable_meta.append(pak)
            # Folder matches but meta cannot be read (zstd): trust the folder
            # when it is unambiguous.
            if len(cands) == 1 and (not uuid or unreadable_meta):
                return cands[0]
            return None

        if load_order is None:
            self.warn("No load order: every pak/unpacked mod found is read, in "
                      "alphabetical order. Inactive mods will inject phantom entries.")
            load_order = []
            for folder in sorted(by_folder):
                pak = by_folder[folder][-1]
                try:
                    u, n, fo, _d = parse_meta(pak.read(f"Mods/{folder}/meta.lsx"))
                    load_order.append((u, n, fo))
                except (ET.ParseError, ValueError, KeyError):
                    continue
            for uuid, (_r, u, n, fo, _d) in sorted(unpacked.items()):
                if uuid == u and all(x[0] != u for x in load_order):
                    load_order.append((u, n, fo))
        else:
            self.active_uuids = {u for u, _n, _f in load_order}

        for i, (uuid, name, folder) in enumerate(load_order):
            if not folder and (uuid or name):
                hit = lookup_meta(uuid, name)
                if hit:
                    uuid, name, folder = hit[0], name or hit[1], hit[2]
            if uuid == MOD_UUID:
                self.own_position = i
                continue  # never read our own previous build
            pak = pak_for(uuid, folder)
            src = None
            if pak is not None:
                try:
                    u, n, fo, deps = parse_meta(pak.read(f"Mods/{folder}/meta.lsx"))
                except (ET.ParseError, ValueError, KeyError):
                    u, n, fo, deps = uuid, name, folder, []
                src = Source(key=name or n, rank=i, kind="pak", uuid=uuid or u,
                             folder=folder or fo, pak=pak, dependencies=deps)
                # LSF data cannot be parsed: prefer an unpacked copy if any
                if any(k.lower().endswith((".lsf",)) and is_relevant(k) for k in pak.files):
                    alt = unpacked.get(uuid) or unpacked.get(folder)
                    if alt:
                        src = Source(key=name, rank=i, kind="dir", uuid=uuid, folder=folder,
                                     root=alt[0], dependencies=alt[4])
                    else:
                        self.warn(f"'{name}' stores lists/progressions as binary LSF: "
                                  f"unpack it with Multitool and give the unpacked folder")
            else:
                alt = unpacked.get(uuid) or unpacked.get(folder) or unpacked.get(name)
                if alt:
                    src = Source(key=name, rank=i, kind="dir", uuid=uuid, folder=folder,
                                 root=alt[0], dependencies=alt[4])
            if src:
                self.sources.append(src)
            else:
                self.missing_mods.append(name or folder or uuid)
        if self.missing_mods:
            self.warn(f"{len(self.missing_mods)} active mod(s) not readable (see report). "
                      f"If one of them adds invocations, its entries stay unsorted.")
        for u in unreadable:
            self.log(f"  [INFO] unreadable pak: {u}")
        self.log(f"[MODS] {sum(1 for s in self.sources if s.kind != 'vanilla')} active mod(s) read")

    # ---------------------------------------------------------------- scan
    def scan(self, language: str):
        for src in sorted(self.sources, key=lambda s: s.rank):
            for vpath, load in src.files():
                self._scan_file(src, vpath, load, language)
        for key, files in self.unreadable_files.items():
            lists = [f for f in files if "passivelists" in f.lower() or "progressions" in f.lower()]
            hint = ("pip install zstandard (or Python 3.14+), or give an unpacked copy"
                    if any("zstd" in f for f in files) else "give an unpacked copy")
            msg = f"'{key}': {len(files)} file(s) not readable ({hint})"
            if lists:
                self.warn(msg + f", including {', '.join(sorted(lists))}")
            else:
                self.log(f"  [INFO] {msg}, no list or progression among them")
        self.log(f"[SCAN] {len(self.nodes)} PassiveList nodes, "
                 f"{len(self.passive_defs)} passives, "
                 f"{len(self.loca) or len(self.loca_en)} loca entries, "
                 f"{len(self.selector_refs)} lists referenced by selectors")

    def _scan_file(self, src: Source, vpath: str, load, language: str):
        low = vpath.lower()
        name = low.rsplit("/", 1)[-1]
        try:
            if name == "passivelists.lsx":
                self._parse_passivelists(load(), vpath, src)
            elif name in ("progressions.lsx", "feats.lsx"):
                self._parse_selectors(load(), src)
            elif name.endswith(".txt") and "/stats/" in "/" + low:
                self._parse_stats(load(), src)
            elif "/localization/" in "/" + low and name.endswith((".xml", ".loca")):
                self._parse_loca(load(), vpath, language)
        except UnsupportedCompression as e:
            self.unreadable_files.setdefault(src.key, set()).add(f"{vpath} ({e})")
        except (ValueError, OSError, struct.error, IndexError, zlib.error) as e:
            self.warn(f"{src.key}: cannot read {vpath}: {e}")

    def _parse_passivelists(self, data: bytes, vpath: str, src: Source):
        if not is_text_xml(data):
            self.warn(f"{src.key}: {vpath} is binary LSF and is ignored")
            return
        try:
            root = ET.fromstring(data)
        except ET.ParseError as e:
            self.warn(f"{src.key}: parse error in {vpath}: {e}")
            return
        # Same virtual path = the earlier file is replaced as a whole.
        previous = self.file_owner.get(vpath)
        if previous is not None:
            before = len(self.nodes)
            self.nodes = [n for n in self.nodes if n.vpath != vpath]
            dropped = before - len(self.nodes)
            if previous.startswith("vanilla:") and src.kind != "vanilla":
                self.warn(f"'{src.key}' replaces the vanilla file {vpath} ({dropped} "
                          f"vanilla lists dropped): Resilient and similar feats may break")
        self.file_owner[vpath] = src.key
        for i, node in enumerate(root.iter("node")):
            if node.get("id") != "PassiveList":
                continue
            a = attrs_of(node)
            uuid = a.get("UUID", "").lower()
            if uuid:
                self.nodes.append(ListNode(
                    uuid=uuid, name=a.get("Name", "") or a.get("Comment", ""),
                    passives=split_passives(a.get("Passives", "")),
                    merged_into=a.get("MergedInto", "").lower(),
                    source=src, order=i, vpath=vpath))

    def _parse_selectors(self, data: bytes, src: Source):
        if not is_text_xml(data):
            return
        for m in SELECTOR_RE.finditer(data.decode("utf-8", "replace")):
            self.selector_refs.setdefault(m.group(2).lower(), set()).add(
                ((m.group(3) or "").strip(), src.key))

    def _parse_stats(self, data: bytes, src: Source):
        raw = data.decode("utf-8-sig", "replace").replace("\r", "")
        if 'type "PassiveData"' not in raw:
            return
        for i, block in enumerate(re.split(r"\n(?=new entry )", raw)):
            m = re.match(r'new entry "([^"]+)"', block)
            if not m or 'type "PassiveData"' not in block:
                continue
            dn = re.search(r'data "DisplayName" "([^";]+)', block)  # ';N' is a version
            us = re.search(r'using "([^"]+)"', block)
            self.passive_defs.setdefault(m.group(1), []).append(PassiveDef(
                m.group(1), dn.group(1) if dn else "", us.group(1) if us else "", src, i))

    def _parse_loca(self, data: bytes, vpath: str, language: str):
        parts = [p.lower() for p in vpath.split("/")]
        try:
            lang = parts[parts.index("localization") + 1]
        except (ValueError, IndexError):
            return
        targets = ([self.loca] if lang == language.lower() else []) + \
                  ([self.loca_en] if lang == "english" else [])
        if not targets:
            return
        entries = {}
        if data[:4] == b"LOCA":
            entries = read_loca_binary(data)
        elif is_text_xml(data):
            try:
                root = ET.fromstring(data)
            except ET.ParseError:
                return
            entries = {c.get("contentuid"): (c.text or "").strip()
                       for c in root.iter("content") if c.get("contentuid")}
        for t in targets:
            t.update(entries)

    # ------------------------------------------------------------- resolve
    def effective_lists(self) -> dict:
        eff = {}
        for n in sorted(self.nodes, key=lambda n: (n.source.rank, n.order)):
            eff[n.uuid] = n
        return eff

    def passive_known(self, p: str) -> bool:
        return p in self.passive_defs or p in VANILLA_DISPLAY_NAMES

    def display_name(self, passive: str) -> str:
        if passive in self.config.name_overrides:
            return self.config.name_overrides[passive]
        text = self._resolve_display(passive, None, set())
        if text:
            return text
        if passive in VANILLA_DISPLAY_NAMES:
            return VANILLA_DISPLAY_NAMES[passive]
        if passive in KNOWN_THIRD_PARTY_NAMES:
            return KNOWN_THIRD_PARTY_NAMES[passive]
        self.unresolved.add(passive)
        name = re.sub(r"^[A-Z]{2,5}_|^SMRHeart_", "", passive)
        return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ")

    def _resolve_display(self, name: str, below, seen: set) -> str:
        """
        Walks Stats definitions from the highest-ranked down. Without its own
        DisplayName, a definition inherits through 'using': same name means
        self-inheritance (continue below), another name jumps to that entry.
        """
        defs = sorted(self.passive_defs.get(name, []),
                      key=lambda d: (d.source.rank, d.order), reverse=True)
        if below is not None:
            defs = [d for d in defs if (d.source.rank, d.order) < below]
        for d in defs:
            if d.display_handle:
                return self.loca.get(d.display_handle) or self.loca_en.get(d.display_handle) or ""
            if d.using:
                nxt_below = (d.source.rank, d.order) if d.using == name else None
                key = (d.using, nxt_below)
                if key in seen:
                    return ""
                seen.add(key)
                return self._resolve_display(d.using, nxt_below, seen)
        return ""

    # --------------------------------------------------------------- build
    def select_targets(self, eff: dict) -> set:
        contributions = {u for u, n in eff.items() if n.merged_into}
        patterns = [re.compile(p, re.I) for p in self.config.selector_patterns]
        candidates = {}
        for uuid, refs in self.selector_refs.items():
            hits = sorted({s for s, _k in refs if any(p.search(s) for p in patterns)})
            if hits:
                candidates[uuid] = f"selector {', '.join(hits)}"
        for uuid in VANILLA_INVOCATION_LISTS:
            candidates.setdefault(uuid, "known vanilla invocation list")
        if not self.selector_refs:
            for uuid, n in eff.items():
                if "invocation" in n.name.lower() and not n.merged_into:
                    candidates.setdefault(uuid, "named like an invocation list (no selector data)")
        else:
            for uuid, n in eff.items():
                if ("invocation" in n.name.lower() and not n.merged_into
                        and uuid not in candidates and n.passives):
                    self.log(f"  [SKIP] Not shown by any selector: {n.name} ({uuid[:8]})")

        targets = set()
        for uuid, reason in sorted(candidates.items()):
            node = eff.get(uuid)
            label = node.name if node else VANILLA_INVOCATION_LISTS.get(uuid, uuid)
            if uuid in self.config.exclude_lists:
                self.log(f"  [SKIP] Excluded list: {label} ({uuid[:8]})")
            elif self.config.only_lists and uuid not in self.config.only_lists:
                continue
            elif uuid in contributions:
                self.log(f"  [SKIP] Contribution source, blocked only: {label} ({uuid[:8]})")
            elif node is None:
                self.warn(f"Base content unknown for '{label}' ({uuid[:8]}): give the "
                          f"vanilla dump (Game Files Unpacked, LSX)")
            elif not node.passives and not any(c.merged_into == uuid for c in eff.values()):
                self.log(f"  [SKIP] Empty list: {label} ({uuid[:8]})")
            else:
                targets.add(uuid)
                self.target_reasons[uuid] = reason
        return targets

    def build(self) -> dict:
        eff = self.effective_lists()
        targets = self.select_targets(eff)
        contribs_by_target = {}
        for n in sorted(eff.values(), key=lambda n: (n.source.rank, n.order)):
            if n.merged_into:
                contribs_by_target.setdefault(n.merged_into, []).append(n)
        result = {}
        for uuid in targets:
            base = eff[uuid]
            merged, seen = [], set()
            for owner, plist in [(base.source.key, base.passives)] + \
                                [(c.source.key, c.passives) for c in contribs_by_target.get(uuid, [])]:
                for p in plist:
                    if p not in seen:
                        merged.append(p)
                        seen.add(p)
                        self.provenance[(uuid, p)] = owner
            kept = []
            for p in merged:
                if p in self.config.exclude_passives:
                    continue
                known = self.passive_known(p) or (base.source.kind == "vanilla" and p in base.passives)
                if not known:
                    if not self.config.keep_unknown_passives:
                        self.unknown_dropped.setdefault(uuid, []).append(p)
                        continue
                    self.unknown_kept.setdefault(uuid, []).append(p)
                kept.append(p)
            kept.sort(key=lambda p: sort_key(self.display_name(p)))
            result[uuid] = (base.name or VANILLA_INVOCATION_LISTS.get(uuid, uuid), kept,
                            contribs_by_target.get(uuid, []))
        return result

    def post_checks(self, result: dict):
        contributors = {c.source.key: c.source for _n, _p, cs in result.values() for c in cs}
        if self.config.is_preset:
            # Not a load-order problem here: these become the Nexus
            # requirements of this pre-built file.
            for s in sorted(self.sources, key=lambda s: s.rank):
                if s.kind == "vanilla":
                    continue
                deps = [n or u for u, n in s.dependencies if u and not BASE_MODULE_RE.match(n or "")]
                self.requirements[s.key] = deps
        elif self.active_uuids is not None:
            for s in contributors.values():
                absent = [n or u for u, n in s.dependencies
                          if u and u not in self.active_uuids and not BASE_MODULE_RE.match(n or "")]
                if absent:
                    self.warn(f"'{s.key}' depends on {', '.join(absent)}, not in the load "
                              f"order: its invocations may not work")
        if self.own_position is not None:
            late = [c.key for c in contributors.values() if c.rank > self.own_position]
            if late:
                self.warn(f"{MOD_NAME} loads before {', '.join(late)}: move it to the bottom")
            self.log(f"[INFO] A previous {MOD_NAME} build is active at position "
                     f"{self.own_position}: replace its pak with this one")
        # Other selectors using the target lists (e.g. Eldritch Adept feats)
        for uuid in result:
            others = sorted({k for s, k in self.selector_refs.get(uuid, set())
                             if not any(re.search(p, s, re.I) for p in self.config.selector_patterns)})
            if others:
                self.log(f"  [INFO] {result[uuid][0]} is also offered by: {', '.join(others)}")

    # ---------------------------------------------------------------- emit
    def render_lists(self, result: dict, reverse: bool) -> str:
        L = ['<?xml version="1.0" encoding="UTF-8"?>', "<save>",
             '    <version major="4" minor="8" revision="0" build="500"/>',
             '    <region id="PassiveLists">', '        <node id="root">', "            <children>"]
        for uuid, (name, passives, _c) in sorted(result.items(), key=lambda kv: kv[1][0]):
            order = list(reversed(passives)) if reverse else passives
            L += ['                <node id="PassiveList">',
                  f'                    <attribute id="Name" type="FixedString" value="{name} (sorted)"/>',
                  f'                    <attribute id="Passives" type="LSString" value="{PASSIVE_SEPARATOR.join(order)}"/>',
                  f'                    <attribute id="UUID" type="guid" value="{uuid}"/>',
                  "                </node>"]
        blocked = {c.uuid: c for _u, (_n, _p, cs) in result.items() for c in cs if c.uuid not in result}
        for cuuid, c in sorted(blocked.items(), key=lambda kv: kv[1].name):
            L += ['                <node id="PassiveList">',
                  f'                    <attribute id="Name" type="FixedString" value="BLOCKED - {c.name}"/>',
                  '                    <attribute id="Passives" type="LSString" value=""/>',
                  f'                    <attribute id="UUID" type="guid" value="{cuuid}"/>',
                  "                </node>"]
        L += ["            </children>", "        </node>", "    </region>", "</save>"]
        return "\n".join(L)

    def render_meta(self) -> str:
        v = version64(MOD_VERSION)
        return f'''<?xml version="1.0" encoding="UTF-8"?>
<save>
    <version major="4" minor="0" revision="9" build="322"/>
    <region id="Config">
        <node id="root">
            <children>
                <node id="Dependencies"/>
                <node id="ModuleInfo">
                    <attribute id="Author" type="LSString" value="{MOD_AUTHOR}"/>
                    <attribute id="CharacterCreationLevelName" type="FixedString" value=""/>
                    <attribute id="Description" type="LSString" value="{self.description()}"/>
                    <attribute id="Folder" type="LSString" value="{MOD_FOLDER}"/>
                    <attribute id="GMTemplate" type="FixedString" value=""/>
                    <attribute id="LobbyLevelName" type="FixedString" value=""/>
                    <attribute id="MD5" type="LSString" value=""/>
                    <attribute id="MainMenuBackgroundVideo" type="FixedString" value=""/>
                    <attribute id="MenuLevelName" type="FixedString" value=""/>
                    <attribute id="Name" type="LSString" value="{MOD_NAME}"/>
                    <attribute id="NumPlayers" type="uint8" value="4"/>
                    <attribute id="PhotoBooth" type="FixedString" value=""/>
                    <attribute id="StartupLevelName" type="FixedString" value=""/>
                    <attribute id="Tags" type="LSString" value=""/>
                    <attribute id="Type" type="FixedString" value="Add-on"/>
                    <attribute id="UUID" type="FixedString" value="{MOD_UUID}"/>
                    <attribute id="Version64" type="int64" value="{v}"/>
                    <children>
                        <node id="PublishVersion">
                            <attribute id="Version64" type="int64" value="{v}"/>
                        </node>
                        <node id="Scripts"/>
                        <node id="TargetModes">
                            <children>
                                <node id="Target">
                                    <attribute id="Object" type="FixedString" value="Story"/>
                                </node>
                            </children>
                        </node>
                    </children>
                </node>
            </children>
        </node>
    </region>
</save>'''

    def description(self) -> str:
        if self.config.variant:
            return f"{MOD_DESCRIPTION} ({self.config.variant})"
        return MOD_DESCRIPTION

    def render_info(self) -> str:
        return json.dumps({"Mods": [{
            "Author": MOD_AUTHOR, "Name": MOD_NAME, "Folder": MOD_FOLDER,
            "Version": MOD_VERSION + ".0", "Description": self.description(),
            "UUID": MOD_UUID, "Group": MOD_UUID,
            "Created": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        }]}, indent=2)

    def render_report(self, result: dict, reverse: bool) -> str:
        L = [f"# {MOD_NAME} {MOD_VERSION} - Report",
             f"Generated: {datetime.now():%Y-%m-%d %H:%M:%S} by the tool v{VERSION}",
             f"Build: {'preset ' + repr(self.config.variant or self.config.variant_folder) if self.config.is_preset else 'your load order'}",
             ""]
        if self.config.is_preset:
            L += ["## Mods in this preset (load order) and their requirements"]
            for key, deps in self.requirements.items():
                L.append(f"  - {key}" + (f"  (requires: {', '.join(deps)})" if deps else ""))
            L.append("")
        if reverse:
            L += ["**DIAGNOSTIC BUILD: lists are written in REVERSE order. Do not publish.**",
                  "An entry that does not follow the reversed order in game is placed by",
                  "something other than this list.", ""]
        for uuid, (name, passives, contribs) in sorted(result.items(), key=lambda kv: kv[1][0]):
            L.append(f"## {name} ({uuid})")
            L.append(f"{len(passives)} invocations, {len(contribs)} contribution(s) absorbed, "
                     f"target because: {self.target_reasons.get(uuid, '?')}")
            for p in passives:
                flag = "  [?]" if p in self.unresolved else ""
                L.append(f"  - {self.display_name(p)}  ({p})  <- {self.provenance.get((uuid, p), '?')}{flag}")
            if self.unknown_dropped.get(uuid):
                L.append(f"  Dropped, defined in no active mod: {', '.join(self.unknown_dropped[uuid])}")
            if self.unknown_kept.get(uuid):
                L.append(f"  Kept, defined in no scanned mod (shown in game only when their mod is "
                         f"installed): {', '.join(self.unknown_kept[uuid])}")
            L.append("")
        contributors = sorted({c.source.key for _n, _p, cs in result.values() for c in cs})
        L += ["## Mods whose invocations are absorbed"] + [f"  - {k}" for k in contributors] + [""]
        if self.unresolved:
            L += ["## Guessed display names ([?] above)",
                  "Add to 'name_overrides' in the YAML if a sort position is wrong:"]
            L += [f'  {p}: "{self.display_name(p)}"' for p in sorted(self.unresolved)] + [""]
        if self.missing_mods:
            L += ["## Active mods not read (no pak or unpacked copy found)"]
            L += [f"  - {m}" for m in self.missing_mods] + [""]
        if self.warnings:
            L += ["## Warnings"] + [f"  - {w}" for w in self.warnings] + [""]
        L += ["## In-game checks",
              "  - Warlock L1, L2, L5: lists fully alphabetical, counts match this report",
              "  - Resilient still offers its ability choice (vanilla lists intact)"]
        return "\n".join(L)

    # ------------------------------------------------------------ validate
    def validate(self, lists_xml: str, out_lists_path: Path, result: dict) -> list:
        errors = []
        try:
            root = ET.fromstring(lists_xml)
        except ET.ParseError as e:
            return [f"Generated XML does not parse: {e}"]
        seen = {}
        for n in root.iter("node"):
            if n.get("id") != "PassiveList":
                continue
            a = attrs_of(n)
            seen[a.get("UUID", "")] = seen.get(a.get("UUID", ""), 0) + 1
            if ";" in a.get("Passives", ""):
                errors.append(f"Semicolon in Passives of {a.get('Name')}")
        dupes = [u for u, k in seen.items() if k > 1]
        if dupes:
            errors.append(f"Duplicate UUID nodes: {dupes}")
        errors += [f"Target list is empty: {n}" for n, p, _c in result.values() if not p]
        layer = out_lists_path.parent.parent.name
        if layer in FORBIDDEN_OUTPUT_LAYERS:
            errors.append(f"Output under vanilla path Public/{layer}: forbidden")
        if layer != MOD_FOLDER:
            errors.append(f"Output folder '{layer}' does not match meta Folder '{MOD_FOLDER}'")
        return errors

    # ----------------------------------------------------------------- run
    def run(self, opts: RunOptions) -> bool:
        load_order = None
        if self.config.is_preset:
            load_order = list(self.config.mods)
            self.log(f"[PRESET] {self.config.variant or self.config.variant_folder}: "
                     f"{len(load_order)} mod(s), your own load order is ignored")
        elif opts.load_order:
            try:
                load_order = read_load_order(opts.load_order, self.log)
            except (ET.ParseError, OSError, KeyError, IndexError) as e:
                self.log(f"[ERROR] Cannot read load order {opts.load_order}: {e}")
                return False
        if opts.vanilla_dir:
            self.discover_vanilla(opts.vanilla_dir)
        else:
            self.warn("No vanilla folder: vanilla invocation lists cannot be rebuilt")
        if opts.paks_dir or opts.unpacked_dir:
            self.discover_mods(load_order, opts.paks_dir, opts.unpacked_dir)
        if self.config.is_preset and self.missing_mods:
            self.log(f"[ERROR] Preset mod(s) not found: {', '.join(self.missing_mods)}")
            return False
        self.scan(opts.language)
        if opts.language != "English" and not self.loca:
            self.warn(f"No {opts.language} localization found: English names used")

        result = self.build()
        if not result:
            self.log("[ERROR] No invocation list to sort.")
            return False
        self.post_checks(result)

        self.log("")
        for uuid, (name, passives, contribs) in sorted(result.items(), key=lambda kv: kv[1][0]):
            dropped = len(self.unknown_dropped.get(uuid, []))
            kept = len(self.unknown_kept.get(uuid, []))
            self.log(f"[SORT] {name}: {len(passives)} invocations, {len(contribs)} contribution(s)"
                     + (f", {dropped} undefined dropped" if dropped else "")
                     + (f", {kept} third-party kept" if kept else ""))
        if self.unresolved:
            self.log(f"[INFO] {len(self.unresolved)} display name(s) guessed, see report")

        base_out = opts.output_dir / self.config.variant_folder if self.config.is_preset \
            else opts.output_dir
        mod_root = base_out / MOD_FOLDER
        lists_dir = mod_root / "Public" / MOD_FOLDER / "Lists"
        lists_xml = self.render_lists(result, opts.reverse)
        errors = self.validate(lists_xml, lists_dir / "PassiveLists.lsx", result)
        if errors:
            for e in errors:
                self.log(f"[ERROR] {e}")
            self.log("[ERROR] Output not written.")
            return False

        (mod_root / "Mods" / MOD_FOLDER).mkdir(parents=True, exist_ok=True)
        lists_dir.mkdir(parents=True, exist_ok=True)
        stale = mod_root / "Public" / "SharedDev" / "Lists" / "PassiveLists.lsx"
        if stale.exists():
            try:
                stale.unlink()
                self.log(f"[CLEAN] Removed stale {stale}")
            except OSError:
                self.warn(f"Delete {stale} by hand before packing: it breaks Resilient")
        (lists_dir / "PassiveLists.lsx").write_text(lists_xml, encoding="utf-8")
        (mod_root / "Mods" / MOD_FOLDER / "meta.lsx").write_text(self.render_meta(), encoding="utf-8")
        (mod_root / "info.json").write_text(self.render_info(), encoding="utf-8")
        (mod_root / "REPORT.md").write_text(self.render_report(result, opts.reverse), encoding="utf-8")
        self.log("")
        if opts.reverse:
            self.log("[DIAG] REVERSE build: testing only, do not publish.")
        self.log(f"[DONE] {mod_root}")
        self.log("Pack it, load it LAST, then check Resilient in game.")
        return True


# =============================================================================
# SETTINGS (.ini)
# =============================================================================

class Settings:
    FILE = "abcs_of_invocations.ini"

    def __init__(self):
        self.cp = configparser.ConfigParser()
        self.path = None
        for p in self._candidates():
            if p.exists():
                try:
                    self.cp.read(p, encoding="utf-8")
                    self.path = p
                    break
                except configparser.Error:
                    pass
        self.path = self.path or self._candidates()[0]
        if not self.cp.has_section("paths"):
            self.cp.add_section("paths")

    def _candidates(self):
        return [Path(__file__).resolve().parent / self.FILE, Path.home() / self.FILE]

    def get(self, key, default=""):
        v = self.cp.get("paths", key, fallback="")
        return v if v else default

    def save(self, values: dict) -> bool:
        for k, v in values.items():
            self.cp.set("paths", k, str(v))
        for p in [self.path] + [c for c in self._candidates() if c != self.path]:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                with open(p, "w", encoding="utf-8") as f:
                    self.cp.write(f)
                self.path = p
                return True
            except OSError:
                continue
        return False


def preset_dir() -> Path:
    return Path(__file__).resolve().parent / PRESETS_DIR


def list_presets() -> dict:
    """Preset name (file stem) -> path, from presets/*.yaml next to the script."""
    d = preset_dir()
    return {p.stem: p for p in sorted(d.glob("*.y*ml"))} if d.is_dir() else {}


def resolve_preset(value: str) -> Path | None:
    p = Path(value)
    if p.suffix.lower() in (".yaml", ".yml") and p.exists():
        return p
    return list_presets().get(value)


def load_config(yaml_path: str, log) -> Config | None:
    if not yaml_path:
        return Config()
    if not YAML_AVAILABLE:
        log("[ERROR] PyYAML missing: pip install pyyaml")
        return None
    try:
        return Config.from_yaml(Path(yaml_path))
    except Exception as e:  # malformed YAML is a user error, report it plainly
        log(f"[ERROR] YAML: {e}")
        return None


# =============================================================================
# GUI
# =============================================================================

if TK_AVAILABLE:
    class SorterGUI:
        ROWS = [
            ("Vanilla dump:", "vanilla_dir", "dir", "Multitool 'Game Files Unpacked' (LSX)"),
            ("BG3 Mods folder (paks):", "paks_dir", "dir", "%LOCALAPPDATA%\\Larian Studios\\Baldur's Gate 3\\Mods"),
            ("Load order:", "load_order", "file", "modsettings.lsx (after Export to Game) or BG3MM .tsv"),
            ("Unpacked mods (optional):", "unpacked_dir", "dir", "Fallback for paks that cannot be read"),
            ("Output folder:", "output_dir", "dir", ""),
            ("YAML config (optional):", "yaml_path", "file", "Your load order mode only: name_overrides, exclude_lists..."),
        ]

        def __init__(self):
            self.root = tk.Tk()
            self.root.title(f"{MOD_NAME} v{VERSION}")
            self.root.geometry("780x720")
            self.root.minsize(660, 600)
            self.settings = Settings()
            defaults = {"paks_dir": default_paks_dir(), "load_order": default_modsettings(),
                        "output_dir": Path.home()}
            self.vars = {k: tk.StringVar(value=self.settings.get(k, str(defaults.get(k) or "")))
                         for _l, k, _t, _h in self.ROWS}
            self.vars["language"] = tk.StringVar(value=self.settings.get("language", "English"))
            self.presets = list_presets()
            modes = [LOAD_ORDER_MODE] + list(self.presets) + ([ALL_PRESETS_MODE] if self.presets else [])
            saved = self.settings.get("mode", LOAD_ORDER_MODE)
            self.vars["mode"] = tk.StringVar(value=saved if saved in modes else LOAD_ORDER_MODE)
            self.modes = modes
            self.reverse = tk.BooleanVar(value=False)  # never persisted: diagnostic only
            self._ui()
            self.root.protocol("WM_DELETE_WINDOW", self._close)

        def _ui(self):
            m = ttk.Frame(self.root, padding=12)
            m.pack(fill="both", expand=True)
            ttk.Label(m, text=MOD_NAME, font=("Helvetica", 13, "bold")).pack()
            ttk.Label(m, text="Sorts Warlock invocation lists by display name, "
                              "following your real load order").pack(pady=(0, 10))
            mode = ttk.Frame(m)
            mode.pack(fill="x", pady=(0, 6))
            ttk.Label(mode, text="Build:", width=24).pack(side="left")
            ttk.Combobox(mode, textvariable=self.vars["mode"], values=self.modes,
                         state="readonly", width=40).pack(side="left")
            for label, key, kind, hint in self.ROWS:
                f = ttk.Frame(m)
                f.pack(fill="x", pady=2)
                ttk.Label(f, text=label, width=24).pack(side="left")
                ttk.Entry(f, textvariable=self.vars[key]).pack(side="left", fill="x", expand=True, padx=(0, 5))
                ttk.Button(f, text="Browse", command=lambda k=key, t=kind: self._browse(k, t)).pack(side="right")
                if hint:
                    ttk.Label(m, text=hint, font=("Helvetica", 8), foreground="gray").pack(anchor="w", padx=(185, 0))
            opt = ttk.Frame(m)
            opt.pack(fill="x", pady=6)
            ttk.Label(opt, text="Sort language:", width=24).pack(side="left")
            ttk.Combobox(opt, textvariable=self.vars["language"], values=LANGUAGES,
                         state="readonly", width=20).pack(side="left")
            ttk.Checkbutton(opt, text="Diagnostic: reverse order",
                            variable=self.reverse).pack(side="left", padx=12)
            ttk.Button(m, text="Generate", command=self._generate).pack(pady=8)
            self.log_box = scrolledtext.ScrolledText(m, height=18, font=("Consolas", 9))
            self.log_box.pack(fill="both", expand=True)
            ttk.Label(m, text="Albator & Claude (Anthropic)", font=("Helvetica", 8)).pack(pady=(4, 0))

        def _browse(self, key, kind):
            p = filedialog.askdirectory() if kind == "dir" else filedialog.askopenfilename(
                filetypes=[("Supported", "*.lsx *.tsv *.yaml *.yml"), ("All files", "*.*")])
            if p:
                self.vars[key].set(p)

        def _log(self, msg):
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
            self.log_box.update_idletasks()

        def _close(self):
            self.settings.save({k: v.get() for k, v in self.vars.items()})
            self.root.destroy()

        def _generate(self):
            self.log_box.delete("1.0", "end")
            v = {k: var.get().strip() for k, var in self.vars.items()}
            if self.settings.save(v):
                self._log(f"[INI] {self.settings.path}")
            mode = v.get("mode") or LOAD_ORDER_MODE
            if mode == LOAD_ORDER_MODE:
                jobs = [v["yaml_path"]]
            elif mode == ALL_PRESETS_MODE:
                jobs = [str(p) for p in self.presets.values()]
            else:
                jobs = [str(self.presets[mode])]
            results = []
            for job in jobs:
                if len(jobs) > 1:
                    self._log(f"\n===== {Path(job).stem} =====")
                results.append(self._run_one(job, v))
            if all(results):
                messagebox.showinfo("Done", "Mod generated. Read REPORT.md before packing.")

        def _run_one(self, yaml_path, v):
            config = load_config(yaml_path, self._log)
            if config is None:
                return False
            opt = lambda k: Path(v[k]) if v[k] else None
            opts = RunOptions(vanilla_dir=opt("vanilla_dir"), paks_dir=opt("paks_dir"),
                              load_order=opt("load_order"), output_dir=Path(v["output_dir"] or "."),
                              unpacked_dir=opt("unpacked_dir"), language=v["language"] or "English",
                              reverse=self.reverse.get())
            try:
                ok = InvocationSorter(config, log=self._log).run(opts)
            except Exception as e:  # surface anything unexpected in the GUI
                import traceback
                self._log("[ERROR] " + str(e))
                self._log(traceback.format_exc())
                ok = False
            return ok

        def run(self):
            self.root.mainloop()


# =============================================================================
# CLI
# =============================================================================

def main():
    ap = argparse.ArgumentParser(description=f"{MOD_NAME} {VERSION}")
    ap.add_argument("--vanilla", type=Path, help="Vanilla dump folder (LSX)")
    ap.add_argument("--paks", type=Path, help="BG3 Mods folder (.pak files)")
    ap.add_argument("--load-order", type=Path, help="modsettings.lsx or BG3MM .tsv")
    ap.add_argument("--unpacked", type=Path, help="Unpacked mods folder (fallback)")
    ap.add_argument("--output", "-o", type=Path, default=Path("./output"))
    ap.add_argument("--config", "-c", default="", help="YAML config")
    ap.add_argument("--language", default="English")
    ap.add_argument("--reverse", action="store_true", help="Diagnostic reverse build")
    ap.add_argument("--preset", action="append", default=[],
                    help="Preset name (presets/<name>.yaml) or YAML path; repeatable")
    ap.add_argument("--all-presets", action="store_true", help="Build every preset")
    a = ap.parse_args()
    if not (a.vanilla or a.paks or a.unpacked):
        if not TK_AVAILABLE:
            ap.error("tkinter unavailable: use --vanilla/--paks")
        SorterGUI().run()
        return
    jobs = []
    for name in (list(list_presets()) if a.all_presets else a.preset):
        path = resolve_preset(name)
        if path is None:
            ap.error(f"preset not found: {name} (available: {', '.join(list_presets()) or 'none'})")
        jobs.append(str(path))
    jobs = jobs or [a.config]
    ok = True
    for job in jobs:
        if len(jobs) > 1:
            print(f"\n===== {Path(job).stem} =====")
        config = load_config(job, print)
        if config is None:
            sys.exit(1)
        ok &= InvocationSorter(config).run(RunOptions(
            a.vanilla, a.paks or default_paks_dir(),
            None if config.is_preset else (a.load_order or default_modsettings()),
            a.output, a.unpacked, a.language, a.reverse))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
