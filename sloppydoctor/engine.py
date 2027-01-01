"""Scanning, data rescue, repair and comparison of floppy disks, and the FAT12 file system.

The work is done by the shared engine (../engine, loaded by native.py). This module only turns its
structures into Python objects, and Python drives into something that the engine can call."""
from __future__ import annotations

import ctypes
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from . import native
from .drive import (FORMATS, SECTOR, AccessDenied, DriveError, Geometry, SectorError, WriteProtected,
                    error_text)
from .i18n import tr
from .native import MAX_SECTORS, byref, lib, text

UNREAD, OK, WEAK, BAD, LOST, RETIRED = range(6)     # the last two only in looks()
WRITES_PER_SERIES = 24

Progress = Callable[[float, str, range], None]


def _quiet(_fraction, _text, _lbas):
    pass


def _never() -> bool:
    return False


class DiskChanged(DriveError):
    pass


ERRORS = {1: DriveError, 2: DiskChanged, 3: WriteProtected, 4: AccessDenied}


def _flags(numbers, size: int = MAX_SECTORS):
    out = (ctypes.c_ubyte * size)()
    for i in numbers or ():
        out[i] = 1
    return out


def _numbers(flags) -> list[int]:
    return [i for i, on in enumerate(bytes(flags)) if on]


def _cut(name: str, size: int) -> bytes:
    """A text that fits in `size` bytes, never cut in the middle of a character."""
    return name.encode()[:size - 1].decode("utf-8", "ignore").encode()


# --------------------------------------------------------------------------- scans

@dataclass
class Scan:
    """Full state of a disk at one moment: a verdict on every sector and its contents."""
    geo: Geometry
    label: str = "Scan"
    created: str = ""
    source: str = ""
    data: bytearray = None
    status: bytearray = None
    tries: list[int] = None
    ms: list[int] = None
    errors: dict[int, int] = field(default_factory=dict)
    lost: set[int] = field(default_factory=set)     # rewritten without the original contents
    name: str = ""                                  # file name in the history

    def __post_init__(self):
        n = self.geo.total
        self.created = self.created or datetime.now().isoformat(timespec="seconds")
        self.data = bytearray(n * SECTOR) if self.data is None else self.data
        self.status = bytearray(n) if self.status is None else self.status
        self.tries = [0] * n if self.tries is None else self.tries
        self.ms = [0] * n if self.ms is None else self.ms

    def copy(self, label: str) -> "Scan":
        return Scan(self.geo, label, "", self.source, bytearray(self.data), bytearray(self.status),
                    list(self.tries), list(self.ms), dict(self.errors), set(self.lost))

    def sector(self, lba: int) -> bytes:
        return bytes(self.data[lba * SECTOR:(lba + 1) * SECTOR])

    def having(self, *statuses: int) -> list[int]:
        return [i for i, s in enumerate(self.status) if s in statuses]

    @property
    def complete(self) -> bool:
        return UNREAD not in self.status

    def covers(self, other: "Scan") -> bool:
        """Whether everything that was read in the other scan was read here too."""
        return all(now != UNREAD or was == UNREAD for now, was in zip(self.status, other.status))

    @property
    def unreadable(self) -> set[int]:
        return set(self.having(BAD, UNREAD))

    def volume(self) -> "Fat12 | None":
        try:
            return Fat12(self.data, self.geo, self.unreadable)
        except NotFat:
            return None

    # The engine works on its own structure; it shares only `data` with this object.

    def native(self) -> native.Scan:
        n = self.geo.total
        out = native.Scan(self.geo.native, _cut(self.label, 40), _cut(self.created, 24), _cut(self.source, 80),
                          _cut(self.name, 160))
        if not isinstance(self.data, bytearray):
            self.data = bytearray(self.data)
        out.buffer = (ctypes.c_ubyte * (n * SECTOR)).from_buffer(self.data)
        out.data = ctypes.addressof(out.buffer)
        ctypes.memmove(out.status, bytes(self.status), n)
        out.tries[:n], out.ms[:n] = [min(v, 65535) for v in self.tries], [min(v, 65535) for v in self.ms]
        for lba, code in self.errors.items():
            out.error[lba] = code
        for lba in self.lost:
            out.lost[lba] = 1
        return out

    def take(self, source: native.Scan, lbas: range | None = None):
        """Copies the state of the given sectors from the structure of the engine."""
        lbas = range(self.geo.total) if lbas is None else lbas
        a, b = lbas.start, lbas.stop
        if source.data and getattr(source, "buffer", None) is None:
            self.data[a * SECTOR:b * SECTOR] = ctypes.string_at(source.data + a * SECTOR, (b - a) * SECTOR)
        self.status[a:b] = bytes(source.status[a:b])
        self.tries[a:b], self.ms[a:b] = source.tries[a:b], source.ms[a:b]
        for i, code in zip(lbas, source.error[a:b]):
            if code:
                self.errors[i] = code
            else:
                self.errors.pop(i, None)
        self.lost = {i for i in self.lost if i not in lbas} | {i for i in lbas if source.lost[i]}


