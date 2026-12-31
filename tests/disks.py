"""Disks for tests: a FAT12 image builder and a simulated drive, both independent of the engine."""
from __future__ import annotations

import random
import struct
import time

from sloppydoctor.drive import DD720, HD120, HD144, SECTOR, DriveError, Geometry, SectorError, raise_for

# geometry -> (sectors/cluster, root directory entries, media byte, sectors/FAT)
STANDARD = {HD144: (1, 224, 0xF0, 9), DD720: (2, 112, 0xF9, 3), HD120: (1, 224, 0xF9, 7)}


def standard_boot(geo: Geometry) -> bytes:
    """A standard (non-bootable) boot sector for the given geometry."""
    spc, root, media, spf = STANDARD[geo]
    boot = bytearray(SECTOR)
    boot[0:3] = b"\xEB\x3C\x90"
    boot[3:11] = b"MSDOS5.0"
    struct.pack_into("<HBHBHHBHHHII", boot, 11, SECTOR, spc, 1, 2, root, geo.total, media, spf,
                     geo.spt, geo.heads, 0, 0)
    boot[38] = 0x29
    boot[43:54] = b"NO NAME    "
    boot[54:62] = b"FAT12   "
    boot[62:66] = b"\xCD\x18\xEB\xFE"
    boot[510:512] = b"\x55\xAA"
    return bytes(boot)


