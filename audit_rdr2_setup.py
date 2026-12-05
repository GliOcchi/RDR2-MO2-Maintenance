"""Read the MO2 profile and report file overlaps without changing the installation."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET


MO2 = Path(r"E:\Modlists\RDR2")
GAME = Path(r"E:\Programas\Steam\steamapps\common\Red Dead Redemption 2")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compare(baseline, current):
    old_mods = {m["name"]: m for m in baseline["mods"]}
    new_mods = {m["name"]: m for m in current["mods"]}
    diff = {
        "removed_mods": sorted(old_mods.keys() - new_mods.keys()),
        "added_mods": sorted(new_mods.keys() - old_mods.keys()),
        "changed_mods": sorted(n for n in old_mods.keys() & new_mods.keys() if old_mods[n] != new_mods[n]),
    }
    for section in ("paths", "root_candidates", "lml_targets", "stream", "merge_hashes"):
        before = baseline.get(section, {})
        after = current.get(section, {})
        diff[section] = sorted(key for key in before.keys() | after.keys() if before.get(key) != after.get(key))
    return diff


def list_mods(root):
    lines = (root / "profiles/Default/modlist.txt").read_text(encoding="utf-8-sig").splitlines()
    return [(line[0], line[1:]) for line in reversed(lines) if line.startswith(("+", "-"))]


def mod_directory(root):
    config = root / "ModOrganizer.ini"
    if config.is_file():
        ini = config.read_text(encoding="utf-8-sig", errors="replace")
        settings = re.search(r"(?ms)^\[Settings\]\s*\n(.*?)(?=^\[|\Z)", ini)
        if settings:
            folder = re.search(r"(?m)^mod_directory=(.+)$", settings[1])
            if folder:
                return Path(folder[1].strip().strip('"').replace("%BASE_DIR%", root.as_posix()))
    return root / "mods"


def audit(root, game):
    mods = []
    paths = defaultdict(list)
    stream = defaultdict(list)
    deployed_root = defaultdict(list)
    targets = defaultdict(list)
    manifests = []
    merge_hashes = {}
    mods_root = mod_directory(root)
    merge_prefixes = ("patch - afd wound decals", "rebaps", "realistic ballistics -", "rb aps pdor", "rspects_", "plantas-e-",
                      "outlaw's catalogue", "oc's no lasso", "the outlaw's return merge",
                      "suhm_ci merge", "ambient lawman riders and", "raging guinea pig",
                      "rdr2 care overhaul - catalog", "blood and wounds", "a fistful of dirt")
    for state, name in list_mods(root):
        if name.endswith("_separator"):
            continue
        folder = mods_root / name
        meta = folder / "meta.ini"
        fields = {}
        if meta.is_file():
            general = meta.read_text(encoding="utf-8-sig", errors="replace").split("\n[", 1)[0]
            fields = dict(re.findall(r"^(\w+)=(.*)$", general, re.M))
        files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
        mods.append(dict(name=name, enabled=state == "+", present=folder.is_dir(), fields=fields, files=files))
        if name.lower().startswith(merge_prefixes):
            for relative in files:
                if Path(relative).suffix.lower() in (".xml", ".ymt", ".meta", ".ini", ".asi", ".dat", ".ymf", ".gxt2"):
                    merge_hashes[f"{name}/{relative}"] = digest(folder / relative)
        if state == "+":
            index_files(name, folder, files, paths, stream, deployed_root, targets, manifests)
    for name, folder in (("Overwrite", root / "overwrite"), ("Physical game", game)):
        files = [p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()] if name == "Overwrite" else [
            p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".ini", ".dll", ".asi")
        ]
        index_files(name, folder, files, paths, stream, deployed_root, targets, manifests)

    def collisions(index):
        cache = {}
        results = {}
        for key, entries in sorted(index.items()):
            if len(entries) < 2:
                continue
            if any(name == "Physical game" for name, _, _ in entries) and all(
                name == "Physical game" for name, _, _ in entries
            ):
                continue
            results[key] = []
            for name, relative, absolute in entries:
                if absolute not in cache:
                    cache[absolute] = digest(absolute)
                results[key].append([name, relative, cache[absolute]])
        return results

    return dict(
        mods=mods, paths=collisions(paths), stream=collisions(stream),
        root_candidates=collisions(deployed_root), lml_targets=collisions(targets),
        manifests=manifests, merge_hashes=merge_hashes,
    )


def index_files(name, folder, files, paths, stream, deployed_root, targets, manifests):
    for relative in files:
        key = relative.lower()
        if key == "meta.ini" or key.endswith(".mohidden"):
            continue
        entry = (name, relative, folder / relative)
        paths[key].append(entry)
        if key.startswith("root/") or (not key.startswith("lml/") and name in ("Physical game", "Overwrite")):
            deployed_root[key.removeprefix("root/")].append(entry)
        parts = key.removeprefix("root/").split("/")
        if parts[0] == "lml" and "stream" in parts and "." in parts[-1]:
            stream[parts[-1]].append(entry)
        if parts[0] == "lml" and parts[-1] == "install.xml":
            try:
                document = ET.parse(entry[2]).getroot()
                directives = [
                    [element.tag, dict(element.attrib), (element.text or "").strip()]
                    for element in document.iter() if element.attrib or (element.text or "").strip()
                ]
                manifests.append([name, relative, directives])
                for element in document.iter():
                    game_path = element.findtext("GamePath")
                    file_path = element.findtext("FilePath")
                    if game_path and file_path:
                        source = entry[2].parent / file_path.strip().replace("\\", "/")
                        if source.is_file():
                            target_key = game_path.strip().replace("\\", "/").lower()
                            targets[target_key].append((name, source.relative_to(folder).as_posix(), source))
                for element in document.iter():
                    if element.tag not in ("StreamingFile", "StreamingFiles") or not element.text:
                        continue
                    source = entry[2].parent / element.text.strip().replace("\\", "/")
                    candidates = [source] if source.is_file() else source.rglob("*")
                    for candidate in candidates:
                        if candidate.is_file():
                            streamed = (name, candidate.relative_to(folder).as_posix(), candidate)
                            bucket = stream[candidate.name.lower()]
                            if streamed not in bucket:
                                bucket.append(streamed)
            except ET.ParseError as error:
                manifests.append([name, relative, str(error)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mo2", type=Path, default=MO2)
    parser.add_argument("--game", type=Path, default=GAME)
    parser.add_argument("--baseline", type=Path, help="compare a previous full JSON audit with the current profile")
    args = parser.parse_args()
    report = audit(args.mo2, args.game)
    if args.baseline:
        report = compare(json.loads(args.baseline.read_text(encoding="utf-8-sig")), report)
    print(json.dumps(report, ensure_ascii=True, indent=2))
