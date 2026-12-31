"""Floppy drives on Windows: raw sectors, track formatting and SCSI commands."""
from __future__ import annotations

import ctypes
import struct
import sys
import time
from ctypes import wintypes

from .drive import (DD720, FORMATS, HD120, HD144, SECTOR, DriveError, Geometry,
                    SectorError, error_text, raise_for)
from .i18n import tr
from .native import lib

GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
NO_BUFFERING, WRITE_THROUGH = 0x20000000, 0x80000000
IOCTL_DISK_GET_DRIVE_GEOMETRY = 0x00070000
IOCTL_DISK_IS_WRITABLE = 0x00070024
IOCTL_DISK_FORMAT_TRACKS = 0x0007C018
IOCTL_STORAGE_CHECK_VERIFY = 0x002D4800
FSCTL_LOCK_VOLUME, FSCTL_UNLOCK_VOLUME = 0x00090018, 0x0009001C
FSCTL_DISMOUNT_VOLUME = 0x00090020
FSCTL_ALLOW_EXTENDED_DASD_IO = 0x00090083
IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x0004D014
INVALID_HANDLE = ctypes.c_void_p(-1).value
BUFFER_SIZE = 64 * 1024
UNSUPPORTED = (1, 50, 87)         # the driver does not know the request
# Error reported by the drive itself (ASC) -> the matching Windows code.
SENSE_CODE = {0x10: 23, 0x11: 23, 0x12: 1122, 0x14: 27, 0x15: 25, 0x02: 25, 0x06: 25, 0x03: 29,
              0x30: 1785, 0x31: 1785}


class _PassThrough(ctypes.Structure):
    _fields_ = [("Length", ctypes.c_ushort), ("ScsiStatus", ctypes.c_ubyte),
                ("PathId", ctypes.c_ubyte), ("TargetId", ctypes.c_ubyte), ("Lun", ctypes.c_ubyte),
                ("CdbLength", ctypes.c_ubyte), ("SenseInfoLength", ctypes.c_ubyte),
                ("DataIn", ctypes.c_ubyte), ("DataTransferLength", ctypes.c_ulong),
                ("TimeOutValue", ctypes.c_ulong), ("DataBuffer", ctypes.c_void_p),
                ("SenseInfoOffset", ctypes.c_ulong), ("Cdb", ctypes.c_ubyte * 16)]


class _PassThroughSense(ctypes.Structure):
    _fields_ = [("Spt", _PassThrough), ("Sense", ctypes.c_ubyte * 32)]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                              wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k.CreateFileW.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    for fn in (k.ReadFile, k.WriteFile):
        fn.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k.SetFilePointerEx.argtypes = [wintypes.HANDLE, ctypes.c_longlong, ctypes.c_void_p,
                                   wintypes.DWORD]
    k.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                  ctypes.c_void_p, wintypes.DWORD,
                                  ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    k.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    k.VirtualAlloc.restype = ctypes.c_void_p
    k.VirtualFree.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    k.QueryDosDeviceW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    return k


def list_floppies() -> list[str]:
    """Floppy drive letters, e.g. ["A:"].

    The kernel device name (\\Device\\FloppyN) decides, not the "removable disk" type,
    so a USB stick or a hard disk never ends up on this list.
    """
    if sys.platform != "win32":
        return []
    k = _kernel32()
    buf = ctypes.create_unicode_buffer(1024)
    found = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if k.QueryDosDeviceW(f"{letter}:", buf, len(buf)) and \
                buf.value.lower().startswith("\\device\\floppy"):
            found.append(f"{letter}:")
    return found


class NoCommands(DriveError):
    """The driver does not pass SCSI commands on to the drive."""


