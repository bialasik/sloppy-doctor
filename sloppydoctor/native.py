"""Loads the engine, a library made from ../engine, and describes its structures (engine/sd.h)."""
from __future__ import annotations

import ctypes
import sys
from ctypes import CFUNCTYPE, POINTER, byref, c_char, c_char_p, c_int, c_long, c_ubyte, c_uint, c_ushort, c_void_p
from pathlib import Path

from . import __version__

SECTOR, MAX_SECTORS, MAX_TRACKS, TEXT_SIZE, PATH_SIZE = 512, 2880, 160, 1200, 1024
LIBRARY = Path(__file__).with_name(
    "engine" + {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so"))
Flags = c_ubyte * MAX_SECTORS
Words = c_ushort * MAX_SECTORS


class EngineMissing(ImportError):
    pass


class Geo(ctypes.Structure):
    _fields_ = [("cyls", c_int), ("heads", c_int), ("spt", c_int)]


class File(ctypes.Structure):
    _fields_ = [("path", c_char * PATH_SIZE), ("size", c_uint), ("start", c_int), ("is_dir", c_int),
                ("entry_lba", c_int), ("entry_off", c_int), ("broken", c_int), ("clusters", c_int),
                ("cluster", POINTER(c_ushort))]


class Fat(ctypes.Structure):
    _fields_ = [("data", c_void_p), ("geo", Geo), ("unread", Flags), ("in_dir", Flags),
                *((name, c_int) for name in (
                    "boot_ok", "spc", "nfats", "spf", "total", "media", "fat_start", "root_start",
                    "data_start", "cluster_count", "pool_format", "mismatch", "files", "room")),
                ("fat", c_ubyte * (12 * SECTOR + 2)), ("missing", c_ubyte * 12),
                ("owner", ctypes.c_short * MAX_SECTORS), ("file", POINTER(File))]


class Scan(ctypes.Structure):
    _fields_ = [("geo", Geo), ("label", c_char * 40), ("created", c_char * 24), ("source", c_char * 80),
                ("name", c_char * 160), ("data", c_void_p), ("status", Flags), ("lost", Flags),
                ("tries", Words), ("ms", Words), ("error", Words)]


class Options(ctypes.Structure):
    _fields_ = [("fix_weak", c_int), ("allow_format", c_int), ("mark_bad", c_int), ("overwrite_lost", c_int),
                ("force", c_int), ("contrast", c_int), ("only", POINTER(c_ubyte))]


class Report(ctypes.Structure):
    _fields_ = [*((name, Flags) for name in ("rewritten", "formatted", "revived", "defects", "skipped",
                                             "retired", "lost")),
                ("moved", ctypes.c_short * MAX_SECTORS), ("notes", c_char * 2000), ("cancelled", c_int)]


class Layout(ctypes.Structure):
    _fields_ = [("image", c_void_p), ("system", Flags), ("fat_start", c_int), ("data_start", c_int),
                ("nfats", c_int), ("root_entries", c_int), ("space", c_int)]


class FileChange(ctypes.Structure):
    _fields_ = [("path", c_char * PATH_SIZE), ("before", c_char * 160), ("after", c_char * 160),
                ("verdict", c_char_p)]


class Drive(ctypes.Structure):
    pass


Drive._fields_ = [
    ("name", c_char * 16),
    ("read", CFUNCTYPE(c_int, c_void_p, c_int, c_int, c_void_p)),
    ("write", CFUNCTYPE(c_int, c_void_p, c_int, c_int, c_void_p)),
    ("format_track", CFUNCTYPE(c_int, c_void_p, Geo, c_int)),
    ("format_disk", CFUNCTYPE(c_int, c_void_p, Geo)),
    ("lock", CFUNCTYPE(c_int, c_void_p)),
    ("set_retries", CFUNCTYPE(c_int, c_void_p, c_int)),
    ("geometry", CFUNCTYPE(c_int, c_void_p, POINTER(Geo))),
    ("set_geometry", CFUNCTYPE(None, c_void_p, Geo)),
    ("now", CFUNCTYPE(c_long, c_void_p)),
    ("close", CFUNCTYPE(None, c_void_p)),
    ("largest", Geo), ("whole_only", c_int), ("fixed_format", c_int)]

OPERATIONS = ("detect", "scan", "rescue", "same_disk", "plan", "repair", "verify", "verify_sectors",
              "write_image", "low_format", "format_pool", "verify_format")


class Request(ctypes.Structure):
    _fields_ = [("operation", c_int), ("drive", POINTER(Drive)), ("poll", CFUNCTYPE(c_int)),
                ("progress", CFUNCTYPE(None, c_int, c_char_p, c_int, c_int)),
                ("live", CFUNCTYPE(None, POINTER(Scan))),
                ("geo", Geo), ("retries", c_int), ("passes", c_int), ("count", c_int), ("serial", c_uint),
                ("label", c_char_p), ("scan", POINTER(Scan)), ("base", POINTER(Scan)),
                ("result", POINTER(Scan)), ("image", c_void_p), ("report", POINTER(Report)),
                ("options", Options), ("layout", Layout), ("sectors", Flags),
                ("tracks", c_ubyte * MAX_TRACKS), ("kind", Flags), ("error", c_char * TEXT_SIZE)]


FUNCTIONS = {       # name: (result, arguments)
    "version": (c_char_p,), "sizes": (None, POINTER(c_int)), "language": (None, c_int),
    "explain": (c_int, c_int, c_char_p, c_int), "error_text": (None, c_int, c_char_p, c_int),
    "is_media_code": (c_int, c_int), "reason": (None, c_char_p),
    "free": (None, c_void_p), "scan_free": (None, POINTER(Scan)), "run": (c_int, POINTER(Request)),
    "fat_open": (POINTER(Fat), c_void_p, POINTER(Geo), c_void_p), "fat_close": (None, POINTER(Fat)),
    "fat_entry": (c_int, POINTER(Fat), c_int), "fat_set": (None, POINTER(Fat), c_int, c_int),
    "fat_cluster_of": (c_int, POINTER(Fat), c_int), "fat_first": (c_int, POINTER(Fat), c_int),
    "fat_is_retired": (c_int, POINTER(Fat), c_int),
    "fat_describe": (None, POINTER(Fat), c_int, c_char_p, c_int),
    "fat_read_file": (c_void_p, POINTER(Fat), c_int),
    "pool_layout": (c_int, POINTER(Geo), c_void_p, c_uint, POINTER(Layout), c_char_p, c_int),
    "looks": (None, POINTER(Scan), POINTER(Fat), c_void_p),
    "describe_scan": (None, POINTER(Scan), POINTER(Fat), c_char_p, c_int),
    "describe_file": (None, POINTER(Scan), POINTER(Fat), c_int, c_char_p, c_int),
    "describe_report": (None, POINTER(Report), POINTER(Options), c_char_p, c_int),
    "change_name": (c_char_p, c_int),
    "compare": (None, POINTER(Scan), POINTER(Fat), POINTER(Scan), POINTER(Fat), c_void_p),
    "compare_files": (POINTER(FileChange), POINTER(Scan), POINTER(Fat), POINTER(Scan), POINTER(Fat),
                      POINTER(c_int)),
    "file_name": (None, POINTER(Scan), c_char_p), "json": (c_void_p, POINTER(Scan), POINTER(c_int)),
    "parse": (POINTER(Scan), c_char_p, c_char_p, c_uint, c_char_p),
    "title": (None, c_char_p, c_char_p, c_int), "safe_name": (None, c_char_p, c_char_p, c_int),
    "demo": (POINTER(Drive), c_int), "demo_free": (None, POINTER(Drive)),
}


def _load() -> ctypes.CDLL:
    script = Path(__file__).parents[1] / "engine" / "build.py"
    if script.exists():             # running from the sources: keep the library up to date
        import importlib.util
        spec = importlib.util.spec_from_file_location("sloppydoctor_build", script)
        build = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(build)
        if build.outdated():
            try:
                build.build()
            except Exception as e:  # noqa: BLE001 - an older library may still fit; checked below
                if not LIBRARY.exists():
                    raise EngineMissing(f"The engine of Sloppy Doctor is not built yet.\n\n{e}\n\n"
                                        "Then run: python engine/build.py") from e
    library = ctypes.CDLL(str(LIBRARY))
    for name, (result, *arguments) in FUNCTIONS.items():
        function = getattr(library, f"sd_{name}")
        function.restype, function.argtypes = result, arguments
        setattr(library, name, function)
    sizes = (c_int * 7)()
    library.sizes(sizes)
    if list(sizes) != [ctypes.sizeof(t) for t in (Scan, File, Fat, Drive, Report, FileChange, Request)] \
            or library.version().decode() != __version__:
        raise EngineMissing("The engine does not match this version of the program. "
                            "Run: python engine/build.py")
    library.language(0)
    return library


lib = _load()


def text(function, *args, size: int = 4000) -> str:
    """Calls a function that writes a text into a buffer."""
    out = ctypes.create_string_buffer(size)
    function(*args, out, size)
    return out.value.decode("utf-8", "replace")


def error_text(code: int) -> str:
    return text(lib.error_text, code)


def explain(code: int) -> tuple[int, str]:
    """(kind of the error, a full sentence about it)"""
    out = ctypes.create_string_buffer(TEXT_SIZE)
    return lib.explain(code, out, TEXT_SIZE), out.value.decode("utf-8", "replace")


__all__ = ["lib", "text", "error_text", "explain", "byref"]
