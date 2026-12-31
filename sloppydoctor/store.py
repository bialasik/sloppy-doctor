"""History of disk states on the computer, and file extraction."""
from __future__ import annotations

import ctypes
import os
from pathlib import Path

from .engine import Scan, describe_file, taken
from .i18n import language, set_language, tr
from .native import byref, lib, text

# Before version 1.0 the program was called Floppy Doctor; keep using its folder if there is one.
HISTORY = Path.home() / "FloppyDoctor"
if not HISTORY.is_dir():
    HISTORY = Path.home() / "SloppyDoctor"


def save(scan: Scan, folder: Path | None = None) -> Path:
    """Saves a state as a pair of files: .img (contents) and .json (sector verdicts)."""
    folder = folder or HISTORY
    folder.mkdir(parents=True, exist_ok=True)
    source, buffer, length = byref(scan.native()), ctypes.create_string_buffer(160), ctypes.c_int()
    lib.file_name(source, buffer)
    name = stem = buffer.value.decode()
    n = 2
    while (folder / f"{name}.json").exists() or (folder / f"{name}.img").exists():
        name, n = f"{stem}_{n}", n + 1
    memory = lib.json(source, byref(length))
    description = ctypes.string_at(memory, length.value)
    lib.free(memory)
    # Image first, description last: a history entry appears only once the data is safe.
    for suffix, payload in ((".img", bytes(scan.data)), (".json", description)):
        with open(folder / (name + suffix), "xb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
    scan.name = name
    return folder / f"{name}.img"


def load(json_path: Path) -> Scan:
    data = json_path.with_suffix(".img").read_bytes()
    found = lib.parse(json_path.read_bytes(), data, len(data), json_path.stem.encode())
    if not found:
        raise ValueError(tr("Damaged history entry: {0}", json_path.name))
    try:
        scan = taken(found)
    finally:
        lib.scan_free(found)
    scan.name = json_path.stem
    return scan


def history(folder: Path | None = None) -> list[Path]:
    """History entries, newest first."""
    return sorted((folder or HISTORY).glob("*.json"), key=lambda p: p.name, reverse=True)


def title(path: Path) -> str:
    """How a history entry is shown on the list: time, label and drive."""
    return text(lib.title, path.stem.encode())


def load_language():
    try:
        set_language((HISTORY / "language.txt").read_text("utf-8").strip())
    except (OSError, UnicodeDecodeError):
        pass


def save_language():
    HISTORY.mkdir(parents=True, exist_ok=True)
    (HISTORY / "language.txt").write_text(language(), "utf-8")


def safe_name(name: str) -> str:
    return text(lib.safe_name, name.encode())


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
