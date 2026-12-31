"""Floppy drives on macOS: raw sectors through /dev/rdiskN.

macOS gives programs no way to send commands to the drive. Compared with Windows there is no
formatting of single tracks, no forcing of a format and no control over the drive's own retries.
"""
from __future__ import annotations

import ctypes
import errno
import fcntl
import os
import plistlib
import re
import socket
import struct
import subprocess
import time

from .drive import DD720, FORMATS, HD144, SECTOR, DriveError, Geometry, SectorError, raise_for
from .i18n import tr

# From <sys/disk.h>: _IOR/_IOW/_IOWR('d', number, size).
GET_BLOCK_SIZE = 0x40000000 | 4 << 16 | ord("d") << 8 | 24
GET_BLOCK_COUNT = 0x40000000 | 8 << 16 | ord("d") << 8 | 25
FORMAT = 0x80000000 | 16 << 16 | ord("d") << 8 | 26
GET_FORMAT_CAPACITIES = 0xC0000000 | 16 << 16 | ord("d") << 8 | 26
SIZES = {geo.total * SECTOR for geo in FORMATS}


def _info(name: str) -> dict:
    """What `diskutil info` knows about a disk; empty when there is no such disk."""
    out = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", name], capture_output=True).stdout
    try:
        info = plistlib.loads(out)
    except (plistlib.InvalidFileException, ValueError):
        return {}
    return {} if info.get("Error") else info


def _size(info: dict) -> int:
    return info.get("IOKitSize", info.get("TotalSize", info.get("Size", -1)))


def is_floppy(info: dict) -> bool:
    """An external USB disk with exactly the size of a floppy, or 0 when it is unformatted.
    Hard disks and USB sticks never match, so they cannot be overwritten by mistake."""
    return (info.get("BusProtocol") == "USB" and info.get("Internal") is False
            and bool(info.get("WholeDisk")) and (_size(info) in SIZES or _size(info) == 0))


def list_floppies() -> list[str]:
    """Disks in floppy drives, e.g. ["disk4"]. macOS shows a drive only while it holds a disk."""
    names = sorted((n for n in os.listdir("/dev") if re.fullmatch(r"disk\d+", n)),
                   key=lambda n: int(n[4:]))
    return [n for n in names if is_floppy(_info(n))]


def _fail(e: OSError, path: str, lba: int | None = None, writing: bool = False):
    """Turns a system error into one of the program's own errors."""
    if e.errno == errno.EBUSY:
        raise DriveError(tr("Another program is using the disk. Close any file manager windows and "
                            "files opened from it, then try again.")) from e
    if e.errno in (errno.ENXIO, errno.ENODEV, errno.ENOENT) or not os.path.exists(path):
        raise_for(1112)
    code = {errno.EIO: 29 if writing else 23, errno.ETIMEDOUT: 121, errno.EROFS: 19,
            errno.EACCES: 5, errno.EPERM: 5}.get(e.errno)
    if code is None:
        raise DriveError(f"{e.strerror} ({e.errno})") from e
    raise_for(code, lba)


def _authorized_open(path: str, flags: int) -> int:
    """Opens a disk through Apple's authopen: the system asks for an administrator password and
    authopen sends the open file back over a socket."""
    ours, theirs = socket.socketpair()
    with ours:
        with theirs:
            process = subprocess.Popen(
                ["/usr/libexec/authopen", "-stdoutpipe", "-o", str(flags), path],
                stdin=subprocess.DEVNULL, stdout=theirs, stderr=subprocess.DEVNULL)
        _, files, _, _ = socket.recv_fds(ours, 16, 1)
    process.wait()
    if not files:
        raise_for(5)
    return files[0]


