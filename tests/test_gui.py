import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from sloppydoctor import gui, i18n, store
from sloppydoctor.drive import DD720, HD144, SECTOR
from sloppydoctor.engine import BAD, OK, UNREAD, Scan
from sloppydoctor.gui import DiskMap
from tests.disks import SimDrive, make_fat12, mount_on_mac


class Event:
    def __init__(self, x, y, delta=0):
        self.x, self.y, self.delta = x, y, delta


class DiskMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as e:
            raise unittest.SkipTest(str(e))
        cls.root.geometry("1200x620+20+20")
        cls.map = DiskMap(cls.root, on_pick=lambda _lba: None)
        cls.map.pack(fill="both", expand=True)
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def show(self, geo, view):
        self.map.show(Scan(geo))
        self.map.set_view(view)

    def test_every_sector_is_found_under_the_mouse(self):
        for geo in (HD144, DD720):
            for view in ("disk", "grid"):
                self.show(geo, view)
                for lba in range(geo.total):
                    self.assertEqual(self.map._at(Event(*self.map.middle(lba))), lba, (view, lba))

    def test_shift_and_ctrl_drag(self):
        self.show(HD144, "grid")
        at = lambda c, h, s: Event(*self.map.middle(HD144.lba(c, h, s)))    # noqa: E731
        self.map._press(at(10, 0, 5), add=True, whole=True)
        self.map._drag(at(12, 0, 9), whole=True)
        self.assertEqual(self.map.marked, {HD144.lba(c, 0, s) for c in (10, 11, 12)
                                           for s in range(1, 19)})
        self.map._press(at(11, 0, 1), add=True)
        self.map._drag(at(12, 0, 18))
        self.assertEqual(self.map.marked, {HD144.lba(10, 0, s) for s in range(1, 19)})

    def test_zoom_keeps_the_point_under_the_mouse(self):
        self.show(HD144, "disk")
        x, y = self.map.middle(1234)
        for delta in (120, 120, 120, -120):
            self.map._wheel(Event(x, y, delta))
        self.assertGreater(self.map.zoom, 1.5)
        self.assertEqual(self.map._at(Event(x, y)), 1234)
        self.map.redraw()
        for lba in range(0, HD144.total, 37):
            self.assertEqual(self.map._at(Event(*self.map.middle(lba))), lba)
        for _ in range(9):
            self.map._wheel(Event(x, y, -120))
        self.assertEqual((self.map.zoom, self.map.shift), (1.0, (0.0, 0.0)))

    def test_physical_orientation(self):
        self.show(HD144, "disk")
        for head, direction in ((0, 1), (1, -1)):
            cx, cy = self.map._polar(head, 0, 0)
            first, last = (self.map.middle(HD144.lba(c, head, 1)) for c in (0, 79))
            self.assertLess(first[1], last[1])                      # cylinder 0 is outside
            self.assertGreater((first[0] - cx) * direction, 0)      # side 0 runs clockwise
            quarter = self.map.middle(HD144.lba(0, head, 5))
            self.assertGreater((quarter[0] - cx) * direction, abs(quarter[1] - cy))

    def test_problem_sectors_stay_visible(self):
        scan = Scan(HD144)
        scan.status[:] = bytes([OK]) * HD144.total
        for lba in (500, 501, 518, 2867):
            scan.status[lba] = BAD
        self.map.set_view("disk")
        self.map.show(scan)
        for zoomed in (False, True):
            if zoomed:
                for _ in range(8):
                    self.map._wheel(Event(*self.map.middle(500), 120))
                self.map.redraw()
                self.assertEqual(len(self.map.find_withtag("glyph")), 4)
            order = {item: n for n, item in enumerate(self.map.find_all())}
            for lba in (500, 501, 518, 2867):
                x, y = self.map.middle(lba)
                cell = self.map.cells[lba]
                above = [i for i in self.map.find_overlapping(x, y, x, y) if order[i] > order[cell]]
                self.assertTrue(all(self.map.type(i) == "text" for i in above), (zoomed, lba))
        self.map.reset_zoom()

    def test_drag_crosses_the_index(self):
        self.show(HD144, "disk")
        self.map._press(Event(*self.map.middle(HD144.lba(10, 0, 17))))
        self.map._drag(Event(*self.map.middle(HD144.lba(11, 0, 2))))
        self.assertEqual(self.map.marked, {HD144.lba(c, 0, s) for c in (10, 11) for s in (17, 18, 1, 2)})
        self.show(HD144, "grid")
        self.map._press(Event(*self.map.middle(HD144.lba(10, 1, 6))))
        self.map._drag(Event(*self.map.middle(HD144.lba(9, 1, 4))))
        self.assertEqual(self.map.marked, {HD144.lba(c, 1, s) for c in (9, 10) for s in (4, 5, 6)})