class Drive:
    """Raw access to a floppy disk that bypasses the Windows cache."""

    formats_tracks = True

    def __init__(self, letter: str, write: bool = False, path: str | None = None):
        self.name = letter
        self._k = _kernel32()
        self._handle = None
        self._locked = False
        self._retries = 3                   # the drive's default
        self._direct = write and path is None   # SCSI commands need write access
        self._old_page: bytes | None = None
        self._buf = self._k.VirtualAlloc(None, BUFFER_SIZE, 0x3000, 0x04)
        if not self._buf:
            raise DriveError(tr("Not enough memory for the buffer."))
        access = GENERIC_READ | (GENERIC_WRITE if write else 0)
        handle = self._k.CreateFileW(path or f"\\\\.\\{letter}", access, 3, None, 3,
                                     NO_BUFFERING | WRITE_THROUGH, None)
        if handle in (None, INVALID_HANDLE):
            code = ctypes.get_last_error()
            self.close()
            if code in (2, 3):
                raise DriveError(tr("Drive {0} was not found. Check that it is connected.", letter))
            raise_for(code)
        self._handle = handle
        if path is None:
            self._check_media()
            self._try_ioctl(FSCTL_ALLOW_EXTENDED_DASD_IO)
            self._check_commands()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self._handle is not None:
            if self._old_page:
                try:
                    self._select(self._old_page)
                except DriveError:
                    pass
                self._old_page = None
            if self._locked:
                self._try_ioctl(FSCTL_UNLOCK_VOLUME)
                self._locked = False
            self._k.CloseHandle(self._handle)
            self._handle = None
        if self._buf:
            self._k.VirtualFree(self._buf, 0, 0x8000)
            self._buf = None

    now = staticmethod(time.perf_counter)

    @property
    def can_force(self) -> bool:
        return self._direct

    def _try_ioctl(self, code: int, data: bytes = b"", out: int = 0) -> tuple[int, bytes]:
        """Returns (error code or 0, data)."""
        inp = ctypes.create_string_buffer(data, len(data)) if data else None
        outp = ctypes.create_string_buffer(out) if out else None
        got = wintypes.DWORD()
        ok = self._k.DeviceIoControl(self._handle, code, inp, len(data), outp, out,
                                     ctypes.byref(got), None)
        return (0 if ok else ctypes.get_last_error() or 31), (outp.raw[:got.value] if outp else b"")

    def _check_media(self):
        # The first commands after a disk is inserted return "media changed".
        for _ in range(4):
            code, _data = self._try_ioctl(IOCTL_STORAGE_CHECK_VERIFY)
            if code not in (21, 1110):
                break
            time.sleep(0.5)
        if code in (21, 1110, 1112):
            raise DriveError(tr("There is no disk in the drive, or the drive is not ready."))

    def _check_commands(self):
        """USB drives take SCSI commands. Internal drives on a floppy controller do not, so their
        sectors are read through Windows instead."""
        if self._direct:
            try:
                self.scsi(bytes([0x12, 0, 0, 0, 36, 0]), receive=36)        # INQUIRY
            except NoCommands:
                self._direct = False

    def geometry(self) -> Geometry | None:
        """Geometry reported by the drive, or None when the disk is not recognized."""
        if self._direct and self._capacity()[1] == 1:
            return None         # Windows reports the largest format here, not the real one
        code, raw = self._try_ioctl(IOCTL_DISK_GET_DRIVE_GEOMETRY, out=24)
        if lib.is_media_code(code):
            return None
        if code:
            raise_for(code)
        cyls, _media, heads, spt, size = struct.unpack("<qIIII", raw)
        geo = Geometry(cyls, heads, spt)
        if size != SECTOR or geo not in FORMATS:
            return None
        return geo

    def _capacity(self) -> tuple[int, int]:
        """(number of sectors, kind: 1 - unrecognized disk, 2 - formatted, 0 - no information)."""
        sense, raw = self.scsi(bytes([0x23, 0, 0, 0, 0, 0, 0, 0, 252, 0, 0, 0]), receive=252)
        if sense != (0, 0, 0) or len(raw) < 12:
            return 0, 0
        return int.from_bytes(raw[4:8], "big"), raw[8] & 3

    def largest_geometry(self) -> Geometry:
        """Format that fits the disk type (the drive tells HD from DD by the hole in the shell)."""
        return DD720 if self._direct and self._capacity()[0] == DD720.total else HD144

    def _select(self, page: bytes) -> bool:
        cdb = bytes([0x55, 0x10, 0, 0, 0, 0, 0, 0, 8 + len(page), 0, 0, 0])
        return self.scsi(cdb, out=bytes(8) + page)[0] == (0, 0, 0)

    def set_geometry(self, geo: Geometry) -> bool:
        """Forces a format on the drive, so it also reads a disk it does not recognize by itself.
        Changes only a drive setting, not the disk."""
        if not self._direct:
            return False
        sense, raw = self.scsi(bytes([0x5A, 0, 5, 0, 0, 0, 0, 0, 40, 0, 0, 0]), receive=40)
        if sense != (0, 0, 0) or len(raw) < 40 or raw[8] & 0x3F != 5:
            return False
        page = bytearray(raw[8:40])
        struct.pack_into(">HBBHH", page, 2, 250 if geo.spt < 15 else 500, geo.heads, geo.spt, SECTOR,
                         geo.cyls)
        if page == raw[8:40] and self._capacity()[1] == 2:
            return True
        self._old_page = self._old_page or bytes(raw[8:40])
        return self._select(bytes(page))

    def check_writable(self):
        code, _ = self._try_ioctl(IOCTL_DISK_IS_WRITABLE)
        if code == 19:
            raise_for(19)

    def lock(self):
        """Exclusive access while writing; without it Windows blocks raw sector writes."""
        if self._locked:
            return
        for _ in range(10):
            code, _data = self._try_ioctl(FSCTL_LOCK_VOLUME)
            if not code:
                self._locked = True
                break
            time.sleep(0.3)
        else:
            raise DriveError(tr("Another program is using the disk. Close any file manager windows "
                                "and files opened from it, then try again."))
        self._try_ioctl(FSCTL_DISMOUNT_VOLUME)

    def _seek(self, lba: int):
        if not self._k.SetFilePointerEx(self._handle, lba * SECTOR, None, 0):
            raise_for(ctypes.get_last_error(), lba)

    def _read_direct(self, lba: int, count: int) -> bytes:
        """READ(10) sent straight to the drive, bypassing Windows and its file system."""
        cdb = struct.pack(">BBIBHB", 0x28, 0, lba, 0, count, 0) + bytes(2)
        for attempt in range(3):
            (key, asc, _), data = self.scsi(cdb, receive=count * SECTOR, lba=lba)
            if key != 6 or asc == 0x28 or attempt == 2:
                break
        if key in (0, 1):
            if len(data) != count * SECTOR:
                raise SectorError(27, lba)
            return data
        raise_for({2: 21, 6: 1110, 5: 87}.get(key) or SENSE_CODE.get(asc, 30), lba)

    def read(self, lba: int, count: int = 1) -> bytes:
        if self._direct:
            return self._read_direct(lba, count)
        self._seek(lba)
        size, got = count * SECTOR, wintypes.DWORD()
        if not self._k.ReadFile(self._handle, self._buf, size, ctypes.byref(got), None):
            raise_for(ctypes.get_last_error(), lba)
        if got.value != size:
            raise SectorError(27, lba)
        return ctypes.string_at(self._buf, size)

    def write(self, lba: int, data: bytes):
        self._seek(lba)
        ctypes.memmove(self._buf, bytes(data), len(data))
        got = wintypes.DWORD()
        if not self._k.WriteFile(self._handle, self._buf, len(data), ctypes.byref(got), None):
            raise_for(ctypes.get_last_error(), lba)
        if got.value != len(data):
            raise SectorError(29, lba)

    def scsi(self, cdb: bytes, out: bytes = b"", receive: int = 0,
             timeout: int = 30, lba: int | None = None) -> tuple[tuple[int, int, int], bytes]:
        """A command sent straight to the drive. Returns ((sense key, ASC, ASCQ), received data);
        (0, 0, 0) means success. Needs write access."""
        size = len(out) or receive
        if out:
            ctypes.memmove(self._buf, out, len(out))
        req = _PassThroughSense()
        spt = req.Spt
        spt.Length, spt.CdbLength, spt.SenseInfoLength = ctypes.sizeof(spt), len(cdb), 32
        spt.DataIn = 0 if out else 1 if receive else 2
        spt.DataTransferLength, spt.TimeOutValue = size, timeout
        spt.DataBuffer = self._buf if size else None
        spt.SenseInfoOffset = _PassThroughSense.Sense.offset
        spt.Cdb[:len(cdb)] = cdb
        got = wintypes.DWORD()
        if not self._k.DeviceIoControl(self._handle, IOCTL_SCSI_PASS_THROUGH_DIRECT,
                                       ctypes.byref(req), ctypes.sizeof(req), ctypes.byref(req),
                                       ctypes.sizeof(req), ctypes.byref(got), None):
            code = ctypes.get_last_error()
            if code in UNSUPPORTED:
                raise NoCommands(error_text(code))
            raise_for(code, lba)
        sense = (0, 0, 0)
        if spt.ScsiStatus:
            sense = (req.Sense[2] & 0x0F, req.Sense[12], req.Sense[13])
        return sense, ctypes.string_at(self._buf, spt.DataTransferLength) if receive else b""

    def set_read_retries(self, count: int) -> int | None:
        """How many times the drive itself retries a failed read. Returns the previous value, or
        None if the drive does not support this. Fewer retries = a stricter and faster sector test."""
        if not self._direct:
            return None
        sense, page = self.scsi(bytes([0x5A, 0, 1, 0, 0, 0, 0, 0, 20, 0, 0, 0]), receive=20)
        if sense != (0, 0, 0) or len(page) < 20 or page[8] & 0x3F != 1:
            return None
        # The header must be zeroed: a Sony USB-FDU rejects it if it is sent back unchanged.
        page = bytes(8) + bytes([1]) + page[9:11] + bytes([count]) + page[12:20]
        sense, _ = self.scsi(bytes([0x55, 0x10, 0, 0, 0, 0, 0, 0, len(page), 0, 0, 0]), out=page)
        return None if sense != (0, 0, 0) else self._swap_retries(count)

    def _swap_retries(self, count: int) -> int:
        old, self._retries = self._retries, count
        return old

    def format_track(self, geo: Geometry, track: int):
        self._old_page = None               # the drive switches to the format it is formatting
        cyl, head = divmod(track, geo.heads)
        # 1.2 MB disks come in 3.5" and 5.25" versions, and Windows treats them as different media.
        for media in (geo.media_type, 1) if geo == HD120 else (geo.media_type,):
            params = struct.pack("<IIIII", media, cyl, cyl, head, head)
            code, _ = self._try_ioctl(IOCTL_DISK_FORMAT_TRACKS, params, out=16)
            if code not in UNSUPPORTED:
                break
        if code in UNSUPPORTED:
            raise SectorError(code, track * geo.spt)
        if code:
            raise_for(code, track * geo.spt)
