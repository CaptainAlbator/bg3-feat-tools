import struct, shutil, sys
from pathlib import Path
import abcs_of_invocations as A

def lz4_literals(data: bytes) -> bytes:
    n = len(data); out = bytearray()
    if n >= 15:
        out.append(0xF0); r = n - 15
        while r >= 255: out.append(255); r -= 255
        out.append(r)
    else:
        out.append(n << 4)
    return bytes(out) + data

def write_pak(path: Path, files: dict, zstd=()):
    body = bytearray(b"\0" * 40); entries = bytearray()
    for name, data in files.items():
        method = 3 if name in zstd else 0
        off = len(body); body += data
        e = name.encode().ljust(256, b"\0") + struct.pack("<IHBBII", off & 0xFFFFFFFF, off >> 32, 0, method, len(data), len(data) if method else 0)
        entries += e
    flist = lz4_literals(bytes(entries)); off = len(body)
    body += struct.pack("<II", len(files), len(flist)) + flist
    struct.pack_into("<4sIQI", body, 0, b"LSPK", 18, off, len(flist))
    path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(bytes(body))

def plist(nodes):
    x = ['<?xml version="1.0" encoding="UTF-8"?><save><region id="PassiveLists"><node id="root"><children>']
    for n in nodes:
        x.append('<node id="PassiveList">' + (f'<attribute id="MergedInto" type="guid" value="{n["m"]}"/>' if n.get("m") else "")
                 + f'<attribute id="Name" type="FixedString" value="{n["name"]}"/><attribute id="Passives" type="LSString" value="{",".join(n["p"])}"/><attribute id="UUID" type="guid" value="{n["u"]}"/></node>')
    return ("".join(x) + "</children></node></region></save>").encode()

def meta(folder, uuid, name):
    return (f'<?xml version="1.0"?><save><region id="Config"><node id="root"><children><node id="Dependencies"/>'
            f'<node id="ModuleInfo"><attribute id="Folder" value="{folder}"/><attribute id="Name" value="{name}"/><attribute id="UUID" value="{uuid}"/></node></children></node></region></save>').encode()

def stats(*names):
    return "\n".join(f'new entry "{n}"\ntype "PassiveData"\ndata "DisplayName" "h_{n};1"\n' for n in names).encode()

def loca(**kv):
    return ("<contentList>" + "".join(f'<content contentuid="h_{k}" version="1">{v}</content>' for k, v in kv.items()) + "</contentList>").encode()

F = Path("fx"); shutil.rmtree(F, ignore_errors=True)
L2 = "333fb1b0-9398-4ca8-953e-6c0f9a59bbed"
V = F / "vanilla"
for sub, nodes in [("Shared/Public/Shared/Lists", [dict(name="Warlock invocations", u=L2, p=["ShouldBeOverridden"])]),
                   ("Shared/Public/SharedDev/Lists", [dict(name="Warlock invocations", u=L2, p=["ThiefOfFiveFates", "AgonizingBlast", "DevilsSight"]),
                                                       dict(name="Resilient", u="aaaaaaaa-0000-0000-0000-000000000001", p=["R1"])]),
                   ("SharedDev/Lists", [dict(name="non virtual", u=L2, p=["Garbage"])])]:
    (V / sub).mkdir(parents=True, exist_ok=True); (V / sub / "PassiveLists.lsx").write_bytes(plist(nodes))
(V / "Shared/Public/SharedDev/Progressions").mkdir(parents=True)
(V / "Shared/Public/SharedDev/Progressions/Progressions.lsx").write_bytes(
    f'<?xml version="1.0"?><save><x value="SelectPassives({L2},2,WarlockInvocations)"/></save>'.encode())

P = F / "Mods"
def mod(pakname, folder, uuid, name, lists=None, st=None, lo=None, extra=None, zstd=()):
    files = {f"Mods/{folder}/meta.lsx": meta(folder, uuid, name)}
    if lists: files[f"Public/{folder}/Lists/PassiveLists.lsx"] = plist(lists)
    if st: files[f"Public/{folder}/Stats/Generated/Data/Passive.txt"] = st
    if lo: files[f"Mods/{folder}/Localization/English/{folder}.xml"] = lo
    files.update(extra or {})
    write_pak(P / f"{pakname}.pak", files, zstd)
    return (uuid, name, folder)