class AppTest(unittest.TestCase):
    """The whole window with a simulated drive."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.addCleanup(i18n.set_language, "en")
        for patch in (mock.patch.object(store, "HISTORY", self.folder / "history"),
                      mock.patch.object(gui, "messagebox"), mock.patch.object(gui, "filedialog")):
            patch.start()
            self.addCleanup(patch.stop)
        try:
            self.app = gui.start()
        except tk.TclError as e:
            raise unittest.SkipTest(str(e))
        self.addCleanup(self.app.root.destroy)
        self.app.drive_box.set(gui.DEMO)
        self.app.demo = gui.DemoDrive(0)

    def wait(self):
        deadline = time.monotonic() + 60
        while self.app.busy and time.monotonic() < deadline:
            self.app.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app.busy)

    def test_disk_to_img_and_back(self):
        app, path = self.app, self.folder / "copy.img"
        original = make_fat12(HD144, {f"FILE{i}.DAT": bytes([i]) * 9000 for i in range(8)})
        bad = {4, 40, 41, 2300, 2879}
        app.demo = SimDrive(original, HD144, dict.fromkeys(bad, ("dead", 0.0)))
        gui.filedialog.asksaveasfilename.return_value = str(path)
        app.read_to_image()
        self.wait()
        saved, missing = path.read_bytes(), app.scan.unreadable
        self.assertEqual(missing, bad)
        for lba in range(HD144.total):
            expected = bytes(SECTOR) if lba in missing else original[lba * SECTOR:(lba + 1) * SECTOR]
            self.assertEqual(saved[lba * SECTOR:(lba + 1) * SECTOR], expected, lba)

        path.write_bytes(original)
        gui.filedialog.askopenfilename.return_value = str(path)
        app.open_image()
        self.assertEqual(len(app.files.get_children()), 8)
        app.demo = SimDrive(bytes(len(original)), HD144)
        gui.messagebox.askyesnocancel.return_value = True
        app.start_write()
        self.wait()
        self.assertEqual(bytes(app.demo.image), original)

        path.write_bytes(b"too short")
        app.open_image()
        gui.messagebox.showerror.assert_called_once()

    def press(self, text):
        """Presses a button in the open dialog."""
        dialog = next(w for w in self.app.root.winfo_children() if isinstance(w, tk.Toplevel))
        found, todo = None, [dialog]
        while todo:
            widget = todo.pop()
            todo += widget.winfo_children()
            if widget.winfo_class() == "TButton" and widget["text"] == text:
                found = widget
        found.invoke()
        self.wait()

    def test_repair_of_selected_sectors(self):
        app, files = self.app, {"A.DAT": bytes(range(256)) * 40}
        original = make_fat12(HD144, files)
        app.demo = SimDrive(original, HD144, {2000: ("data", 0.0), 2600: ("data", 0.0)})
        app.start_scan()
        self.wait()
        for marked, written in (({40, 2000}, [2000]), ({40, 41}, [40, 41])):    # bad ones first
            app.map.mark(marked)
            app.update_buttons()
            self.assertEqual(app.buttons["sectors"]["text"], f"Repair selected ({len(written)})…")
            app.demo.writes.clear()
            app.start_sector_repair()
            self.press("Repair")
            self.assertEqual((app.demo.writes, app.scan.having(BAD)), (written, [2600]))
        self.assertEqual(bytes(app.demo.image), original)

    def test_repair_after_the_system_has_mounted_the_disk(self):
        app = self.app
        app.demo = SimDrive(make_fat12(HD144, {"A.DAT": bytes(range(256)) * 40}), HD144,
                            {3: ("header", 0.0), 2600: ("data", 0.0), 2700: ("data", 0.0)})
        app.start_scan()
        self.wait()
        for number, (button, start) in enumerate((("Repair", app.start_sector_repair), ("Repair", app.start_repair),
                                                  ("Format", app.start_format)), 1):
            mount_on_mac(app.demo.image, HD144, number)
            truth = bytes(app.demo.image)
            app.map.mark([2600] if number == 1 else [])
            app.update_buttons()
            start()
            self.press(button)
            gui.messagebox.showerror.assert_not_called()
            if button == "Repair":
                self.assertEqual(bytes(app.demo.image), truth)
                self.assertEqual(app.scan.having(BAD), [3, 2700] if number == 1 else [])
            self.assertEqual(app.log_box.get("1.0", "end").count("The system has changed something"), number)
        self.assertEqual((app.scan.label, app.volume.files), ("After FAT format", []))
        saved = [store.load(path).label for path in store.history()]
        self.assertEqual(saved.count("Updated scan"), 3)

    def test_force_mode_without_a_scan(self):
        app, original = self.app, make_fat12(HD144, {"A.DAT": bytes(range(256)) * 400})
        app.demo = SimDrive(original, HD144, {100: ("soft", 0.0), 2000: ("soft", 0.0)})
        self.assertEqual(app.buttons["force"].state(), ("disabled",))
        deadline = time.monotonic() + 10
        while not app.map.cells and time.monotonic() < deadline:    # Windows gives the window its size later
            app.root.update()
        app.map._press(Event(*app.map.middle(100)))
        self.assertEqual((app.map.marked, app.buttons["force"]["text"]), ({100}, "Force mode (1)…"))
        self.assertEqual((app.buttons["force"].state(), app.buttons["repair"].state()), ((), ("disabled",)))
        app.start_force()
        self.press("Bombard")
        gui.messagebox.showerror.assert_not_called()
        self.assertEqual((app.scan.label, app.scan.status[100], app.scan.status[2000]),
                         ("After sector repair", OK, UNREAD))
        self.assertEqual({i // 18 for i in app.demo.writes}, {100 // 18})
        self.assertEqual(app.demo.formatted, [])        # not without a copy of the whole disk, unless asked
        expected = bytearray(original)
        expected[100 * SECTOR:101 * SECTOR] = bytes(SECTOR)
        self.assertEqual(app.demo.image, expected)
        self.assertEqual(len(app.change_table.get_children()), 1)

        # the next sector, with the result of the first one in place of a scan
        mount_on_mac(app.demo.image, HD144, 1)
        expected = bytes(app.demo.image)
        app.map.mark([2000])
        app.update_buttons()
        app.start_force()
        self.press("Bombard")
        self.assertEqual((bytes(app.demo.image), app.scan.status[2000]), (expected, OK))

        # the saved copies hold only a part of the disk and are never written as a whole one
        copy = next(p for p in store.history() if store.load(p).label == "Partial scan")
        self.assertEqual(store.load(copy).source, app.demo.name)
        gui.filedialog.askopenfilename.return_value = str(copy.with_suffix(".img"))
        app.demo = SimDrive(b"\x11" * len(original), HD144)
        app.start_write()
        self.wait()
        part = set(store.load(copy).having(OK, BAD))
        self.assertEqual(set(app.demo.writes), part)
        self.assertLess(len(part), 200)
        gui.messagebox.askyesnocancel.assert_not_called()
        gui.messagebox.showwarning.assert_not_called()

    def test_force_mode_without_a_scan_on_another_disk(self):
        app = self.app
        app.demo = SimDrive(make_fat12(DD720, {"A.DAT": b"x" * 9000}), DD720, {1000: ("soft", 0.0)})
        app.pick("side0")
        app.start_force()
        self.press("Bombard")
        self.assertEqual((app.map.scan.geo, app.map.marked, app.demo.writes), (DD720, set(), []))
        app.map.mark([1000])
        app.start_force()
        self.press("Bombard")
        self.assertEqual((app.scan.geo, app.scan.status[1000]), (DD720, OK))

        other = make_fat12(DD720, {"B.DAT": bytes(range(256)) * 100})
        app.demo = SimDrive(other, DD720, {1100: ("soft", 0.0)})
        for answer in (False, True):
            gui.messagebox.askyesno.return_value = answer
            app.map.mark([1100])
            app.start_force()
            self.press("Bombard")
            self.assertEqual(bool(app.demo.writes), answer)
        self.assertEqual((bytes(app.demo.image), app.scan.status[1100]), (other, OK))

    def test_stop_before_anything_is_written(self):
        app = self.app
        app.demo = SimDrive(make_fat12(HD144, {}), HD144, {2000: ("soft", 0.0)}, speed=0.05)
        app.map.mark([2000])
        app.start_force()
        gui.messagebox.reset_mock()
        app.root.after(150, app.stop)
        self.press("Bombard")
        self.assertEqual((app.demo.writes, app.scan, store.history()), ([], None, []))
        self.assertEqual(app.status["text"], "Stopped. Nothing was written to the disk.")
        self.assertEqual(gui.messagebox.mock_calls, [])

    def test_empty_map_follows_the_chosen_format(self):
        app = self.app
        app.format_box.current(1 + list(gui.FORMATS).index(DD720))
        app.change_format()
        self.assertEqual(app.map.scan.geo, DD720)
        app.reset()
        self.assertEqual(app.map.scan.geo, HD144)

    def test_format_on_a_drive_that_cannot_create_tracks(self):
        app = self.app
        app.demo = SimDrive(make_fat12(HD144, {"A.DAT": b"x" * 9000}), HD144, {34: ("data", 0.0)})
        app.demo.formats_tracks = False
        app.start_scan()
        self.wait()
        self.assertEqual(app.scan.having(BAD), [34])
        app.start_format()
        self.press("Format")
        gui.messagebox.showerror.assert_not_called()
        self.assertEqual((app.scan.having(BAD), app.scan.label), ([], "After FAT format"))
        self.assertEqual((app.volume.files, app.demo.formatted), ([], []))

    def test_language_switch_keeps_the_scan(self):
        app = self.app
        app.start_scan()
        self.wait()
        scan = app.scan
        app.map.mark([4, 2300])
        app.language_box.current(1)
        app.change_language()
        self.assertEqual(app.headline["text"][:19], "Uszkodzone sektory:")
        self.assertEqual((app.scan, app.map.marked), (scan, {4, 2300}))
        self.assertEqual((store.HISTORY / "language.txt").read_text("utf-8"), "pl")


if __name__ == "__main__":
    unittest.main()
