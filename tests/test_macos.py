import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from sloppydoctor.drive import DD720, HD144, SECTOR, AccessDenied, DriveError, SectorError, WriteProtected
from sloppydoctor.engine import (BAD, OK, DiskChanged, Options, Scan, check_same_disk, format_pool, low_format, renew,
                                 repair, scan_disk, verify_sectors)
from tests.disks import make_fat12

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
        self.assertNotIn(self.attach(HD144.total), macos.list_floppies())

    def test_errors(self):
        with self.assertRaises(DriveError):
            macos.Drive("disk99")
        name = self.attach(HD144.total)
        drive = macos.Drive(name)
        self.addCleanup(drive.close)
        drive._writable = False
        with self.assertRaises(WriteProtected):
            drive.check_writable()

    def test_format_and_repair_of_single_sectors(self):
        with macos.Drive(self.attach(HD144.total), write=True) as drive:
            drive.write(500, os.urandom(18 * SECTOR))
            fresh = low_format(drive, Scan(HD144))
            self.assertEqual((set(fresh.status), set(fresh.data)), ({OK}, {0}))
            format_pool(drive, fresh, range(HD144.total))
            scan = scan_disk(drive, HD144)
            self.assertEqual(scan.volume().files, [])
            scan.status[34] = BAD
            report = repair(drive, scan, Options(allow_format=False, only=frozenset([34, 100])))
            self.assertEqual(report.rewritten, [34, 100])
            self.assertEqual(set(verify_sectors(drive, scan, report, [34, 100]).status), {OK})

    def test_repair_of_a_disk_that_the_system_has_mounted(self):
        """macOS writes to every disk that it mounts, which must not look like another disk."""
        name, files = self.attach(HD144.total), {"A.DAT": os.urandom(30_000), "DIR\\B.DAT": os.urandom(5_000)}
        image, changed = make_fat12(HD144, files), 0
        with macos.Drive(name, write=True) as drive:
            for lba in range(0, HD144.total, 18):
                drive.write(lba, image[lba * SECTOR:(lba + 18) * SECTOR])
            scan = scan_disk(drive, HD144)
        for lba in (40, 2000, 41):                      # closing the drive has mounted the disk
            with macos.Drive(name, write=True) as drive:
                if check_same_disk(drive, scan):
                    changed += 1
                    with self.assertRaises(DiskChanged):
                        repair(drive, scan, Options())
                options = Options(allow_format=False, only=frozenset([lba]))
                copy = renew(drive, scan, options) or scan
                report = repair(drive, copy, options)
                self.assertEqual(report.rewritten, [lba])
                scan = verify_sectors(drive, copy, report, [lba])
            volume = scan.volume()
            self.assertEqual({f.path: volume.read_file(f) for f in volume.files
                              if not f.is_dir and f.path[0] != "."}, files)
        self.assertGreater(changed, 0)

    def owner(self, returncode=0, stderr="", **changes):
        """The loop that gives disks to the user, but run without root; it only logs its commands."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.log, self.asked, owner = Path(folder.name) / "log", 0, macos._Owner()
        self.log.touch()

        def run(script):
            self.asked += 1
            if returncode:
                return subprocess.CompletedProcess([], returncode, "", stderr)
            for old, new in ({"/usr/sbin/chown": f"echo >> '{self.log}'"} | changes).items():
                self.assertIn(old, script)
                script = script.replace(old, new)
            return subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, timeout=20)
        patch = mock.patch.object(macos, "_as_admin", run)
        patch.start()
        self.addCleanup(patch.stop)
        return owner

    def logged(self, lines):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and len(self.log.read_text().splitlines()) < lines:
            time.sleep(0.05)
        return self.log.read_text().splitlines()

    def test_password_is_needed_once(self):
        first, second, user = self.attach(HD144.total), self.attach(DD720.total), os.getuid()
        owner = self.owner(USB="Disk Image")
        for name in (first, second, first):
            self.assertTrue(owner.take(name))
        given = [f"{user} /dev/{name} /dev/r{name}" for name in (first, second, first)]
        self.assertEqual((self.logged(3), self.asked), (given, 1))
        os.close(owner.pipe)                    # the program has ended
        back = " ".join(line.removeprefix(f"{user} ") for line in given)
        self.assertEqual(self.logged(4)[3:], [f"root {back}"])

    def test_only_floppies_are_given_away(self):
        """Any program of the same user can write to the pipe."""
        name, large = self.attach(HD144.total), self.attach(4096)
        owner = self.owner()                    # a RAM disk is not a USB disk
        self.assertTrue(owner.start())
        os.write(owner.pipe, f"{name}\ndisk0\ndisk0s1\n../disk0\n$(id)\n;id\n\n".encode())
        os.close(owner.pipe)
        self.assertEqual(self.logged(1), ["root"])
        owner = self.owner(USB="Disk Image")
        self.assertTrue(owner.start())
        os.write(owner.pipe, f"disk0\n{large}\n".encode())
        os.close(owner.pipe)
        self.assertEqual(self.logged(1), ["root"])

    def test_refused_password(self):
        with self.assertRaises(AccessDenied):
            self.owner(1, "execution error: User canceled. (-128)").take("disk99")
        owner = self.owner(1, "execution error: something else (-1)")
        self.assertFalse(owner.take("disk99"))  # authopen takes over, and this is not tried again
        self.assertFalse(owner.take("disk99"))
        self.assertEqual(self.asked, 1)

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
