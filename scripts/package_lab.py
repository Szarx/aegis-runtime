"""Package only the reviewed Trace Lab distribution and its notices."""

import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = ("aegis-lab.html", "aegis-compare.mjs", "NOTICES.txt")


def package():
    version = json.loads((ROOT / "dashboard/package.json").read_text("utf-8"))["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected a numbered preview")
    build = ROOT / "dashboard/build"
    entries = {}
    for name in FILES:
        path = build / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
            raise ValueError("Rebuild with npm run lab")
        entries[name] = path.read_bytes()
    entries["START.md"] = (ROOT / "docs/trace-lab-start.md").read_bytes()
    dest = ROOT / "artifacts" / ("aegis-trace-lab-" + version + ".zip")
    dest.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(dest, "x") as archive:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(dest) as archive:
        if archive.namelist() != list(entries) or any(archive.read(k) != v for k, v in entries.items()):
            raise ValueError("Archive does not match build")
    print(dest.name, dest.stat().st_size, hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    package()
