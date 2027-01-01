"""Checks the drive access of Windows 95 (vwin32.c) against a pretended BIOS and MS-DOS: every operation
must end the same as on a plain simulated disk. The engine itself is tested in ../tests.
Needs build/win9x/sdtest.exe: python win9x/build.py --test"""
import random
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from sloppydoctor import engine, store  # noqa: E402
from sloppydoctor.drive import DD720, HD120, HD144, SECTOR  # noqa: E402
from tests.disks import SimDrive, make_fat12  # noqa: E402

EXE = HERE.parent / "build" / "win9x" / "sdtest.exe"
LETTER = {"data": "d", "weak": "w", "header": "h", "soft": "s", "dead": "x"}
BIOS = ["bios", "win98", "usb", "ext", "silent42", "no42", "limit8", "limit1"]


def make_disk(geo, fill: float = 0.6, seed: int = 1) -> bytes:
    rng = random.Random(seed)
    room = int(geo.total * SECTOR * fill)
    files = {"README.TXT": b"hello " * 300, "DIR\\ONE.BIN": rng.randbytes(20_000),
             "DIR\\TWO.BIN": rng.randbytes(3_000), "BIG.BIN": rng.randbytes(room), "EMPTY.TXT": b"",
             "LAST.BIN": rng.randbytes(9_000)}
    return make_fat12(geo, files)


def run_c(folder: Path, mode: str, image: bytes, geo, faults, *operation) -> dict:
    path = folder / mode
    (folder / f"{mode}.in").write_bytes(image)
    (folder / f"{mode}.faults").write_text(
        "".join(f"{lba} {LETTER[kind]} {round(chance * 100)}\n" for lba, (kind, chance) in faults.items()))
    subprocess.run([EXE, mode, f"{path}.in", f"{path}.faults", str(geo.spt), path, *map(str, operation)],
                   check=True, timeout=60)
    out = dict(line.partition(" ")[::2] for line in Path(f"{path}.txt").read_text("latin-1").splitlines())
    for suffix in ("disk", "scan"):
        file = Path(f"{path}.{suffix}")
        out[f"{suffix}.data"] = file.read_bytes() if file.exists() else None
    return out