def taken(pointer) -> Scan:
    s = pointer.contents
    scan = Scan(Geometry(s.geo.cyls, s.geo.heads, s.geo.spt), s.label.decode(), s.created.decode(),
                s.source.decode("utf-8", "replace"), name=s.name.decode("utf-8", "replace"))
    scan.take(s)
    return scan


def blank_scan(geo: Geometry, source: str) -> Scan:
    """State of a disk on which the drive finds no sectors at all."""
    n = geo.total
    return Scan(geo, "Scan", source=source, status=bytearray([BAD]) * n, tries=[1] * n,
                errors=dict.fromkeys(range(n), 1785))


def looks(scan: Scan, volume: "Fat12 | None") -> list[int]:
    """The state of every sector as shown on the map."""
    out = (ctypes.c_ubyte * MAX_SECTORS)()
    lib.looks(byref(scan.native()), volume and volume.native, out)
    return list(out[:scan.geo.total])


def error_name(scan: Scan, lba: int) -> str:
    return error_text(scan.errors[lba]) if lba in scan.errors else ""


def describe_scan(scan: Scan, volume: "Fat12 | None") -> str:
    """One line about the whole disk."""
    return text(lib.describe_scan, byref(scan.native()), volume and volume.native)


def describe_file(scan: Scan, info: "FileInfo") -> str:
    return text(lib.describe_file, byref(scan.native()), info.volume.native, info.index)


# --------------------------------------------------------------------------- FAT12

@dataclass
class FileInfo:
    path: str
    size: int
    is_dir: bool
    entry_lba: int
    lbas: list[int]
    broken_chain: bool              # FAT chain broken, looped or unreadable
    volume: "Fat12" = field(repr=False, compare=False)
    index: int = field(repr=False, compare=False)


class NotFat(Exception):
    pass


class Fat12:
    """A view of a disk image. `unreadable` are sectors without reliable contents."""

    native = None

    def __init__(self, data: bytes | bytearray, geo: Geometry, unreadable: set[int] = frozenset()):
        self.data = data if isinstance(data, bytearray) else bytearray(data)
        self._buffer = (ctypes.c_ubyte * (geo.total * SECTOR)).from_buffer(self.data)
        self.native = lib.fat_open(self._buffer, byref(geo.native), _flags(unreadable))
        if not self.native:
            raise NotFat(tr("The disk has no readable FAT12 file system."))
        fat = self.native.contents
        self.geo, self.boot_ok, self.fat_mismatch = geo, bool(fat.boot_ok), bool(fat.mismatch)
        self.data_start, self.cluster_count = fat.data_start, fat.cluster_count
        self.files = []
        for index in range(fat.files):
            f = fat.file[index]
            lbas = [lba for c in f.cluster[:f.clusters] for lba in self.cluster_lbas(c)]
            self.files.append(FileInfo(f.path.decode("utf-8", "replace"), f.size, bool(f.is_dir),
                                       f.entry_lba, lbas, bool(f.broken), self, index))

    def __del__(self):
        if self.native:
            lib.fat_close(self.native)

    def entry(self, cluster: int) -> int:
        """What the FAT says about a cluster; -1 when that is unreadable."""
        return lib.fat_entry(self.native, cluster)

    def set_entry(self, cluster: int, value: int):
        lib.fat_set(self.native, cluster, value)

    def cluster_lbas(self, cluster: int) -> range:
        first = lib.fat_first(self.native, cluster)
        return range(first, first + self.native.contents.spc)

    def cluster_of(self, lba: int) -> int:
        """0 when the sector does not belong to any cluster."""
        return lib.fat_cluster_of(self.native, lba)

    def is_retired(self, lba: int) -> bool:
        return bool(lib.fat_is_retired(self.native, lba))

    def describe(self, lba: int) -> str:
        return text(lib.fat_describe, self.native, lba)

    def read_file(self, info: FileInfo) -> bytes:
        size = min(info.size, len(info.lbas) * SECTOR)
        memory = lib.fat_read_file(self.native, info.index)
        try:
            return ctypes.string_at(memory, size)
        finally:
            lib.free(memory)