def make_fat12(geo: Geometry, files: dict[str, bytes], label: str = "DEMO") -> bytes:
    """Builds a FAT12 image. Keys are 8.3 names with an optional folder: "DIR\\FILE.TXT"."""
    image = bytearray(geo.total * SECTOR)
    image[:SECTOR] = standard_boot(geo)
    spc, root_entries, media, spf = STANDARD[geo]
    fat, next_free, root_start = [media | 0xF00, 0xFFF], 2, 1 + 2 * spf
    data_start = root_start + root_entries // 16

    def offset_of(cluster: int) -> int:
        return (data_start + (cluster - 2) * spc) * SECTOR

    def allocate(content: bytes) -> int:
        nonlocal next_free
        count = max(1, -(-len(content) // (spc * SECTOR)))
        start = next_free
        assert offset_of(start + count) <= len(image), "too much data for this disk"
        fat.extend([*range(start + 1, start + count), 0xFFF])
        offset = offset_of(start)
        image[offset:offset + len(content)] = content
        next_free += count
        return start

    def dirent(name: str, attr: int, start: int, size: int) -> bytes:
        if name in (".", ".."):
            base, ext = name, ""
        else:
            base, _, ext = name.partition(".")
        raw = base.encode("cp852").ljust(8) + ext.encode("cp852").ljust(3)
        assert len(raw) == 11, name
        return raw + bytes([attr]) + bytes(10) + struct.pack("<HHHI", 0, 0x2A21, start, size)

    root = [label.encode("cp852").ljust(11) + b"\x08" + bytes(20)]
    dirs: dict[str, list[bytes]] = {}
    for path, content in files.items():
        folder, _, name = path.rpartition("\\")
        entry = dirent(name, 0x20, allocate(content) if content else 0, len(content))
        (dirs.setdefault(folder, []) if folder else root).append(entry)
    for folder, entries in dirs.items():
        start = allocate(bytes((len(entries) + 2) * 32))
        body = dirent(".", 0x10, start, 0) + dirent("..", 0x10, 0, 0) + b"".join(entries)
        offset = offset_of(start)
        image[offset:offset + len(body)] = body
        root.append(dirent(folder, 0x10, start, 0))
    assert len(root) <= root_entries
    offset = root_start * SECTOR
    image[offset:offset + 32 * len(root)] = b"".join(root)
    packed = sum(value << 12 * n for n, value in enumerate(fat)).to_bytes(spf * SECTOR, "little")
    image[SECTOR:SECTOR + 2 * spf * SECTOR] = packed * 2
    return bytes(image)


class SimDrive:
    """A floppy disk in memory with faults that behave like real ones.

    Kinds of faults (faults: lba -> (kind, chance of a successful read)):
      data   - damaged data (CRC); rewriting removes the fault
      weak   - reads succeed only sometimes; rewriting removes the fault
      header - destroyed sector header; only formatting the track helps
      soft   - worn surface; comes back to life after many writes (SOFT_WRITES)
      dead   - physically damaged surface; nothing helps
    """

    SOFT_WRITES = 90

    def __init__(self, image: bytes, geo: Geometry,
                 faults: dict[int, tuple[str, float]] | None = None,
                 seed: int = 1, speed: float = 0.0, write_protected: bool = False):
        self.name = "Simulation"
        self.geo = geo
        self.image = bytearray(image)
        self.faults = dict(faults or {})
        self.speed = speed                  # 1.0 = speed of a real drive, 0 = instant
        self.write_protected = write_protected
        self.format_wipes_all = False       # a driver that ignores the track number
        self.format_supported = True
        self.formats_tracks = True          # False: only the whole disk at once, as on macOS
        self.can_force = True
        self.recognized = True              # False: the drive reads only after a format is forced
        self.unplug_after: int | None = None
        self.formatted: list[int] = []
        self.writes: list[int] = []
        self._hits: dict[int, int] = {}
        self._rng = random.Random(seed)
        self._clock = 0.0
        self._forced: Geometry | None = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def close(self):
        pass

    def now(self) -> float:
        return self._clock

    def _spend(self, seconds: float):
        self._clock += seconds
        if self.speed:
            time.sleep(seconds * self.speed)
        if self.unplug_after is not None:
            self.unplug_after -= 1
            if self.unplug_after < 0:
                raise DriveError("The drive was disconnected.")

    def geometry(self) -> Geometry | None:
        return self.geo if self.recognized else None

    def largest_geometry(self) -> Geometry:
        return HD144 if self.geo.spt >= 15 else DD720

    def set_geometry(self, geo: Geometry) -> bool:
        self._forced = geo
        return True

    def check_writable(self):
        if self.write_protected:
            raise_for(19)

    def lock(self):
        pass

    def set_read_retries(self, count: int) -> int | None:
        return 3

    def read(self, lba: int, count: int = 1) -> bytes:
        if (self._forced or (self.geo if self.recognized else None)) != self.geo:
            raise SectorError(1785, lba)
        for i in range(lba, lba + count):
            kind, chance = self.faults.get(i, ("", 1.0))
            if kind and self._rng.random() >= chance:
                self._spend(1.2)
                raise SectorError(27 if kind == "header" else 23, i)
        self._spend(0.08 + 0.011 * count)
        return bytes(self.image[lba * SECTOR:(lba + count) * SECTOR])

    def write(self, lba: int, data: bytes):
        self.check_writable()
        count = len(data) // SECTOR
        self._spend(0.08 + 0.011 * count)
        for n in range(count):
            i = lba + n
            kind = self.faults.get(i, ("", 1.0))[0]
            if kind == "header":
                raise SectorError(27, i)
            if kind == "soft":
                self._hits[i] = self._hits.get(i, 0) + 1
            if kind in ("data", "weak") or self._hits.get(i, 0) >= self.SOFT_WRITES:
                self.faults.pop(i, None)
            self.image[i * SECTOR:(i + 1) * SECTOR] = data[n * SECTOR:(n + 1) * SECTOR]
            self.writes.append(i)

    def format_track(self, geo: Geometry, track: int):
        self.check_writable()
        if not self.format_supported or not self.formats_tracks:
            raise SectorError(50, track * geo.spt)
        self._format(geo, track)

    def format_disk(self, geo: Geometry):
        self.check_writable()
        if not self.format_supported:
            raise SectorError(50, 0)
        for track in range(geo.tracks):
            self._format(geo, track)

    def _format(self, geo: Geometry, track: int):
        self._spend(0.4)
        self.formatted.append(track)
        self._forced = geo
        for t in range(geo.tracks) if self.format_wipes_all else (track,):
            for i in geo.track_lbas(t):
                self.image[i * SECTOR:(i + 1) * SECTOR] = b"\xF6" * SECTOR
                if self.faults.get(i, ("",))[0] not in ("dead", "soft"):
                    self.faults.pop(i, None)
