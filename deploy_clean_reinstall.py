"""Switch the closed portable MO2 instance to the verified reinstall."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import xml.etree.ElementTree as ET


ROOT = Path(r"E:\Modlists\RDR2")
WORK = Path(__file__).resolve().parent / "Reinstall-2026-11-16"
PENDING = ROOT / "reinstall-pending-2026-11-16"
BACKUP = ROOT / "pre-reinstall-backup-2026-11-16"
LIVE = ROOT / "mods"
NEXT = PENDING / "mods"
PROFILE = ROOT / "profiles/Default/modlist.txt"
ORDER = ROOT / "overwrite/lml/mods.xml"
CONFIG = ROOT / "ModOrganizer.ini"


def entries(data):
    return [(line[0], line[1:]) for line in data.decode("utf-8-sig").splitlines() if line.startswith(("+", "-"))]


def file_sizes(directory):
    return {path.relative_to(directory).as_posix(): path.stat().st_size
            for path in directory.rglob("*") if path.is_file()}


def write_atomic(path, data):
    temporary = path.with_name(path.name + ".reinstall-pending")
    with temporary.open("xb") as stream:
        stream.write(data)
    temporary.replace(path)


def set_metadata(data, values):
    end_marker = re.search(rb"(?m)^\[(?!General\])", data)
    end = end_marker.start() if end_marker else len(data)
    head, rest = data[:end], data[end:]
    newline = b"\r\n" if b"\r\n" in head else b"\n"
    for key, value in values.items():
        encoded = json.dumps(value, ensure_ascii=False).encode("utf-8")
        expression = rb"(?m)^" + key.encode() + rb"=[^\r\n]*"
        replacement = key.encode() + b"=" + encoded
        head, count = re.subn(expression, lambda _: replacement, head, count=1)
        if not count:
            head = head.rstrip(b"\r\n") + newline + replacement + newline + newline
    return head + rest


def main():
    raise SystemExit("Retired deployment. Install to the canonical mods directory and keep staging in the workspace.")


def historical_main():
    for directory in (LIVE, NEXT, PENDING):
        assert directory.resolve() == directory and directory.is_relative_to(ROOT.resolve()), directory
    source = WORK / "Staged Mods"
    before_profile, before_order, before_config = PROFILE.read_bytes(), ORDER.read_bytes(), CONFIG.read_bytes()
    assert not re.search(rb"(?m)^mod_directory=", before_config)
    line_end = b"\r\n" if b"[Settings]\r\n" in before_config else b"\n"
    section = b"[Settings]" + line_end
    assert before_config.count(section) == 1
    new_config = before_config.replace(section, section + b"mod_directory=" + NEXT.as_posix().encode() + line_end, 1)
    new_profile = (WORK / "Profile Draft/modlist.txt").read_bytes()
    new_order = (WORK / "Profile Draft/overwrite/lml/mods.xml").read_bytes()
    current = dict((name, state) for state, name in entries(before_profile))
    desired = dict((name, state) for state, name in entries(new_profile))
    assert set(current) - set(desired) == {
        "PATCH - AFD Wound Decals", "Ambient Gang - RDR Gang Addon", "Ultimate ASI Loader"
    }
    assert {name for name in desired.keys() & current.keys() if desired[name] != current[name]} == set()
    assert all("Bollard" not in name and "Project NA" not in name for name in desired)
    unlisted = {p.name for p in source.iterdir() if p.is_dir()} - set(desired)
    assert unlisted == {"Pets and Beasts for RDR2", "RealNPCs", "Van der Linde Rescue - Unofficial EnRAGE Add-on"}
    parked = PENDING / "unused staged mods"
    parked.mkdir(exist_ok=True)
    for name in unlisted:
        if (NEXT / name).exists():
            assert not (parked / name).exists()
            (NEXT / name).rename(parked / name)
        assert file_sizes(source / name) == file_sizes(parked / name)
    season = "Immersive Seasons 11522 1.1 2026/Root/ImmersiveSeasons.dat"
    expected = {k: v for k, v in file_sizes(source).items()
                if k.split("/", 1)[0] in desired and not k.endswith("/meta.ini") and k != season}
    received = {k: v for k, v in file_sizes(NEXT).items()
                if not k.endswith("/meta.ini") and k != season}
    assert expected == received, "Transferred payload differs from staging"
    rows = json.loads((WORK / "placement-report.json").read_text(encoding="utf-8"))
    for name in desired:
        if name.endswith("_separator"):
            if not (NEXT / name).is_dir():
                shutil.copytree(LIVE / name, NEXT / name)
            assert file_sizes(LIVE / name) == file_sizes(NEXT / name)
            continue
        target = NEXT / name / "meta.ini"
        if target.is_file():
            continue
        previous = LIVE / name / "meta.ini"
        data = previous.read_bytes() if previous.is_file() else b"[General]\nmodid=0\n"
        values = {}
        if name == "RB APS PDOR CUSTOM INI":
            values["notes"] = "Preset oficial do ReBAPS 1.2 para PDOR 1.39 ou posterior. Mantido intacto e instalado depois do PDOR no MO2."
        if name == "ReBAPS":
            values.update(installationFile="", notes="Overlay refeito dos downloads originais de ReBAPS FULL 1.3.0, Outlaw's Catalogue, Catalogue Improvements e RDO Improvements. Depois do FULL no MO2. O manifesto delega gameconfig.xml ao Syyyke sem arquivos ocultos.")
        if name == "PATCH - SUHM - Dispatch Routes":
            values["notes"] = "Depois de Super Ultimate Horse Mod. Suprime três rotas do manifesto original para manter o comportamento anterior de Dispatch, Blackwater e Saint Denis sem arquivos ocultos."
        if rows.get(name, {}).get("original_archive"):
            values["installationFile"] = rows[name]["original_archive"]
        target.write_bytes(set_metadata(data, values) if values else data)

    # Keep the season counter even though the executable and its default settings
    # came from the download. The existing overwrite and saves are never moved.
    if (LIVE / season).is_file():
        shutil.copyfile(LIVE / season, NEXT / season)

    active = [name for flag, name in reversed(entries(new_profile)) if flag == "+"]
    assert len(active) == len(set(active)) == 103
    assert set(desired) == {p.name for p in NEXT.iterdir() if p.is_dir()}
    files = {}
    for name in active:
        for path in (NEXT / name).rglob("*"):
            if path.is_file():
                relative = path.relative_to(NEXT / name).as_posix().casefold()
                assert not relative.endswith(".mohidden"), (name, relative)
                files[relative] = name, path
    assert files["root/peddamageoverhaul.ini"][0] == "RB APS PDOR CUSTOM INI"
    assert files["lml/realisticballisticsaps/install.xml"][0] == "ReBAPS"
    assert files["lml/suhm/install.xml"][0] == "PATCH - SUHM - Dispatch Routes"
    for filename in ("colter.ymt", "thieves_landing.ymt", "twinrock.ymt"):
        path = "lml/ambient gang - rdr1 gang addon/scenario/" + filename
        assert files[path][0] == "Ambient Gang - New Gang Hideout"
    config = ET.fromstring(new_order)
    assert config.findall("./LoadOrder/Mod")[-1].text == "PDOR Blood Stack"
    assert any(e.get("folder") == "Immersive Seasons" and e.findtext("Enabled") == "true"
               for e in config.findall("./Mods/Mod"))

    if not BACKUP.exists():
        BACKUP.mkdir()
        shutil.copytree(PROFILE.parent, BACKUP / "Default")
        shutil.copyfile(CONFIG, BACKUP / "ModOrganizer.ini")
        shutil.copyfile(ORDER, BACKUP / "lml-mods.xml")
    assert (BACKUP / "Default/modlist.txt").read_bytes() == before_profile
    assert (BACKUP / "lml-mods.xml").read_bytes() == before_order
    assert (BACKUP / "ModOrganizer.ini").read_bytes() == before_config
    assert PROFILE.read_bytes() == before_profile and ORDER.read_bytes() == before_order and CONFIG.read_bytes() == before_config
    try:
        write_atomic(PROFILE, new_profile)
        write_atomic(ORDER, new_order)
        write_atomic(CONFIG, new_config)
        assert PROFILE.read_bytes() == new_profile and ORDER.read_bytes() == new_order
        assert CONFIG.read_bytes() == new_config
        assert set(desired) == {p.name for p in NEXT.iterdir() if p.is_dir()}
    except Exception:
        write_atomic(PROFILE, before_profile)
        write_atomic(ORDER, before_order)
        write_atomic(CONFIG, before_config)
        raise
    result = {"active_mods": len(active), "separators": sum(n.endswith("_separator") for n in desired),
              "modlist_sha256": hashlib.sha256(new_profile).hexdigest(),
              "LML_sha256": hashlib.sha256(new_order).hexdigest(),
              "backup": str(BACKUP), "previous_mods": str(LIVE), "mods_directory": str(NEXT)}
    (WORK / "deployment.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