@dataclass
class PoolLayout:
    """An empty file system that uses only the selected sectors."""
    system: dict[int, bytes]        # sectors to write: boot sector, FAT and root directory
    fat_start: int
    data_start: int
    nfats: int
    root_entries: int
    space: int                      # sectors for files

    @classmethod
    def taken(cls, layout: native.Layout) -> "PoolLayout":
        """Copies the structure of the engine and releases its memory."""
        system = {i: ctypes.string_at(layout.image + i * SECTOR, SECTOR) for i in _numbers(layout.system)}
        lib.free(layout.image)
        return cls(system, layout.fat_start, layout.data_start, layout.nfats, layout.root_entries, layout.space)


def standard_root(geo: Geometry) -> int:
    """Entries in the root directory of an ordinary disk."""
    return 112 if geo.spt == 9 else 224


def pool_layout(geo: Geometry, pool, serial: int = 0) -> PoolLayout:
    """Lays out FAT12 inside a pool of sectors. ValueError explains why that is impossible."""
    layout, why = native.Layout(), ctypes.create_string_buffer(native.TEXT_SIZE)
    if not lib.pool_layout(byref(geo.native), _flags(pool), serial, byref(layout), why, len(why)):
        raise ValueError(why.value.decode())
    return PoolLayout.taken(layout)


# --------------------------------------------------------------------------- running the engine

class _Job:
    """One operation of the engine. Exceptions cannot pass through C code, so those from the drive
    and from the caller's functions wait in `problem` until the engine has returned."""
    lock = threading.Lock()

    def __init__(self, drive=None, progress: Progress = _quiet, cancel: Callable[[], bool] = _never,
                 on_start: Callable[[Scan], None] | None = None, **values):
        self.drive, self.progress, self.cancel, self.on_start = drive, progress, cancel, on_start
        self.problem: BaseException | None = None
        self.source, self.scan = None, None         # the scan that is being filled in
        self.keep = []                              # memory that the engine uses
        r = self.request = native.Request()
        types = dict(native.Request._fields_)
        r.poll, r.progress = types["poll"](self._poll), types["progress"](self._progress)
        r.live = types["live"](self._live)
        if isinstance(drive, DemoDrive):
            r.drive = drive.native
        elif drive:
            r.drive = ctypes.pointer(self._wrap(drive))
        for name in ("scan", "base"):
            if values.get(name) is not None:
                values[name] = ctypes.pointer(values[name].native())
        for name, value in values.items():
            setattr(r, name, value)
        self.keep.append(values)

    def run(self, operation: str) -> native.Request:
        self.request.operation = native.OPERATIONS.index(operation)
        with self.lock:
            kind = lib.run(byref(self.request))
        if self.problem and not (kind and isinstance(self.problem, DriveError)):
            raise self.problem
        if kind:
            raise ERRORS[kind](self.request.error.decode("utf-8", "replace")) from self.problem
        return self.request

    def result(self, operation: str) -> Scan | None:
        """Runs an operation that returns a scan: the same object that `on_start` got."""
        pointer = self.run(operation).result
        if not pointer:
            return None
        try:
            if self.scan is None:
                return taken(pointer)
            self.scan.take(pointer.contents)
            return self.scan
        finally:
            lib.scan_free(pointer)

    # ---- called by the engine

    def _call(self, function, *args):
        try:
            return function(*args)
        except BaseException as e:  # noqa: BLE001 - raised again in run()
            self.problem = self.problem or e
            return None

    def _poll(self) -> int:
        return int(self.problem is not None or bool(self._call(self.cancel)) or self.problem is not None)

    def _progress(self, permille: int, message: bytes, first: int, end: int):
        if self.scan is not None and end > first:
            self.scan.take(self.source, range(first, end))
        self._call(self.progress, permille / 1000, message.decode("utf-8", "replace"), range(first, end))

    def _live(self, pointer):
        self.source, self.scan = pointer.contents, taken(pointer)
        if self.on_start:
            self._call(self.on_start, self.scan)

    def _wrap(self, drive) -> native.Drive:
        """A structure through which the engine calls a Python drive."""
        def guarded(action) -> int:
            try:
                action()
                return 0
            except SectorError as e:
                return e.code
            except WriteProtected:
                return 19
            except AccessDenied:
                return 5
            except BaseException as e:  # noqa: BLE001 - raised again in run()
                self.problem = self.problem or e
                lib.reason(str(e).encode())
                return -1

        def writable():
            drive.check_writable()
            drive.lock()

        def set_retries(_, count: int) -> int:
            try:
                old = drive.set_read_retries(count)
            except DriveError:
                old = None
            return -1 if old is None else old

        def geometry(_, out) -> int:
            geo = self._call(drive.geometry)
            if geo:
                out[0] = geo.native
            return int(geo is not None)

        def as_geometry(geo: native.Geo) -> Geometry:
            return Geometry(geo.cyls, geo.heads, geo.spt)
        functions = {
            "read": lambda _, lba, count, out: guarded(
                lambda: ctypes.memmove(out, drive.read(lba, count), count * SECTOR)),
            "write": lambda _, lba, count, data: guarded(
                lambda: drive.write(lba, ctypes.string_at(data, count * SECTOR))),
            "format_track": lambda _, geo, track: guarded(lambda: drive.format_track(as_geometry(geo), track)),
            "lock": lambda _: guarded(writable),
            "set_retries": set_retries, "geometry": geometry,
            "set_geometry": lambda _, geo: self._call(drive.set_geometry, as_geometry(geo)),
            "now": lambda _: int((self._call(drive.now) or 0) * 1000),
            "close": lambda _: None,
        }
        types = dict(native.Drive._fields_)
        out = native.Drive(_cut(drive.name, 16), largest=drive.largest_geometry().native,
                           no_format=not drive.formats_tracks, fixed_format=not drive.can_force,
                           **{name: types[name](function) for name, function in functions.items()})
        self.keep.append(out)
        return out


