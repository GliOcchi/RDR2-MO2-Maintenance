"""Build focused patches for the November 16 additions."""

from copy import deepcopy
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from compare_blood_sources import archive_bytes
from build_blood_merge import serialize, digest
from audit_rdr2_setup import mod_directory
import xml.etree.ElementTree as ET


ROOT = Path(r"E:\Modlists\RDR2")
WORK = Path(__file__).resolve().parent
DEST = WORK / "Recent Mod Merges"
CAMERA_ARCHIVE = Path(r"C:\Users\Occhi\Downloads\Rspect's Cameras-6010-1-3-1745784721 (1).zip")
CAM = "lml/Rspect's Cameras/"
OLD_CAMERA = "Rspects_Cameras_RecoilEnabled_NoSmoothing_MERGE"
NEW_CAMERA = "Rspects_Cameras_NoRecoil_NoSmoothing_MERGE"
WATER = "PATCH - VAXIS Water and VESTIGIA"
LOOT = "PATCH - Kiddo Economy and Restored Pickup"
DEAD = "PATCH - Clean Dead Eye Seasons and VESTIGIA"
PATCHES = (NEW_CAMERA, WATER, LOOT, DEAD)


def canonical(node):
    return ET.canonicalize(ET.tostring(node), strip_text=True)


def unique_pairs(rows):
    result = {}
    for key, value in rows:
        assert key and key not in result, key
        result[key] = value
    return result


def selective_xml(base, donor, selection, collect):
    a, b = map(ET.fromstring, (base, donor))
    old = unique_pairs(collect(a))
    extras = unique_pairs(collect(b))
    assert selection <= old.keys() & extras.keys()
    expected = {key: canonical(value) for key, value in old.items() if key not in selection}
    selected_nodes = {old[key] for key in selection}
    parents = {child: parent for parent in a.iter() for child in parent if child in selected_nodes}
    for key in selection:
        original = old[key]
        parent = parents[original]
        position = list(parent).index(original)
        parent.remove(original)
        copy = deepcopy(extras[key])
        if key == "deadeye":
            copy.find("Name").text = original.findtext("Name")
        parent.insert(position, copy)
    output = serialize(a)
    verified = unique_pairs(collect(ET.fromstring(output)))
    assert verified.keys() == old.keys()
    assert all(canonical(verified[k]) == value for k, value in expected.items())
    return output


def camera_merge():
    with ZipFile(CAMERA_ARCHIVE) as archive:
        source = archive.read(CAM + "cameras.ymt")
        manifest = archive.read(CAM + "install.xml")
        asi = archive.read("RspectsCameras.asi")
    parsed = ET.fromstring(source)
    smoothing = [n.find("Modifiers") for n in parsed.iter()
                 if n.findtext("Name") == "0xFBE36564" and n.find("Modifiers") is not None]
    group, = smoothing
    item, = [n for n in group if (n.text or "").strip() == "0x1385680D"]
    group.remove(item)
    output = serialize(parsed)
    assert canonical(ET.fromstring(output)) == canonical(parsed)
    old = archive_bytes("Rspects_Cameras_RecoilEnabled_NoSmoothing_MERGE.zip", CAM+"cameras.ymt")
    reader = lambda data: [n.get("value") for n in ET.fromstring(data).iter("RecoilShakeAmplitudeScaling")]
    assert reader(output) != reader(old)
    assert reader(output) == reader(source)
    return {CAM+"cameras.ymt": output, CAM+"install.xml": manifest, "Root/RspectsCameras.asi": asi}, {
        "original_archive": CAMERA_ARCHIVE.name, "smoothing_modifier_removed": "0x1385680D",
        "recoil_values_differ_from_previous_recoil_archive": sum(x != y for x, y in zip(reader(old), reader(output)))}


def water_merge(base, donor):
    block = re.compile(rb"(?ms)^// water reflection\s*\r?\n.*?^tessellation\.deepsurface\.screenspaceerror[^\r\n]*")
    value = re.compile(rb"(?m)^([a-zA-Z][a-zA-Z0-9_.]+)([ \t]+)([^\r\n#/]+)")
    allowed = (b"water.", b"waterreflection.", b"tessellation.water.", b"tessellation.deepsurface.")
    start = block.search(base)
    end = block.search(donor)
    assert start and end
    b = unique_pairs((m[1], m[3].strip()) for m in value.finditer(start[0]) if m[1].startswith(allowed))
    d = unique_pairs((m[1], m[3].strip()) for m in value.finditer(end[0]) if m[1].startswith(allowed))
    assert b.keys() == d.keys()
    changed = {k for k in b if b[k] != d[k]}
    updated = value.sub(lambda m: (m[1]+m[2]+d[m[1]]) if m[1] in changed else m[0], start[0])
    selected = {m[1]: m[3].strip() for m in value.finditer(updated) if m[1] in d}
    assert selected == d
    return base[:start.start()]+updated+base[start.end():], sorted(k.decode() for k in changed)


