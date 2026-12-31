import os
import sys
import tempfile
import unittest

from sloppydoctor import drive as d
from sloppydoctor import windows as w
from sloppydoctor.fat import Fat12, make_fat12, standard_boot


class GeometryTest(unittest.TestCase):
    def test_lba_chs_roundtrip(self):
        for geo in d.FORMATS:
            for lba in range(geo.total):
                self.assertEqual(geo.lba(*geo.chs(lba)), lba)
        self.assertEqual(d.HD144.total * 512, 1474560)
        self.assertEqual(d.DD720.total * 512, 737280)


class ErrorsTest(unittest.TestCase):
    def test_disconnected_drive_is_not_a_bad_sector(self):
        for code in (2, 6, 21, 55, 433, 1110, 1112):
            with self.assertRaises(d.DriveError):
                d.raise_for(code, 5)
        with self.assertRaises(d.SectorError):
            d.raise_for(23, 5)
        with self.assertRaises(d.WriteProtected):
            d.raise_for(19, 5)

    def test_ioctl_codes(self):
        def ctl(device, function, access):
            return device << 16 | access << 14 | function << 2
        self.assertEqual(w.IOCTL_DISK_GET_DRIVE_GEOMETRY, ctl(7, 0, 0))
        self.assertEqual(w.IOCTL_DISK_IS_WRITABLE, ctl(7, 9, 0))
        self.assertEqual(w.IOCTL_DISK_FORMAT_TRACKS, ctl(7, 6, 3))
        self.assertEqual(w.IOCTL_STORAGE_CHECK_VERIFY, ctl(0x2D, 0x200, 1))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WindowsDriveOnFileTest(unittest.TestCase):
    """The WinAPI path (unbuffered open, seek, read, write) checked on an ordinary file."""

    def setUp(self):
        fd, self.path = tempfile.mkstemp()
        os.write(fd, os.urandom(64 * 512))
        os.close(fd)

    def tearDown(self):
        os.remove(self.path)

    def test_read_write(self):
        with open(self.path, "rb") as f:
            original = f.read()
        with w.Drive("X:", write=True, path=self.path) as drv:
            self.assertEqual(drv.read(3, 18), original[3 * 512:21 * 512])
            drv.write(7, b"\xAB" * 1024)
            self.assertEqual(drv.read(7, 2), b"\xAB" * 1024)
            with self.assertRaises(d.SectorError):
                drv.read(63, 2)
        with open(self.path, "rb") as f:
            now = f.read()
        self.assertEqual(now, original[:7 * 512] + b"\xAB" * 1024 + original[9 * 512:])

    def test_drive_without_scsi_commands(self):
        """Internal drives on a floppy controller reject SCSI commands, just as a file does."""
        with open(self.path, "rb") as f:
            original = f.read()
        with w.Drive("X:", write=True, path=self.path) as drv:
            drv._direct = True
            with self.assertRaises(w.NoCommands):
                drv.scsi(bytes(6))
            drv._check_commands()
            self.assertFalse(drv.can_force)
            self.assertEqual(drv.read(3, 18), original[3 * 512:21 * 512])
            self.assertIsNone(drv.set_read_retries(0))
            self.assertFalse(drv.set_geometry(d.HD144))
            self.assertEqual(drv.largest_geometry(), d.HD144)

    def test_format_falls_back_to_the_525_inch_type(self):
        with w.Drive("X:", write=True, path=self.path) as drv:
            tried = []
            drv._try_ioctl = lambda code, data, out: (tried.append(data[0]), (0 if data[0] == 1 else 87, b""))[1]
            drv.format_track(d.HD120, 3)
            self.assertEqual(tried, [17, 1])
            with self.assertRaises(d.SectorError):
                drv.format_track(d.HD144, 3)
            self.assertEqual(tried, [17, 1, 2])

    def test_missing_drive(self):
        with self.assertRaises(d.DriveError):
            w.Drive("X:", path=self.path + ".missing")

    def test_only_floppies_are_listed(self):
        self.assertNotIn(os.environ.get("SystemDrive", "C:"), w.list_floppies())


class FatTest(unittest.TestCase):
    def setUp(self):
        self.files = {"A.TXT": b"abc" * 1000, "EMPTY.DAT": b"", "DIR\\B.BIN": bytes(range(256)) * 9,
                      "ŁÓDŹ.TXT": b"x"}

    def test_roundtrip_all_formats(self):
        for geo in d.FORMATS:
            vol = Fat12(make_fat12(geo, self.files), geo)
            found = {f.path: vol.read_file(f) for f in vol.files if not f.is_dir}
            self.assertEqual(found, self.files)
            self.assertFalse(any(f.broken_chain for f in vol.files))
            self.assertEqual(vol.label, "DEMO")

    def test_entry_packing(self):
        vol = Fat12(make_fat12(d.HD144, {}), d.HD144)
        for c in range(2, vol.cluster_count + 2):
            vol.set_entry(c, c * 7 & 0xFFF)
        for c in range(2, vol.cluster_count + 2):
            self.assertEqual(vol.entry(c), c * 7 & 0xFFF)

    def test_survives_lost_boot_and_first_fat(self):
        image = bytearray(make_fat12(d.HD144, self.files))
        image[:3 * 512] = bytes(3 * 512)
        vol = Fat12(image, d.HD144, {0, 1, 2})
        self.assertFalse(vol.boot_ok)
        self.assertEqual({f.path for f in vol.files if not f.is_dir}, set(self.files))

    def test_garbage_never_crashes(self):
        import random
        rng = random.Random(3)
        base = make_fat12(d.DD720, self.files)
        for _ in range(60):
            image = bytearray(base)
            for _ in range(200):
                image[rng.randrange(14 * 512)] = rng.randrange(256)
            image[:512] = standard_boot(d.DD720)
            vol = Fat12(image, d.DD720)
            for f in vol.files:
                vol.read_file(f)

    def test_long_names(self):
        image = bytearray(make_fat12(d.HD144, {"LONGNA~1.TXT": b"q"}))
        name = "Long name łódź.txt"
        short = b"LONGNA~1TXT"
        check = 0
        for b in short:
            check = ((check & 1) << 7 | check >> 1) + b & 0xFF
        text = (name + "\0").encode("utf-16-le").ljust(52, b"\xff")
        entries = []
        for n in (2, 1):
            part = text[(n - 1) * 26:n * 26]
            entries.append(bytes([n | (0x40 if n == 2 else 0)]) + part[:10] + b"\x0f\0" +
                           bytes([check]) + part[10:22] + b"\0\0" + part[22:26])
        root = 19 * 512
        old = bytes(image[root + 32:root + 64])
        image[root + 32:root + 128] = b"".join(entries) + old
        vol = Fat12(image, d.HD144)
        self.assertEqual([f.path for f in vol.files], [name])


if __name__ == "__main__":
    unittest.main()