class DemoDrive:
    """The simulated damaged disk of the engine, for trying the program without hardware."""
    name = "Simulation"

    def __init__(self, speed: float = 0.12):
        self.native = lib.demo(round(speed * 100))

    def __del__(self):
        lib.demo_free(self.native)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def close(self):
        pass

    def check_writable(self):
        pass

    def geometry(self) -> Geometry:
        return next(iter(FORMATS))

    largest_geometry = geometry

    def set_geometry(self, geo: Geometry):
        self.native.contents.set_geometry(ctypes.cast(self.native, ctypes.c_void_p), geo.native)


# --------------------------------------------------------------------------- reading

def detect_format(drive, progress: Progress = _quiet,
                  cancel: Callable[[], bool] = _never) -> tuple[Geometry, bool]:
    """(format, whether anything can be read). Does not rely on the system recognizing the disk."""
    r = _Job(drive, progress, cancel).run("detect")
    return Geometry(r.geo.cyls, r.geo.heads, r.geo.spt), bool(r.count)


def scan_disk(drive, geo: Geometry, retries: int = 3, label: str = "Scan",
              progress: Progress = _quiet, cancel: Callable[[], bool] = _never,
              on_start: Callable[[Scan], None] | None = None, passes: int = 1,
              base: Scan | None = None, tracks: list[int] | None = None) -> Scan:
    """Reads the whole disk. `passes` > 1 reads every track several times and catches sectors that
    read only sometimes. With `base` and `tracks` only those tracks are read; the rest is copied."""
    return _Job(drive, progress, cancel, on_start, geo=geo.native, retries=retries, label=label.encode(),
                passes=passes, base=base, tracks=_flags(tracks, native.MAX_TRACKS)).result("scan")


def check_same_disk(drive, scan: Scan) -> bool:
    """Prevents writing the data of one disk to another. Returns whether the system has changed
    something on this disk since the scan."""
    return bool(_Job(drive, scan=scan).run("same_disk").count)


def rescue(drive, scan: Scan, passes: int = 10, progress: Progress = _quiet,
           cancel: Callable[[], bool] = _never) -> int:
    """More attempts to read the bad sectors of `scan`. Writes nothing to the disk.
    Returns the number of recovered sectors."""
    job = _Job(drive, progress, cancel, scan=scan, passes=passes)
    job.source, job.scan = job.request.scan.contents, scan
    job.source.buffer = True                # `data` is shared, so there is nothing to copy
    try:
        return job.run("rescue").count
    finally:
        scan.take(job.source)