FIVE = "55555555-0000-0000-0000-000000000005"
order = [
 mod("Chiz", "Chiz", "c0000000-0000-0000-0000-000000000001", "Chiz Warlock",
     lists=[dict(name="Pacts", u="c1000000-0000-0000-0000-000000000001", m=L2, p=["PactOfTheTome", "PactOfTheBlade", "PactOfTheTalisman"]),
            dict(name="New", u="c1000000-0000-0000-0000-000000000002", m=L2, p=["EldritchMind", "RepellingBlast_PoisonSpray", "CHIZ_Dummy_Invocation"]),
            dict(name="5e Spells Invocations L2", u=FIVE, p=["AgonizingBlast_MindSliver"]),
            dict(name="Hexblade Extra Invocation", u="c1000000-0000-0000-0000-000000000009", p=["PactOfTheBlade"])],
     st=stats("EldritchMind", "RepellingBlast_PoisonSpray", "AgonizingBlast"),
     lo=loca(EldritchMind="Eldritch Mind", RepellingBlast_PoisonSpray="Repelling Blast: Poison Spray", AgonizingBlast="Agonising Blast: Eldritch Blast")),
 mod("Patch5e", "Patch5e", "c0000000-0000-0000-0000-000000000002", "5e Patch",
     lists=[dict(name="5e Spells Invocations L2", u=FIVE, m=L2, p=["AgonizingBlast_MindSliver"])],
     st=stats("AgonizingBlast_MindSliver"), lo=loca(AgonizingBlast_MindSliver="Agonising Blast: Mind Sliver")),
 mod("Blocker", "Blocker", "c0000000-0000-0000-0000-000000000003", "Some Blocker",
     lists=[dict(name="kill New", u="c1000000-0000-0000-0000-000000000002", p=[])]),
 ]
overrider = mod("Overrider", "Overrider", "c0000000-0000-0000-0000-000000000004", "SharedDev Overrider",
     extra={"Public/SharedDev/Lists/PassiveLists.lsx": plist([dict(name="x", u="bbbbbbbb-0000-0000-0000-000000000001", p=["X"])])})
order += [
 mod("Zstd", "Zstd", "c0000000-0000-0000-0000-000000000005", "Zstd Mod",
     lists=[dict(name="z", u="c1000000-0000-0000-0000-000000000010", m=L2, p=["ZInv"])], zstd={"Public/Zstd/Lists/PassiveLists.lsx"}),
 mod("ABCs", A.MOD_FOLDER, A.MOD_UUID, A.MOD_NAME, extra={"Public/SharedDev/Lists/PassiveLists.lsx": plist([dict(name="old", u=L2, p=["OldBuild"])])}),
 mod("LateMod", "LateMod", "c0000000-0000-0000-0000-000000000007", "Late Contributor",
     lists=[dict(name="late", u="c1000000-0000-0000-0000-000000000011", m=L2, p=["OneWithShadows"])]),
]
mod("Inactive", "Inactive", "c0000000-0000-0000-0000-0000000000ff", "Inactive",
    lists=[dict(name="ghost", u="c1000000-0000-0000-0000-0000000000ff", m=L2, p=["Phantom"])], st=stats("Phantom"))
def write_order(order):
  rows = "".join(f'<node id="ModuleShortDesc"><attribute id="Folder" value="{f}"/><attribute id="Name" value="{n}"/><attribute id="UUID" value="{u}"/></node>'
               for u, n, f in [("x", "GustavX", "GustavX")] + order)
  (F / "modsettings.lsx").write_bytes(f'<?xml version="1.0"?><save><region id="ModuleSettings"><node id="root"><children><node id="Mods"><children>{rows}</children></node></children></node></region></save>'.encode())

