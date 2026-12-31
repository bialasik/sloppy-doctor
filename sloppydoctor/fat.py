"""The FAT12 file system: reading, even from a damaged image, and creating."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .drive import DD720, HD120, HD144, SECTOR, Geometry
from .i18n import tr

BAD_CLUSTER = 0xFF7
POOL_MARK = b"FDOCTOR"          # in the boot sector: formatted within a selection of sectors
# geometry -> (sectors/cluster, root directory entries, media byte, sectors/FAT)
STANDARD = {HD144: (1, 224, 0xF0, 9), DD720: (2, 112, 0xF9, 3), HD120: (1, 224, 0xF9, 7)}
EMPTY_DIR_SECTOR = (b"\xE5" + bytes(31)) * 16


@dataclass
class FileInfo:
    path: str
    size: int
    start: int
    is_dir: bool
    entry_lba: int
    entry_off: int
    clusters: list[int] = field(default_factory=list)
    lbas: list[int] = field(default_factory=list)
    broken_chain: bool = False      # FAT chain broken, looped or unreadable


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


class NotFat(Exception):
    pass


class Fat12:
    """A view of a disk image. `unreadable` are sectors without reliable contents."""

    def __init__(self, data: bytes | bytearray, geo: Geometry, unreadable: set[int] = frozenset()):
        self.data, self.geo, self.unreadable = data, geo, set(unreadable)
        self.boot_ok = 0 not in self.unreadable and self._parse_boot(self.sector(0))
        if not self.boot_ok:
            if geo not in STANDARD or not self._parse_boot(standard_boot(geo)) or \
                    not self._fat_signature():
                raise NotFat(tr("The disk has no readable FAT12 file system."))
        self.fat = self._merged_fat()
        self.files: list[FileInfo] = []
        self._walk()
        self._owners = {lba: f for f in self.files for lba in f.lbas}

    def sector(self, lba: int) -> bytes:
        return bytes(self.data[lba * SECTOR:(lba + 1) * SECTOR])

    def _parse_boot(self, b: bytes) -> bool:
        bps, spc, res, nfats, root, total, media, spf = struct.unpack_from("<HBHBHHBH", b, 11)
        if bps != SECTOR or spc not in (1, 2, 4, 8) or not 1 <= res < self.geo.total or nfats not in (1, 2) \
                or not 0 < root <= 512 or root % 16 or not 0 < spf <= 12 \
                or not 0 < total <= self.geo.total or media < 0xF0:
            return False
        data_start = res + nfats * spf + root // 16
        count = (total - data_start) // spc
        if count <= 0 or (count + 2) * 3 > spf * SECTOR * 2:
            return False
        self.spc, self.nfats, self.spf, self.total, self.media = spc, nfats, spf, total, media
        self.fat_start, self.root_start, self.data_start = res, res + nfats * spf, data_start
        self.cluster_count = count
        self.pool_format = b[66:66 + len(POOL_MARK)] == POOL_MARK
        return True

    def _fat_signature(self) -> bool:
        """Is there really a FAT where it should be (used when the boot sector is missing)."""
        for copy in range(self.nfats):
            lba = self.fat_start + copy * self.spf
            if lba not in self.unreadable:
                return self.sector(lba)[:3] == bytes([self.media, 0xFF, 0xFF])
        return False

    # ---- FAT

    def fat_copies(self, index: int) -> list[int]:
        return [self.fat_start + c * self.spf + index for c in range(self.nfats)]

    def _merged_fat(self) -> bytearray:
        """The FAT put together from both copies: each gives the sectors that could be read."""
        out = bytearray()
        self.fat_missing: set[int] = set()
        self.fat_mismatch: set[int] = set()
        for i in range(self.spf):
            good = [self.sector(s) for s in self.fat_copies(i) if s not in self.unreadable]
            if not good:
                self.fat_missing.add(i)
            elif any(g != good[0] for g in good):
                self.fat_mismatch.add(i)
            out += good[0] if good else bytes(SECTOR)
        return out

    def valid(self, cluster: int) -> bool:
        return 2 <= cluster < self.cluster_count + 2

    def entry(self, cluster: int) -> int | None:
        """Value of a FAT entry, or None when it lies in an unreadable sector."""
        off = cluster * 3 // 2
        if self.fat_missing and {off // SECTOR, (off + 1) // SECTOR} & self.fat_missing:
            return None
        value = self.fat[off] | self.fat[off + 1] << 8
        return value >> 4 if cluster & 1 else value & 0xFFF

    def set_entry(self, cluster: int, value: int):
        off = cluster * 3 // 2
        if cluster & 1:
            self.fat[off] = self.fat[off] & 0x0F | (value & 0x0F) << 4
            self.fat[off + 1] = value >> 4
        else:
            self.fat[off] = value & 0xFF
            self.fat[off + 1] = self.fat[off + 1] & 0xF0 | value >> 8

    def cluster_lbas(self, cluster: int) -> range:
        first = self.data_start + (cluster - 2) * self.spc
        return range(first, first + self.spc)

    def cluster_of(self, lba: int) -> int | None:
        if lba < self.data_start:
            return None
        cluster = (lba - self.data_start) // self.spc + 2
        return cluster if self.valid(cluster) else None

    def chain(self, start: int) -> tuple[list[int], bool]:
        """(clusters, whether the chain is broken)."""
        out, seen, cluster = [], set(), start
        while True:
            if cluster is None or not self.valid(cluster) or cluster in seen:
                return out, True
            out.append(cluster)
            seen.add(cluster)
            cluster = self.entry(cluster)
            if cluster is not None and cluster >= 0xFF8:
                return out, False

    # ---- directories

    def _walk(self):
        self.dir_lbas = set(range(self.root_start, self.data_start))
        self.label = ""
        visited: set[int] = set()
        queue = [("", list(range(self.root_start, self.data_start)))]
        while queue:
            prefix, lbas = queue.pop(0)
            for info in self._read_dir(prefix, lbas):
                self.files.append(info)
                if info.is_dir and info.start not in visited:
                    visited.add(info.start)
                    self.dir_lbas.update(info.lbas)
                    queue.append((info.path + "\\", info.lbas))

    def _read_dir(self, prefix: str, lbas: list[int]):
        lfn: list[tuple[int, int, str]] = []
        for lba in lbas:
            if lba in self.unreadable:
                lfn = []
                continue
            raw = self.sector(lba)
            for off in range(0, SECTOR, 32):
                e = raw[off:off + 32]
                if e[0] == 0:
                    return
                if e[0] == 0xE5:
                    lfn = []
                    continue
                attr = e[11]
                if attr == 0x0F:
                    part = (e[1:11] + e[14:26] + e[28:32]).decode("utf-16-le", "replace")
                    lfn.append((e[0] & 0x3F, e[13], part))
                    continue
                long_name, lfn = self._long_name(lfn, e[:11]), []
                if attr & 0x08:
                    if not prefix:
                        self.label = e[:11].decode("cp852").rstrip()
                    continue
                base = (b"\xE5" + e[1:8] if e[0] == 5 else e[:8]).decode("cp852").rstrip()
                ext = e[8:11].decode("cp852").rstrip()
                name = long_name or (f"{base}.{ext}" if ext else base)
                if name in (".", ".."):
                    continue
                start, size = struct.unpack_from("<HI", e, 26)
                info = FileInfo(prefix + name, size, start, bool(attr & 0x10), lba, off)
                self._fill_chain(info)
                yield info

    @staticmethod
    def _long_name(parts, short: bytes) -> str:
        if not parts:
            return ""
        check = 0
        for byte in short:
            check = ((check & 1) << 7 | check >> 1) + byte & 0xFF
        parts = sorted(parts)
        if [p[0] for p in parts] != list(range(1, len(parts) + 1)) or \
                any(p[1] != check for p in parts):
            return ""
        return "".join(p[2] for p in parts).split("\0")[0]

    def _fill_chain(self, info: FileInfo):
        if info.start == 0 and info.size == 0 and not info.is_dir:
            return
        info.clusters, info.broken_chain = self.chain(info.start)
        if not info.is_dir:
            need = -(-info.size // (self.spc * SECTOR))
            if len(info.clusters) < need:
                info.broken_chain = True
            elif len(info.clusters) >= need:
                info.broken_chain = False
                info.clusters = info.clusters[:max(need, 1)]
        info.lbas = [s for c in info.clusters for s in self.cluster_lbas(c)]

    def read_file(self, info: FileInfo) -> bytes:
        return b"".join(self.sector(s) for s in info.lbas)[:info.size]

    # ---- what a sector belongs to

    def owner(self, lba: int) -> FileInfo | None:
        return self._owners.get(lba)

    def is_free(self, lba: int) -> bool:
        if self.is_skipped(lba):
            return True
        cluster = self.cluster_of(lba)
        if cluster is None:                     # leftover after the last cluster
            return lba >= self.data_start
        return self.entry(cluster) in (0, BAD_CLUSTER) and lba not in self._owners

    def is_skipped(self, lba: int) -> bool:
        """A sector between the boot sector and the FAT, skipped when formatting a selection."""
        return self.pool_format and 0 < lba < self.fat_start

    def is_retired(self, lba: int) -> bool:
        if self.is_skipped(lba):
            return True
        cluster = self.cluster_of(lba)
        return cluster is not None and self.entry(cluster) == BAD_CLUSTER

    def fat_index(self, lba: int) -> int | None:
        if self.fat_start <= lba < self.root_start:
            return (lba - self.fat_start) % self.spf
        return None

    def describe(self, lba: int) -> str:
        if self.is_skipped(lba):
            return tr("not used (before the FAT)")
        if lba < self.fat_start:
            return tr("boot sector")
        if lba < self.root_start:
            return tr("FAT, copy {0}", (lba - self.fat_start) // self.spf + 1)
        if lba < self.data_start:
            return tr("root directory")
        info = self._owners.get(lba)
        if info:
            return tr("folder {0}", info.path) if info.is_dir else tr("file {0}", info.path)
        if self.is_retired(lba):
            return tr("not used (marked in the FAT)")
        if self.is_free(lba):
            return tr("free space")
        return tr("in use, but no file refers to it")


@dataclass
class PoolLayout:
    """An empty file system that uses only the selected sectors."""
    system: dict[int, bytes]        # sectors to write: boot sector, FAT and root directory
    data: list[int]                 # sectors for files
    fat_start: int
    data_start: int
    nfats: int
    root_entries: int


def pool_layout(geo: Geometry, pool: set[int], serial: int = 0) -> PoolLayout:
    """Lays out FAT12 inside a pool of sectors. The system cannot use the rest of the disk: clusters
    outside the pool are marked as bad in the FAT, and sectors before the FAT belong to the
    reserved area. A cluster has one sector, so the pool is reproduced exactly."""
    _, std_root, media, _ = STANDARD[geo]
    spf = -(-(geo.total + 2) * 3 // (2 * SECTOR))
    good = bytearray(geo.total)
    for lba in pool:
        good[lba] = 1
    best = None
    for nfats in (2, 1):
        for root in sorted({std_root, 112, 64, 32, 16}, reverse=True):
            length = nfats * spf + root // 16
            start = good.find(b"\1" * length, 1)
            if start < 0:
                continue
            # Selected sectors in front of the FAT are lost, so what counts is what remains.
            # A second FAT copy is worth up to 20% of the capacity, a full root directory up to 3%.
            score = sum(good[start:]) * (1 if nfats == 2 else 0.8) * (1 if root >= std_root else 0.97)
            if any(good[start + length:]) and (best is None or score > best[0]):
                best = score, start, nfats, root
    if best is None:
        raise ValueError(tr("The selection is too small or too fragmented. The FAT and the root "
                            "directory need at least {0} consecutive sectors, with room for files "
                            "after them.", spf + 1))
    _, start, nfats, root = best
    boot = bytearray(standard_boot(geo))
    struct.pack_into("<BHBH", boot, 13, 1, start, nfats, root)
    struct.pack_into("<H", boot, 22, spf)
    struct.pack_into("<I", boot, 39, serial)
    boot[66:66 + len(POOL_MARK)] = POOL_MARK
    image = bytearray(geo.total * SECTOR)
    image[:SECTOR] = boot
    image[start * SECTOR:start * SECTOR + 3] = bytes([media, 0xFF, 0xFF])
    vol = Fat12(image, geo)
    for cluster in range(2, vol.cluster_count + 2):
        if not good[vol.cluster_lbas(cluster)[0]]:
            vol.set_entry(cluster, BAD_CLUSTER)
    for copy in range(nfats):
        offset = (start + copy * spf) * SECTOR
        image[offset:offset + spf * SECTOR] = vol.fat
    used = [0, *range(start, vol.data_start)]
    return PoolLayout({i: bytes(image[i * SECTOR:(i + 1) * SECTOR]) for i in used},
                      [i for i in range(vol.data_start, geo.total) if good[i]],
                      start, vol.data_start, nfats, root)


def make_fat12(geo: Geometry, files: dict[str, bytes], label: str = "DEMO") -> bytes:
    """Builds a FAT12 image. Keys are 8.3 names with an optional folder: "DIR\\FILE.TXT"."""
    image = bytearray(geo.total * SECTOR)
    image[:SECTOR] = standard_boot(geo)
    spc, root_entries, media, spf = STANDARD[geo]
    for copy in range(2):
        lba = 1 + copy * spf
        image[lba * SECTOR:lba * SECTOR + 3] = bytes([media, 0xFF, 0xFF])
    vol = Fat12(image, geo)
    next_free = 2

    def allocate(content: bytes) -> int:
        nonlocal next_free
        count = max(1, -(-len(content) // (spc * SECTOR)))
        start = next_free
        if start + count > vol.cluster_count + 2:
            raise ValueError(tr("Too much data for this disk"))
        for c in range(start, start + count):
            vol.set_entry(c, c + 1 if c < start + count - 1 else 0xFFF)
        offset = vol.cluster_lbas(start)[0] * SECTOR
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
        offset = vol.cluster_lbas(start)[0] * SECTOR
        image[offset:offset + len(body)] = body
        root.append(dirent(folder, 0x10, start, 0))
    assert len(root) <= root_entries
    offset = vol.root_start * SECTOR
    image[offset:offset + 32 * len(root)] = b"".join(root)
    for copy in range(2):
        offset = (1 + copy * spf) * SECTOR
        image[offset:offset + spf * SECTOR] = vol.fat
    return bytes(image)