# --------------------------------------------------------------------------- repair

@dataclass
class Plan:
    """What is known about the contents of every sector that needs repair."""
    weak: list[int]             # contents were read, worth refreshing
    from_fat: list[int]         # restored from the other FAT copy
    from_boot: list[int]        # standard boot sector
    free: list[int]             # free space, contents do not matter
    lost: list[int]             # contents unknown but needed
    fat_lost: list[int]         # FAT unreadable in both copies
    retired: list[int]          # already marked as unusable in the FAT
    volume: Fat12 | None

    @property
    def unknown(self) -> set[int]:
        return set(self.lost) | set(self.fat_lost)


def make_plan(scan: Scan) -> Plan:
    kinds = bytes(_Job(scan=scan).run("plan").kind)
    return Plan(*([i for i, k in enumerate(kinds) if k == kind] for kind in range(1, 8)), scan.volume())


@dataclass
class Options:
    fix_weak: bool = True
    allow_format: bool = True
    mark_bad: bool = False
    overwrite_lost: bool = False
    force: int = 0                          # force mode: at most this many rounds per track
    contrast: bool = False                  # force mode: only the AA / 00 / 55 / FF patterns
    only: frozenset[int] | None = None      # repair only these sectors

    @property
    def native(self) -> native.Options:
        only = None if self.only is None else _flags(self.only)
        return native.Options(self.fix_weak, self.allow_format, self.mark_bad, self.overwrite_lost,
                              self.force, self.contrast, only)


@dataclass
class Report:
    rewritten: list[int] = field(default_factory=list)      # rewriting was enough
    formatted: list[int] = field(default_factory=list)      # formatting the track helped
    revived: list[int] = field(default_factory=list)        # came back to life in force mode
    defects: list[int] = field(default_factory=list)        # physically damaged surface
    skipped: list[int] = field(default_factory=list)        # left alone: contents unknown
    retired: list[int] = field(default_factory=list)        # clusters marked as bad in the FAT
    lost: list[int] = field(default_factory=list)           # written without the original contents
    moved: dict[int, int] = field(default_factory=dict)     # old sector -> new sector
    notes: list[str] = field(default_factory=list)
    cancelled: bool = False
    native: native.Report = field(default=None, repr=False, compare=False)

    @classmethod
    def taken(cls, pointer) -> "Report":
        source = native.Report.from_buffer_copy(pointer.contents)
        lib.free(pointer)
        lists = [_numbers(getattr(source, name)) for name, _ in native.Report._fields_[:7]]
        return cls(*lists, {i: new for i, new in enumerate(source.moved) if new >= 0},
                   source.notes.decode().splitlines(), bool(source.cancelled), source)


def repair(drive, scan: Scan, options: Options, progress: Progress = _quiet,
           cancel: Callable[[], bool] = _never) -> Report:
    """Repairs a disk. The caller must save `scan` to a file first (a copy of the data)."""
    return Report.taken(_Job(drive, progress, cancel, scan=scan, options=options.native).run("repair").report)


def renew(drive, scan: Scan, options: Options, retries: int = 3, progress: Progress = _quiet,
          cancel: Callable[[], bool] = _never, on_start: Callable[[Scan], None] | None = None) -> Scan | None:
    """A copy of the disk that can be safely written back to it, for repair() and the formatting
    functions. Reads again what the system has changed since the scan and, for force mode without a full
    scan, the tracks it needs. None means that `scan` is good as it is. When stopped, the result is not
    complete and must not be used."""
    return _Job(drive, progress, cancel, on_start, scan=scan, options=options.native,
                retries=retries).result("renew")


def describe_report(report: Report, options: Options) -> str:
    return text(lib.describe_report, byref(report.native), byref(options.native))


def verify(drive, before: Scan, report: Report, retries: int = 3, progress: Progress = _quiet,
           cancel: Callable[[], bool] = _never,
           on_start: Callable[[Scan], None] | None = None, passes: int = 1) -> Scan:
    """An independent, full scan after the repair. This, not the report, shows the disk's state."""
    return _Job(drive, progress, cancel, on_start, scan=before, report=ctypes.pointer(report.native),
                retries=retries, passes=passes).result("verify")


