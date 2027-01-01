"""The Sloppy Doctor window."""
from __future__ import annotations

import ctypes
import math
import queue
import sys
import tempfile
import threading
import tkinter as tk
import traceback
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

from . import engine, store
from .drive import FORMATS, HD144, SECTOR, AccessDenied, DriveError, Geometry, WriteProtected
from .engine import (BAD, LOST, OK, RETIRED, UNREAD, WEAK, DemoDrive, Options, Scan, looks, pool_layout,
                     standard_root)
from .hardware import Drive, list_floppies
from .i18n import LANGUAGES, language, set_language, tr

APP = "Sloppy Doctor"
MAC = sys.platform == "darwin"
# Tk on macOS draws text at 72 dpi, so the same size needs a bigger number.
FAMILY, MONO, BIGGER = ("Helvetica Neue", "Menlo", 3) if MAC else ("Segoe UI", "Consolas", 0)
MOD, MOD_NAME = ("Command", "Cmd") if MAC else ("Control", "Ctrl")
RIGHT_BUTTONS = (2, 3) if MAC else (3,)
ROOM = 0 if MAC else 6           # buttons on macOS are roomy enough by themselves
DEMO = "Demo (simulated disk)"
IMAGE_LABEL = "IMG file"
# state -> (color, glyph on the map, name). The glyph repeats the meaning of the color.
LOOK = {
    OK: ("#0aac23", "", "good"),
    WEAK: ("#fbb315", "•", "weak"),
    BAD: ("#dc3c3d", "×", "bad"),
    LOST: ("#6a4ce2", "?", "working, contents lost"),
    RETIRED: ("#5c5c5c", "–", "not used"),
    UNREAD: ("#d4d4d4", "", "not read"),
}
NO_COMPARISON = "Choose two scans to compare."
INK, INK2, SURFACE = "#191919", "#666666", "#ffffff"


def font(size: int, style: str = "normal", family: str = FAMILY):
    return family, size + BIGGER, style


def welcome() -> str:
    # macOS shows a drive only while it holds a disk.
    return tr('Insert a disk, click ⟳ and choose "Scan".') if MAC else \
        tr('Insert a disk and choose "Scan".')


