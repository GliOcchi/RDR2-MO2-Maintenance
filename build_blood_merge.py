"""Build the blood compatibility overlay from downloaded sources."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from compare_blood_sources import archive_bytes, damage_sources, fields, index, xml


WORK = Path(__file__).resolve().parent
STAGE = WORK / "Reinstall-2026-11-16"
DECODER = WORK.parent / "Realistic Ballistics Merge/work/pso/bin/Debug/net8.0/pso.exe"
FADE_FORMAT = ">2f"
AFD_FADE = ("0x51E0226F", "0x05B9BDE1")
WOUNDS_FADE = ("0x51E0226F", "0x5677D2F1")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def serialize(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def damage_merge():
    sources = damage_sources()
    documents = {name: xml(sources[name]) for name in ("dev", "stable", "compat")}
    current, old, official = (index(documents[k]) for k in ("dev", "stable", "compat"))
    assert current.keys() == old.keys() == official.keys()
    dev_changes = {key for key in old if fields(old[key]) != fields(current[key])}
    compat_changes = {key for key in old if fields(old[key]) != fields(official[key])}
    assert len(dev_changes) == 5 and len(compat_changes) == 368
    assert all(fields(current[k]) == fields(official[k]) for k in dev_changes & compat_changes)
    for key in compat_changes - dev_changes:
        current[key].attrib.update(official[key].attrib)
        current[key].text = official[key].text
    output = serialize(documents["dev"])
    check = index(xml(output))
    assert all(fields(check[k]) == fields(official[k] if k in compat_changes else current[k]) for k in check)
    return output, {"source_hashes": {name: digest(data) for name, data in sources.items()},
                    "PDOR_DEV_fields": len(dev_changes), "official_compatibility_fields": len(compat_changes)}


def decode(path):
    subprocess.run([str(DECODER), str(path)], cwd=path.parent, check=True, capture_output=True)
    result = path.parent / "work" / (path.name + ".ci.xml")
    return xml(result.read_bytes())


def decals(root):
    section = next(e for e in root if e.tag.endswith("0x3D3E0F42"))
    result = {}
    for entry in section:
        identity = entry[0].text.split("_")[-1].upper()
        assert identity not in result
        result[identity] = entry
    return result


def fade(entry, identifiers):
    return tuple(float(next(e for e in entry if e.tag.endswith(key)).get("value")) for key in identifiers)


def locate_fade(data, identity, old, fade_in):
    name_hash = struct.pack(">I", int(identity, 16))
    field_values = struct.pack(">3f", fade_in, *old)
    offsets = []
    pos = data.find(name_hash)
    while pos >= 0:
        if data[pos + 68:pos + 80] == field_values:
            offsets.append(pos + 72)
        pos = data.find(name_hash, pos + 1)
    assert len(offsets) == 1, (identity, offsets)
    return offsets[0]


def project_decals():
    source = archive_bytes(
        "Blood and Wounds* 1.6 *.zip",
        "BloodLust BloodCrave BloodBath and IIB compatible/lml/BloodAndWounds/projdecal.ymt",
    )
    afd = archive_bytes("A Fistful of Dirt*.zip", "lml/AFD_Persistence/Data/projdecal.ymt")
    donor = decals(xml(afd))
    with tempfile.TemporaryDirectory(dir=STAGE) as scratch:
        folder = Path(scratch)
        (folder / "work").mkdir()
        original = folder / "stock.ymt"
        original.write_bytes(source)
        before = decode(original)
        entries = decals(before)
        assert len(entries) == 399 and len(donor) == 367
        modified = bytearray(source)
        changes = {}
        preserved_new = []
        for identity, node in entries.items():
            if identity not in donor:
                preserved_new.append(identity)
                continue
            afd_entry = donor[identity]
            if "0xFEF3A62A" not in (afd_entry.findtext("Flags") or "").split():
                continue
            old = fade(node, WOUNDS_FADE)
            new = fade(afd_entry, AFD_FADE)
            assert new[1] == -1.0
            if old == new:
                continue
            start = locate_fade(source, identity, old, fade(node, ("0x09743235",))[0])
            struct.pack_into(FADE_FORMAT, modified, start, *new)
            changes[identity] = (start, new)

        result = folder / "merged.ymt"
        result.write_bytes(modified)
        after = decode(result)
        actual = decals(after)
        assert actual.keys() == entries.keys()
        for name, (_, expected) in changes.items():
            assert struct.pack(FADE_FORMAT, *fade(actual[name], WOUNDS_FADE)) == struct.pack(FADE_FORMAT, *expected)
            for tag in WOUNDS_FADE:
                prior = next(c for c in entries[name] if c.tag.endswith(tag))
                changed = next(c for c in actual[name] if c.tag.endswith(tag))
                prior.attrib.update(changed.attrib)
        assert ET.canonicalize(serialize(before), strip_text=True) == ET.canonicalize(serialize(after), strip_text=True)
        assert len(modified) == len(source) and changes
        return bytes(modified), {"source_sha256": digest(source), "afd_sha256": digest(afd),
                                "total_records": len(entries), "wound_records_modified": len(changes),
                                "records_without_AFD_ID_preserved": len(preserved_new)}


def vfx_merge():
    source = archive_bytes("WhyEm's BloodCrave*.zip", "bloodfx/vfxbloodinfo.ymt")
    iib = (STAGE / "Original Packages/122/ImprovementsInBlood/vfxbloodinfo.ymt").read_bytes()
    root = xml(source)
    target, donor = index(root), index(xml(iib))
    assert target.keys() == donor.keys()
    # Keep WhyEm's links to decal settings and its damage scaling. Import only
    # the original IIB tint and decal lifetime parameters at matching paths.
    selected = {"colR", "colG", "colB", "decalLifeMin", "decalLifeMax"}
    changes = {k for k in target if k[-1][0] in selected and fields(target[k]) != fields(donor[k])}
    for key in changes:
        target[key].attrib.update(donor[key].attrib)
        target[key].text = donor[key].text
    output = serialize(root)
    compared = index(xml(output))
    assert all(fields(compared[k]) == fields(donor[k] if k in changes else target[k]) for k in compared)
    return output, {"imported_IIB_tint_and_lifetime_fields": len(changes),
                    "whyem_sha256": digest(source), "iib_sha256": digest(iib)}


def joaat(value):
    if value.lower().startswith("0x"):
        return int(value, 16)
    result = 0
    for byte in value.lower().encode("ascii"):
        result = (result + byte) & 0xFFFFFFFF
        result = (result + (result << 10)) & 0xFFFFFFFF
        result ^= result >> 6
    result = (result + (result << 3)) & 0xFFFFFFFF
    result ^= result >> 11
    return (result + (result << 15)) & 0xFFFFFFFF


def gore_assets():
    source = archive_bytes("Outlaws Catalogue Compatibility Patch*.zip", "/assets_drawable.ymt")
    gore = archive_bytes("Head Bleed V2 - Gore Framework*.zip", "/gore_entries.xml")
    author_asset = archive_bytes("Head Bleed V2 - Gore Framework*.zip", "/assets_drawable.ymt")
    reference = xml(gore)
    assert reference.get("sourceSha256") == digest(author_asset).upper()
    candidate = source
    expected = xml(source)
    count = 0
    for group in reference.find("MetaPedAssetList"):
        old = expected.find(group.tag)
        ids = {joaat(item.findtext("guid")) for item in old}
        added = {joaat(item.findtext("guid")) for item in group}
        assert len(added) == len(group) and ids.isdisjoint(added)
        marker = ("</" + group.tag + ">").encode()
        assert candidate.count(marker) == 1
        candidate = candidate.replace(marker, b"\n".join(ET.tostring(item) for item in group) + b"\n" + marker, 1)
        old.extend(deepcopy(item) for item in group)
        count += len(added)
    assert count == int(reference.get("entryCount")) == 41
    assert ET.canonicalize(serialize(xml(candidate)), strip_text=True) == ET.canonicalize(serialize(expected), strip_text=True)
    return candidate, {"gore_drawables_added": count, "outlaw_sha256": digest(source),
                       "official_gore_entries_sha256": digest(gore)}


def main():
    name = "PATCH - PDOR 1.39 and Blood Stack"
    destination = STAGE / "Rebuilt Patches"
    sources = {
        "update:/common/data/ai/peddamageinfo.meta": ("peddamageinfo.meta", damage_merge),
        "update:/x64/data/effects/projdecal.ymt": ("projdecal.ymt", project_decals),
        "update:/x64/data/effects/vfxbloodinfo.ymt": ("vfxbloodinfo.ymt", vfx_merge),
        "update:/x64/packs/base/data/metapeds/assets_drawable.ymt": ("assets_drawable.ymt", gore_assets),
    }
    manifest = ET.Element("EasyInstall")
    ET.SubElement(manifest, "Name").text = "PDOR 1.39 and Blood Stack"
    ET.SubElement(manifest, "Version").text = "1.0"
    resource = ET.SubElement(ET.SubElement(manifest, "Resources"), "Resource")
    payload = {}
    evidence = {}
    for target, (member, merge) in sources.items():
        payload[member], evidence[member] = merge()
        replacement = ET.SubElement(resource, "FileReplacement")
        ET.SubElement(replacement, "GamePath").text = target
        ET.SubElement(replacement, "FilePath").text = member
        evidence[member]["sha256"] = digest(payload[member])
    ET.indent(manifest)
    payload["install.xml"] = serialize(manifest)
    output = destination / (name + ".zip")
    prefix = "lml/PDOR Blood Stack/"
    with ZipFile(output, "x", ZIP_DEFLATED) as package:
        for member, data in payload.items():
            package.writestr(prefix + member, data)
    with ZipFile(output) as package:
        assert package.testzip() is None
        assert all(package.read(prefix + member) == data for member, data in payload.items())
    (destination / "Blood Stack Source Provenance.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