def lml_package(name, resources):
    manifest = ET.Element("EasyInstall")
    ET.SubElement(manifest, "Name").text = name
    ET.SubElement(manifest, "Version").text = "1.0"
    resource = ET.SubElement(ET.SubElement(manifest, "Resources"), "Resource")
    for target, file in resources.items():
        entry = ET.SubElement(resource, "FileReplacement")
        ET.SubElement(entry, "GamePath").text = target
        ET.SubElement(entry, "FilePath").text = file
    ET.indent(manifest)
    return serialize(manifest)


def build():
    mods = mod_directory(ROOT)
    water_name = "VAXIS's PBW - Physics Based Water v.2.0"
    pbw_prefix = "lml/PBW v.2.0/"
    file = "visualsettings.dat"
    base = (mods/"VESTIGIA/lml/VESTIGIA/active/ess"/file).read_bytes()
    donor = (mods/water_name/pbw_prefix/file).read_bytes()
    assert donor == archive_bytes("PBW v.2.0.0*.zip", "/" + file)
    water, changed = water_merge(base, donor)
    clean = mods/"Clean Dead Eye - No Orange Filter (Keeps Lethal Zones and Eagle Eye)/lml/Clean Dead Eye"
    season = mods/"Immersive Seasons 11522 1.1 2026/lml/Immersive Seasons"
    tc = "timecycle_mods_3.xml"
    fx = "animpostfx.ymt"
    timecycle = selective_xml((mods/"VESTIGIA/lml/VESTIGIA/active/ess"/tc).read_bytes(),
                              (clean/tc).read_bytes(),
                              {"deadeyelight", "deadeyedark"},
                              lambda tree: ((n.get("name").casefold(), n) for n in tree))
    postfx = selective_xml((season/fx).read_bytes(), (clean/fx).read_bytes(), {"deadeye"},
                           lambda tree: ((n.findtext("Name").strip().casefold(), n)
                                         for n in tree.find("RegisteredStacks")))
    weapon = "Restored Weapon Pickup Animations and Looting"
    economy = "Kiddo's Hardcore Loot Economy Overhaul"
    lf = "lootconfigdata.meta"
    loot_base, loot_donor = [(mods/n/"lml"/n/lf).read_bytes() for n in (economy, weapon)]
    collect = lambda tree: (((parent.tag, n.get("key") or f"{n.tag}[{i}]"), n)
                            for parent in tree for i, n in enumerate(parent))
    a, b = map(lambda d: unique_pairs(collect(ET.fromstring(d))), (loot_base, loot_donor))
    assert a.keys() == b.keys()
    differences = {k for k in a if canonical(a[k]) != canonical(b[k])}
    changes = {
        ("LootActionPromptTables", "LOOT_WEAPON_PROMPT_TABLE"),
        ("LootConfigs", "DEFAULT_LOOTABLE_HUMAN_CONFIG"),
        ("LootConfigs", "LOOTABLE_WEAPON_CONFIG"),
        ("LootLongAnimDataSets", "WEAPON_AMMO_LOOT_DATA"),
        ("LootQuickAnimDataSets", "WEAPON_AMMO_LOOT_DATA"),
    }
    assert differences - changes == {("Constants", "LootForEquippedWeaponsAndAmmoTunables[35]")}
    assert changes <= differences
    loot = selective_xml(loot_base, loot_donor, changes, collect)
    camera, recoil = camera_merge()

    def dedicated(name, resources, files):
        return {f"lml/{name}/{key}": value for key, value in
                (files | {"install.xml": lml_package(name, resources)}).items()}

    outputs = {
        NEW_CAMERA: camera,
        WATER: {pbw_prefix+file: water},
        LOOT: dedicated("Pickup and Loot Economy", {"update:/common/data/ai/looting/"+lf: lf}, {lf: loot}),
        DEAD: dedicated("Clean Dead Eye Visual Compatibility", {
            "update:/common/data/timecycle/"+tc: tc, "update:/x64/data/effects/"+fx: fx},
            {tc: timecycle, fx: postfx}),
    }
    DEST.mkdir(exist_ok=True)
    evidence = {"camera": recoil, "water_keys": changed, "loot_records": sorted(changes),
                "timecycle_records": ["DeadEyeLight", "DeadEyeDark"], "animpostfx_records": ["DEADEYE"]}
    for name, files in outputs.items():
        path = DEST / (name + ".zip")
        with ZipFile(path, "x", ZIP_DEFLATED) as archive:
            for member, data in files.items():
                archive.writestr(member, data)
        with ZipFile(path) as archive:
            assert archive.testzip() is None
            assert {member: digest(archive.read(member)) for member in files} == {
                member: digest(data) for member, data in files.items()}
    (DEST/"validation.json").write_text(json.dumps(evidence, indent=2)+"\n",encoding="utf-8")
    print("Built", len(outputs), "packages;", len(changed), "water keys")


if __name__ == "__main__":
    build()