class Drive:
    """Raw access to a floppy disk that bypasses the system cache."""

    formats_tracks = False
    can_force = False
    now = staticmethod(time.perf_counter)

    def __init__(self, name: str, write: bool = False):
        self.name = name
        self._write = write
        self._file: int | None = None
        info = _info(name)
        if not info:
            raise DriveError(tr("Drive {0} was not found. Check that it is connected.", name))
        self._writable = bool(info.get("WritableMedia", True))
        if write:
            self.check_writable()
        self._open()

    @property
    def _path(self) -> str:
        return f"/dev/r{self.name}"

    def _open(self):
        if self._write:             # macOS refuses raw writes to a mounted disk
            done = subprocess.run(["/usr/sbin/diskutil", "unmountDisk", self.name],
                                  capture_output=True)
            if done.returncode:
                _fail(OSError(errno.EBUSY, ""), self._path)
        flags = os.O_RDWR if self._write else os.O_RDONLY
        try:
            self._file = os.open(self._path, flags)
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EPERM):
                _fail(e, self._path)
            self._file = _authorized_open(self._path, flags)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self._file is None:
            return
        os.close(self._file)
        self._file = None
        if self._write:             # show the disk in Finder again, if it has a file system
            try:
                subprocess.run(["/usr/sbin/diskutil", "mountDisk", self.name], capture_output=True,
                               timeout=30)
            except subprocess.TimeoutExpired:
                pass

    def _number(self, request: int, layout: str) -> int:
        try:
            raw = fcntl.ioctl(self._file, request, bytes(struct.calcsize(layout)))
        except OSError as e:
            _fail(e, self._path)
        return struct.unpack(layout, raw)[0]

    def geometry(self) -> Geometry | None:
        """Geometry that matches the size of the disk, or None when it is not recognized."""
        size, count = self._number(GET_BLOCK_SIZE, "=I"), self._number(GET_BLOCK_COUNT, "=Q")
        return next((g for g in FORMATS if size == SECTOR and g.total == count), None)

    def _capacities(self) -> list[int]:
        """Sector counts that the drive can format this disk to."""
        room = 32
        buffer = ctypes.create_string_buffer(16 * room)
        request = struct.pack("=QI4x", ctypes.addressof(buffer), room)
        try:
            reply = fcntl.ioctl(self._file, GET_FORMAT_CAPACITIES, request)
        except OSError:
            return []
        count = struct.unpack("=QI4x", reply)[1]
        entries = struct.iter_unpack("=QI4x", buffer.raw[:16 * min(count, room)])
        return [blocks for blocks, size in entries if size == SECTOR]

    def largest_geometry(self) -> Geometry:
        """Format that fits the disk type."""
        return DD720 if max(self._capacities(), default=0) == DD720.total else HD144

    def set_geometry(self, geo: Geometry) -> bool:
        return self.geometry() == geo

    def check_writable(self):
        if not self._writable:
            raise_for(19)

    def lock(self):
        """Nothing to do: an unmounted disk opened for writing is already ours."""

    def set_read_retries(self, count: int) -> int | None:
        return None

    def read(self, lba: int, count: int = 1) -> bytes:
        try:
            data = os.pread(self._file, count * SECTOR, lba * SECTOR)
        except OSError as e:
            _fail(e, self._path, lba)
        if len(data) != count * SECTOR:     # an unformatted disk has no sectors at all
            raise SectorError(27 if data else 1785, lba)
        return data

    def write(self, lba: int, data: bytes):
        try:
            done = os.pwrite(self._file, bytes(data), lba * SECTOR)
        except OSError as e:
            _fail(e, self._path, lba, writing=True)
        if done != len(data):
            raise SectorError(29, lba)

    def format_track(self, geo: Geometry, track: int):
        raise SectorError(50, track * geo.spt)

    def format_disk(self, geo: Geometry):
        """Formats the whole disk. The system then treats it as a new disk, maybe with a new
        number, so it has to be found and opened again."""
        if geo.total not in self._capacities():
            raise SectorError(50, 0)
        others = set(list_floppies()) - {self.name}
        try:
            fcntl.ioctl(self._file, FORMAT, struct.pack("=QI4x", geo.total, SECTOR))
        except OSError as e:
            if e.errno in (errno.ENOTTY, errno.ENOTSUP, errno.EINVAL):
                raise SectorError(50, 0) from e
            _fail(e, self._path)
        os.close(self._file)
        self._file = None
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            time.sleep(1)
            for name in list_floppies():
                if name not in others and _size(_info(name)) == geo.total * SECTOR:
                    self.name = name
                    self._open()
                    return
        raise DriveError(tr("Drive {0} was not found. Check that it is connected.", self.name))