class Check(unittest.TestCase):
    maxDiff = 2000

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def compare(self, image, geo, faults, *operation, modes=BIOS) -> dict:
        """Runs the operation in all modes at once. Returns the result of the plain simulator."""
        with ThreadPoolExecutor(8) as pool:
            jobs = {m: pool.submit(run_c, self.folder, m, image, geo, faults, *operation) for m in ["sim", *modes]}
        results = {m: job.result() for m, job in jobs.items()}
        plain = results.pop("sim")
        self.assertNotIn("fatal", plain)
        for mode, result in results.items():
            self.assertEqual(result["state"], "0 0 0", f"{mode}: locks, disk type, refused calls")
            for key in ("found", "scan.status", "after.status", "scan.data", "disk.data"):
                if key == "found" and "nothing" in plain:
                    continue        # an unformatted disk: only the type of the drive is known
                self.assertEqual(result.get(key), plain.get(key), (mode, operation, key))
        return plain

    def test_scan(self):
        for geo in (HD144, DD720, HD120):
            image, spt = make_disk(geo), geo.spt
            dead = {i: ("dead", 0.0) for i in range(30 * spt, 34 * spt)} | {
                i: ("dead", 0.0) for i in range(50 * spt, 51 * spt - 3)}
            faults = {5: ("data", 0.0), 100: ("header", 0.0), 101: ("dead", 0.0), 700: ("soft", 0.0),
                      geo.total - 1: ("data", 0.0), **dead}
            for passes in (1, 3):
                result = self.compare(image, geo, faults, "scan", passes)
                self.assertEqual(result["found"], str(spt))
                self.assertEqual({i for i, s in enumerate(result["scan.status"]) if s != "1"}, set(faults))

    def test_repair(self):
        image = make_disk(HD144)
        big = next(f for f in engine.Fat12(image, HD144).files if f.path == "BIG.BIN").lbas
        faults = {0: ("data", 0.0), 3: ("data", 0.0), 12: ("data", 0.0), 2500: ("data", 0.0),
                  2600: ("header", 0.0), 2700: ("dead", 0.0), big[40]: ("dead", 0.0), 2650: ("soft", 0.0),
                  big[300]: ("header", 0.0), big[301]: ("data", 0.0), big[900]: ("data", 0.0)}
        for flags in ((1, 1, 0, 0), (1, 1, 1, 1), (1, 0, 1, 0), (1, 0, 0, 1)):
            for only in ((), (2500, 2600, 2700, big[40], big[900])):
                for modes, damage in (([m for m in BIOS if m != "win98"], faults),
                                      (["win98"], {i: f for i, f in faults.items() if i})):
                    result = self.compare(image, HD144, damage, "repair", *flags, 0, 0, *only, modes=modes)
                    self.assertEqual(result["after.status"][2500], "1")

    def test_damaged_first_sector(self):
        """Windows 98 then refuses the whole disk. It must not pass for a blank one and lose its tracks."""
        image, faults = make_disk(HD144), {0: ("data", 0.0), 2600: ("data", 0.0)}
        for operation in (("repair", 1, 1, 1, 1, 0, 0), ("repair", 1, 1, 0, 0, 6, 0, 0), ("force", 1, 0),
                          ("force", 1, 2600)):
            result = run_c(self.folder, "win98", image, HD144, faults, *operation)
            self.assertIn("nothing", result)
            self.assertIn("refuse to read the rest", result["fatal"])
            self.assertEqual((result["state"], result["disk.data"]), ("0 0 0", image))
        result = run_c(self.folder, "win98", image, HD144, faults, "low", 0)        # formatting brings it back
        self.assertEqual((result["state"], result["after.status"]), ("0 0 0", "1" * HD144.total))

    def test_force(self):
        faults = {2600: ("soft", 0.0), 2700: ("dead", 0.0), 1000: ("soft", 0.0), 1001: ("header", 0.0)}
        for contrast in (0, 1):
            result = self.compare(make_disk(HD144), HD144, faults, "repair", 1, 1, 0, 0, 6, contrast)
            self.assertEqual((result["revived"], result["defects"]), ("1000 1001 2600", "2700"))

    def test_force_without_a_scan(self):
        faults = {2600: ("soft", 0.0), 2700: ("dead", 0.0), 2601: ("header", 0.0), 1000: ("soft", 0.0)}
        for allow_format, defects in ((1, "2700"), (0, "2601 2700")):
            result = self.compare(make_disk(HD144), HD144, faults, "force", allow_format, 2600, 2700)
            self.assertEqual(result["defects"], defects)
            self.assertEqual({i // 18 for i, s in enumerate(result["after.status"]) if s != "0"} - {0, 1},
                             {2600 // 18, 2700 // 18} | {i // 18 for i in self.folders(HD144)})

    def folders(self, geo) -> list[int]:
        return [i for f in engine.Fat12(make_disk(geo), geo).files if f.is_dir for i in f.lbas]

    def test_format_within_a_selection(self):
        for geo in (HD144, DD720, HD120):
            for left_out in ((), ((1, 40),), ((1, 600), (900, 1000)), ((20, 30), (700, geo.total - 1))):
                self.compare(make_disk(geo), geo, {geo.total - 5: ("dead", 0.0)}, "pool", 0x12345678,
                             *(f"{a}-{b}" for a, b in left_out), modes=["bios", "usb"])

    def test_format_from_scratch(self):
        for geo in (HD144, DD720):
            image = random.Random(3).randbytes(geo.total * SECTOR)
            faults = {i: ("header", 0.0) for i in range(geo.total)} | {900: ("dead", 0.0)}
            for refresh in (0, 5):
                result = self.compare(image, geo, faults, "low", refresh)
                self.assertEqual(result["after.status"], "1" * 900 + "3" + "1" * (geo.total - 901))
                self.assertEqual(result["disk.data"][:900 * SECTOR], (b"\0" if refresh else b"\xF6") * (900 * SECTOR))

    def test_format_an_empty_track(self):
        """Free space on a disk formatted by MS-DOS is full of F6, the same as a track after formatting."""
        image = bytearray(make_disk(HD144, 0.1))
        image[2000 * SECTOR:] = b"\xF6" * (880 * SECTOR)
        faults = {2601: ("header", 0.0), 2710: ("header", 0.0), 2711: ("dead", 0.0)}
        result = self.compare(bytes(image), HD144, faults, "repair", 1, 1, 0, 0, 0, 0)
        self.assertEqual([i for i, s in enumerate(result["after.status"]) if s != "1"], [2711])

    def test_image(self):
        other = make_disk(HD144, 0.3, 9)
        (self.folder / "other").write_bytes(other)
        faults = {77: ("header", 0.0), 78: ("data", 0.0)}
        result = self.compare(make_disk(HD144), HD144, faults, "image", self.folder / "other", 1)
        self.assertEqual((result["failed"], result["disk.data"] == other), ("0", True))

    def test_problems_with_the_drive(self):
        image = make_disk(HD144)
        for mode, text in (("nodisk", "There is no disk"), ("busy", "Another program")):
            c = run_c(self.folder, mode, image, HD144, {5: ("data", 0.0)}, "repair", 1, 1, 0, 0, 0, 0)
            self.assertIn(text, c["fatal"])
            self.assertEqual(c["state"], "0 0 0")
            self.assertIn(c["disk.data"], (None, image))

    def test_history(self):
        """Saved scans move freely between this version and the one for current systems."""
        image = make_disk(HD144)
        big = next(f for f in engine.Fat12(image, HD144).files if f.path == "BIG.BIN").lbas
        faults = {big[7]: ("dead", 0.0), 2800: ("data", 0.0)}
        past, files, theirs = (self.folder / name for name in ("past", "files", "theirs"))
        for folder in (past, files, theirs):
            folder.mkdir()
        drive = SimDrive(image, HD144, faults)
        engine.detect_format(drive)
        scan = engine.scan_disk(drive, HD144, 3)
        scan.source = "ąę \"x\".img"
        store.save(scan, past)
        scan.source = "ж ł.img"             # no Windows code page has both letters
        store.save(scan, past)
        result = run_c(self.folder, "sim", image, HD144, faults, "store", past, files)
        self.assertTrue(result["saved"].startswith("1 "))
        self.assertEqual(len(store.history(past)), 3)
        raw = Path(f"{self.folder / 'sim'}.txt").read_bytes()
        self.assertEqual(raw.count(b"|1\r\n") + raw.count(b"|1\n"), 3, raw[-3000:])
        mine = store.load(past / f"{result['saved'][2:]}.json")
        self.assertEqual((mine.label, mine.source, mine.data), ("Scan", "Simulation", scan.data))
        self.assertEqual("".join(map(str, mine.status)), result["scan.status"])
        self.assertEqual((mine.status, mine.tries, mine.errors), (scan.status, scan.tries, scan.errors))
        self.assertEqual(result["extracted"], "6 1")
        store.extract(scan, theirs)
        for path in theirs.rglob("*.*"):
            if not path.name.startswith("INCOMPLETE"):
                self.assertEqual((files / path.relative_to(theirs)).read_bytes(), path.read_bytes(), path)
        self.assertIn("BIG.BIN: unreadable sectors: 1", (files / "INCOMPLETE_FILES.txt").read_text())


if __name__ == "__main__":
    unittest.main()
