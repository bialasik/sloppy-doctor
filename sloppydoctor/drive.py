"""Access to floppy drives: shared types and errors."""
from __future__ import annotations

from dataclasses import dataclass

from .i18n import tr
from .native import SECTOR, Geo, error_text, explain, lib  # noqa: F401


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
    def native(self) -> Geo:
        return Geo(self.cyls, self.heads, self.spt)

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


def raise_for(code: int, lba: int | None = None):
    """Only some codes describe a damaged spot on the disk. Any other code stops the work, so that an
    unplugged drive does not look like 2880 bad sectors."""
    if lba is not None and lib.is_media_code(code):
        raise SectorError(code, lba)
    kind, message = explain(code)
    raise {3: WriteProtected, 4: AccessDenied}.get(kind, DriveError)(message)