class DiskMap(tk.Canvas):
    """A sector map with two views.

    "disk" - a round disk like in a real 3.5" floppy: cylinder 0 outside, index at the top.
             The numbering direction follows from the rotation (ISO/IEC 9529-1, 4.14-4.15): side 0
             is the one with the metal hub and, seen from that side, it turns counterclockwise, so
             consecutive sectors run clockwise on it, and the other way round on side 1.
             The data ring is wider than in reality so that it can be read.
    "grid" - a rectangular grid: cylinders across, sectors down.
    """

    LEFT, TOP, GAP = 30, 24, 44
    OUTER, INNER = 0.96, 0.33       # edges of the data area as a fraction of the disk radius
    SIDE_NAME = ("Side 0: bottom, with the metal hub", "Side 1: top, label side")
    THIN = 7                        # rings thinner than this get no glyphs, and bad sectors are thicker

    def __init__(self, parent, on_pick=None, view: str = "disk", **kw):
        super().__init__(parent, background=SURFACE, highlightthickness=0, **kw)
        self.scan: Scan | None = None
        self.volume = None
        self.view = view
        self.marked: set[int] = set()
        self.cells: dict[int, int] = {}
        self.state: list[int] = []
        self.on_pick = on_pick
        self.anchor: int | None = None
        self.kept: set[int] = set()
        self.erase = False
        self.zoom, self.shift, self.pan_from = 1.0, (0.0, 0.0), (0, 0)
        self._pending = None
        self.bind("<Configure>", lambda _e: self.reset_zoom())
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", lambda _e: self.delete("tip"))
        self.bind("<Button-1>", self._press)
        self.bind(f"<{MOD}-Button-1>", lambda e: self._press(e, add=True))
        self.bind("<Shift-Button-1>", lambda e: self._press(e, add=True, whole=True))
        self.bind("<B1-Motion>", self._drag)
        self.bind("<Shift-B1-Motion>", lambda e: self._drag(e, whole=True))
        self.bind("<MouseWheel>", self._wheel)
        for button in RIGHT_BUTTONS:
            self.bind(f"<Button-{button}>", lambda e: setattr(self, "pan_from", (e.x, e.y)))
            self.bind(f"<B{button}-Motion>", self._pan)

    def show(self, scan: Scan | None, volume=None):
        self.scan, self.volume, self.marked = scan, volume, set()
        self.redraw()

    def set_view(self, view: str):
        self.view = view
        self.reset_zoom()

    def mark(self, lbas):
        self.marked = set(lbas)
        self._draw_marks()

    # ---- zooming the disk

    def reset_zoom(self):
        self.zoom, self.shift = 1.0, (0.0, 0.0)
        self.redraw()

    def _wheel(self, event):
        if self.view != "disk" or not self.cells:
            return
        zoom = min(12.0, max(1.0, self.zoom * (1.3 if event.delta > 0 else 1 / 1.3)))
        if zoom < 1.05:
            self.reset_zoom()
            return
        factor = zoom / self.zoom
        self.zoom = zoom
        self.shift = tuple(p - (p - s) * factor for p, s in zip((event.x, event.y), self.shift))
        self.delete("tip")
        self.scale("all", event.x, event.y, factor, factor)
        # Text and glyphs do not scale by themselves, so redraw after a moment without movement.
        if self._pending:
            self.after_cancel(self._pending)
        self._pending = self.after(120, self.redraw)

    def _pan(self, event):
        dx, dy = event.x - self.pan_from[0], event.y - self.pan_from[1]
        self.pan_from = (event.x, event.y)
        if self.view == "disk" and self.zoom > 1:
            self.shift = (self.shift[0] + dx, self.shift[1] + dy)
            self.delete("tip")
            self.move("all", dx, dy)

    # ---- geometry

    def _layout(self):
        geo = self.scan.geo
        width, height = self.winfo_width(), self.winfo_height()
        if self.view == "disk":
            self.radius = max(40, min(width / geo.heads - 50, height - 62) / 2)
            self.centers = [(width * (2 * h + 1) / (2 * geo.heads), 40 + self.radius)
                            for h in range(geo.heads)]
            self.arc = max(2, round(90 / geo.spt))      # segments per arc of one sector
            self.ring = (self.OUTER - self.INNER) / geo.cyls
            self.cw = self.ch = self.ring * self.radius * self.zoom
        else:
            self.cw = max(3, (width - self.LEFT - 8) // geo.cyls)
            room = height - self.TOP - self.GAP * (geo.heads - 1) - 22
            self.ch = max(3, min(room // (geo.spt * geo.heads), self.cw * 2))

    def _polar(self, head: int, r: float, turn: float) -> tuple[float, float]:
        """A point on the disk: r is a fraction of the radius, turn is counted from the index."""
        angle = 2 * math.pi * turn * (1 if head == 0 else -1)
        cx, cy = self.centers[head]
        return ((cx + r * self.radius * math.sin(angle)) * self.zoom + self.shift[0],
                (cy - r * self.radius * math.cos(angle)) * self.zoom + self.shift[1])

    def _edges(self, lba: int, pad: float = 0) -> list[list[tuple[float, float]]]:
        """The four edges of a sector: lower cylinder, higher cylinder, lower sector, higher sector.
        `pad` moves them outwards by that many pixels (disk view only)."""
        geo = self.scan.geo
        cyl, head, sector = geo.chs(lba)
        if self.view == "disk":
            pad /= self.radius * self.zoom
            r0 = self.OUTER - cyl * self.ring + pad
            r1 = r0 - self.ring - 2 * pad
            turns = [(sector - 1 + k / self.arc) / geo.spt for k in range(self.arc + 1)]
            turns[0] -= pad / (2 * math.pi * r0)
            turns[-1] += pad / (2 * math.pi * r0)
            outer = [self._polar(head, r0, t) for t in turns]
            inner = [self._polar(head, r1, t) for t in turns]
            return [outer, inner, [outer[0], inner[0]], [outer[-1], inner[-1]]]
        x0, y0, x1, y1 = self._box(lba)
        return [[(x0, y0), (x0, y1)], [(x1, y0), (x1, y1)], [(x0, y0), (x1, y0)], [(x0, y1), (x1, y1)]]

    def _box(self, lba: int):
        cyl, head, sector = self.scan.geo.chs(lba)
        x = self.LEFT + cyl * self.cw
        y = self.TOP + head * (self.scan.geo.spt * self.ch + self.GAP) + (sector - 1) * self.ch
        gap = 1 if min(self.cw, self.ch) < 12 else 2
        return x, y, x + self.cw - gap, y + self.ch - gap

    def middle(self, lba: int) -> tuple[float, float]:
        cyl, head, sector = self.scan.geo.chs(lba)
        if self.view == "disk":
            return self._polar(head, self.OUTER - (cyl + 0.5) * self.ring,
                               (sector - 0.5) / self.scan.geo.spt)
        x0, y0, x1, y1 = self._box(lba)
        return (x0 + x1) / 2, (y0 + y1) / 2

    def _at(self, event) -> int | None:
        if self.scan is None or not self.cells:
            return None
        geo = self.scan.geo
        if self.view == "disk":
            x, y = ((p - s) / self.zoom for p, s in zip((event.x, event.y), self.shift))
            for head, (cx, cy) in enumerate(self.centers):
                r = math.hypot(x - cx, y - cy) / self.radius
                if self.INNER < r < self.OUTER:
                    turn = math.atan2((x - cx) * (1 if head == 0 else -1), cy - y) / (2 * math.pi) % 1
                    return geo.lba(min(int((self.OUTER - r) / self.ring), geo.cyls - 1), head,
                                   min(int(turn * geo.spt), geo.spt - 1) + 1)
            return None
        cyl = int((event.x - self.LEFT) // self.cw)
        head, y = divmod(event.y - self.TOP, geo.spt * self.ch + self.GAP)
        head, sector = int(head), int(y // self.ch) + 1
        if 0 <= cyl < geo.cyls and 0 <= head < geo.heads and sector <= geo.spt:
            return geo.lba(cyl, head, sector)
        return None

    # ---- drawing

    def redraw(self):
        self._pending = None
        self.delete("all")
        self.cells.clear()
        if self.winfo_width() < 50:
            return
        if self.scan is None:
            self.create_text(self.winfo_width() // 2, self.winfo_height() // 2, fill=INK2,
                             text=tr("The sector map will appear here"), font=font(11))
            return
        self._layout()
        self.state = looks(self.scan, self.volume)
        if self.view == "disk":
            self._draw_disks()
        else:
            self._draw_grid()
        for lba in range(self.scan.geo.total):
            self._style(lba)
        self._stack()
        self._draw_marks()

    def _draw_grid(self):
        geo, small = self.scan.geo, font(8)
        for head in range(geo.heads):
            top = self._box(geo.lba(0, head, 1))[1]
            bottom = top + geo.spt * self.ch
            self.create_text(self.LEFT, top - 13, anchor="w", fill=INK, text=tr("Side {0}", head),
                             font=font(9, "bold"))
            for cyl in range(0, geo.cyls, 10):
                self.create_text(self.LEFT + cyl * self.cw + self.cw // 2, bottom + 8, fill=INK2,
                                 text=str(cyl), font=small)
            for sector in (1, geo.spt // 2, geo.spt):
                self.create_text(self.LEFT - 5, top + (sector - 1) * self.ch + self.ch // 2,
                                 anchor="e", fill=INK2, text=str(sector), font=small)
        for lba in range(geo.total):
            self.cells[lba] = self.create_rectangle(*self._box(lba), width=0)

    def _circle(self, head: int, r: float, **kw):
        (x, top), (_, bottom) = self._polar(head, r, 0), self._polar(head, r, 0.5)
        half = (bottom - top) / 2
        return self.create_oval(x - half, top, x + half, bottom, **kw)

    def _draw_disks(self):
        geo, small = self.scan.geo, font(8)
        for head in range(geo.heads):
            x, y = self._polar(head, 1.0, 0)
            name = tr(self.SIDE_NAME[head])
            if self.winfo_width() < 340 * geo.heads:
                name = name.split(",")[0]
            self.create_text(x, y - 28 * self.zoom, text=name, fill=INK,
                             font=font(9, "bold"))
            self._circle(head, 1.0, fill="#3d3a38", outline="")
        for lba in range(geo.total):
            outer, inner, _, _ = self._edges(lba)
            self.cells[lba] = self.create_polygon(*outer, *reversed(inner))
        for head in range(geo.heads):
            for cyl in range(10, geo.cyls, 10):
                self._circle(head, self.OUTER - cyl * self.ring, outline="#d9f2dc")
            for sector in range(geo.spt):
                turn = sector / geo.spt
                self.create_line(self._polar(head, self.OUTER, turn),
                                 self._polar(head, self.INNER, turn), fill=SURFACE,
                                 width=3 if sector == 0 else 1)
                x, y = self._polar(head, 1.0, turn + 0.5 / geo.spt)
                cx, cy = self._polar(head, 0, 0)
                away = 9 / math.hypot(x - cx, y - cy)
                self.create_text(x + (x - cx) * away, y + (y - cy) * away, text=str(sector + 1),
                                 fill=INK2, font=small)
            step = 20 if self.radius * self.zoom < 400 else 10
            for cyl in range(0 if self.radius * self.zoom > 200 else step, geo.cyls, step):
                x, y = self._polar(head, self.OUTER - (cyl + 0.5) * self.ring, 0)
                self.create_text(x, y + 6, text=str(cyl), fill=INK, font=font(8, "bold"))
            x, y = self._polar(head, 1.0, 0)            # index mark: start of the track
            self.create_polygon(x - 6, y - 12, x + 6, y - 12, x, y - 2, fill=INK)
            if head == 0:                               # metal hub with the drive holes
                self._circle(head, 0.27, fill="#c4c7ca", outline="#8d9195", width=2)
                (x, y), s = self._polar(head, 0, 0), 0.045 * self.radius * self.zoom
                self.create_rectangle(x - s, y - s, x + s, y + s, fill="#3d3a38", outline="")
                x, y = self._polar(head, 0.17, 0.12)
                self.create_rectangle(x - s * 1.2, y - s * .7, x + s * 1.2, y + s * .7,
                                      fill="#3d3a38", outline="")
            else:
                self._circle(head, 0.27, fill="#e9e7e4", outline="#b5b1ac", width=2)

    def _style(self, lba: int):
        """The color of a sector and, for bad ones, a highlight that does not depend on color."""
        state = self.state[lba]
        color, glyph, _ = LOOK[state]
        item = self.cells[lba]
        self.itemconfigure(item, fill=color)
        if self.view == "disk":
            problem = state not in (OK, UNREAD)
            thin = problem and self.ch < self.THIN
            self.itemconfigure(item, outline=color if thin else "", width=3 if thin else 0,
                               tags=("problem",) if problem else ())
            if thin:                    # a white outline makes bad sectors stand out without color
                self.create_polygon(*self.coords(item), fill=SURFACE, outline=SURFACE, width=6,
                                    tags=f"g{lba}")
        if glyph and min(self.cw, self.ch) >= self.THIN:
            self.create_text(*self.middle(lba), text=glyph, tags=(f"g{lba}", "glyph"),
                             fill=INK if state == WEAK else "#ffffff",
                             font=("Segoe UI", -int(min(self.cw + 2, self.ch + 2, 26)), "bold"))

    def _stack(self):
        """Layer order: outlines, bad sectors, glyphs, selection outline, tooltip."""
        for tag in ("problem", "glyph", "mark", "tip"):
            self.tag_raise(tag)

    def update_cells(self, lbas):
        """Refreshes sectors during a scan without drawing the whole map."""
        if self.scan is None or not self.cells:
            return
        for lba in lbas:
            state = self.scan.status[lba]
            if state != self.state[lba]:
                self.state[lba] = state
                self.delete(f"g{lba}")
                self._style(lba)
        self._stack()

    def _draw_marks(self):
        """Selection outline: only edges with no selected sector behind them are drawn."""
        self.delete("mark")
        if not self.scan or not self.cells:
            return
        geo = self.scan.geo
        lines = []
        thin = self.view == "disk" and self.ch < self.THIN
        for lba in self.marked:
            cyl, head, sector = geo.chs(lba)
            around = [(cyl - 1, sector), (cyl + 1, sector), (cyl, sector - 1), (cyl, sector + 1)]
            if self.view == "disk":
                around[2:] = [(cyl, (s - 1) % geo.spt + 1) for _, s in around[2:]]
            for edge, (c, s) in zip(self._edges(lba, 5 if thin else 0), around):
                inside = 0 <= c < geo.cyls and 1 <= s <= geo.spt
                if not inside or geo.lba(c, head, s) not in self.marked:
                    lines.append(edge)
        for width, color in ((3, SURFACE), (1, INK)) if thin else ((5, SURFACE), (2, INK)):
            for edge in lines:
                self.create_line(*edge, fill=color, width=width, capstyle="round", tags="mark")

    # ---- mouse

    def _press(self, event, add: bool = False, whole: bool = False):
        self.anchor = lba = self._at(event) if self.on_pick else None
        if lba is None:
            return
        self.kept = set(self.marked) if add else set()
        self.erase = lba in self.kept       # started on a selected sector: deselects
        if whole:
            self._drag(event, whole)
            return
        self.mark(self.kept ^ {lba})
        self.on_pick(lba)

    def _drag(self, event, whole: bool = False):
        """Dragging selects a rectangle (on the disk: a slice of a ring) on one side,
        and with `whole` entire tracks."""
        lba = self._at(event)
        if lba is None or self.anchor is None or lba == self.anchor and not whole:
            return
        geo = self.scan.geo
        (c0, head, s0), (c1, other, s1) = geo.chs(self.anchor), geo.chs(lba)
        if head != other:
            return
        if self.view == "disk" and (s1 - s0) % geo.spt > geo.spt // 2 or \
                self.view == "grid" and s1 < s0:
            s0, s1 = s1, s0                     # the shorter way round, also across the index
        sectors = [(s0 - 1 + k) % geo.spt + 1 for k in range((s1 - s0) % geo.spt + 1)]
        if whole:
            sectors = range(1, geo.spt + 1)
        area = {geo.lba(c, head, s) for s in sectors for c in range(min(c0, c1), max(c0, c1) + 1)}
        self.mark(self.kept - area if self.erase else self.kept | area)
        self.on_pick(None)

    def _hover(self, event):
        self.delete("tip")
        lba = self._at(event)
        if lba is None:
            return
        text = sector_text(self.scan, self.volume, self.state[lba], lba)
        item = self.create_text(0, 0, anchor="nw", text=text, fill=INK, font=font(9),
                                tags="tip")
        x0, y0, x1, y1 = self.bbox(item)
        w, h = x1 - x0, y1 - y0
        x = event.x + 16 if event.x + 30 + w < self.winfo_width() else event.x - w - 16
        y = event.y + 16 if event.y + 30 + h < self.winfo_height() else event.y - h - 16
        self.moveto(item, max(x, 6), max(y, 6))
        x0, y0, x1, y1 = self.bbox(item)
        self.create_rectangle(x0 - 6, y0 - 4, x1 + 6, y1 + 4, fill="#fbfbfb", outline="#b0b0b0",
                              tags="tip")
        self.tag_raise(item)


def sector_text(scan: Scan, volume, state: int, lba: int) -> str:
    cyl, head, sector = scan.geo.chs(lba)
    lines = [tr("Cylinder {0}, side {1}, sector {2}  (no. {3})", cyl, head, sector, lba),
             tr("Status: {0}", tr(LOOK[state][2]))]
    if scan.tries[lba]:
        lines.append(tr("Read attempts: {0}", scan.tries[lba]))
    if state in (BAD, WEAK, RETIRED) and lba in scan.errors:
        lines.append(tr("Last error: {0}", engine.error_name(scan, lba)))
    if volume:
        lines.append(tr("Contains: {0}", volume.describe(lba)))
    return "\n".join(lines)


class Legend(ttk.Frame):
    """Legend and counters in one."""

    def __init__(self, parent, title: str = ""):
        super().__init__(parent)
        self.counts = {}
        if title:
            ttk.Label(self, text=title).pack(side="left", padx=(0, 10))
        for state, (color, glyph, name) in LOOK.items():
            tk.Label(self, text=glyph or " ", bg=color, fg=INK if state == WEAK else "white",
                     width=2, font=font(9, "bold")).pack(side="left", padx=(0, 5))
            label = ttk.Label(self, text=tr(name))
            label.pack(side="left", padx=(0, 16))
            self.counts[state] = label

    def show(self, states: list[int]):
        for state, label in self.counts.items():
            label.configure(text=f"{tr(LOOK[state][2])}: {states.count(state)}")


def table(parent, columns: list[tuple[str, int]], height: int = 8) -> ttk.Treeview:
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height)
    for name, width in columns:
        tree.heading(name, text=name)
        tree.column(name, width=width, minwidth=40, stretch=True)
    bar = ttk.Scrollbar(frame, command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    tree.tag_configure("problem", foreground="#b3261e")
    tree.frame = frame
    return tree


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(APP)
        width = min(1400, root.winfo_screenwidth() - 60)
        height = min(980, root.winfo_screenheight() - 110)
        root.geometry(f"{width}x{height}+30+20")
        self.queue: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None
        self.writing = False
        self.closing = False
        self.scan: Scan | None = None
        self.volume = None
        self.demo = None
        self.entries: list[Path] = []
        self.cache: dict[Path, Scan] = {}
        row = tkfont.nametofont("TkDefaultFont").metrics("linespace") + 6
        ttk.Style(root).configure("Treeview", rowheight=row)
        self.view = tk.StringVar(value="disk")
        self._build()
        self.refresh_drives()
        self.refresh_history()
        self.show_scan(None)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(50, self._poll)

    # ---- building the window

    def _build(self):
        bar = ttk.Frame(self.root, padding=(10, 10, 10, 4))
        bar.pack(fill="x")
        # Packed first, so that a narrow screen never hides them.
        self.reset_button = ttk.Button(bar, text=tr("Reset"), command=self.reset)
        self.reset_button.pack(side="right")
        self.language_box = ttk.Combobox(bar, state="readonly", width=8,
                                         values=list(LANGUAGES.values()))
        self.language_box.set(LANGUAGES[language()])
        self.language_box.pack(side="right", padx=(0, 8))
        self.language_box.bind("<<ComboboxSelected>>", lambda _e: self.change_language())
        ttk.Label(bar, text=tr("Drive:")).pack(side="left")
        self.drive_box = ttk.Combobox(bar, state="readonly", width=20 if MAC else 28)
        self.drive_box.pack(side="left", padx=(4, 2))
        ttk.Button(bar, text="⟳", width=3, command=self.refresh_drives).pack(side="left")
        ttk.Label(bar, text=tr("Format:")).pack(side="left", padx=(14, 0))
        self.format_box = ttk.Combobox(bar, state="readonly", width=12,
                                       values=[tr("detect")] + [geo.name for geo in FORMATS])
        self.format_box.current(0)
        self.format_box.pack(side="left", padx=4)
        self.format_box.bind("<<ComboboxSelected>>", lambda _e: self.change_format())
        ttk.Label(bar, text=tr("Tries per sector:")).pack(side="left", padx=(14, 0))
        self.retries = tk.IntVar(value=3)
        ttk.Spinbox(bar, from_=1, to=50, width=4, textvariable=self.retries).pack(side="left", padx=4)
        self.thorough = tk.BooleanVar()
        ttk.Checkbutton(bar, text=tr("Thorough scan (3× slower)"), variable=self.thorough
                        ).pack(side="left", padx=(14, 0))

        actions = ttk.Frame(self.root, padding=(10, 2, 10, 8))
        actions.pack(fill="x")
        self.buttons = {}
        for key, text, command in (
                ("scan", tr("1. Scan"), self.start_scan),
                ("rescue", tr("2. Rescue data…"), self.start_rescue),
                ("repair", tr("3. Repair all…"), self.start_repair),
                ("sectors", tr("Repair selected…"), self.start_sector_repair),
                ("force", tr("Force mode…"), self.start_force),
                ("format", tr("Format FAT…"), self.start_format),
                ("stop", tr("Stop"), self.stop)):
            button = ttk.Button(actions, text=text, command=command)
            button.pack(side="right" if key == "stop" else "left", padx=(0, 6), ipadx=ROOM, ipady=2)
            self.buttons[key] = button
        self.menu = tk.Menu(self.root, tearoff=False)
        self.menu.add_command(label=tr("Read disk to IMG…"), command=self.read_to_image)
        self.menu.add_command(label=tr("Write IMG to disk…"), command=self.start_write)
        self.menu.add_separator()
        self.menu.add_command(label=tr("Open IMG…"), command=self.open_image)
        self.menu.add_command(label=tr("Save this scan as IMG…"), command=self.save_image)
        self.menu.add_separator()
        self.menu.add_command(label=tr("Extract files…"), command=self.extract_files)
        ttk.Menubutton(actions, text=tr("IMG and files"), menu=self.menu
                       ).pack(side="left", padx=(6 if MAC else 12, 0), ipadx=ROOM, ipady=2)

        footer = ttk.Frame(self.root, padding=(10, 4, 10, 8))
        footer.pack(side="bottom", fill="x")
        self.bar = ttk.Progressbar(footer, length=260, maximum=1.0)
        self.bar.pack(side="right")
        self.status = ttk.Label(footer, text=welcome())
        self.status.pack(side="left", fill="x", expand=True)

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=10)
        self._build_state_tab()
        self._build_compare_tab()
        log_tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(log_tab, text=tr("Log"))
        self.log_box = tk.Text(log_tab, state="disabled", wrap="word", font=font(10, family=MONO),
                               relief="flat")
        self.log_box.pack(fill="both", expand=True)
        # Texts differ in width between languages, so the narrowest useful window does too.
        self.root.update_idletasks()
        needed = max(row.winfo_reqwidth() for row in (bar, actions, self.toolbar))
        self.root.minsize(min(needed + 20, self.root.winfo_screenwidth() - 60), 640)

    def _build_state_tab(self):
        tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(tab, text=tr("Disk status"))
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        picks = tk.Menu(self.root, tearoff=False)
        for text, what in ((tr("All good sectors"), "good"), (tr("Whole disk"), "all"),
                           (tr("All of side 0"), "side0"), (tr("All of side 1"), "side1"),
                           (tr("Invert selection"), "invert"), (tr("Clear selection"), "none")):
            picks.add_command(label=text, command=lambda what=what: self.pick(what))
        self.pick_button = ttk.Menubutton(row, text=tr("Select"), menu=picks)
        self.pick_button.pack(side="right", padx=(10, 0))
        self.headline = ttk.Label(row, text=tr("No scan"), font=font(12, "bold"))
        self.headline.pack(side="left")
        row = ttk.Frame(tab)
        row.pack(fill="x", pady=(0, 6))
        self.toolbar = row
        self.legend = Legend(row)
        self.legend.pack(side="left")
        for value, text in (("grid", tr("Grid")), ("disk", tr("Disk"))):
            ttk.Radiobutton(row, text=text, value=value, variable=self.view,
                            command=self.change_view).pack(side="right", padx=(10, 0))
        ttk.Label(row, text=tr("View:")).pack(side="right")
        hint = ttk.Label(tab, foreground=INK2, text=(
            tr("Selecting: click, {0}+click, drag, Shift+drag (whole tracks). With {0} or Shift "
               "from a selected spot: deselects. The mouse wheel zooms the disk, the right button "
               "moves it.", MOD_NAME)))
        hint.pack(side="bottom", fill="x", pady=(6, 0))
        hint.bind("<Configure>", lambda e: hint.configure(wraplength=e.width))
        panes = ttk.Panedwindow(tab, orient="vertical")
        panes.pack(fill="both", expand=True)
        self.map = DiskMap(panes, on_pick=self._pick_sector, height=540)
        panes.add(self.map, weight=4)
        self.lists = ttk.Notebook(panes)
        panes.add(self.lists, weight=1)
        self.problems = table(self.lists, [(tr("Sector"), 80), (tr("Cylinder / side / no."), 170),
                                           (tr("Status"), 210), (tr("Tries"), 60), (tr("Last error"), 240),
                                           (tr("Contains"), 300)], 5)
        self.problems.bind("<<TreeviewSelect>>", self._problem_selected)
        self.lists.add(self.problems.frame, text=tr("Bad sectors"))
        self.files = table(self.lists, [(tr("File"), 420), (tr("Size"), 110), (tr("Status"), 420)], 5)
        self.files.bind("<<TreeviewSelect>>", self._file_selected)
        self.lists.add(self.files.frame, text=tr("Files"))

    def _build_compare_tab(self):
        tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(tab, text=tr("Before / after"))
        tab.columnconfigure((0, 1), weight=1, uniform="half")
        tab.rowconfigure(3, weight=3)
        tab.rowconfigure(4, weight=2)
        self.compare_boxes, self.compare_maps = [], []
        for col, title in enumerate((tr("Before:"), tr("After:"))):
            row = ttk.Frame(tab)
            row.grid(row=0, column=col, sticky="ew", padx=4)
            ttk.Label(row, text=title, font=font(10, "bold")).pack(side="left")
            box = ttk.Combobox(row, state="readonly", width=52)
            box.pack(side="left", padx=6, fill="x", expand=True)
            box.bind("<<ComboboxSelected>>", lambda _e: self.show_comparison())
            self.compare_boxes.append(box)
            disk = DiskMap(tab, height=400)
            disk.grid(row=3, column=col, sticky="nsew", padx=4, pady=4)
            self.compare_maps.append(disk)
        self.compare_text = ttk.Label(tab, text=tr(NO_COMPARISON),
                                      font=font(11, "bold"))
        self.compare_text.grid(row=1, column=0, columnspan=2, sticky="w", padx=4, pady=(8, 2))
        self.compare_legend = Legend(tab, tr("legend|After:"))
        self.compare_legend.grid(row=2, column=0, columnspan=2, sticky="w", padx=4)
        self.change_table = table(tab, [(tr("Sector (cyl. / side / no.)"), 170), (tr("Change"), 190),
                                         (tr("Contains"), 200)], 7)
        self.change_table.frame.grid(row=4, column=0, sticky="nsew", padx=4)
        self.change_table.bind("<<TreeviewSelect>>", self._change_selected)
        self.file_table = table(tab, [(tr("File"), 150), (tr("Before"), 160), (tr("After"), 160),
                                       (tr("Result"), 100)], 7)
        self.file_table.frame.grid(row=4, column=1, sticky="nsew", padx=4)

    # ---- helpers

    def log(self, text: str):
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def change_view(self):
        for disk in (self.map, *self.compare_maps):
            disk.set_view(self.view.get())

    def change_format(self):
        """Without a scan the map shows an empty disk of the chosen format."""
        if self.scan is None and not self.busy:
            self.show_scan(None)

    def change_language(self):
        """Builds the window again in the chosen language. The scan, settings and log stay."""
        code = list(LANGUAGES)[self.language_box.current()]
        if self.busy or code == language():
            return
        drive, kind = self.drive_box.current(), self.format_box.current()
        tab, log = self.tabs.index("current"), self.log_box.get("1.0", "end-1c")
        tries, thorough, marked = self.tries(), self.thorough.get(), set(self.map.marked)
        compared = [box.current() for box in self.compare_boxes]
        set_language(code)
        for child in self.root.winfo_children():
            child.destroy()
        self._build()
        self.log_box.configure(state="normal")
        self.log_box.insert("end", log)
        self.log_box.configure(state="disabled")
        self.refresh_drives()
        self.refresh_history()
        self.drive_box.current(min(drive, len(self.drive_box["values"]) - 1))
        self.format_box.current(kind)
        self.retries.set(tries)
        self.thorough.set(thorough)
        self.change_view()
        self.show_scan(self.scan)
        if self.scan:
            self.status.configure(text="")
        self.map.mark(marked)
        self._pick_sector(None)
        for box, index in zip(self.compare_boxes, compared):
            if 0 <= index < len(self.entries):
                box.current(index)
        if any(index >= 0 for index in compared):
            self.show_comparison()
        self.tabs.select(tab)
        try:
            store.save_language()
        except OSError as e:
            self.log(tr("The chosen language could not be saved: {0}", e))

    def reset(self):
        """Puts the window back to its initial state. Saved scans and the log stay."""
        if self.busy:
            return
        self.demo = None
        self.cache.clear()
        self.format_box.current(0)
        self.retries.set(3)
        self.thorough.set(False)
        self.view.set("disk")
        self.change_view()
        self.show_scan(None)
        for box in self.compare_boxes:
            box.set("")
        for disk in self.compare_maps:
            disk.show(None)
        for tree in (self.change_table, self.file_table):
            tree.delete(*tree.get_children())
        self.compare_text.configure(text=tr(NO_COMPARISON))
        self.compare_legend.show([])
        self.lists.select(0)
        self.tabs.select(0)
        self.bar["value"] = 0
        self.refresh_drives()
        self.refresh_history()
        self.status.configure(text=welcome())
        self.log(tr("--- Program state was reset ---"))

    def refresh_drives(self):
        current = self.drive_box.get()
        values = list_floppies() + [tr(DEMO)]
        self.drive_box["values"] = values
        self.drive_box.set(current if current in values else values[0])

    def refresh_history(self):
        self.entries = store.history()
        names = []
        for path in self.entries:
            names.append(store.title(path))
        for box in self.compare_boxes:
            box["values"] = names

    @property
    def busy(self) -> bool:
        return self.thread is not None

    def update_buttons(self):
        ready = self.scan is not None and not self.busy
        damaged = ready and self.scan.complete and bool(self.scan.having(BAD, WEAK))
        forced = 0 if self.busy else len(self.sectors_to_force())
        allowed = {"scan": not self.busy, "stop": self.busy, "repair": damaged, "force": damaged or forced > 0,
                   "rescue": ready and bool(self.scan.having(BAD))}
        for index, on in ((0, not self.busy), (1, not self.busy), (3, not self.busy), (4, ready),
                          (6, ready and self.volume is not None)):
            self.menu.entryconfigure(index, state="normal" if on else "disabled")
        picked = len(self.sectors_to_repair()) if ready and self.scan.complete else 0
        allowed["sectors"] = picked > 0
        self.buttons["sectors"].configure(
            text=tr("Repair selected ({0})…", picked) if picked else tr("Repair selected…"))
        self.buttons["force"].configure(
            text=tr("Force mode ({0})…", forced) if forced else tr("Force mode…"))
        pool = len(self.map.marked) if ready and self.scan.complete else 0
        allowed["format"] = not self.busy and not (
            self.scan and self.scan.complete and self.scan.geo not in FORMATS)
        self.buttons["format"].configure(text=tr("Format FAT ({0})…", pool) if pool else tr("Format FAT…"))
        for widget in (self.reset_button, self.language_box):
            widget.state(["disabled" if self.busy else "!disabled"])
        self.pick_button.state(["disabled" if self.busy else "!disabled"])
        for key, on in allowed.items():
            self.buttons[key].state(["!disabled" if on else "disabled"])

    def tries(self) -> int:
        try:
            return min(50, max(1, self.retries.get()))
        except tk.TclError:
            self.retries.set(3)
            return 3

    def open_drive(self, choice: str, write: bool = False, geo: Geometry | None = None):
        """Opens the drive and, if needed, forces a format it does not recognize by itself."""
        if choice == tr(DEMO):
            drive = self.demo = self.demo or DemoDrive()
        else:
            try:            # on Windows, commands sent straight to the drive need write access
                drive = Drive(choice, write=write or not MAC)
            except (AccessDenied, WriteProtected):
                if write or MAC:
                    raise
                drive = Drive(choice)
        try:
            if geo:
                drive.set_geometry(geo)
        except DriveError:
            drive.close()
            raise
        return drive

    def chosen_geometry(self) -> Geometry | None:
        index = self.format_box.current()
        return list(FORMATS)[index - 1] if index > 0 else None

    # ---- background work

    def run_job(self, work, done, writing: bool = False):
        """`work` runs in its own thread, `done(result)` back in the window thread."""
        self.cancel.clear()
        self.writing = writing

        def body():
            try:
                self.queue.put(("done", done, work()))
            except Exception as e:      # noqa: BLE001 - every error must reach the user
                self.queue.put(("error", e, traceback.format_exc()))
        self.thread = threading.Thread(target=body, daemon=True)
        self.thread.start()
        self.update_buttons()

    def progress(self, fraction: float, text: str, lbas: range):
        self.queue.put(("progress", fraction, text, lbas))

    def scan_started(self, scan: Scan):
        self.queue.put(("live", scan))

    def _poll(self):
        latest = None
        try:
            while True:
                kind, *args = self.queue.get_nowait()
                if kind == "progress":
                    latest = args
                    if args[2]:
                        self.map.update_cells(args[2])
                elif kind == "live":
                    self.map.show(args[0])
                    self.headline.configure(text=tr("Reading…"))
                    self.files.delete(*self.files.get_children())
                    self.tabs.select(0)
                elif kind == "log":
                    self.log(args[0])
                elif kind == "done":
                    latest = None
                    self._finish()
                    args[0](args[1])
                elif kind == "error":
                    latest = None
                    self._finish()
                    self._failed(*args)
        except queue.Empty:
            pass
        if latest:
            self.bar["value"] = latest[0]
            self.status.configure(text=latest[1])
            if self.map.state and self.scan is not self.map.scan:
                self.legend.show(self.map.state)
        if self.closing and not self.busy:
            self.root.destroy()
            return
        self.root.after(50, self._poll)

    def _finish(self):
        self.thread, self.writing = None, False
        self.bar["value"] = 0
        if MAC:                     # formatting may have given the disk a new number
            self.refresh_drives()
        self.status.configure(text=tr("Done."))
        self.update_buttons()

    def _failed(self, error: Exception, trace: str):
        self.status.configure(text=tr("Stopped because of an error."))
        self.log(tr("ERROR: {0}", error))
        self.show_scan(self.scan)
        if isinstance(error, AccessDenied) and sys.platform == "win32":
            if messagebox.askyesno(APP, tr("{0}\n\nRestart the program as administrator?", error)):
                arguments = None if getattr(sys, "frozen", False) else "-m sloppydoctor"
                started = ctypes.windll.shell32.ShellExecuteW(
                    None, "runas", sys.executable, arguments, str(Path(__file__).parents[1]), 1)
                if started > 32:
                    self.root.destroy()
        elif isinstance(error, (DriveError, OSError, ValueError)):
            messagebox.showerror(APP, str(error))
        else:
            self.log(trace)
            messagebox.showerror(APP, tr("Unexpected error: {0}\n\nDetails are in the Log tab.",
                                         error))

    def stop(self):
        self.cancel.set()
        self.status.configure(text=tr("Stopping after the current drive operation…"))

    def close(self):
        if self.busy:
            text = (tr("The program is writing to the disk. Stop after the current track and quit?")
                    if self.writing else tr("The program is reading the disk. Stop and quit?"))
            if not messagebox.askyesno(APP, text):
                return
            self.closing = True
            self.stop()
        else:
            self.root.destroy()

    # ---- scan

    def start_scan(self, target: Path | None = None):
        """Scans the disk and, with `target`, also saves its raw image there."""
        choice, forced, tries = self.drive_box.get(), self.chosen_geometry(), self.tries()
        passes = 3 if self.thorough.get() else 1

        def work():
            with self.open_drive(choice, geo=forced) as drive:
                geo, found = (forced, True) if forced else \
                    engine.detect_format(drive, self.progress, self.cancel.is_set)
                if found:
                    scan = engine.scan_disk(drive, geo, tries, "Scan", self.progress,
                                            self.cancel.is_set, self.scan_started, passes)
                else:
                    scan = engine.blank_scan(geo, drive.name)
            if self.cancel.is_set() and not found:
                return Scan(geo)
            if scan.complete:
                store.save(scan)
            return scan

        def done(scan):
            self._scanned(scan)
            if target and scan.complete and scan.having(OK, WEAK):
                self._write_image_file(target)
            elif scan.complete and not scan.having(OK, WEAK) and messagebox.askyesno(
                    APP, tr("The drive found no PC sectors on this disk. It is unformatted, "
                            "demagnetized or from another system (such as an Amiga, a C64 or an "
                            "old Mac).\n\nFormat it from scratch as FAT?")):
                self.start_format()
        self.run_job(work, done)

    def _scanned(self, scan: Scan):
        self.show_scan(scan)
        self.refresh_history()
        if scan.name:
            self.log(tr("{0}  {1} ({2}, {3}): {4}  Copy: {5}", scan.created, tr(scan.label), tr(scan.source),
                        scan.geo.name, self.headline["text"], store.HISTORY / f"{scan.name}.img"))
        else:
            self.status.configure(text=tr("Scan stopped. Repairing needs a complete scan."))

    def show_scan(self, scan: Scan | None, geo: Geometry | None = None):
        """Without a scan the map shows an empty disk, so that sectors can be selected for force mode."""
        self.scan = scan
        self.volume = scan.volume() if scan else None
        self.map.show(scan or Scan(geo or self.chosen_geometry() or HD144), self.volume)
        self.files.delete(*self.files.get_children())
        self.problems.delete(*self.problems.get_children())
        self.update_buttons()
        if scan is None:
            self.headline.configure(text=tr("No scan"))
            self.legend.show([])
            self.lists.tab(0, text=tr("Bad sectors"))
            return
        states = looks(scan, self.volume)
        self.legend.show(states)
        self.headline.configure(text=engine.describe_scan(scan, self.volume))
        wrong = [i for i, s in enumerate(states)
                 if s in (WEAK, BAD, LOST) or s == RETIRED and scan.status[i] != OK]
        self.lists.tab(0, text=tr("Bad sectors ({0})", len(wrong)))
        for i in wrong:
            self.problems.insert("", "end", iid=str(i), values=(
                i, "{} / {} / {}".format(*scan.geo.chs(i)), tr(LOOK[states[i]][2]), scan.tries[i],
                engine.error_name(scan, i), self.volume.describe(i) if self.volume else ""))
        if self.volume:
            for i, info in enumerate(self.volume.files):
                if info.is_dir:
                    continue
                state = engine.describe_file(scan, info)
                self.files.insert("", "end", iid=str(i), tags=() if state == "OK" else ("problem",),
                                  values=(info.path, f"{info.size:,}".replace(",", " "), state))

    def _file_selected(self, _event):
        picked = self.files.selection()
        if picked and self.volume:
            self.map.mark(i for item in picked for i in self.volume.files[int(item)].lbas)
            self.update_buttons()

    def _problem_selected(self, _event):
        picked = {int(i) for i in self.problems.selection()}
        # The list only mirrors the selection on the map if that is what caused the event.
        if picked and picked != self._listed(self.map.marked):
            self.map.mark(picked)
        self.update_buttons()

    def _listed(self, lbas) -> set[int]:
        return {i for i in lbas if self.problems.exists(str(i))}

    def pick(self, what: str):
        scan = self.map.scan
        total = range(scan.geo.total)
        self.map.mark({"good": scan.having(OK), "all": total,
                       "side0": [i for i in total if scan.geo.chs(i)[1] == 0],
                       "side1": [i for i in total if scan.geo.chs(i)[1] == 1],
                       "invert": set(total) - self.map.marked, "none": ()}[what])
        self._pick_sector(None)

    def selected_problems(self) -> list[int]:
        """Selected sectors that need repair, without those marked as unusable."""
        if self.scan is None:
            return []
        return sorted(i for i in self.map.marked if self.scan.status[i] in (WEAK, BAD)
                      and not (self.volume and self.volume.is_retired(i)))

    def sectors_to_force(self) -> list[int]:
        """Selected sectors that are bad, weak or not read yet: force mode does not need a scan."""
        return sorted(i for i in self.map.marked if self.map.scan.status[i] != OK)

    def sectors_to_repair(self) -> list[int]:
        """What "Repair selected" writes: the selected sectors that need repair or, when all of them
        are good, every one of them, to refresh their contents."""
        if self.scan is None:
            return []
        return self.selected_problems() or sorted(
            i for i in self.map.marked if self.scan.status[i] == OK
            and not (self.volume and self.volume.is_retired(i)))

    def _pick_sector(self, _lba: int | None):
        if self.busy:                           # a scan is running, there is nothing to repair yet
            return
        rows = sorted(self._listed(self.map.marked))
        self.files.selection_set(())
        self.problems.selection_set([str(i) for i in rows])
        if rows:
            self.problems.see(str(rows[0]))
        self.update_buttons()

    # ---- rescue

    def start_rescue(self):
        dialog = tk.Toplevel(self.root)
        dialog.title(tr("Rescue data"))
        body = ttk.Frame(dialog, padding=16)
        body.pack()
        count = len(self.scan.having(BAD))
        ttk.Label(body, justify="left", wraplength=440, text=(
            tr("Unread sectors: {0}. The program will try to read them many more times, moving the "
               "head in from a different side each time. Nothing will be written to the disk.\n\n"
               "It sometimes helps to clean the drive head, or to take the disk out and put it "
               "back in, before another attempt.", count))).pack(anchor="w")
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=12)
        ttk.Label(row, text=tr("Number of passes:")).pack(side="left")
        passes = tk.IntVar(value=10)
        ttk.Spinbox(row, from_=1, to=200, width=5, textvariable=passes).pack(side="left", padx=6)

        def go():
            try:
                number = min(200, max(1, passes.get()))
            except tk.TclError:
                number = 10
            dialog.destroy()
            self._rescue(number)
        self._dialog_buttons(dialog, body, tr("Rescue"), go)

    def _dialog_buttons(self, dialog, body, text, command):
        row = ttk.Frame(body)
        row.pack(anchor="e", pady=(8, 0))
        confirm = ttk.Button(row, text=text, command=command)
        confirm.pack(side="left", padx=6)
        ttk.Button(row, text=tr("Cancel"), command=dialog.destroy).pack(side="left")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.geometry(f"+{self.root.winfo_rootx() + 220}+{self.root.winfo_rooty() + 120}")
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.grab_set()
        return confirm

    def _rescue(self, passes: int):
        choice, scan = self.drive_box.get(), self.scan.copy("After rescue")

        def work():
            self.scan_started(scan)
            with self.open_drive(choice, geo=scan.geo) as drive:
                found = engine.rescue(drive, scan, passes, self.progress, self.cancel.is_set)
            if found:
                store.save(scan)
            return found

        def done(found):
            if found:
                self._scanned(scan)
            else:
                self.show_scan(self.scan)
            left = len(self.scan.having(BAD))
            messagebox.showinfo(APP, tr("Recovered sectors: {0}.\nStill unreadable: {1}.",
                                        len(found), left))
        self.run_job(work, done)

    # ---- repair

    def start_repair(self):
        plan, scan = engine.make_plan(self.scan), self.scan
        dialog = tk.Toplevel(self.root)
        dialog.title(tr("Repair disk"))
        body = ttk.Frame(dialog, padding=16)
        body.pack()
        ttk.Label(body, text=tr("What the program will do with this disk"), font=font(11, "bold")
                  ).pack(anchor="w")
        lost_files = sorted({plan.volume.describe(i) for i in plan.lost}) if plan.volume else []
        rows = [(len(plan.weak), tr("weak sectors: contents are known and will be written again")),
                (len(plan.free), tr("bad sectors in free space: they held nothing")),
                (len(plan.from_fat), tr("FAT sectors restored from the other copy")),
                (len(plan.from_boot), tr("boot sector replaced with a standard one")),
                (len(plan.lost), tr("sectors with unrecovered contents: left alone by default")),
                (len(plan.fat_lost), tr("FAT sectors unreadable in both copies: left alone")),
                (len(plan.retired), tr("sectors already marked as not used: left alone"))]
        for count, text in rows:
            if count:
                ttk.Label(body, text=f"{count:>5}  {text}").pack(anchor="w", pady=1)
        if lost_files:
            shown = ", ".join(lost_files[:4]) + (tr(" and {0} more", len(lost_files) - 4)
                                                 if len(lost_files) > 4 else "")
            ttk.Label(body, text=tr("Unrecovered contents affect: {0}.",
                                    shown), foreground="#b3261e",
                      wraplength=520, justify="left").pack(anchor="w", pady=(4, 0))
        ttk.Separator(body).pack(fill="x", pady=10)
        defaults = Options()
        variables = {}
        for key, text in (
                ("fix_weak", tr("Refresh weak sectors")),
                ("allow_format", tr("If rewriting does not help, format the track and restore its "
                                    "contents from the saved copy")),
                ("mark_bad", tr("Mark permanently damaged areas as unusable and move their data to "
                                "good ones")),
                ("overwrite_lost", tr("Also overwrite sectors with unrecovered contents (other "
                                      "hardware will not be able to recover them later)"))):
            variables[key] = tk.BooleanVar(value=getattr(defaults, key))
            state = "normal" if key != "overwrite_lost" or plan.lost else "disabled"
            ttk.Checkbutton(body, text=text, variable=variables[key], state=state
                            ).pack(anchor="w", pady=2)
        ttk.Label(body, foreground=INK2, wraplength=520, justify="left", text=(
            tr("A copy of the current state is saved in {0}. After the repair the program scans "
               "the disk again and shows a comparison.",
               store.HISTORY))).pack(anchor="w", pady=(10, 0))

        def go():
            options = Options(**{k: v.get() for k, v in variables.items()})
            dialog.destroy()
            self._repair(scan, options)
        self._dialog_buttons(dialog, body, tr("Repair"), go)

    def start_sector_repair(self):
        scan, picked = self.scan, self.sectors_to_repair()
        good = scan.status[picked[0]] == OK
        plan = engine.make_plan(scan)
        known = [i for i in picked if i not in plan.unknown]
        lost = [i for i in picked if i in plan.lost]
        blocked = [i for i in picked if i in plan.fat_lost]
        dialog = tk.Toplevel(self.root)
        dialog.title(tr("Repair selected sectors"))
        body = ttk.Frame(dialog, padding=16)
        body.pack()
        ttk.Label(body, text=tr("Selected good sectors: {0}", len(picked)) if good else
                  tr("Selected bad sectors: {0}", len(picked)), font=font(11, "bold")).pack(anchor="w")
        for i in picked[:10]:
            cyl, head, sector = scan.geo.chs(i)
            what = plan.volume.describe(i) if plan.volume else tr("contents unknown")
            note = ("" if i in known else tr(", contents not recovered"))
            ttk.Label(body, text=tr("{0}  (cylinder {1}, side {2}, sector {3}): {4}{5}",
                                    i, cyl, head, sector, what, note), foreground=INK if i in known else "#b3261e"
                      ).pack(anchor="w", pady=1)
        if len(picked) > 10:
            ttk.Label(body, text=tr("and {0} more", len(picked) - 10)).pack(anchor="w")
        ttk.Label(body, wraplength=520, justify="left", text=(
            (tr("These sectors read without errors. Writing the same contents again refreshes the "
                "magnetic recording.") + " " if good else "")
            + tr("The program will write only these sectors and check each of them three times. It "
                 "will not format anything."))).pack(anchor="w", pady=(10, 0))
        if blocked:
            ttk.Label(body, wraplength=520, justify="left", foreground="#b3261e", text=(
                tr("FAT sectors unreadable in both copies will be skipped: {0}.", len(blocked)))
                      ).pack(anchor="w", pady=(4, 0))
        ttk.Separator(body).pack(fill="x", pady=10)
        overwrite, retire = tk.BooleanVar(), tk.BooleanVar()
        if lost:
            ttk.Checkbutton(body, variable=overwrite, command=lambda: refresh(), text=(
                tr("Also overwrite sectors with unrecovered contents: {0} (their data will be lost)",
                   len(lost)))
                            ).pack(anchor="w", pady=2)
        ttk.Checkbutton(body, variable=retire, text=(
            tr("If rewriting does not help, mark these areas as unusable (this also changes the "
               "FAT)"))
                        ).pack(anchor="w", pady=2)

        def go():
            options = Options(allow_format=False, mark_bad=retire.get(),
                              overwrite_lost=overwrite.get(), only=frozenset(picked))
            dialog.destroy()
            self._repair(scan, options)
        start = self._dialog_buttons(dialog, body, tr("Repair"), go)

        def refresh():
            start.state(["!disabled" if known or overwrite.get() else "disabled"])
        refresh()

    # ---- force mode

    def start_force(self):
        scan, picked = self.scan or self.map.scan, self.sectors_to_force()
        chosen = picked or scan.having(BAD, WEAK)
        geo, plan = scan.geo, engine.make_plan(scan)
        tracks = sorted({i // geo.spt for i in chosen})
        losing = [i for i in sorted(plan.unknown) if i // geo.spt in tracks and scan.status[i] == BAD]
        can_format = self.drive_box.get() == tr(DEMO) or Drive.formats_tracks
        dialog = tk.Toplevel(self.root)
        dialog.title(tr("Force mode"))
        body = ttk.Frame(dialog, padding=16)
        body.pack()

        def say(text, color=INK, **kw):
            ttk.Label(body, text=text, wraplength=560, justify="left", foreground=color, **kw
                      ).pack(anchor="w", pady=(0, 6))
        say(tr("Selected sectors: {0}, tracks: {1}", len(chosen), len(tracks)) if not scan.complete else
            tr("Selected bad sectors: {0}, tracks: {1}", len(chosen), len(tracks)) if picked else
            tr("All bad sectors: {0}, tracks: {1}",
               len(chosen), len(tracks)), font=font(11, "bold"))
        if not scan.complete:
            say(tr("The disk was not scanned. The program will first read these tracks and save a copy of "
                   "them, so only the sectors that cannot be read will lose their contents."))
        say(tr("Each of these tracks will be formatted and overwritten with different bit "
               "patterns, {0} writes per round, until all its sectors hold data or the rounds run "
               "out. No sector will be marked as unusable.", engine.WRITES_PER_SERIES)
            if can_format and scan.complete else
            tr("Each of these tracks will be overwritten with different bit patterns, {0} writes per "
               "round, until all its sectors hold data or the rounds run out. No sector will be marked "
               "as unusable.", engine.WRITES_PER_SERIES))
        say(tr("The other sectors of these tracks are restored from the saved copy at the end, "
               "even if you press \"Stop\"."))
        if losing:
            files = sorted({plan.volume.describe(i) for i in losing}) if plan.volume else []
            shown = ", ".join(files[:4]) + (tr(" and {0} more", len(files) - 4) if len(files) > 4 else "")
            say(tr("Unread sectors with data: {0}. Their old contents will be lost", len(losing))
                + (f" ({shown})." if files else "."), "#b3261e")
        row = ttk.Frame(body)
        row.pack(anchor="w", pady=(4, 0))
        ttk.Label(row, text=tr("Maximum rounds per track:")).pack(side="left")
        series = tk.IntVar(value=30)
        ttk.Spinbox(row, from_=1, to=500, width=5, textvariable=series,
                    command=lambda: estimate()).pack(side="left", padx=6)
        time_label = ttk.Label(row, foreground=INK2)
        time_label.pack(side="left", padx=6)

        contrast = tk.BooleanVar(value=False)
        for value, text in ((False, tr("All patterns (8)")),
                            (True, tr("Strong contrast only: AA / 00 / 55 / FF"))):
            ttk.Radiobutton(body, text=text, variable=contrast, value=value
                            ).pack(anchor="w", pady=(6 if not value else 0, 2))
        # Without a full copy there would be nothing to restore if the drive erased more than one track.
        formatting = tk.BooleanVar(value=scan.complete)
        if can_format and not scan.complete:
            ttk.Checkbutton(body, variable=formatting, text=(
                tr("Also format these tracks (helps when the drive cannot find a sector)"))
                            ).pack(anchor="w", pady=(6, 2))
            say(tr("Some drives may erase other tracks while formatting, and without a scan there is no copy "
                   "of them."), INK2)

        def number() -> int:
            try:
                return min(500, max(1, series.get()))
            except tk.TclError:
                return 30

        def estimate(*_):
            minutes = max(1, round(number() * len(tracks) * 8 / 60))
            time_label.configure(text=tr("about {0} min at most", minutes))
        series.trace_add("write", estimate)
        estimate()

        def go():
            options = Options(allow_format=formatting.get(), force=number(), contrast=contrast.get(),
                              only=frozenset(chosen))
            dialog.destroy()
            self._repair(scan, options, bool(picked))
        self._dialog_buttons(dialog, body, tr("Bombard"), go)

    # ---- formatting within selected sectors

    def start_format(self):
        if self.scan and self.scan.complete:
            self._format_dialog(self.scan)
            return
        # Without a scan the disk type is enough, because everything is created from scratch.
        choice, forced = self.drive_box.get(), self.chosen_geometry()

        def work():
            with self.open_drive(choice) as drive:
                drive.check_writable()
                return Scan(forced or drive.geometry() or drive.largest_geometry(), source=drive.name)
        self.run_job(work, self._format_dialog)

    def _format_dialog(self, scan: Scan):
        geo = scan.geo
        marked = set(self.map.marked) if scan is self.scan else set()
        marked = marked or set(range(geo.total))
        faulty = marked & set(scan.having(BAD, WEAK))
        dialog = tk.Toplevel(self.root)
        dialog.title(tr("Format as FAT"))
        body = ttk.Frame(dialog, padding=16)
        body.pack()

        def say(text="", color=INK, **kw):
            label = ttk.Label(body, text=text, wraplength=540, justify="left", foreground=color, **kw)
            label.pack(anchor="w", pady=(0, 6))
            return label
        whole, good = len(marked) == geo.total, scan.having(OK)
        say(tr("Whole disk: {0}", geo.name) if whole else
            tr("Selected sectors: {0} of {1}", len(marked), geo.total), font=font(11, "bold"))
        if not whole:
            say(tr("The system will store files only in the selected sectors. The rest will be "
                   "marked as unusable."))
        low = tk.BooleanVar(value=not good or whole and bool(faulty))
        tracks = self.drive_box.get() == tr(DEMO) or Drive.formats_tracks
        box = ttk.Checkbutton(body, variable=low, command=lambda: refresh(), text=(
            tr("First format the whole disk physically (from scratch, takes a few minutes)") if tracks else
            tr("First write every sector of the disk anew (takes a few minutes)")))
        box.pack(anchor="w", pady=(0, 2))
        box.state(["!disabled" if good else "disabled"])
        row = ttk.Frame(body)
        row.pack(anchor="w", padx=(24, 0), pady=(0, 6))
        pound, writes = tk.BooleanVar(value=False), tk.IntVar(value=8)
        pound_box = ttk.Checkbutton(row, variable=pound, command=lambda: refresh(), text=(
            tr("Refresh the surface with strong contrast, writes per track:")))
        pound_box.pack(side="left")
        writes_box = ttk.Spinbox(row, from_=4, to=200, increment=4, width=5, textvariable=writes)
        writes_box.pack(side="left", padx=6)
        skip = tk.BooleanVar(value=True)
        skip_box = ttk.Checkbutton(body, variable=skip, command=lambda: refresh(), text=(
            tr("Skip sectors that are bad or weak now: {0}", len(faulty))))
        if faulty and good:
            skip_box.pack(anchor="w", pady=(0, 6))
        summary = say()
        files = [f for f in self.volume.files if not f.is_dir] if self.volume else []
        if not scan.complete:
            say(tr("The disk was not scanned, so there is no copy of it. Everything on it will be "
                   "lost."),
                "#b3261e")
        elif not good:
            say(tr("There will be no copy, because the drive cannot read anything from this disk. "
                   "If it holds data from another computer, that data will be lost for good."), "#b3261e")
        else:
            say((tr("All files on the disk will be erased ({0}). ", len(files)) if files else
                 tr("The current contents of the disk will be erased. "))
                + tr("A copy of everything that could be read stays in {0}.",
                     store.HISTORY), "#b3261e")

        def pool() -> set[int]:
            return marked - faulty if skip.get() else marked

        def number() -> int:
            if not (low.get() and pound.get()):
                return 0
            try:
                return min(200, max(1, writes.get()))
            except tk.TclError:
                return 8

        def go():
            chosen, from_scratch, times = marked if low.get() else pool(), low.get(), number()
            dialog.destroy()
            self._format(scan, chosen, from_scratch, times)
        start = self._dialog_buttons(dialog, body, tr("Format"), go)

        def refresh():
            skip_box.state(["disabled" if low.get() else "!disabled"])
            pound_box.state(["!disabled" if low.get() else "disabled"])
            writes_box.state(["!disabled" if low.get() and pound.get() else "disabled"])
            if low.get():
                # Writing a whole track once takes about 0.3 s on a real drive.
                extra = round((number() + 1) * geo.tracks * 0.3 / 60)
                summary.configure(foreground=INK, text=(
                    (tr("Every track gets new sectors, and the program checks all of them. The file "
                        "system will use only those that hold data well") if tracks else
                     tr("macOS cannot format disks physically, so the program erases every sector by "
                        "writing it and then checks all of them. The file system will use only those "
                        "that hold data well"))
                    + ("." if whole else tr(" and belong to the selection."))
                    + (tr(" Before the check, each track is written {0} times with alternating AA "
                          "/ 00 / 55 / FF patterns, which adds about {1} min.", number(), extra)
                       if number() else "")))
                start.state(["!disabled"])
                return
            try:
                layout = pool_layout(geo, pool() | {0})
            except ValueError as e:
                summary.configure(text=str(e), foreground="#b3261e")
                start.state(["disabled"])
                return
            text = (tr("Space for files: {0:.0f} KB. The FAT and the root directory will take "
                       "sectors {1}–{2}.",
                       layout.space / 2, layout.fat_start, layout.data_start - 1))
            wasted = sum(0 < i < layout.fat_start for i in pool())
            if wasted:
                text += tr(" Selected sectors before them ({0}) will not be used.", wasted)
            if layout.nfats == 1:
                text += tr(" Only one copy of the FAT fits in this selection instead of two.")
            if layout.root_entries < standard_root(geo):
                text += (tr(" The root directory will hold at most {0} entries, so use subfolders "
                            "if you have many files.", layout.root_entries))
            if 0 not in pool():
                text += tr(" Sector 0 will be used too, because the system starts reading there.")
            summary.configure(text=text, foreground=INK)
            start.state(["!disabled"])
        writes.trace_add("write", lambda *_: refresh())
        refresh()

    def _format(self, scan: Scan, pool: set[int], low: bool = False, times: int = 0):
        choice, tries = self.drive_box.get(), self.tries()

        def work():
            with self.open_drive(choice, True, scan.geo) as drive:
                base, chosen = scan, pool
                try:
                    if scan.complete:
                        base = self._renew(drive, scan, Options(only=frozenset()), tries)
                        if base is None:
                            return self._stopped
                    if low:
                        base = engine.low_format(drive, base, tries, self.progress,
                                                 self.cancel.is_set, self.scan_started, times)
                        chosen = pool & set(base.having(OK))
                except engine.DiskChanged:
                    if not low:
                        raise
                    return None
                try:
                    layout, dropped = engine.format_pool(drive, base, chosen, self.progress,
                                                         self.cancel.is_set)
                except (ValueError, DriveError) as e:
                    if not low:
                        raise
                    store.save(base)            # the physical format is still worth showing
                    return None, str(e), base
                self.writing = False
                after = engine.verify_format(drive, base, layout, tries, self.progress,
                                             self.cancel.is_set, self.scan_started)
            if after.complete:
                store.save(after)
            return layout, dropped, after

        def done(result):
            if callable(result):
                result()
                return
            if result is None:
                if messagebox.askyesno(APP, tr("The disk in the drive is not the one that was "
                                               "scanned.\n\nFormat it from scratch without "
                                               "scanning? Everything on it will be lost, and there "
                                               "will be no copy."), icon="warning",
                                       default="no"):
                    self._format(Scan(scan.geo), set(range(scan.geo.total)), True, times)
                return
            layout, dropped, after = result
            self._scanned(after)
            if layout is None:
                messagebox.showwarning(APP, tr("The disk is physically formatted, but a file "
                                               "system could not be created on it.\n\n{0}",
                                               dropped))
                return
            if not after.complete:
                return
            wrong = [i for i, data in layout.system.items()
                     if after.status[i] == BAD or after.sector(i) != data]
            text = (tr("The disk is formatted. Space for files: {0:.0f} KB, unused sectors: {1}.",
                       layout.space / 2, looks(after, self.volume).count(RETIRED)))
            if times:
                text += tr(" Each track was refreshed with strong contrast, writes: {0}.", times)
            if dropped:
                text += (tr("\n\nSectors that did not accept the FAT and were marked as unusable: "
                            "{0}.", ", ".join(map(str, dropped))))
            if wrong:
                text += (tr("\n\nWarning: the check found errors in the system area (sectors {0}). "
                            "Select sectors without them and format again.",
                            ", ".join(map(str, wrong))))
            self.log(text)
            (messagebox.showwarning if wrong else messagebox.showinfo)(APP, text)
        self.run_job(work, done, writing=True)

    def _renew(self, drive, scan: Scan, options: Options, tries: int) -> Scan | None:
        """The copy of the disk that the next step relies on, saved to a file. None when stopped."""
        fresh = engine.renew(drive, scan, options, tries, self.progress, self.cancel.is_set,
                             self.scan_started)
        if self.cancel.is_set():
            return None
        if fresh and scan.complete:
            self.queue.put(("log", tr("The system has changed something on this disk since the scan, so the "
                                      "changed parts were read again.")))
        fresh = fresh or scan
        fresh.source = fresh.source or drive.name       # an empty map belongs to no drive
        if not fresh.name:
            store.save(fresh)
        return fresh

    def _stopped(self):
        self.show_scan(self.scan)
        self.refresh_history()
        self.status.configure(text=tr("Stopped. Nothing was written to the disk."))

    def _repair(self, scan: Scan, options: Options, picked: bool = False):
        """Repairs the disk and checks the result. `scan` may be empty in force mode; `picked` means
        that the user selected the sectors, so they make sense also on a disk that was not scanned."""
        choice, tries, forced = self.drive_box.get(), self.tries(), self.chosen_geometry()
        passes = 3 if self.thorough.get() else 1
        detect = not scan.having(OK, WEAK, BAD) and forced != scan.geo

        def work():
            with self.open_drive(choice, True, None if detect else scan.geo) as drive:
                if detect:
                    geo, found = engine.detect_format(drive, self.progress, self.cancel.is_set)
                    if found and geo != scan.geo:
                        return lambda: self._other_format(geo)
                    drive.set_geometry(scan.geo)
                try:
                    copy = self._renew(drive, scan, options, tries)
                except engine.DiskChanged:
                    if not (options.force and picked):
                        raise
                    return lambda: self._other_disk(scan.geo, options)
                if copy is None:
                    return self._stopped
                report = engine.repair(drive, copy, options, self.progress, self.cancel.is_set)
                if report.cancelled and not options.force:
                    return copy, report, None
                # Force mode puts the contents back when stopped, so the result is worth showing.
                self.cancel.clear()
                self.writing = False
                if options.only is not None:
                    after = engine.verify_sectors(drive, copy, report, options.only, tries,
                                                  self.progress, self.cancel.is_set,
                                                  self.scan_started)
                else:
                    after = engine.verify(drive, copy, report, tries, self.progress,
                                          self.cancel.is_set, self.scan_started, passes)
            if after.covers(copy):
                store.save(after)
            return copy, report, after

        def done(result):
            if callable(result):
                result()
                return
            copy, report, after = result
            text = engine.describe_report(report, options)
            self.log(text)
            if after is None or not after.covers(copy):
                self.show_scan(None)
                messagebox.showwarning(APP, text + tr("\n\nWork was stopped before the result was "
                                                      "checked. Scan the disk again."))
                return
            self._scanned(after)
            self.select_comparison(copy, after)
            messagebox.showinfo(APP, text)
        self.run_job(work, done, writing=True)

    def _other_format(self, geo: Geometry):
        """The sectors were selected on a map of a different format, so they mean other places."""
        self.show_scan(None, geo)
        messagebox.showinfo(APP, tr("This is a {0} disk, and the map showed a different format. Nothing was "
                                    "written. The map is right now, so select the sectors again.", geo.name))

    def _other_disk(self, geo: Geometry, options: Options):
        self.show_scan(self.scan)
        if messagebox.askyesno(APP, tr("The disk in the drive is not the one that was scanned.\n\nRun "
                                       "force mode on the selected sectors anyway? The program will first "
                                       "read their tracks and save a copy of them."),
                               icon="warning", default="no"):
            self._repair(Scan(geo), replace(options, allow_format=False), True)

    # ---- files and images

    def extract_files(self):
        folder = filedialog.askdirectory(title=tr("Where should the files from the disk be saved?"))
        if not folder:
            return
        try:
            count, damaged = store.extract(self.scan, Path(folder))
        except (OSError, ValueError) as e:
            messagebox.showerror(APP, str(e))
            return
        text = tr("Files saved: {0}.", count)
        if damaged:
            text += (tr("\nIncomplete: {0}. Missing parts were filled with zeros; the list is in "
                        "INCOMPLETE_FILES.txt.", len(damaged)))
        self.log(tr("Extracted to {0}. {1}", folder, text))
        messagebox.showinfo(APP, text)

    def _ask_image(self, dialog, title: str, **options) -> Path | None:
        path = dialog(title=title, filetypes=[(tr("Raw disk image"), "*.img *.ima")], **options)
        return Path(path) if path else None

    def _load_image(self, path: Path) -> tuple[bytes, Geometry] | None:
        """A raw image has no header, so its size alone tells the disk format."""
        try:
            size = path.stat().st_size
            geo = next((g for g in FORMATS if g.total * SECTOR == size), None)
            if geo:
                return path.read_bytes(), geo
        except OSError as e:
            messagebox.showerror(APP, str(e))
            return None
        messagebox.showerror(APP, tr("This file is not a complete 720 KB, 1.2 MB or 1.44 MB "
                                     "disk image."))
        return None

    def _part_of_disk(self, path: Path) -> list[int] | None:
        """The sectors that an image from the history really holds, or None when it holds all of them."""
        try:
            scan = store.load(path.with_suffix(".json"))
        except (OSError, ValueError):       # not from the history: a plain image
            return None
        return None if scan.complete else scan.having(OK, WEAK, BAD)

    def read_to_image(self):
        path = self._ask_image(filedialog.asksaveasfilename, tr("Where should the image be saved?"),
                               defaultextension=".img")
        if path:
            self.start_scan(path)

    def open_image(self):
        """Shows an image file as if it were a scanned disk; no drive is needed."""
        path = self._ask_image(filedialog.askopenfilename, tr("Open IMG"))
        loaded = self._load_image(path) if path else None
        if loaded:
            image, geo = loaded
            self.show_scan(Scan(geo, IMAGE_LABEL, source=path.name, data=bytearray(image),
                                status=bytearray([OK]) * geo.total))
            self.tabs.select(0)
            self.status.configure(text=tr("Image file: {0}", path))
            self.log(tr("Image opened: {0}", path))

    def save_image(self):
        path = self._ask_image(filedialog.asksaveasfilename, tr("Where should the image be saved?"),
                               defaultextension=".img")
        if path:
            self._write_image_file(path)

    def _write_image_file(self, path: Path):
        try:
            path.write_bytes(self.scan.data)
        except OSError as e:
            messagebox.showerror(APP, str(e))
            return
        missing = len(self.scan.unreadable)
        note = tr(" Unreadable sectors filled with zeros: {0}.", missing) if missing else ""
        self.log(tr("Image saved: {0}.{1}", path, note))
        messagebox.showinfo(APP, tr("Image saved.{0}", note))

    def start_write(self):
        path = self._ask_image(filedialog.askopenfilename, tr("Choose an image to write"),
                               initialdir=store.HISTORY if store.HISTORY.exists() else None)
        loaded = self._load_image(path) if path else None
        if not loaded:
            return
        image, geo = loaded
        choice, tries = self.drive_box.get(), self.tries()
        part = self._part_of_disk(path)
        if part and not messagebox.askokcancel(
                APP, tr("The image {0} holds only {1} sectors, because the rest of that disk was not "
                        "scanned. Only they will be written to the disk in drive {2}. Make sure that it is "
                        "the same disk.", path.name, len(part), choice), icon="warning", default="cancel"):
            return
        answer = False if part else messagebox.askyesnocancel(
            APP, tr("Everything on the disk in drive {0} will be replaced with the image {1} "
                    "({2}).\n\nFormat the disk first?\n\nYes: format and write (new or damaged "
                    "disk)\nNo: write only\nCancel: do nothing",
                    choice, path.name, geo.name), icon="warning", default="cancel")
        if answer is None:
            return

        def work():
            with self.open_drive(choice, write=True) as drive:
                engine.write_image(drive, image, geo, answer, self.progress, self.cancel.is_set, part)
                self.writing = False
                after = engine.scan_disk(drive, geo, tries, "After writing", self.progress,
                                         self.cancel.is_set, self.scan_started)
            if after.complete:
                store.save(after)
            return after

        def done(after):
            self._scanned(after)
            if not after.complete:
                return
            wrong = sum(after.sector(i) != image[i * SECTOR:(i + 1) * SECTOR]
                        for i in part or range(geo.total))
            if wrong:
                messagebox.showwarning(APP, tr("Sectors that do not match the image: {0}. Use "
                                               "another disk.", wrong))
            else:
                messagebox.showinfo(APP, tr("The image was written. The verification read matches "
                                            "completely."))
        self.run_job(work, done, writing=True)

    # ---- comparison

    def select_comparison(self, before: Scan, after: Scan):
        names = [p.stem for p in self.entries]
        for box, scan in zip(self.compare_boxes, (before, after)):
            if scan.name in names:
                box.current(names.index(scan.name))
        self.show_comparison()
        self.tabs.select(1)

    def _entry(self, box) -> Scan | None:
        index = box.current()
        if index < 0:
            return None
        path = self.entries[index]
        if path not in self.cache:
            self.cache[path] = store.load(path)
        return self.cache[path]

    def show_comparison(self):
        try:
            pair = [self._entry(box) for box in self.compare_boxes]
            diff = engine.compare(*pair) if None not in pair else None
        except (OSError, ValueError, KeyError) as e:
            messagebox.showerror(APP, tr("Cannot compare: {0}", e))
            return
        for disk, scan in zip(self.compare_maps, pair):
            disk.show(scan, scan.volume() if scan else None)
        self.change_table.delete(*self.change_table.get_children())
        self.file_table.delete(*self.file_table.get_children())
        if diff is None:
            return
        parts = [f"{tr(name)}: {diff.count(kind)}" for kind, name in engine.CHANGE_NAME.items()
                 if diff.count(kind)]
        self.compare_text.configure(
            text=tr("Sectors: {0}", ", ".join(parts) or tr("no differences")))
        after = self.compare_maps[1].volume
        self.compare_legend.show(looks(pair[1], after))
        for lba, kind in sorted(diff.changes.items()):
            cyl, head, sector = pair[0].geo.chs(lba)
            self.change_table.insert(
                "", "end", iid=str(lba), tags=("problem",) if kind in ("still", "worse", "lost") else (),
                values=(f"{lba}  ({cyl} / {head} / {sector})", tr(engine.CHANGE_NAME[kind]),
                        after.describe(lba) if after else ""))
        for row in diff.files:
            self.file_table.insert("", "end", values=row,
                                   tags=() if row[2] == "OK" else ("problem",))
        for disk in self.compare_maps:
            disk.mark(diff.changes)

    def _change_selected(self, _event):
        picked = [int(i) for i in self.change_table.selection()]
        for disk in self.compare_maps:
            disk.mark(picked)


def start() -> App:
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            # Gives the program its own icon on the taskbar instead of the Python one.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SloppyDoctor")
        except (AttributeError, OSError):
            pass
    store.load_language()
    root = tk.Tk(className=APP)
    icons = Path(__file__).with_name("icons")
    root.icons = [tk.PhotoImage(master=root, file=icons / f"{size}.png")
                  for size in (256, 48, 32, 16)]
    if MAC:
        try:                        # the window has light colors also when the system is dark
            root.tk.call("::tk::unsupported::MacWindowStyle", "appearance", ".", "aqua")
        except tk.TclError:
            pass
    root.iconphoto(True, *root.icons)
    app = App(root)
    if MAC:
        root.createcommand("::tk::mac::Quit", app.close)
    return app


def self_test(report: str):
    """Scans the simulated disk in the real window and writes the verdict to a file.
    The build uses it to check that the packaged program really starts."""
    with tempfile.TemporaryDirectory() as folder:
        store.HISTORY = Path(folder)
        app = start()
        app.demo = DemoDrive(0)
        app.drive_box.set(tr(DEMO))
        app.start_scan()

        def check():
            if app.busy:
                app.root.after(100, check)
                return
            Path(report).write_text(f"{app.headline['text']}\nMinimum window: {app.root.minsize()}, "
                                    f"screen: {app.root.winfo_screenwidth()}\n", "utf-8")
            app.root.after(5000, app.root.destroy)
        check()
        app.root.mainloop()


def main():
    if sys.argv[1:2] == ["--self-test"]:
        self_test(sys.argv[2])
    else:
        start().root.mainloop()
