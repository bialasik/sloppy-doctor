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


def mount_on_mac(image: bytearray, geo: Geometry, number: int):
    """What macOS writes to a disk just by mounting it: a log in the folder .fseventsd. Every mount
    puts a file with a new number in a new cluster, removes the previous one and touches the FAT."""
    spc, root_entries, _, spf = STANDARD[geo]
    root = (1 + 2 * spf) * SECTOR
    data = root + root_entries * 32
    fat = int.from_bytes(image[SECTOR:(1 + spf) * SECTOR], "little")
    count = (len(image) - data) // (spc * SECTOR)

    def free() -> int:
        return next(c for c in range(2, count + 2) if not fat >> 12 * c & 0xFFF)

    def offset(cluster: int) -> int:
        return data + (cluster - 2) * spc * SECTOR

    def dirent(name: bytes, attr: int, start: int, size: int = 0) -> bytes:
        return name + bytes([attr]) + bytes(14) + struct.pack("<HI", start, size)
    short, entries = b"FSEVEN~1   ", range(root, data, 32)
    found = next((i for i in entries if image[i:i + 11] == short), None)
    if found is None:
        folder = free()
        fat |= 0xFFF << 12 * folder
        check = 0
        for c in short:
            check = ((check & 1) << 7 | check >> 1) + c & 0xFF
        wide = ".fseventsd".encode("utf-16-le") + bytes(2) + b"\xFF" * 4
        found = next(i for i in entries if not image[i]) + 32
        image[found - 32:found] = (b"\x41" + wide[:10] + b"\x0F\0" + bytes([check]) + wide[10:22] + bytes(2)
                                   + wide[22:26])
        image[found:found + 32] = dirent(short, 0x12, folder)
        image[offset(folder):offset(folder) + 64] = dirent(b".          ", 0x10, folder) + dirent(b"..         ", 0x10, 0)
    folder = int.from_bytes(image[found + 26:found + 28], "little")
    log = offset(folder) + 64
    new, old = free(), int.from_bytes(image[log + 26:log + 28], "little")
    fat = (fat | 0xFFF << 12 * new) & ~((0xFFF if old else 0) << 12 * old)
    image[log:log + 32] = dirent(b"%08d   " % number, 0x20, new, 400)
    image[offset(new):offset(new) + 400] = random.Random(number).randbytes(400)
    image[SECTOR:root] = fat.to_bytes(spf * SECTOR, "little") * 2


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
        self.formats_tracks = True          # False: as on macOS, which cannot create tracks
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

    def _format(self, geo: Geometry, track: int):
        self._spend(0.4)
        self.formatted.append(track)
        self._forced = geo
        for t in range(geo.tracks) if self.format_wipes_all else (track,):
            for i in geo.track_lbas(t):
                self.image[i * SECTOR:(i + 1) * SECTOR] = b"\xF6" * SECTOR
                if self.faults.get(i, ("",))[0] not in ("dead", "soft"):
                    self.faults.pop(i, None)
