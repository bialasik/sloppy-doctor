import os
import subprocess
import sys
import unittest

from sloppydoctor.drive import DD720, HD144, DriveError, SectorError, WriteProtected

if sys.platform == "darwin":
    from sloppydoctor import macos

USB_FLOPPY = {"BusProtocol": "USB", "Internal": False, "WholeDisk": True, "TotalSize": 1474560}


@unittest.skipUnless(sys.platform == "darwin", "macOS only")
class MacDriveOnRamDiskTest(unittest.TestCase):
    """The real device path (open, read, write, sizes) checked on a RAM disk as big as a floppy."""

    def attach(self, sectors):
        out = subprocess.run(["hdiutil", "attach", "-nomount", f"ram://{sectors}"],
                             capture_output=True, text=True, check=True).stdout
        name = out.strip().removeprefix("/dev/")
        self.addCleanup(subprocess.run, ["hdiutil", "detach", "-force", name], capture_output=True)
        return name

    def test_read_and_write(self):
        name, data = self.attach(HD144.total), os.urandom(18 * 512)
        with macos.Drive(name, write=True) as drive:
            self.assertEqual(drive.geometry(), HD144)
            drive.check_writable()
            drive.write(2862, data)
            with self.assertRaises((SectorError, DriveError)):
                drive.read(HD144.total)
        with macos.Drive(name) as drive:
            self.assertEqual(drive.read(2862, 18), data)
            with self.assertRaises(DriveError):
                drive.write(0, bytes(512))

    def test_other_sizes(self):
        with macos.Drive(self.attach(DD720.total)) as drive:
            self.assertEqual(drive.geometry(), DD720)
            with self.assertRaises(SectorError) as caught:
                drive.format_disk(DD720)            # a RAM disk cannot be formatted
            self.assertEqual(caught.exception.code, 50)
        with macos.Drive(self.attach(4096)) as drive:
            self.assertIsNone(drive.geometry())

    def test_only_floppies_are_listed(self):
        self.assertTrue(macos.is_floppy(USB_FLOPPY))
        self.assertTrue(macos.is_floppy(USB_FLOPPY | {"TotalSize": 0}))
        for change in ({"TotalSize": 8_000_000_000}, {"Internal": True}, {"WholeDisk": False},
                       {"BusProtocol": "Disk Image"}):
            self.assertFalse(macos.is_floppy(USB_FLOPPY | change), change)
        info = macos._info(self.attach(HD144.total))
        self.assertTrue(macos.is_floppy(info | {"BusProtocol": "USB", "Internal": False}), info)
        self.assertEqual(macos.list_floppies(), [])

    def test_errors(self):
        with self.assertRaises(DriveError):
            macos.Drive("disk99")
        name = self.attach(HD144.total)
        drive = macos.Drive(name)
        self.addCleanup(drive.close)
        drive._writable = False
        with self.assertRaises(WriteProtected):
            drive.check_writable()

    @unittest.skipUnless(os.environ.get("CI"), "changes who may open disks, so only on a CI machine")
    def test_opening_through_authopen(self):
        name = self.attach(HD144.total)
        rule = subprocess.run(["sudo", "security", "authorizationdb", "write",
                               f"sys.openfile.readwrite./dev/r{name}", "allow"], capture_output=True)
        if rule.returncode:
            self.skipTest(f"cannot allow it without a password: {rule.stderr.decode().strip()}")
        file = macos._authorized_open(f"/dev/r{name}", os.O_RDWR)
        self.addCleanup(os.close, file)
        self.assertEqual(len(os.pread(file, 512, 0)), 512)


if __name__ == "__main__":
    unittest.main()
