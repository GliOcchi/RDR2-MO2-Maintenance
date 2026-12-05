"""Compare keyed XML resources from the original archives."""

from collections import Counter
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile


DOWNLOADS = Path(r"D:\Downloads\Wabbajack Downloads\RDR2")


def archive_bytes(pattern, suffix):
    archives = list(DOWNLOADS.glob(pattern))
    if len(archives) != 1:
        raise ValueError((pattern, archives))
    with ZipFile(archives[0]) as archive:
        paths = [p for p in archive.namelist() if p.casefold().endswith(suffix.casefold())]
        if len(paths) != 1:
            raise ValueError((suffix, paths))
        return archive.read(paths[0])


def xml(data):
    normalized = re.sub(rb"<(/?)(0x[0-9a-fA-F]+)(?=[\s/>])", rb"<\1UNK_MEMBER_\2", data)
    return ET.fromstring(normalized)


def index(root):
    nodes = {}

    def walk(node, key):
        nodes[key] = node
        seen = Counter()
        for child in node:
            name = child.get("key") or child.findtext("Name") or child.findtext("Id")
            name = (name or "").strip()
            identity = (child.tag, name)
            seen[identity] += 1
            walk(child, key + ((child.tag, name, seen[identity]),))

    walk(root, ((root.tag, "", 1),))
    return nodes


def fields(node):
    return sorted(node.attrib.items()), (node.text or "").strip()


def damage_sources():
    member = "/common/data/ai/peddamageinfo.meta"
    return {
        "stable": archive_bytes("Ped Damage Overhaul Reloaded*1.38.2*.zip", member),
        "dev": archive_bytes("PDO Reloaded 1.39*.zip", member),
        "compat": archive_bytes("PDOR Compatibility Patches*.zip", "WhyEm's Blood/peddamageinfo.meta"),
        "whyem": archive_bytes("WhyEm's BloodCrave*.zip", "bloodHaemorrhage/peddamageinfo.meta"),
    }


if __name__ == "__main__":
    trees = {k: index(xml(data)) for k, data in damage_sources().items()}
    stable = trees["stable"]
    for name, other in trees.items():
        changed = {key for key in stable.keys() & other.keys() if fields(stable[key]) != fields(other[key])}
        print(name, "changed", len(changed), "added", len(other.keys() - stable.keys()),
              "removed", len(stable.keys() - other.keys()))
        print(Counter(key[-1][0] for key in changed).most_common(18))
    overlap = [key for key in stable.keys() & trees["compat"].keys() & trees["dev"].keys()
               if fields(stable[key]) != fields(trees["compat"][key])
               and fields(stable[key]) != fields(trees["dev"][key])
               and fields(trees["dev"][key]) != fields(trees["compat"][key])]
    print("independent conflicting fields", len(overlap))
    print(Counter(key[-1][0] for key in overlap).most_common(18))
