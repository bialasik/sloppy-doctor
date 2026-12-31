"""Floppy drives on macOS: raw sectors through /dev/rdiskN.

macOS gives programs no way to send commands to the drive. Compared with Windows there is no
forcing of a format and no control over the drive's own retries. There is no physical formatting
either: the system has a call for it (DKIOCFORMAT), but in Apple's drivers for USB drives
(IOUSBMassStorageUFIDevice, IOSCSIBlockCommandsDevice) the functions behind it are empty.
"""
from __future__ import annotations

import errno
import fcntl
import os
import plistlib
import re
import socket
import struct
import subprocess
import tempfile
import time

from .drive import FORMATS, HD144, SECTOR, DriveError, Geometry, SectorError, raise_for
from .i18n import tr

# From <sys/disk.h>: _IOR('d', number, size).
GET_BLOCK_SIZE = 0x40000000 | 4 << 16 | ord("d") << 8 | 24
GET_BLOCK_COUNT = 0x40000000 | 8 << 16 | ord("d") << 8 | 25
SIZES = {geo.total * SECTOR for geo in FORMATS}

# Disks belong to root. This loop runs as root for as long as the program is open and makes the user
# the owner of the disks that the program names, so the system asks for the password only once.
# Other programs of the same user could write to the pipe too, so the loop checks by itself that a
# disk is a floppy in a USB drive. At the end the disks go back to root.
OWNER = """
exec 3< '{pipe}' || exit 1
{{
  given=
  while read -r name <&3; do
    case $name in disk[0-9]|disk[0-9][0-9]|disk[0-9][0-9][0-9]) ;; *) continue ;; esac
    info=$(/usr/sbin/diskutil info -plist $name)
    get() {{ printf %s "$info" | /usr/bin/plutil -extract "$1" raw -o - -; }}
    case "$(get BusProtocol) $(get Internal) $(get WholeDisk) $(get IOKitSize)" in
      {floppies}) ;;
      *) continue ;;
    esac
    /usr/sbin/chown {user} /dev/$name /dev/r$name && given="$given /dev/$name /dev/r$name"
  done
  /usr/sbin/chown root $given
}} > /dev/null 2>&1 &
"""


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


def _as_admin(script: str) -> subprocess.CompletedProcess:
    """Runs a shell script as root. The system asks for an administrator password."""
    return subprocess.run(
        ["/usr/bin/osascript", "-e", "on run argv", "-e", "do shell script (item 1 of argv) with "
         "prompt (item 2 of argv) with administrator privileges", "-e", "end run", script,
         tr("Sloppy Doctor needs an administrator password to read and write floppy disks. It asks "
            "once, and the permission lasts until you close the program.")],
        capture_output=True, text=True)


class _Owner:
    """The program's end of the pipe to the OWNER loop, started when a disk first needs it."""

    def __init__(self):
        self.pipe: int | None = None
        self.works = True

    def start(self) -> bool:
        with tempfile.TemporaryDirectory() as folder:       # only this user can look inside
            path = os.path.join(folder, "disks")
            os.mkfifo(path, 0o600)
            # Open for reading too: otherwise this would wait for the loop. The loop ends when this
            # end closes, also when the program crashes.
            pipe = os.open(path, os.O_RDWR)
            floppies = "|".join(f'"USB false true {size}"' for size in sorted({0} | SIZES))
            done = _as_admin(OWNER.format(pipe=path, floppies=floppies, user=os.getuid()))
        if not done.returncode:
            self.pipe = pipe
            return True
        os.close(pipe)
        if "-128" in done.stderr:           # the user pressed "Cancel"
            raise_for(5)
        return False

    def take(self, name: str) -> bool:
        """Makes the user the owner of a disk; False when that does not work on this system."""
        if self.works and (self.pipe is not None or self.start()):
            os.write(self.pipe, f"{name}\n".encode())
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if os.access(f"/dev/r{name}", os.R_OK | os.W_OK):
                    return True
                time.sleep(0.05)
        self.works = False
        return False


_owner = _Owner()


def _authorized_open(path: str, flags: int) -> int:
    """Opens a disk through Apple's authopen, which asks for a password every time and sends the
    open file back over a socket. Used only when the OWNER loop does not work."""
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
        self._file = self._try_open(flags)
        if self._file is None and _owner.take(self.name):
            self._file = self._try_open(flags)
        if self._file is None:
            self._file = _authorized_open(self._path, flags)

    def _try_open(self, flags: int) -> int | None:
        """None when the user has no permission yet."""
        try:
            return os.open(self._path, flags)
        except PermissionError:
            return None
        except OSError as e:
            _fail(e, self._path)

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

    def largest_geometry(self) -> Geometry:
        """What to assume about a disk that the system does not recognize."""
        return HD144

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
