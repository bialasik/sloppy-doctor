"""Scanning, data rescue, repair and comparison of floppy disks."""
from __future__ import annotations

import os
import statistics
import struct
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from .drive import FORMATS, SECTOR, DriveError, Geometry, SectorError, error_text
from .fat import (BAD_CLUSTER, EMPTY_DIR_SECTOR, STANDARD, Fat12, FileInfo, NotFat, PoolLayout,
                  pool_layout, standard_boot)
from .i18n import tr

UNREAD, OK, WEAK, BAD = range(4)

Progress = Callable[[float, str, range], None]


def _quiet(_fraction, _text, _lbas):
    pass


def _never() -> bool:
    return False


class DiskChanged(DriveError):
    pass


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

    def store(self, lba: int, data: bytes):
        self.data[lba * SECTOR:(lba + 1) * SECTOR] = data

    def having(self, *statuses: int) -> list[int]:
        return [i for i, s in enumerate(self.status) if s in statuses]

    @property
    def complete(self) -> bool:
        return UNREAD not in self.status

    @property
    def unreadable(self) -> set[int]:
        return set(self.having(BAD, UNREAD))

    def volume(self) -> Fat12 | None:
        try:
            return Fat12(self.data, self.geo, self.unreadable)
        except NotFat:
            return None


def file_state(scan: Scan, info: FileInfo) -> tuple[int, int]:
    """(unreadable sectors, sectors with lost contents) in the given file."""
    bad = sum(scan.status[i] in (BAD, UNREAD) for i in info.lbas)
    return bad, sum(i in scan.lost for i in info.lbas)


# --------------------------------------------------------------------------- reading

# Measured on a Sony USB-FDU: a track takes 240-270 ms, a sector 208 ms (one revolution),
# and every retry made by the drive itself adds more revolutions of 200 ms each.
FIRST_TRACK_MS, SLOW_TRACK_MS, SLOW_SECTOR_MS = 1500, 700, 700


def _timed_read(drive, lba: int, count: int = 1) -> tuple[bytes, int]:
    start = drive.now()
    data = drive.read(lba, count)
    return data, int((drive.now() - start) * 1000)


def _move_head(drive, geo: Geometry, away_from: int, variant: int = 0, scan: Scan | None = None):
    """Moves the head away from the track. The next tries approach from different sides, and
    the drive cannot return data from its own buffer instead of the disk."""
    cyl = geo.chs(away_from)[0]
    targets = (0, geo.cyls - 1, max(cyl - 1, 0), min(cyl + 1, geo.cyls - 1))
    if scan:                # reading from a dead area would take several seconds
        targets = [c for c in targets if scan.status[geo.lba(c, 0, 1)] != BAD] or targets
    target = targets[variant % len(targets)]
    if target == cyl:
        target = 0 if cyl > geo.cyls // 2 else geo.cyls - 1
    try:
        drive.read(geo.lba(target, 0, 1))
    except SectorError:
        pass


def _read_sector(drive, scan: Scan, lba: int, tries: int, cancel=_never) -> bool:
    """Reads one sector up to `tries` times and stores the result in the scan."""
    for attempt in range(tries):
        if attempt:
            if cancel():
                break
            _move_head(drive, scan.geo, lba, scan.tries[lba], scan)
        scan.tries[lba] += 1
        try:
            data, ms = _timed_read(drive, lba)
        except SectorError as e:
            scan.errors[lba] = e.code
            continue
        scan.store(lba, data)
        scan.ms[lba] = ms
        scan.status[lba] = OK if scan.tries[lba] == 1 else WEAK
        return True
    scan.status[lba] = BAD
    return False


def _set_retries(drive, count: int) -> int | None:
    """Changes the number of retries made by the drive itself; None if that is not possible."""
    try:
        return drive.set_read_retries(count)
    except DriveError:
        return None


# Test spots: different cylinders on both sides, because often only the start of a disk is ruined.
PROBES = [(cyl, head) for cyl in (40, 79, 20, 60, 5, 30) for head in (0, 1)]


def _any_readable(drive, geo: Geometry, cancel=_never) -> bool:
    """Whether the last sector of the track can be read in any of the test spots."""
    old = _set_retries(drive, 0)
    try:
        for cyl, head in PROBES:
            if cancel():
                return False
            try:
                drive.read(geo.lba(cyl, head, geo.spt))
                return True
            except SectorError:
                pass
        return False
    finally:
        if old is not None:
            _set_retries(drive, old)


def detect_format(drive, progress: Progress = _quiet,
                  cancel: Callable[[], bool] = _never) -> tuple[Geometry, bool]:
    """(format, whether anything can be read). Does not rely on Windows recognizing the disk or on
    a FAT: it forces one format after another and checks whether the drive finds sectors."""
    reported = drive.geometry()
    first = reported or drive.largest_geometry()
    for geo in [first] + [g for g in FORMATS if g != first]:
        progress(0, tr("Detecting the disk format: {0}?", geo.name), range(0))
        drive.set_geometry(geo)
        if _any_readable(drive, geo, cancel):
            return geo, True
        if not drive.can_force:
            break
    drive.set_geometry(first)
    return first, False


def blank_scan(geo: Geometry, source: str) -> Scan:
    """State of a disk on which the drive finds no sectors at all."""
    n = geo.total
    return Scan(geo, "Scan", source=source, status=bytearray([BAD]) * n, tries=[1] * n,
                errors=dict.fromkeys(range(n), 1785))


