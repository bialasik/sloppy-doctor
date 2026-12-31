"""Access to floppy drives: shared types, error codes and a simulated drive."""
from __future__ import annotations

import random
import time
from dataclasses import dataclass

from .i18n import tr

SECTOR = 512


@dataclass(frozen=True)
class Geometry:
    cyls: int
    heads: int
    spt: int

    @property
    def total(self) -> int:
        return self.cyls * self.heads * self.spt

    @property
    def tracks(self) -> int:
        return self.cyls * self.heads

    def chs(self, lba: int) -> tuple[int, int, int]:
        """LBA -> (cylinder, side, sector counted from 1)."""
        track, sector = divmod(lba, self.spt)
        cyl, head = divmod(track, self.heads)
        return cyl, head, sector + 1

    def lba(self, cyl: int, head: int, sector: int) -> int:
        return (cyl * self.heads + head) * self.spt + sector - 1

    def track_lbas(self, track: int) -> range:
        return range(track * self.spt, (track + 1) * self.spt)

    @property
    def name(self) -> str:
        return tr(FORMATS.get(self, (f"{self.cyls}/{self.heads}/{self.spt}", 0))[0])

    @property
    def media_type(self) -> int:
        """The WinAPI MEDIA_TYPE value needed to format tracks."""
        return FORMATS.get(self, ("", 0))[1]


HD144 = Geometry(80, 2, 18)
DD720 = Geometry(80, 2, 9)
HD120 = Geometry(80, 2, 15)
FORMATS = {HD144: ("1.44 MB", 2), DD720: ("720 KB", 5), HD120: ("1.2 MB", 17)}


class DriveError(Exception):
    """An error after which there is no point in going on (no disk, drive unplugged...)."""


class AccessDenied(DriveError):
    pass


class WriteProtected(DriveError):
    pass


class SectorError(Exception):
    """A read/write error in one spot on the disk - the operation can continue."""

    def __init__(self, code: int, lba: int):
        self.code, self.lba = code, lba
        super().__init__(tr("sector {0}: {1}", lba, error_text(code)))


ERROR_TEXT = {
    5: "access denied",
    19: "the disk is write-protected",
    21: "the drive is not ready (no disk?)",
    23: "data error (CRC)",
    25: "the head cannot find the track",
    27: "sector not found",
    29: "write error",
    30: "read error",
    31: "the device reports a failure",
    121: "the drive timed out",
    1110: "the disk was changed",
    1112: "no disk in the drive",
    1117: "I/O error",
    1122: "sector header not found",
    1123: "wrong track number in the sector header",
    1785: "unrecognized or unformatted disk",
}
# Only these codes describe a damaged spot on the disk. Any other code stops the work,
# so that an unplugged drive does not look like 2880 bad sectors.
MEDIA_CODES = {23, 25, 27, 29, 30, 31, 121, 1117, 1122, 1123, 1785}


def error_text(code: int) -> str:
    return tr(ERROR_TEXT[code]) if code in ERROR_TEXT else tr("system error {0}", code)


def raise_for(code: int, lba: int | None = None):
    if code == 19:
        raise WriteProtected(tr("The disk is write-protected. Close the write-protect tab in the "
                                "corner of the disk and try again."))
    if code == 5:
        raise AccessDenied(tr("The system denied access to the drive."))
    if lba is not None and code in MEDIA_CODES:
        raise SectorError(code, lba)
    text = error_text(code)
    raise DriveError(text[0].upper() + text[1:] + ".")


# --------------------------------------------------------------------------- simulator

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
                 faults: dict[int, tuple[str, float]] | None = None, seed: int = 1, speed: float = 0.0, write_protected: bool = False):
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
                raise DriveError(tr("The drive was disconnected."))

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
