"""Reconstruct a staging tree exclusively from unpacked source archives."""

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import shutil


WORK = Path(__file__).resolve().parent
STAGE = WORK / "Reinstall-2026-11-16"

# These entries incorporate local work and need separate reconstruction.
DERIVED = {
    "PATCH - AFD Wound Decals",
    "ReBAPS",
    "RB APS PDOR CUSTOM INI",
    "Plantas-e-Fauna-Sem-Estacoes-1.1",
    "Rspects_Cameras_RecoilEnabled_NoSmoothing_MERGE",
    "Weapon-Effects-1.4",
    "WashAtWaterContainers",
}

# The prior audit identified the selected option through an exact comparison
# of its manifest and both decal resources against the author's 1.6 archive.
VARIANTS = {
    "Blood and Wounds": "BloodLust BloodCrave BloodBath and IIB compatible",
}

RESTORE_SOURCE_NAMES = {
    "Realistic Ballistics - Advanced Projectile Simulation (ReBAPS)": {
        "lml/RealisticBallisticsAPS/gameconfig.xml.mohidden",
    },
}

EXCLUDED_LOCAL_FILES = {
    "ScriptHookRDR": {
        "Root/OptiPatcher.asi.mohidden",
        "Root/fakenvapi.dll.mohidden",
        "Root/fakenvapi.ini.mohidden",
    },
    "RDR2 Care Overhaul - Player And Horse Care": {
        "Root/RDR2CareOverhaul/config.iniBAJ",
        "Root/RDR2CareOverhaul/config.iniIT1",
    },
}

ARCHIVE_LAYOUTS = {"Cherry Blossoms In Blackwater"}


def signature(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def suffix_score(member, target):
    score = 0
    for left, right in zip(reversed(member.parts), reversed(target.parts)):
        if left.casefold() != right.casefold():
            break
        score += 1
    return score


def stage_mod(mod, package, destination):
    source_files = defaultdict(list)
    mapped = {}
    unresolved = {}
    excluded = []
    omitted_local = []
    for path in package.rglob("*"):
        if path.is_file():
            source_files[path.name.casefold()].append(path.relative_to(package))
    targets = mod["files"]
    if mod["name"] in ARCHIVE_LAYOUTS:
        targets = [member.as_posix() for members in source_files.values() for member in members]
    for old_path in targets:
        target = Path(old_path)
        if old_path == "meta.ini":
            continue
        if old_path in EXCLUDED_LOCAL_FILES.get(mod["name"], ()):
            omitted_local.append(old_path)
            continue
        if old_path.casefold().endswith(".mohidden"):
            if old_path not in RESTORE_SOURCE_NAMES.get(mod["name"], ()):
                excluded.append(old_path)
                continue
            target = target.with_suffix("")
        candidates = source_files[target.name.casefold()]
        if not candidates:
            unresolved[old_path] = "absent from archive"
            continue
        scores = [(suffix_score(member, target), member) for member in candidates]
        highest = max(score for score, _ in scores)
        best = sorted(member for score, member in scores if score == highest)
        if len(best) > 1 and len({signature(package / member) for member in best}) != 1:
            unresolved[old_path] = [str(member) for member in best]
            continue
        mapped[target.as_posix()] = best[0].as_posix()
    if unresolved or excluded or not mapped:
        return {"status": "review", "mapped": mapped, "unresolved": unresolved, "previously_hidden": excluded}
    for target, member in mapped.items():
        path = destination / target
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(package / member, path)
    return {"status": "staged", "mapped": mapped, "omitted_local": omitted_local}


def main():
    data = json.loads((STAGE / "source-inventory.json").read_text(encoding="utf-8"))
    inventory = json.loads((WORK / "final-audit.json").read_text(encoding="utf-8-sig"))["mods"]
    archives = {row["archive"]: row for row in data["archives"]}
    destination = STAGE / "Staged Mods"
    destination.mkdir()
    records = {}
    for mod in inventory:
        name = mod["name"]
        archive = mod["fields"].get("installationFile")
        record = archives.get(archive, {})
        if name in DERIVED:
            result = {"status": "rebuild local package"}
        elif record.get("status") != "extracted":
            result = {"status": "source unavailable", "source_status": record.get("status")}
        else:
            package = STAGE / record["folder"]
            if name in VARIANTS:
                package /= VARIANTS[name]
            result = stage_mod(mod, package, destination / name)
        records[name] = {"archive": archive, "was_enabled": mod["enabled"], **result}
    (STAGE / "placement-report.json").write_text(
        json.dumps(records, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