def _find_flaky(drive, scan: Scan, lbas: range, cancel):
    """On a track with errors a sector that was read at the first try may just have been lucky,
    so it is read two more times."""
    for number in range(2):
        for i in [i for i in lbas if scan.status[i] == OK]:
            if cancel():
                return
            try:
                drive.read(i)
            except SectorError as e:
                scan.status[i], scan.errors[i] = WEAK, e.code
            scan.tries[i] += 1


def scan_disk(drive, geo: Geometry, retries: int = 3, label: str = "Scan",
              progress: Progress = _quiet, cancel: Callable[[], bool] = _never,
              on_start: Callable[[Scan], None] | None = None, passes: int = 1,
              base: Scan | None = None, tracks: list[int] | None = None) -> Scan:
    """Reads the whole disk. Tracks are read in one go; those that failed or were suspiciously
    slow (the drive retries by itself) are checked sector by sector.
    `passes` > 1 reads every track several times and catches sectors that read only sometimes.
    With `base` and `tracks` only those tracks are read; the rest is copied from an earlier scan."""
    if base is None:
        scan, tracks = Scan(geo, label, source=drive.name), list(range(geo.tracks))
    else:
        scan = base.copy(label)
        for i in (i for t in tracks for i in geo.track_lbas(t)):
            scan.store(i, bytes(SECTOR))
            scan.status[i], scan.tries[i], scan.ms[i] = UNREAD, 0, 0
            scan.errors.pop(i, None)
    if on_start:
        on_start(scan)
    try:
        drive.read(0)                   # spin up the motor so that it does not distort the timings
    except SectorError:
        pass
    # In a dead area the drive has nothing to retry, and every retry costs more revolutions.
    normal = _set_retries(drive, 1)
    if normal is not None:
        _set_retries(drive, normal)
    hurried = False

    def hurry(on: bool):
        nonlocal hurried
        if normal is not None and hurried != on:
            hurried = on
            _set_retries(drive, 0 if on else normal)

    good_times: list[int] = []
    dead_tracks = 0                     # how many of the latest tracks were completely unreadable
    for done, track in enumerate(tracks):
        if cancel():
            break
        lbas = geo.track_lbas(track)
        cyl, head = divmod(track, geo.heads)
        text = tr("Reading cylinder {0}, side {1}", cyl, head)
        progress(done / len(tracks), text, range(0))
        data, ms = None, 0
        hurry(dead_tracks > 0)
        for number in range(0 if dead_tracks else passes):    # dead area: test sectors only
            if number:
                _move_head(drive, geo, lbas[0], number)
            try:
                data, took = _timed_read(drive, lbas[0], geo.spt)
                ms = max(ms, took)
            except SectorError:
                data = None
                break
        limit = max(SLOW_TRACK_MS, 2.5 * statistics.median(good_times)) if good_times \
            else FIRST_TRACK_MS
        if data is not None and ms <= limit:
            good_times.append(ms)
            scan.data[lbas[0] * SECTOR:(lbas[-1] + 1) * SECTOR] = data
            for i in lbas:
                scan.status[i], scan.tries[i], scan.ms[i] = OK, 1, ms // geo.spt
            dead_tracks = 0
        else:
            # First a quick pass with one try each. After a dead track the next one is probably dead
            # too, so testing two of its sectors is enough.
            in_dead_area = dead_tracks > 0
            hurry(True)
            for i in [lbas[0], lbas[geo.spt // 2]] if in_dead_area else lbas:
                if cancel():
                    break
                progress(done / len(tracks), tr("{0}, sector {1}", text, geo.chs(i)[2]), range(0))
                _read_sector(drive, scan, i, 1)
            if in_dead_area:
                alive = any(scan.status[i] == OK for i in lbas)
                for i in (i for i in lbas if scan.status[i] == UNREAD):
                    if cancel():
                        break
                    if alive:
                        _read_sector(drive, scan, i, 1)
                    else:
                        scan.status[i], scan.tries[i] = BAD, 1
                        scan.errors[i] = scan.errors[lbas[0]]
            failed = [i for i in lbas if scan.status[i] == BAD]
            if len(failed) == geo.spt and not in_dead_area:
                failed = [lbas[0], lbas[geo.spt // 2]]      # confirm with the full number of tries
            elif len(failed) == geo.spt:
                failed = []
            if failed:
                hurry(False)
            more = retries if normal is not None else retries - 1
            for i in failed:                # the list may grow while we go
                if cancel():
                    break
                progress(done / len(tracks), tr("{0}, sector {1}", text, geo.chs(i)[2]), range(0))
                if more and _read_sector(drive, scan, i, more, cancel) and len(failed) == 2:
                    failed += [j for j in lbas if scan.status[j] == BAD and j not in failed]
            dead_tracks = dead_tracks + 1 if all(scan.status[i] == BAD for i in lbas) else 0
            hurry(dead_tracks > 0)
            read = [scan.ms[i] for i in lbas if scan.status[i] == OK]
            if read:
                slow = max(SLOW_SECTOR_MS, 4 * statistics.median(read))
                for i in lbas:
                    if scan.status[i] == OK and scan.ms[i] > slow:
                        scan.status[i] = WEAK
            if data is None:
                _find_flaky(drive, scan, lbas, cancel)
        progress((done + 1) / len(tracks), text, lbas)
    hurry(False)
    return scan


def check_same_disk(drive, scan: Scan):
    """Prevents writing the data of one disk to another."""
    def telling(i):     # a sector with distinctive contents
        return len(set(scan.sector(i))) > 1
    good = [i for i in range(scan.geo.total) if scan.status[i] == OK]
    varied = [i for i in good if telling(i)]
    pool = varied or good
    picks = [i for i in (0, 1, scan.geo.spt + 1) if i in pool]
    picks += pool[::max(1, len(pool) // 4)][:5]
    matched = 0
    for i in dict.fromkeys(picks):
        try:
            data = drive.read(i)
        except SectorError:
            continue
        if data != scan.sector(i):
            raise DiskChanged(tr("The disk in the drive is not the one that was scanned, or its "
                                 "contents have changed since the scan. Scan it again."))
        matched += 1
    if not matched:
        raise DiskChanged(tr("Cannot confirm that this is the same disk: none of the check sectors "
                             "is readable."))


def rescue(drive, scan: Scan, passes: int = 10, progress: Progress = _quiet,
           cancel: Callable[[], bool] = _never) -> list[int]:
    """More attempts to read the bad sectors. Writes nothing to the disk."""
    check_same_disk(drive, scan)
    recovered = []
    todo = scan.having(BAD)
    total = max(1, len(todo) * passes)
    step = 0
    for number in range(passes):
        # Every other pass runs backwards: a different order of head moves may make a sector readable.
        for lba in sorted(todo, reverse=bool(number % 2)):
            if cancel():
                return recovered
            progress(step / total, tr("Pass {0} of {1}, sector {2} (recovered: {3})",
                                      number + 1, passes, lba, len(recovered)), range(0))
            step += 1
            _move_head(drive, scan.geo, lba, number)
            if _read_sector(drive, scan, lba, 1):
                scan.status[lba] = WEAK
                recovered.append(lba)
                progress(step / total, tr("Sector recovered"), range(lba, lba + 1))
        todo = [i for i in todo if scan.status[i] == BAD]
        if not todo:
            break
    return recovered


# --------------------------------------------------------------------------- repair plan

@dataclass
class Plan:
    """What is known about the contents of every sector that needs repair."""
    want: bytearray
    weak: list[int] = field(default_factory=list)       # contents were read, worth refreshing
    from_fat: list[int] = field(default_factory=list)   # restored from the other FAT copy
    from_boot: list[int] = field(default_factory=list)  # standard boot sector
    free: list[int] = field(default_factory=list)       # free space, contents do not matter
    lost: list[int] = field(default_factory=list)       # contents unknown but needed
    fat_lost: list[int] = field(default_factory=list)   # FAT unreadable in both copies
    retired: list[int] = field(default_factory=list)    # already marked as unusable in the FAT
    volume: Fat12 | None = None

    @property
    def unknown(self) -> set[int]:
        return set(self.lost) | set(self.fat_lost)


def make_plan(scan: Scan) -> Plan:
    plan = Plan(bytearray(scan.data), weak=scan.having(WEAK), volume=scan.volume())
    vol = plan.volume
    unreadable = scan.unreadable

    def put(lba, data):
        plan.want[lba * SECTOR:(lba + 1) * SECTOR] = data

    for lba in sorted(unreadable):
        index = vol.fat_index(lba) if vol else None
        if vol is None:
            plan.lost.append(lba)
            put(lba, bytes(SECTOR))
        elif index is not None:
            source = next((s for s in vol.fat_copies(index) if s not in unreadable), None)
            if source is None:
                plan.fat_lost.append(lba)
            else:
                plan.from_fat.append(lba)
                put(lba, scan.sector(source))
        elif lba == 0 and scan.geo in STANDARD:
            plan.from_boot.append(lba)
            put(lba, standard_boot(scan.geo))
        elif vol.is_retired(lba):
            plan.retired.append(lba)
        elif vol.is_free(lba):
            plan.free.append(lba)
            put(lba, bytes(SECTOR))
        else:
            plan.lost.append(lba)
            # Zeros in a directory mean "end of list" and would hide the remaining files.
            put(lba, EMPTY_DIR_SECTOR if lba in vol.dir_lbas else bytes(SECTOR))
    return plan


# --------------------------------------------------------------------------- repair

@dataclass
class Options:
    fix_weak: bool = True
    allow_format: bool = True
    mark_bad: bool = False
    overwrite_lost: bool = False
    force: int = 0                          # force mode: at most this many rounds per track
    contrast: bool = False                  # force mode: only the patterns from CONTRAST
    only: frozenset[int] | None = None      # repair only these sectors


@dataclass
class Report:
    rewritten: list[int] = field(default_factory=list)      # rewriting was enough
    formatted: list[int] = field(default_factory=list)      # formatting the track helped
    revived: list[int] = field(default_factory=list)        # came back to life in force mode
    defects: list[int] = field(default_factory=list)        # physically damaged surface
    skipped: list[int] = field(default_factory=list)    # left alone: contents unknown
    moved: dict[int, int] = field(default_factory=dict)     # old sector -> new sector
    retired: list[int] = field(default_factory=list)        # clusters marked as bad in the FAT
    lost: set[int] = field(default_factory=set)             # written without the original contents
    notes: list[str] = field(default_factory=list)
    cancelled: bool = False


# Patterns with extremely dense and sparse flux changes: alternating them remagnetizes
# the surface, and they are hard to read, so a weak sector will not pass by accident.
PATTERNS = (b"\xAA", b"\x00", b"\x55", b"\xFF", b"\x6D\xB6\xDB", b"\xF6", b"\x4E", b"\x92\x49\x24")
# Alternates the sparsest (4 µs) and the densest (2 µs) flux changes that MFM writes at 1.44 MB.
CONTRAST = (b"\xAA", b"\x00", b"\x55", b"\xFF")
WRITES_PER_SERIES = 24


class _Repairer:
    def __init__(self, drive, scan: Scan, options: Options, progress: Progress, cancel):
        self.drive, self.scan, self.opt = drive, scan, options
        self.progress, self.cancel = progress, cancel
        self.geo = scan.geo
        self.plan = make_plan(scan)
        self.want = self.plan.want
        self.report = Report(lost=set(scan.lost))
        self.can_format = options.allow_format and self.geo.media_type != 0
        self.format_trusted = False
        self.failed: set[int] = set()

    def content(self, lba: int, count: int = 1) -> bytes:
        return bytes(self.want[lba * SECTOR:(lba + count) * SECTOR])

    def write_verified(self, lbas, tries: int = 2) -> list[int]:
        """Writes sectors, moves the head away and reads them back. Returns those that failed."""
        left = list(lbas)
        for attempt in range(tries):
            written = []
            for i in left:
                try:
                    self.drive.write(i, self.content(i))
                    written.append(i)
                except SectorError:
                    pass
            if written:
                _move_head(self.drive, self.geo, written[0], attempt)
            # Three reads: a ruined surface can return correct data once.
            left = [i for i in left
                    if i not in written or not all(self._matches(i) for _ in range(3))]
            if not left:
                break
        return left

    def _matches(self, lba: int) -> bool:
        try:
            return self.drive.read(lba) == self.content(lba)
        except SectorError:
            return False

    def write_track(self, track: int, reads: int = 1) -> list[int]:
        return self.write_run(self.geo.track_lbas(track), reads)

    def write_run(self, lbas: range, reads: int) -> list[int]:
        """Writes and checks consecutive sectors of one track. Returns those that failed."""
        try:
            self.drive.write(lbas[0], self.content(lbas[0], len(lbas)))
            _move_head(self.drive, self.geo, lbas[0])
            if all(self.drive.read(lbas[0], len(lbas)) == self.content(lbas[0], len(lbas))
                   for _ in range(reads)):
                return []
        except SectorError:
            pass
        return self.write_verified(lbas)

    def _witnesses(self, track: int) -> list[int]:
        """Good sectors outside the track: one on the other side, one on another cylinder."""
        cyl = track // self.geo.heads
        near = [i for t in range(cyl * self.geo.heads, (cyl + 1) * self.geo.heads) if t != track
                for i in self.geo.track_lbas(t)]
        far = [i for i in range(self.geo.total) if self.geo.chs(i)[0] != cyl]
        picks = []
        for group in (near, far):
            good = [i for i in group if self.scan.status[i] == OK]
            pick = next((i for i in good if len(set(self.scan.sector(i))) > 1), None)
            if pick is None and good:
                pick = good[0]
            if pick is not None:
                picks.append(pick)
        return picks

    def format_track(self, track: int) -> list[int]:
        """Formats a track and restores its contents. Returns the sectors that are still bad."""
        lbas = self.geo.track_lbas(track)
        witnesses = [] if self.format_trusted else \
            [i for i in self._witnesses(track) if self._matches(i)]
        failed = list(lbas)
        try:
            for _ in range(2):
                try:
                    self.drive.format_track(self.geo, track)
                except SectorError as e:
                    if e.code in (1, 50, 87):
                        self.can_format = False
                        self.report.notes.append(tr("This drive cannot format single tracks, so "
                                                    "that step was skipped."))
                        return self.write_track(track, reads=3)
                if not all(self._matches(i) for i in witnesses):
                    self._restore_everything()
                    return [i for i in lbas if i in self.failed]
                self.format_trusted = self.format_trusted or bool(witnesses)
                failed = self.write_track(track, reads=3)
                if not failed:
                    break
        except DriveError as e:
            raise DriveError(
                tr("{0}\n\nWork was interrupted while restoring track {1}/{2}. Its contents are "
                   "safe in the scan saved before the repair: use \"Write image to disk\".",
                   e, track // self.geo.heads, track % self.geo.heads)) from e
        return failed

    def _restore_everything(self):
        """The driver erased more than it was told to: restore the whole disk from memory."""
        self.can_format = False
        self.report.notes.append(tr("Formatting one track on this drive also erases others. The "
                                    "whole disk was rewritten from the saved copy, and further "
                                    "formatting was turned off."))
        unknown = self.plan.unknown
        for track in range(self.geo.tracks):
            self.progress(track / self.geo.tracks, tr("Restoring the whole disk from the saved copy"), range(0))
            self.failed.update(self.write_track(track))
        self.report.lost |= unknown - self.failed

    # ---- force mode

    def _bad_on_track(self, track: int, want: bytes, suspects, reads: int) -> list[int]:
        """Bad sectors of a track. Suspects first, because a bad sector takes long to read."""
        lbas = self.geo.track_lbas(track)

        def good(i):
            start = (i - lbas[0]) * SECTOR
            try:
                return all(self.drive.read(i) == want[start:start + SECTOR] for _ in range(reads))
            except SectorError:
                return False
        bad = [i for i in sorted(suspects) if not good(i)]
        if bad:
            return bad
        try:
            if all(self.drive.read(lbas[0], len(lbas)) == want for _ in range(reads)):
                return []
        except SectorError:
            pass
        return [i for i in lbas if not good(i)]

    def bombard(self, track: int, suspects: list[int], report_progress) -> list[int]:
        """Formats a track and overwrites it many times until all its sectors hold data.
        The contents come back from the copy at the end, also when stopped.
        Returns the sectors that are still bad."""
        lbas = self.geo.track_lbas(track)
        size, name = len(lbas) * SECTOR, "{}/{}".format(*divmod(track, self.geo.heads))
        content = self.content(lbas[0], len(lbas))
        witnesses = [] if self.format_trusted else \
            [i for i in self._witnesses(track) if self._matches(i)]
        bad, writes, old_retries = list(suspects), 0, None
        patterns = CONTRAST if self.opt.contrast else PATTERNS
        try:
            old_retries = self.drive.set_read_retries(1)
            for series in range(self.opt.force):
                if self.cancel():
                    break
                report_progress(series / self.opt.force, tr("Track {0}: round {1} of up to {2}, "
                                                            "writes: {3}, bad sectors: {4}",
                                                            name, series + 1, self.opt.force, writes, ", ".join(map(str, bad))))
                if self.can_format:
                    try:
                        self.drive.format_track(self.geo, track)
                    except SectorError as e:
                        if e.code in (1, 50, 87):
                            self.can_format = False
                            self.report.notes.append(
                                tr("This drive cannot format single tracks, so only writes were "
                                   "used."))
                    if not all(self._matches(i) for i in witnesses):
                        self._restore_everything()
                    self.format_trusted = self.format_trusted or bool(witnesses)
                    witnesses = []
                for n in range(WRITES_PER_SERIES):
                    if self.cancel():
                        break
                    pattern = patterns[(series + n) % len(patterns)]
                    fill = (pattern * size)[:size]
                    try:
                        self.drive.write(lbas[0], fill)
                    except SectorError:
                        pass
                    writes += 1
                _move_head(self.drive, self.geo, lbas[0])
                bad = self._bad_on_track(track, fill, bad, 3)
                if not bad:     # the pattern holds, but does the real content hold too?
                    self._write_plain(lbas[0], content)
                    _move_head(self.drive, self.geo, lbas[0])
                    bad = self._bad_on_track(track, content, suspects, 5)
                    if not bad:
                        return []
            self._write_plain(lbas[0], content)
            _move_head(self.drive, self.geo, lbas[0])
            return self._bad_on_track(track, content, (), 3)
        except DriveError as e:
            raise DriveError(
                tr("{0}\n\nWork was interrupted while track {1} held test patterns. Its contents "
                   "are safe in the scan saved before the repair: use \"Write image to disk\".",
                   e, name)
            ) from e
        finally:
            try:
                if old_retries is not None:
                    self.drive.set_read_retries(old_retries)
            except DriveError:
                pass

    def _write_plain(self, lba: int, data: bytes):
        try:
            self.drive.write(lba, data)
        except SectorError:             # at least some sectors, when the whole track rejects a write
            for n in range(len(data) // SECTOR):
                try:
                    self.drive.write(lba + n, data[n * SECTOR:(n + 1) * SECTOR])
                except SectorError:
                    pass

    def run_force(self) -> Report:
        """Force mode: the contents of bad sectors are not protected."""
        report, scan = self.report, self.scan
        targets = set(scan.having(BAD, WEAK))
        if self.opt.only is not None:
            targets &= self.opt.only
        tracks = sorted({i // self.geo.spt for i in targets})
        for n, track in enumerate(tracks):
            if self.cancel():
                break
            suspects = [i for i in self.geo.track_lbas(track) if scan.status[i] in (BAD, WEAK)]
            left = self.bombard(track, suspects, lambda part, text, n=n: self.progress(
                (n + part) / len(tracks), text, range(0)))
            self.failed.update(left)
            report.revived += [i for i in suspects if i not in left]
            report.lost |= {i for i in self.plan.unknown
                            if i // self.geo.spt == track and i not in left}
        report.cancelled = self.cancel()
        report.defects = sorted(self.failed)
        return report

    def run(self) -> Report:
        if self.opt.force:
            return self.run_force()
        plan, opt, report = self.plan, self.opt, self.report
        targets = set(plan.from_fat + plan.from_boot + plan.free)
        if opt.fix_weak:
            targets.update(plan.weak)
        if opt.overwrite_lost:
            targets.update(plan.lost)
        # Leave clusters marked as bad alone: somebody already found them faulty.
        if plan.volume:
            targets = {i for i in targets if not plan.volume.is_retired(i)}
        if opt.only is not None:
            targets &= opt.only
        untouchable = plan.unknown - targets
        tracks = sorted({i // self.geo.spt for i in targets})
        for n, track in enumerate(tracks):
            if self.cancel():
                report.cancelled = True
                break
            cyl, head = divmod(track, self.geo.heads)
            self.progress(n / len(tracks), tr("Repairing cylinder {0}, side {1}",
                                              cyl, head), range(0))
            todo = sorted(i for i in targets if i // self.geo.spt == track)
            left = self.write_verified(todo)
            report.rewritten += [i for i in todo if i not in left]
            on_track = set(self.geo.track_lbas(track))
            if left and self.can_format:
                if on_track & untouchable:
                    report.notes.append(
                        tr("Track {0}/{1} was not formatted: it holds sectors whose contents were "
                           "not recovered, and formatting would erase them for good.", cyl, head))
                else:
                    still = self.format_track(track)
                    report.formatted += [i for i in left if i not in still]
                    left = still
            self.failed.update(left)
            self.failed -= on_track - set(left)
        report.rewritten = [i for i in report.rewritten if i not in self.failed]
        report.formatted = [i for i in report.formatted if i not in self.failed]
        report.lost |= set(plan.lost) & set(report.rewritten + report.formatted)
        skipped = untouchable - report.lost
        report.skipped = sorted(skipped if opt.only is None else skipped & opt.only)
        report.defects = sorted(self.failed)
        if report.defects and opt.mark_bad and not report.cancelled:
            self.progress(1.0, tr("Marking damaged areas as unusable"), range(0))
            self.retire_defects()
        return report

    # ---- marking permanently damaged areas as unusable

    def retire_defects(self):
        note = self.report.notes.append
        failed = self.failed
        unusable = failed | (self.plan.unknown - self.report.lost)
        try:
            vol = Fat12(self.want, self.geo, unusable)
        except NotFat:
            note(tr("Damaged areas were not marked, because the disk has no readable FAT12 file "
                    "system."))
            return
        if not vol.boot_ok or vol.fat_missing or \
                any(i in unusable for i in range(vol.root_start)):
            note(tr("Damaged areas were not marked, because the system area of the disk is itself "
                    "damaged. Move the data to another disk."))
            return
        before = bytes(vol.fat)
        spare = [c for c in range(2, vol.cluster_count + 2) if vol.entry(c) == 0 and
                 all(i not in unusable and self.scan.status[i] == OK for i in vol.cluster_lbas(c))]
        by_cluster = {c: f for f in vol.files if not f.is_dir for c in f.clusters}
        entry_updates: set[int] = set()
        moved: dict[int, int] = {}
        hidden = self.plan.unknown - self.report.lost - failed
        for cluster in sorted({c for c in map(vol.cluster_of, failed) if c}):
            old = vol.cluster_lbas(cluster)
            value = vol.entry(cluster)
            if value == BAD_CLUSTER:
                continue
            if value != 0:
                info = by_cluster.get(cluster)
                if info is None:
                    note(tr("Sector {0}: the damaged area holds a folder or data that belongs to "
                            "no file, so it cannot be moved safely.", old[0]))
                    continue
                if hidden & set(old):
                    # Moving it would turn a read error into silent zeros inside the file.
                    note(tr("File {0}: the damaged area was not moved, because the sector next to "
                            "it has unrecovered contents.", info.path))
                    continue
                target = None
                while spare and target is None:
                    candidate = spare.pop(0)
                    new = vol.cluster_lbas(candidate)
                    self.want[new[0] * SECTOR:(new[-1] + 1) * SECTOR] = \
                        self.content(old[0], len(old))
                    if not self.write_verified(new):
                        target = candidate
                if target is None:
                    note(tr("There is no free space to move a part of file {0}.", info.path))
                    continue
                position = info.clusters.index(cluster)
                vol.set_entry(target, value)
                if position:
                    vol.set_entry(info.clusters[position - 1], target)
                else:
                    struct.pack_into("<H", self.want, info.entry_lba * SECTOR + info.entry_off + 26,
                                     target)
                    entry_updates.add(info.entry_lba)
                info.clusters[position] = target
                moved.update(zip(old, vol.cluster_lbas(target)))
            vol.set_entry(cluster, BAD_CLUSTER)
            self.report.retired += old
        if bytes(vol.fat) == before:
            return
        changed = set()
        for i in range(vol.spf):
            new = vol.fat[i * SECTOR:(i + 1) * SECTOR]
            if new != before[i * SECTOR:(i + 1) * SECTOR]:
                for lba in vol.fat_copies(i):
                    self.want[lba * SECTOR:(lba + 1) * SECTOR] = new
                    changed.add(lba)
        broken = self.write_verified(sorted(changed)) + self.write_verified(sorted(entry_updates))
        if broken:
            note(tr("The FAT could not be written completely. Move the data to another disk."))
        self.report.moved = moved
        lost_source = set(self.plan.lost)
        self.report.lost |= {new for old, new in moved.items() if old in lost_source}


def repair(drive, scan: Scan, options: Options, progress: Progress = _quiet,
           cancel: Callable[[], bool] = _never) -> Report:
    """Repairs a disk. The caller must save `scan` to a file first (a copy of the data)."""
    if not scan.complete:
        raise DriveError(tr("The scan is incomplete. Scan the whole disk before repairing it."))
    drive.check_writable()
    drive.lock()
    check_same_disk(drive, scan)
    return _Repairer(drive, scan, options, progress, cancel).run()


def verify(drive, before: Scan, report: Report, retries: int = 3, progress: Progress = _quiet,
           cancel: Callable[[], bool] = _never,
           on_start: Callable[[Scan], None] | None = None, passes: int = 1) -> Scan:
    """An independent, full scan after the repair. This, not the report, shows the disk's state."""
    after = scan_disk(drive, before.geo, retries, "After repair", progress, cancel, on_start, passes)
    after.lost = {i for i in report.lost if after.status[i] in (OK, WEAK)}
    return after


def verify_sectors(drive, before: Scan, report: Report, sectors, retries: int = 3,
                   progress: Progress = _quiet, cancel: Callable[[], bool] = _never,
                   on_start: Callable[[Scan], None] | None = None) -> Scan:
    """A quick check after repairing selected sectors. Reads their whole tracks three times, because
    a write may have harmed the neighbors, plus everything changed by marking areas as unusable."""
    touched = set(sectors) | set(report.moved.values())
    if report.retired:
        touched |= set(range(before.volume().data_start)) | {
            f.entry_lba for f in before.volume().files}
    tracks = sorted({i // before.geo.spt for i in touched})
    after = scan_disk(drive, before.geo, retries, "After sector repair", progress, cancel, on_start,
                      3, before, tracks)
    after.lost = {i for i in report.lost if after.status[i] in (OK, WEAK)}
    return after


def _format_all(drive, geo: Geometry):
    """Formats every track. Before each step yields (part done, cylinder, side) so that the caller
    can show progress or stop. SectorError means that the drive cannot format this disk."""
    if not drive.formats_tracks:
        yield 0, 0, 0
        drive.format_disk(geo)
        return
    for track in range(geo.tracks):
        yield track / geo.tracks, *divmod(track, geo.heads)
        try:
            drive.format_track(geo, track)
        except SectorError as e:
            if e.code in (1, 50, 87):
                raise
            # A damaged track shows up in the check that follows.


def write_image(drive, image: bytes, geo: Geometry, format_first: bool,
                progress: Progress = _quiet, cancel: Callable[[], bool] = _never) -> list[int]:
    """Writes a whole image to a disk. Returns the sectors that could not be written."""
    if len(image) != geo.total * SECTOR:
        raise DriveError(tr("The image size does not match the disk format."))
    drive.check_writable()
    drive.lock()
    worker = _Repairer(drive, Scan(geo, data=bytearray(image)), Options(), progress, cancel)
    worker.want = bytearray(image)
    steps = geo.tracks * (2 if format_first else 1)
    # Format everything first, then write: this is safe even when
    # the driver formats more than one track at a time.
    if format_first:
        try:
            for part, cyl, _ in _format_all(drive, geo):
                if cancel():
                    raise DriveError(tr("Formatting was stopped. The disk does not hold complete "
                                        "data now."))
                progress(part / 2, tr("Formatting cylinder {0}", cyl) if drive.formats_tracks else
                         tr("Formatting the whole disk. This cannot be stopped."), range(0))
        except SectorError as e:
            raise DriveError(tr("This drive cannot format tracks. Format the disk with your "
                                "system's own tool, then write the image without formatting.")) from e
    drive.set_geometry(geo)
    failed = []
    for track in range(geo.tracks):
        if cancel():
            raise DriveError(tr("Writing was stopped. The disk holds only part of the data."))
        progress((steps - geo.tracks + track) / steps, tr("Writing cylinder {0}", track // geo.heads),
                 range(0))
        failed += worker.write_track(track)
    return failed


def _refresh_track(drive, lbas: range, writes: int, cancel):
    """Remagnetizes a track: `writes` writes that alternate the sparsest and densest flux changes.
    Ends with zeros: their dense pattern is the hardest to read, which makes the scan stricter."""
    left = list(lbas)
    for pattern in [CONTRAST[n % len(CONTRAST)] for n in range(writes)] + [b"\0"]:
        if cancel() or not left:
            return
        if len(left) == len(lbas):
            try:
                drive.write(lbas[0], pattern * SECTOR * len(lbas))
                continue
            except SectorError:
                pass
        # One sector on the track rejects writes: refresh the others.
        for i in list(left):
            try:
                drive.write(i, pattern * SECTOR)
            except SectorError:
                left.remove(i)


def low_format(drive, scan: Scan, retries: int = 3, progress: Progress = _quiet,
               cancel: Callable[[], bool] = _never,
               on_start: Callable[[Scan], None] | None = None, refresh: int = 0) -> Scan:
    """Physically formats the whole disk: every track gets new headers and sectors. Also works for
    new disks and disks from other systems. Returns a scan that shows what holds data.
    An incomplete `scan` means the user formats without scanning, so there is nothing to compare.
    `refresh` is the number of strong-contrast writes on every track before it is checked."""
    geo = scan.geo
    # Shares of the progress bar: formatting and scanning each take about as long as 2 writes.
    whole = 4 + (refresh + 1 if refresh else 0)
    interrupted = DriveError(tr("Formatting was stopped. The disk has no file system now, so "
                                "format it again."))
    drive.check_writable()
    drive.lock()
    if not scan.complete:
        pass
    elif scan.having(OK):
        check_same_disk(drive, scan)
    elif _any_readable(drive, geo):
        raise DiskChanged(tr("The disk in the drive is not the one that was scanned: that one had "
                             "no readable sectors. Scan it again."))
    try:
        for part, cyl, head in _format_all(drive, geo):
            if cancel():
                raise interrupted
            progress(part * 2 / whole, tr("Formatting cylinder {0}, side {1}", cyl, head)
                     if drive.formats_tracks else
                     tr("Formatting the whole disk. This cannot be stopped."), range(0))
    except SectorError as e:
        raise DriveError(tr("This drive cannot format this disk as {0}. Choose another format at "
                            "the top of the window and scan the disk again.", geo.name)) from e
    drive.set_geometry(geo)
    for track in range(geo.tracks if refresh else 0):
        cyl, head = divmod(track, geo.heads)
        progress((2 + track / geo.tracks * (refresh + 1)) / whole,
                 tr("Refreshing cylinder {0}, side {1} with strong contrast", cyl, head), range(0))
        _refresh_track(drive, geo.track_lbas(track), refresh, cancel)
        if cancel():
            raise interrupted
    fresh = scan_disk(drive, geo, retries, "After full format",
                      lambda part, text, lbas: progress(1 - (1 - part) * 2 / whole, text, lbas), cancel, on_start,
                      passes=2)
    if not fresh.complete:
        raise DriveError(tr("Checking was stopped. The disk is physically formatted but has no "
                            "file system yet."))
    return fresh


def format_pool(drive, scan: Scan, pool, progress: Progress = _quiet,
                cancel: Callable[[], bool] = _never) -> tuple[PoolLayout, list[int]]:
    """Creates an empty FAT12 in the sectors from `pool` only. The boot sector is always sector 0.
    Returns the layout and the pool sectors that dropped out by rejecting the FAT or directory."""
    if not scan.complete:
        raise DriveError(tr("The scan is incomplete. Scan the whole disk before formatting it."))
    geo, pool, dropped = scan.geo, set(pool) | {0}, []
    serial = int.from_bytes(os.urandom(4), "little")    # tells the system it is a new disk
    layout = pool_layout(geo, pool, serial)     # fails before anything is written
    drive.check_writable()
    drive.lock()
    check_same_disk(drive, scan)
    worker = _Repairer(drive, scan, Options(), progress, cancel)
    while True:
        for lba, data in layout.system.items():
            worker.want[lba * SECTOR:(lba + 1) * SECTOR] = data
        tracks = sorted({i // geo.spt for i in layout.system})
        failed = []
        for n, track in enumerate(tracks):
            if cancel():
                raise DriveError(tr("Formatting was stopped. The disk has no complete file system "
                                    "now. Format it again or write an image from a saved copy."))
            progress(n / len(tracks), tr("Writing the FAT and the root directory"), range(0))
            lbas = [i for i in geo.track_lbas(track) if i in layout.system]
            runs = [[0], lbas[1:]] if lbas[0] == 0 and lbas[1:2] != [1] else [lbas]
            for run in filter(None, runs):
                failed += worker.write_run(range(run[0], run[-1] + 1), 3)
        if not failed:
            return layout, dropped
        if 0 in failed:
            raise DriveError(tr("Sector 0 does not hold data, and the system starts reading there, "
                                "so the disk cannot be formatted. Try force mode on that sector."))
        dropped += failed
        pool -= set(failed)
        try:
            layout = pool_layout(geo, pool, serial)
        except ValueError as e:
            raise DriveError(tr("Sectors {0} did not accept the FAT, and without them: {1}",
                                ", ".join(map(str, failed)), e)) from e


def verify_format(drive, before: Scan, layout: PoolLayout, retries: int = 3,
                  progress: Progress = _quiet, cancel: Callable[[], bool] = _never,
                  on_start: Callable[[Scan], None] | None = None) -> Scan:
    """Reads the tracks changed by formatting again. Other verdicts come from the previous scan."""
    tracks = sorted({i // before.geo.spt for i in layout.system})
    after = scan_disk(drive, before.geo, retries, "After FAT format", progress, cancel, on_start,
                      3, before, tracks)
    after.lost = set()          # the old files are gone anyway
    return after


# --------------------------------------------------------------------------- comparison

CHANGE_NAME = {
    "fixed": "repaired",
    "lost": "working, contents lost",
    "retired": "not used",
    "still": "no improvement",
    "worse": "worse",
    "changed": "contents changed",
}


@dataclass
class Comparison:
    changes: dict[int, str]
    files: list[tuple[str, str, str, str]]      # (path, before, after, result)

    def count(self, kind: str) -> int:
        return sum(v == kind for v in self.changes.values())


def describe_file(scan: Scan, info: FileInfo | None) -> str:
    if info is None:
        return tr("none")
    bad, lost = file_state(scan, info)
    parts = []
    if bad:
        parts.append(tr("unreadable sectors: {0}", bad))
    if lost:
        parts.append(tr("lost sectors: {0}", lost))
    if info.broken_chain:
        parts.append(tr("broken FAT chain"))
    return ", ".join(parts) or "OK"


def compare(before: Scan, after: Scan) -> Comparison:
    if before.geo != after.geo:
        raise ValueError(tr("These scans come from disks with different formats."))
    vol_a, vol_b = before.volume(), after.volume()
    changes: dict[int, str] = {}
    for i in range(before.geo.total):
        a, b = before.status[i], after.status[i]
        if UNREAD in (a, b):
            continue
        if i in after.lost and i not in before.lost:
            changes[i] = "lost"
        elif vol_b and vol_b.is_retired(i) and (b != OK or not (vol_a and vol_a.is_retired(i))):
            changes[i] = "retired"
        elif b < a:
            changes[i] = "fixed"
        elif b > a:
            changes[i] = "worse"
        elif a in (WEAK, BAD):
            changes[i] = "still"
        elif before.sector(i) != after.sector(i):
            changes[i] = "changed"
    files_a = {f.path: f for f in vol_a.files if not f.is_dir} if vol_a else {}
    files_b = {f.path: f for f in vol_b.files if not f.is_dir} if vol_b else {}
    rows = []
    for path in sorted(files_a | files_b):
        fa, fb = files_a.get(path), files_b.get(path)
        state_a, state_b = describe_file(before, fa), describe_file(after, fb)
        if state_a == state_b == "OK":
            same = vol_a.read_file(fa) == vol_b.read_file(fb)
            verdict = tr("unchanged") if same else tr("contents changed")
        elif state_b == "OK":
            verdict = tr("file|repaired") if fa else tr("new")
        elif fb is None:
            verdict = tr("gone")
        else:
            verdict = tr("no improvement") if state_a == state_b else tr("incomplete")
        rows.append((path, state_a, state_b, verdict))
    return Comparison(changes, rows)


def error_name(scan: Scan, lba: int) -> str:
    return error_text(scan.errors[lba]) if lba in scan.errors else ""