def verify_sectors(drive, before: Scan, report: Report, sectors, retries: int = 3,
                   progress: Progress = _quiet, cancel: Callable[[], bool] = _never,
                   on_start: Callable[[Scan], None] | None = None) -> Scan:
    """A quick check after repairing selected sectors: reads their whole tracks three times."""
    return _Job(drive, progress, cancel, on_start, scan=before, report=ctypes.pointer(report.native),
                sectors=_flags(sectors), retries=retries).result("verify_sectors")


# --------------------------------------------------------------------------- writing whole disks

def write_image(drive, image: bytes, geo: Geometry, format_first: bool,
                progress: Progress = _quiet, cancel: Callable[[], bool] = _never, only=None) -> int:
    """Writes a whole image to a disk, or just the tracks that have all their sectors in `only`.
    Returns the number of sectors that could not be written."""
    if len(image) != geo.total * SECTOR:
        raise DriveError(tr("The image size does not match the disk format."))
    buffer = ctypes.create_string_buffer(bytes(image), len(image))
    return _Job(drive, progress, cancel, geo=geo.native, image=ctypes.addressof(buffer),
                count=int(format_first),
                sectors=_flags(range(geo.total) if only is None else only)).run("write_image").count


def low_format(drive, scan: Scan, retries: int = 3, progress: Progress = _quiet,
               cancel: Callable[[], bool] = _never,
               on_start: Callable[[Scan], None] | None = None, refresh: int = 0) -> Scan:
    """Physically formats the whole disk: every track gets new headers and sectors. Also works for
    new disks and disks from other systems. Returns a scan that shows what holds data.
    An incomplete `scan` means the user formats without scanning, so there is nothing to compare.
    `refresh` is the number of strong-contrast writes on every track before it is checked."""
    return _Job(drive, progress, cancel, on_start, scan=scan, retries=retries,
                count=refresh).result("low_format")


def format_pool(drive, scan: Scan, pool, progress: Progress = _quiet,
                cancel: Callable[[], bool] = _never) -> tuple[PoolLayout, list[int]]:
    """Creates an empty FAT12 in the sectors from `pool` only. The boot sector is always sector 0.
    Returns the layout and the pool sectors that dropped out by rejecting the FAT or directory."""
    serial = int.from_bytes(os.urandom(4), "little")    # tells the system it is a new disk
    r = _Job(drive, progress, cancel, scan=scan, sectors=_flags(pool), serial=serial).run("format_pool")
    return PoolLayout.taken(r.layout), _numbers(r.kind)


def verify_format(drive, before: Scan, layout: PoolLayout, retries: int = 3,
                  progress: Progress = _quiet, cancel: Callable[[], bool] = _never,
                  on_start: Callable[[Scan], None] | None = None) -> Scan:
    """Reads the tracks changed by formatting again. Other verdicts come from the previous scan."""
    return _Job(drive, progress, cancel, on_start, scan=before, retries=retries,
                layout=native.Layout(system=_flags(layout.system))).result("verify_format")


# --------------------------------------------------------------------------- comparison

KINDS = ("", "fixed", "lost", "retired", "still", "worse", "changed")
CHANGE_NAME = {kind: lib.change_name(i).decode() for i, kind in enumerate(KINDS) if kind}


@dataclass
class Comparison:
    changes: dict[int, str]
    files: list[tuple[str, str, str, str]]      # (path, before, after, result)

    def count(self, kind: str) -> int:
        return sum(v == kind for v in self.changes.values())


def compare(before: Scan, after: Scan) -> Comparison:
    if before.geo != after.geo:
        raise ValueError(tr("These scans come from disks with different formats."))
    volumes = before.volume(), after.volume()
    pair = [value for scan, volume in zip((before, after), volumes)
            for value in (byref(scan.native()), volume and volume.native)]
    changes, count = (ctypes.c_ubyte * MAX_SECTORS)(), ctypes.c_int()
    lib.compare(*pair, changes)
    table = lib.compare_files(*pair, byref(count))
    files = [tuple(value.decode("utf-8", "replace") for value in (f.path, f.before, f.after, f.verdict))
             for f in table[:count.value]]
    lib.free(table)
    return Comparison({i: KINDS[k] for i, k in enumerate(changes) if k}, files)
