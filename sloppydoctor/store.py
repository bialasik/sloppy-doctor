"""History of disk states on the computer, and file extraction."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .drive import SECTOR, Geometry
from .engine import Scan, describe_file
from .i18n import language, set_language, tr, tr_label

# Before version 1.0 the program was called Floppy Doctor; keep using its folder if there is one.
HISTORY = Path.home() / "FloppyDoctor"
if not HISTORY.is_dir():
    HISTORY = Path.home() / "SloppyDoctor"
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10))}


def save(scan: Scan, folder: Path | None = None) -> Path:
    """Saves a state as a pair of files: .img (contents) and .json (sector verdicts)."""
    folder = folder or HISTORY
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{scan.created[:19].replace(':', '').replace('T', '_')}_" \
           f"{safe_name(scan.label)} ({safe_name(scan.source.rstrip(':'))})"
    name, n = stem, 2
    while (folder / f"{name}.json").exists() or (folder / f"{name}.img").exists():
        name, n = f"{stem}_{n}", n + 1
    meta = {
        "version": 1, "label": scan.label, "created": scan.created, "source": scan.source,
        "geometry": [scan.geo.cyls, scan.geo.heads, scan.geo.spt],
        "status": "".join(map(str, scan.status)), "tries": scan.tries, "ms": scan.ms,
        "errors": {str(k): v for k, v in scan.errors.items()}, "lost": sorted(scan.lost),
    }
    # Image first, description last: a history entry appears only once the data is safe.
    for suffix, payload in ((".img", bytes(scan.data)), (".json", json.dumps(meta).encode())):
        with open(folder / (name + suffix), "xb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
    scan.name = name
    return folder / f"{name}.img"


def load(json_path: Path) -> Scan:
    meta = json.loads(json_path.read_text("utf-8"))
    geo = Geometry(*meta["geometry"])
    data = bytearray(json_path.with_suffix(".img").read_bytes())
    status = bytearray(int(c) for c in meta["status"])
    if len(data) != geo.total * SECTOR or len(status) != geo.total:
        raise ValueError(tr("Damaged history entry: {0}", json_path.name))
    return Scan(geo, meta["label"], meta["created"], meta["source"], data, status, meta["tries"],
                meta["ms"], {int(k): v for k, v in meta["errors"].items()}, set(meta["lost"]),
                json_path.stem)


def history(folder: Path | None = None) -> list[Path]:
    """History entries, newest first."""
    return sorted((folder or HISTORY).glob("*.json"), key=lambda p: p.name, reverse=True)


def title(path: Path) -> str:
    """How a history entry is shown on the list: time, label and drive."""
    date, _, rest = path.stem.partition("_")
    time, _, rest = rest.partition("_")
    if parts := re.fullmatch(r"(.+) \((.+)\)(_\d+)?", rest):
        rest = f"{tr_label(parts[1])} ({tr_label(parts[2])}){parts[3] or ''}"
    return f"{date} {time[:2]}:{time[2:4]}:{time[4:6]}  {rest}"


def load_language():
    try:
        set_language((HISTORY / "language.txt").read_text("utf-8").strip())
    except (OSError, UnicodeDecodeError):
        pass


def save_language():
    HISTORY.mkdir(parents=True, exist_ok=True)
    (HISTORY / "language.txt").write_text(language(), "utf-8")


def safe_name(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "_"
    return f"_{name}" if name.split(".")[0].upper() in RESERVED else name


def extract(scan: Scan, target: Path) -> tuple[int, list[str]]:
    """Saves the files from the image to a folder. Returns (number of files, incomplete ones)."""
    vol = scan.volume()
    if vol is None:
        raise ValueError(tr("The disk has no readable FAT12 file system."))
    damaged, count = [], 0
    for info in vol.files:
        path = target.joinpath(*(safe_name(p) for p in info.path.split("\\")))
        if info.is_dir:
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        stem, n = path, 2
        while path.exists():
            path = stem.with_name(f"{stem.stem} ({n}){stem.suffix}")
            n += 1
        path.write_bytes(vol.read_file(info))
        count += 1
        state = describe_file(scan, info)
        if state != "OK":
            damaged.append(f"{info.path}: {state}")
    if damaged:
        report, n = target / tr("INCOMPLETE_FILES.txt"), 2
        while report.exists():
            report, n = target / tr("INCOMPLETE_FILES ({0}).txt", n), n + 1
        report.write_text("\n".join(damaged) + "\n", "utf-8")
    return count, damaged