write_order(order)
logs = []
ok = A.InvocationSorter(A.Config(), log=logs.append).run(A.RunOptions(V, P, F / "modsettings.lsx", F / "out"))
print("\n".join(logs))
out = (F / "out" / A.MOD_FOLDER / "Public" / A.MOD_FOLDER / "Lists" / "PassiveLists.lsx").read_text()
import xml.etree.ElementTree as ET
got = {a["UUID"][:8]: a["Passives"] for n in ET.fromstring(out).iter("node") if n.get("id") == "PassiveList"
       for a in [{x.get("id"): x.get("value") for x in n.findall("attribute")}]}
print(got)
exp_l2 = "AgonizingBlast,AgonizingBlast_MindSliver,DevilsSight,OneWithShadows,PactOfTheBlade,PactOfTheTome,ThiefOfFiveFates"
checks = {
 "ok": ok,
 "L2 sorted, SharedDev base, blocked New ignored, inactive/zstd/own/garbage absent": got.get(L2[:8]) == exp_l2,
 "contributions blocked (Pacts, 5e, late)": all(got.get(k) == "" for k in ["c1000000", "55555555"]) and got.get("c1000000") == "",
 "blocked-by-other mod not re-emitted": "c1000000-0000-0000-0000-000000000002" not in out,
 "hexblade not targeted": "c1000000-0000-0000-0000-000000000009" not in out,
 "zstd warned": any("Zstd Mod" in l and "not readable" in l for l in logs),
 "late contributor warned": any("loads before Late Contributor" in l for l in logs),
 "own build seen": any("previous ABCs" in l for l in logs),
 "talisman dropped": "PactOfTheTalisman" not in out,
}
write_order(order[:1] + [overrider]); logs2 = []
A.InvocationSorter(A.Config(), log=logs2.append).run(A.RunOptions(V, P, F / "modsettings.lsx", F / "out2"))
checks["path override warned + vanilla SharedDev L2 dropped"] = any("replaces the vanilla file" in l for l in logs2) and \
    "ShouldBeOverridden" in (F / "out2" / A.MOD_FOLDER / "Public" / A.MOD_FOLDER / "Lists" / "PassiveLists.lsx").read_text()
# ---- presets (distribution builds), own load order ignored
def preset(folder, mods):
    return A.Config(mods=[(u, n, f) for u, n, f in mods], variant=folder, variant_folder=folder,
                    keep_unknown_passives=True)
chiz, p5e = order[0], order[1]
write_order(order)  # a load order that must be ignored by presets
outs = {}
for cfg in [preset("Main", [chiz]), preset("Main5e", [chiz, p5e])]:
    lg = []
    okp = A.InvocationSorter(cfg, log=lg.append).run(A.RunOptions(V, P, F / "modsettings.lsx", F / "outp"))
    txt = (F / "outp" / cfg.variant_folder / A.MOD_FOLDER / "Public" / A.MOD_FOLDER / "Lists" / "PassiveLists.lsx").read_text()
    outs[cfg.variant_folder] = (okp, txt, lg)
m_ok, m_txt, m_log = outs["Main"]
f_ok, f_txt, f_log = outs["Main5e"]
checks["presets build"] = m_ok and f_ok
checks["preset ignores load order (no Blocker/LateMod effect)"] = "OneWithShadows" not in m_txt and "EldritchMind" in m_txt
checks["main preset: no 5e entries, 5e list not blocked"] = "AgonizingBlast_MindSliver" not in m_txt and FIVE not in m_txt
checks["5e preset: 5e entries sorted in, 5e list blocked"] = "AgonizingBlast_MindSliver" in f_txt and FIVE in f_txt
checks["presets keep third-party pacts"] = "PactOfTheTalisman" in m_txt and "PactOfTheTalisman" in f_txt
checks["variant in meta description"] = "(Main5e)" in (F / "outp" / "Main5e" / A.MOD_FOLDER / "Mods" / A.MOD_FOLDER / "meta.lsx").read_text()
lgx = []
okx = A.InvocationSorter(preset("Bad", [("ffffffff-0000-0000-0000-000000000000", "Missing Mod", "")]),
                         log=lgx.append).run(A.RunOptions(V, P, None, F / "outp"))
checks["preset with a missing mod fails loudly"] = (not okx) and any("Preset mod(s) not found" in l for l in lgx)
for k, v in checks.items(): print(("PASS " if v else "FAIL ") + k)
sys.exit(0 if all(checks.values()) else 1)
