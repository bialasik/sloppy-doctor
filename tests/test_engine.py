import random
import tempfile
import unittest
from pathlib import Path

from sloppydoctor import store
from sloppydoctor.drive import DD720, HD120, HD144, SECTOR, DriveError, SectorError, WriteProtected
from sloppydoctor.engine import (BAD, OK, UNREAD, WEAK, DiskChanged, Fat12, Options, Scan, blank_scan, check_same_disk,
                                 compare, detect_format, format_pool, low_format, make_plan, renew, repair, rescue,
                                 scan_disk, verify, verify_format, verify_sectors, write_image)
from tests.disks import SimDrive, make_fat12, mount_on_mac

RNG = random.Random(7)
FILES = {f"FILE{i}.DAT": RNG.randbytes(9000 + 700 * i) for i in range(6)}
FILES["DIR\\NOTES.TXT"] = RNG.randbytes(5000)
IMAGE = make_fat12(HD144, FILES)
VOL = Fat12(IMAGE, HD144)
BY_NAME = {f.path: f for f in VOL.files}
FREE = 2000


def sim(faults=None, image=IMAGE, geo=HD144, **kw):
    return SimDrive(image, geo, faults, **kw)


def contents(scan):
    vol = scan.volume()
    return {f.path: vol.read_file(f) for f in vol.files if not f.is_dir}


def cycle(drive, **options):
    before = scan_disk(drive, drive.geo)
    report = repair(drive, before, Options(**options))
    after = verify(drive, before, report)
    return before, report, after


class ScanTest(unittest.TestCase):
    def test_clean_disk(self):
        scan = scan_disk(sim(), HD144)
        self.assertEqual(set(scan.status), {OK})
        self.assertEqual(bytes(scan.data), IMAGE)

    def test_finds_exactly_the_bad_sectors(self):
        scan = scan_disk(sim({5: ("data", 0), 700: ("header", 0), 2879: ("dead", 0)}), HD144)
        self.assertEqual(scan.having(BAD), [5, 700, 2879])
        self.assertEqual(scan.having(WEAK), [])

    def test_flaky_sectors_are_reported(self):
        faults = {i: ("weak", 0.5) for i in range(40, 2800, 97)}
        quick = scan_disk(sim(faults), HD144, retries=8)
        thorough = scan_disk(sim(faults), HD144, retries=8, passes=3)
        self.assertLessEqual(set(quick.having(WEAK, BAD)), set(faults))
        self.assertLessEqual(set(thorough.having(WEAK, BAD)), set(faults))
        self.assertGreater(len(thorough.having(WEAK)), len(faults) * 0.6)
        self.assertGreater(len(thorough.having(WEAK)), len(quick.having(WEAK)))

    def test_unreadable_disk_does_not_take_hours(self):
        drive = sim({i: ("header", 0) for i in range(36, HD144.total)})
        scan = scan_disk(drive, HD144)
        self.assertEqual(scan.having(BAD), list(range(36, HD144.total)))
        self.assertLess(drive.now() / 1.2, 160 * 4)
        # a readable part behind a dead area must not get lost
        faults = {i: ("header", 0) for i in range(36, 1000) if i % 18 != 1}
        scan = scan_disk(sim(faults), HD144)
        self.assertEqual(scan.having(BAD), sorted(faults))

    def test_cancel_and_unplug(self):
        calls = iter(range(10 ** 6))
        scan = scan_disk(sim(), HD144, cancel=lambda: next(calls) > 20)
        self.assertIn(UNREAD, scan.status)
        with self.assertRaises(DriveError):
            repair(sim(), scan, Options())
        drive = sim()
        drive.unplug_after = 30
        with self.assertRaises(DriveError):
            scan_disk(drive, HD144)

    def test_rescue_recovers_original_data_without_writing(self):
        lba = BY_NAME["FILE2.DAT"].lbas[3]
        drive = sim({lba: ("data", 0.12)}, seed=5)
        scan = scan_disk(drive, HD144, retries=1)
        self.assertEqual(scan.having(BAD), [lba])
        self.assertEqual(rescue(drive, scan, passes=60), 1)
        self.assertEqual(bytes(scan.data), IMAGE)
        self.assertEqual(scan.status[lba], WEAK)
        self.assertEqual(drive.writes, [])


class RepairTest(unittest.TestCase):
    def test_weak_free_and_fat_sectors_are_fully_repaired(self):
        weak = BY_NAME["FILE1.DAT"].lbas[0]
        drive = sim({weak: ("weak", 0.4), FREE: ("data", 0), 3: ("data", 0)}, seed=2)
        before, report, after = cycle(drive)
        self.assertIn(BAD, before.status)
        self.assertEqual(set(after.status), {OK})
        self.assertEqual(bytes(after.data), IMAGE)
        self.assertEqual(after.lost, set())
        diff = compare(before, after)
        self.assertEqual(set(diff.changes.values()), {"fixed"})
        self.assertTrue(all(row[3] == "unchanged" for row in diff.files))

    def test_header_damage_needs_format_and_keeps_track_data(self):
        track = FREE // 18
        drive = sim({FREE: ("header", 0)})
        before, report, after = cycle(drive, allow_format=False)
        self.assertEqual(report.defects, [FREE])
        self.assertEqual(drive.formatted, [])
        drive = sim({FREE: ("header", 0)})
        before, report, after = cycle(drive)
        self.assertEqual(drive.formatted, [track])
        self.assertEqual(report.formatted, [FREE])
        self.assertEqual(bytes(after.data), IMAGE)

    def test_lost_data_is_left_alone_by_default(self):
        info = BY_NAME["FILE3.DAT"]
        drive = sim({info.lbas[4]: ("data", 0), info.lbas[5]: ("header", 0)})
        before, report, after = cycle(drive)
        self.assertEqual(report.skipped, info.lbas[4:6])
        self.assertEqual(drive.writes, [])
        self.assertEqual(drive.formatted, [])
        self.assertEqual(after.having(BAD), info.lbas[4:6])

    def test_track_with_unrecovered_data_is_not_formatted(self):
        last_file_lba = max(i for f in VOL.files for i in f.lbas)
        free_same_track = last_file_lba + 1
        self.assertEqual(free_same_track // 18, last_file_lba // 18)
        drive = sim({last_file_lba: ("data", 0), free_same_track: ("header", 0)})
        _, report, after = cycle(drive)
        self.assertEqual(drive.formatted, [])
        self.assertIn("was not formatted", " ".join(report.notes))
        self.assertEqual(report.skipped, [last_file_lba])

    def test_overwriting_lost_data_is_reported_as_lost(self):
        info = BY_NAME["FILE3.DAT"]
        lba = info.lbas[4]
        drive = sim({lba: ("header", 0)})
        before, report, after = cycle(drive, overwrite_lost=True)
        self.assertEqual(set(after.status), {OK})
        self.assertEqual(after.lost, {lba})
        diff = compare(before, after)
        self.assertEqual(diff.changes[lba], "lost")
        row = next(r for r in diff.files if r[0] == info.path)
        self.assertEqual(row[3], "incomplete")
        expected = bytearray(IMAGE)
        expected[lba * SECTOR:(lba + 1) * SECTOR] = bytes(SECTOR)
        self.assertEqual(bytes(after.data), bytes(expected))

    def test_zeros_on_a_worn_sector_never_pass_for_contents(self):
        """The sector fails the check after the repair, but the final scan may manage to read it."""
        lba, read = BY_NAME["FILE3.DAT"].lbas[4], 0
        for seed in range(20):
            for options in (Options(overwrite_lost=True), Options(force=1)):
                drive = sim({lba: ("dead", 0.5)}, seed=seed)
                before = scan_disk(drive, HD144)
                before.status[lba] = BAD
                report = repair(drive, before, options)
                after = verify(drive, before, report)
                read += after.status[lba] != BAD
                self.assertEqual(lba in after.lost, after.status[lba] != BAD)
        self.assertGreater(read, 10)

    def test_lost_directory_sector_does_not_hide_other_files(self):
        many = {f"F{i:02}.TXT": b"%d" % i for i in range(40)}
        drive = sim({20: ("data", 0)}, image=make_fat12(HD144, many))
        _, _, after = cycle(drive, overwrite_lost=True)
        self.assertEqual(len(contents(after)), 40 - 16)

    def test_both_fat_copies_lost_are_never_overwritten(self):
        drive = sim({2: ("data", 0), 11: ("data", 0)})
        _, report, _ = cycle(drive, overwrite_lost=True)
        self.assertEqual(report.skipped, [2, 11])
        self.assertEqual(drive.writes, [])

    def test_boot_sector_is_rebuilt(self):
        drive = sim({0: ("data", 0)})
        _, _, after = cycle(drive)
        self.assertEqual(contents(after), FILES)

    def test_dead_sectors_are_retired_and_files_moved(self):
        for geo in (HD144, DD720):
            image = make_fat12(geo, FILES)
            by_name = {f.path: f for f in Fat12(image, geo).files}
            first = by_name["FILE0.DAT"].lbas[0]
            mid = by_name["FILE4.DAT"].lbas[6:9]
            sub = by_name["DIR\\NOTES.TXT"].lbas[0]
            free = geo.total - 40
            # chance=0.3: a read succeeds in the end, but the surface cannot be repaired
            drive = sim({**{i: ("dead", 0.3) for i in (first, *mid, sub)}, free: ("dead", 0)},
                        image=image, geo=geo, seed=11)
            before = scan_disk(drive, geo, retries=40)
            for i in (first, *mid, sub):
                drive.faults[i] = ("dead", 0)
            report = repair(drive, before, Options(mark_bad=True))
            after = verify(drive, before, report)
            self.assertEqual(contents(after), FILES)
            self.assertEqual(after.lost, set())
            vol = after.volume()
            self.assertFalse(vol.fat_mismatch)
            self.assertTrue(all(vol.is_retired(i) for i in after.having(BAD)))
            self.assertFalse(any(after.status[i] == BAD for f in vol.files for i in f.lbas))
            diff = compare(before, after)
            retired = {i for i, kind in diff.changes.items() if kind == "retired"}
            self.assertEqual(retired, set(report.retired))
            self.assertLessEqual({first, *mid, sub, free}, retired)
            # a second repair has nothing left to do
            drive.writes.clear()
            repair(drive, after, Options())
            self.assertEqual(drive.writes, [])

    def test_driver_wiping_whole_disk_is_detected_and_undone(self):
        drive = sim({FREE: ("header", 0), 1000: ("header", 0)})
        drive.format_wipes_all = True
        _, report, after = cycle(drive)
        self.assertEqual(bytes(after.data), IMAGE)
        self.assertEqual(set(after.status), {OK})
        self.assertIn("also erases others", " ".join(report.notes))
        self.assertEqual(len(drive.formatted), 1)

    def test_only_selected_sectors_are_written(self):
        info = BY_NAME["FILE3.DAT"]
        faults = {FREE: ("data", 0), FREE + 1: ("data", 0), 2500: ("header", 0),
                  info.lbas[0]: ("data", 0)}

        def run(only, **kw):
            drive = sim(faults)
            before = scan_disk(drive, HD144)
            options = Options(allow_format=False, mark_bad=False, only=frozenset(only), **kw)
            report = repair(drive, before, options)
            reads = drive.now()
            after = verify_sectors(drive, before, report, only)
            self.assertLess(drive.now() - reads, 30)
            self.assertTrue(after.complete)
            self.assertEqual(drive.formatted, [])
            self.assertLessEqual(set(drive.writes), set(only))
            # the quick check must agree with an independent full scan
            full = verify(drive, before, report)
            self.assertEqual((after.status, after.data, after.lost),
                             (full.status, full.data, full.lost))
            return report, after
        report, after = run([FREE])
        self.assertEqual((report.rewritten, report.skipped), ([FREE], []))
        self.assertEqual(after.having(BAD), sorted(set(faults) - {FREE}))
        report, _ = run([2500])
        self.assertEqual(report.defects, [2500])
        report, _ = run([info.lbas[0]])
        self.assertEqual(report.skipped, [info.lbas[0]])
        report, after = run([info.lbas[0]], overwrite_lost=True)
        self.assertEqual(after.lost, {info.lbas[0]})

    def test_selected_good_sectors_are_refreshed(self):
        """Only when picked by hand: a repair of the whole disk leaves good sectors alone."""
        lba = BY_NAME["FILE3.DAT"].lbas[0]
        drive = sim()
        _, report, _ = cycle(drive)
        self.assertEqual((report.rewritten, drive.writes), ([], []))
        before = scan_disk(drive, HD144)
        report = repair(drive, before, Options(allow_format=False, only=frozenset([0, lba, FREE])))
        self.assertEqual((report.rewritten, drive.writes), ([0, lba, FREE], [0, lba, FREE]))
        self.assertEqual(bytes(drive.image), IMAGE)

    def test_selected_sector_can_be_retired_without_format(self):
        lba = BY_NAME["FILE4.DAT"].lbas[0]
        drive = sim({lba: ("dead", 0.4), FREE: ("data", 0)}, seed=3)
        before = scan_disk(drive, HD144, retries=30, passes=4)
        self.assertEqual(before.status[lba], WEAK)
        drive.faults[lba] = ("dead", 0)
        report = repair(drive, before, Options(allow_format=False, mark_bad=True,
                                               only=frozenset([lba])))
        after = verify_sectors(drive, before, report, [lba])
        self.assertEqual(contents(after), FILES)
        self.assertTrue(after.volume().is_retired(lba))
        self.assertEqual(after.status[FREE], BAD)
        self.assertEqual(bytes(after.data), bytes(verify(drive, before, report).data))

    def test_force_revives_soft_sectors(self):
        info = BY_NAME["FILE3.DAT"]
        soft, lost, dead = FREE, info.lbas[4], 2500
        faults = {soft: ("soft", 0), lost: ("soft", 0), dead: ("dead", 0)}
        drive = sim(faults)
        _, report, _ = cycle(drive, overwrite_lost=True)
        self.assertEqual(report.defects, sorted(faults))        # an ordinary repair is not enough
        drive = sim(faults)
        before = scan_disk(drive, HD144)
        report = repair(drive, before, Options(force=8))
        after = verify_sectors(drive, before, report, faults)
        self.assertEqual(report.revived, sorted([soft, lost]))
        self.assertEqual(report.defects, [dead])
        self.assertEqual(after.having(BAD, WEAK), [dead])
        self.assertEqual(after.lost, {lost})
        self.assertEqual(report.retired, [])
        # neighbors on the bombarded tracks got their contents back
        expected = bytearray(IMAGE)
        for i in (lost, dead):
            expected[i * SECTOR:(i + 1) * SECTOR] = bytes(SECTOR)
        self.assertEqual(bytes(after.data), bytes(expected))
        self.assertEqual({i // 18 for i in drive.writes}, {i // 18 for i in faults})

    def test_force_contrast_patterns(self):
        for contrast, count in ((True, 4), (False, 8)):
            drive = sim({FREE: ("soft", 0)})
            before = scan_disk(drive, HD144)
            fills, write = [], drive.write
            drive.write = lambda lba, data: (fills.append(bytes(data[:3])), write(lba, data))
            report = repair(drive, before, Options(force=8, contrast=contrast))
            self.assertEqual(report.revived, [FREE])
            self.assertEqual(bytes(drive.image), IMAGE)
            tests = fills[:-1]                  # the last write restores the real contents
            self.assertEqual(len(set(tests)), count)
            self.assertEqual([f[0] for f in tests[:4]], [0xAA, 0x00, 0x55, 0xFF])
            self.assertTrue(all(a != b for a, b in zip(tests[:24], tests[1:24])))

    def test_force_restores_content_when_stopped(self):
        for limit in (3, 30, 90):
            drive = sim({FREE: ("dead", 0), FREE + 1: ("soft", 0)})
            before = scan_disk(drive, HD144)
            stop = lambda: len(drive.writes) > limit * 18
            report = repair(drive, before, Options(force=50, only=frozenset([FREE])), cancel=stop)
            self.assertTrue(report.cancelled)
            self.assertEqual(bytes(drive.image), IMAGE)

    def test_force_with_unsupported_or_greedy_format(self):
        drive = sim({FREE: ("soft", 0)})
        drive.format_supported = False
        _, report, after = cycle(drive, force=8)
        self.assertEqual((report.revived, bytes(after.data)), ([FREE], IMAGE))
        drive = sim({FREE: ("soft", 0)})
        drive.format_wipes_all = True
        _, report, after = cycle(drive, force=8)
        self.assertEqual((report.revived, bytes(after.data)), ([FREE], IMAGE))
        self.assertEqual(len(drive.formatted), 1)

    def test_marginal_surface_is_not_declared_fixed(self):
        fooled = 0
        for seed in range(40):
            drive = sim({FREE: ("dead", 0.3)}, seed=seed)
            before = scan_disk(drive, HD144, passes=3)
            before.status[FREE] = BAD
            fooled += not repair(drive, before, Options()).defects
        self.assertLess(fooled, 10)

    def test_format_not_supported(self):
        drive = sim({FREE: ("header", 0)})
        drive.format_supported = False
        _, report, after = cycle(drive, mark_bad=True)
        self.assertEqual(report.defects, [FREE])
        self.assertTrue(after.volume().is_retired(FREE))
        self.assertEqual(contents(after), FILES)

    def test_other_disk_is_refused(self):
        before = scan_disk(sim({FREE: ("data", 0)}), HD144)
        other = sim(image=make_fat12(HD144, {"OTHER.TXT": b"zzz"}))
        with self.assertRaises(DiskChanged):
            repair(other, before, Options())
        self.assertEqual(other.writes, [])
        check_same_disk(sim(), before)

    def test_write_protection(self):
        drive = sim({FREE: ("data", 0)}, write_protected=True)
        with self.assertRaises(WriteProtected):
            repair(drive, scan_disk(drive, HD144), Options())

    def test_unplug_during_repair_points_to_backup(self):
        messages = []
        for after in range(1, 60):
            drive = sim({FREE: ("header", 0)})
            before = scan_disk(drive, HD144)
            drive.unplug_after = after
            try:
                repair(drive, before, Options())
            except DriveError as e:
                messages.append(str(e))
        self.assertTrue(any("Write IMG" in m for m in messages))

    def test_random_damage_never_corrupts_silently(self):
        for seed in range(25):
            rng = random.Random(seed)
            faults = {rng.randrange(HD144.total): (rng.choice(["data", "weak", "header", "dead"]),
                                                   rng.choice([0, 0, 0.5])) for _ in range(30)}
            drive = sim(faults, seed=seed)
            before, report, after = cycle(drive, overwrite_lost=bool(seed % 2))
            vol = after.volume()
            if vol is None:
                continue
            for info in vol.files:
                if info.is_dir or info.path not in FILES:
                    continue
                damaged = info.broken_chain or any(
                    after.status[i] == BAD or i in after.lost for i in info.lbas)
                if not damaged:
                    self.assertEqual(vol.read_file(info), FILES[info.path], (seed, info.path))


class RenewTest(unittest.TestCase):
    """The system changes a disk between the scan and the repair, or there was no scan at all."""

    def test_mounting_does_not_make_it_another_disk(self):
        for geo in (HD144, DD720):
            image = make_fat12(geo, FILES)
            drive = sim({3: ("header", 0), geo.total - 9: ("data", 0)}, image, geo)
            scan = scan_disk(drive, geo)
            self.assertFalse(check_same_disk(drive, scan))
            self.assertIsNone(renew(drive, scan, Options()))
            for number in range(1, 5):
                mount_on_mac(drive.image, geo, number)
                truth = bytes(drive.image)
                self.assertTrue(check_same_disk(drive, scan))
                with self.assertRaises(DiskChanged):        # an old copy would undo the changes
                    repair(drive, scan, Options())
                self.assertEqual(drive.writes, [])
                copy = renew(drive, scan, Options())
                self.assertEqual((copy.label, copy.having(BAD)), ("Updated scan", scan.having(BAD)))
                self.assertEqual(copy.volume().files[-1].path, f".fseventsd\\{number:08}")
                if number % 2:
                    scan = copy                             # both after one mount and after two
            report = repair(drive, copy, Options())
            self.assertEqual((report.formatted, bytes(drive.image)), ([3], truth))
            self.assertEqual(contents(verify(drive, copy, report)) | FILES, contents(copy))

    def test_unreadable_folder_does_not_hide_another_disk(self):
        """Without the folder nobody knows whose the contents are, and the boot sectors are the same."""
        files = {f"DIR\\F{n}.BIN": random.Random(n).randbytes(9000) for n in range(4)}
        for geo in (HD144, DD720):
            image = make_fat12(geo, files)
            folder = next(f for f in Fat12(image, geo).files if f.is_dir).lbas[0]
            drive = sim({folder: ("data", 0)}, image, geo)
            scan = scan_disk(drive, geo)
            self.assertEqual([f.path for f in scan.volume().files], ["DIR"])
            for other in ({"X.BIN": bytes(range(256)) * 99}, {"DIR\\Y.BIN": random.Random(9).randbytes(200000)}):
                with self.assertRaises(DiskChanged):
                    check_same_disk(sim(image=make_fat12(geo, other), geo=geo), scan)
            for number in range(1, 5):                      # but the same disk is still the same
                mount_on_mac(drive.image, geo, number)
                self.assertTrue(check_same_disk(drive, scan))

    def test_rescue_and_formatting_after_mounting(self):
        lba = BY_NAME["FILE2.DAT"].lbas[3]
        drive = sim({lba: ("data", 0.3)}, seed=5)
        scan = scan_disk(drive, HD144, retries=1)
        scan.status[lba] = BAD
        mount_on_mac(drive.image, HD144, 1)
        self.assertEqual(rescue(drive, scan, passes=60), 1)
        copy = renew(drive, scan, Options(only=frozenset()))
        layout, _ = format_pool(drive, copy, range(HD144.total))
        self.assertEqual(verify_format(drive, copy, layout).volume().files, [])

    def test_known_contents_survive_the_update(self):
        """Sectors that were read before and are unreadable now."""
        mine, freed = BY_NAME["FILE2.DAT"].lbas[3], BY_NAME["FILE5.DAT"].lbas[-1] + 30
        drive = sim()
        mount_on_mac(drive.image, HD144, 1)
        scan = scan_disk(drive, HD144)
        log = scan.volume().files[-1].lbas[0]
        mount_on_mac(drive.image, HD144, 2)
        truth = bytes(drive.image)
        for both in (False, True):                          # both copies of the FAT, or just one
            drive = sim({i: ("data", 0) for i in (mine, freed, log, 19, 1, *([10] if both else []))}, truth)
            copy = renew(drive, scan, Options(only=frozenset([mine, freed, log])))
            self.assertEqual(copy.status[mine], WEAK)
            self.assertEqual(copy.sector(mine), IMAGE[mine * SECTOR:(mine + 1) * SECTOR])
            self.assertEqual((copy.status[freed], copy.status[log]), (BAD, BAD))    # may hold something new
            self.assertEqual(copy.status[1], WEAK if both else BAD)
            repair(drive, copy, Options())
            after = scan_disk(drive, HD144)
            self.assertEqual(after.having(BAD), [log] if both else [])      # by the old FAT it is in use
            self.assertEqual(contents(after) | FILES, contents(after))

    def test_changes_made_by_the_user_need_a_new_scan(self):
        info = BY_NAME["FILE4.DAT"]
        for lbas in ([i for f in VOL.files for i in f.lbas], [info.lbas[5]]):
            drive = sim({info.lbas[4]: ("weak", 0.5)})
            scan = scan_disk(drive, HD144, retries=9)
            mount_on_mac(drive.image, HD144, 1)
            for i in lbas:
                drive.image[i * SECTOR:(i + 1) * SECTOR] = bytes(SECTOR)
            with self.assertRaises(DiskChanged):
                renew(drive, scan, Options(only=frozenset([info.lbas[4]])))
            self.assertEqual(drive.writes, [])

    def test_new_file_gets_into_the_copy(self):
        more = make_fat12(HD144, FILES | {"NEW.DAT": RNG.randbytes(20_000)})
        drive = sim({FREE: ("data", 0)})
        scan = scan_disk(drive, HD144)
        drive.image[:] = more
        copy = renew(drive, scan, Options(only=frozenset()))
        self.assertEqual(bytes(copy.data), more)

    def test_empty_disks_look_alike_but_no_data_is_lost(self):
        blank = scan_disk(sim({FREE: ("header", 0), 2: ("header", 0)}, make_fat12(HD144, {})), HD144)
        drive = sim({FREE: ("header", 0), 2: ("header", 0)})        # the same boot sector, but with files
        repair(drive, renew(drive, blank, Options()), Options())
        self.assertEqual(bytes(drive.image), IMAGE)

    def test_changes_during_random_damage(self):
        for seed in range(25):
            rng = random.Random(seed)
            drive = sim({rng.randrange(HD144.total): (rng.choice(["data", "weak", "header", "dead"]),
                                                      rng.choice([0, 0.5])) for _ in range(30)}, seed=seed)
            scan = scan_disk(drive, HD144)
            for number in range(rng.randrange(1, 4)):
                mount_on_mac(drive.image, HD144, number)
            options = Options(mark_bad=bool(seed % 3), overwrite_lost=bool(seed % 2))
            try:
                copy = renew(drive, scan, options)
                report = repair(drive, copy or scan, options)
            except DiskChanged as e:
                self.fail(f"{seed}: {e}")
            after = verify(drive, copy or scan, report)
            vol = after.volume()
            for info in vol.files if vol else ():
                if info.path in FILES and not info.broken_chain and not any(
                        after.status[i] == BAD or i in after.lost for i in info.lbas):
                    self.assertEqual(vol.read_file(info), FILES[info.path], (seed, info.path))

    # ---- force mode without a scan

    def force(self, drive, *lbas, scan=None, **options):
        options = Options(force=8, only=frozenset(lbas), **options)
        copy = renew(drive, scan or Scan(drive.geo), options)
        report = repair(drive, copy, options)
        after = verify_sectors(drive, copy, report, options.only)
        self.assertTrue(after.covers(copy))
        return copy, report, after

    def test_force_without_a_scan(self):
        for geo in (HD144, DD720):
            lba = BY_NAME["FILE3.DAT"].lbas[4]
            image = make_fat12(geo, FILES)
            drive = sim({lba: ("soft", 0), lba + 1: ("weak", 0.5)}, image, geo)
            copy, report, after = self.force(drive, lba, allow_format=False)
            track = lba // geo.spt
            read = {i // geo.spt for i in copy.having(OK, WEAK, BAD)}
            self.assertLessEqual({0, 1, track}, read)
            self.assertLess(len(read), 6)
            self.assertEqual(copy.label, "Partial scan")
            self.assertEqual((report.lost, report.defects, drive.formatted), ([lba], [], []))
            self.assertEqual({i // geo.spt for i in drive.writes}, {track})
            expected = bytearray(image)
            expected[lba * SECTOR:(lba + 1) * SECTOR] = bytes(SECTOR)
            self.assertEqual(bytes(drive.image), bytes(expected))
            self.assertEqual(after.having(BAD, WEAK), [])
            self.assertEqual(len(after.having(OK)), len(read) * geo.spt)

    def test_force_without_a_scan_on_good_sectors(self):
        drive = sim()
        _, report, _ = self.force(drive, FREE, FREE + 1)
        self.assertEqual((report.rewritten, report.revived), ([FREE, FREE + 1], []))
        self.assertEqual(drive.formatted, [FREE // 18])
        self.assertEqual(bytes(drive.image), IMAGE)

    def test_force_without_a_scan_in_the_system_area(self):
        """What is known about a disk without reading all of it: the other FAT and where the folders are."""
        many = {f"DIR\\F{i:02}.TXT": b"%d" % i for i in range(40)}
        image = make_fat12(HD144, {"BIG.DAT": bytes(300_000), **many})
        folder = next(f for f in Fat12(image, HD144).files if f.is_dir).lbas
        drive = sim({3: ("soft", 0)}, image)
        self.force(drive, 3)
        self.assertEqual(bytes(drive.image), image)
        drive = sim({folder[1]: ("soft", 0)}, image)
        self.force(drive, folder[1])
        self.assertEqual(len(contents(scan_disk(drive, HD144))), 1 + 40 - 16)

    def test_force_without_a_scan_then_again(self):
        """The result serves as the scan for the next attempt, also after the disk was mounted."""
        drive = sim({FREE: ("soft", 0), 2500: ("soft", 0)})
        _, _, after = self.force(drive, FREE)
        mount_on_mac(drive.image, HD144, 1)
        truth = bytes(drive.image)
        _, report, after = self.force(drive, 2500, scan=after)
        self.assertEqual((report.revived, bytes(drive.image)), ([2500], truth))
        self.assertEqual(after.status[FREE], OK)
        self.assertIn(".fseventsd\\00000001", contents(after))
        with self.assertRaises(DiskChanged):
            renew(sim(image=make_fat12(HD144, {"OTHER.DAT": bytes(range(256)) * 999})), after, Options())

    def test_force_without_a_scan_on_an_unreadable_disk(self):
        drive = sim({i: ("soft", 0) for i in range(HD144.total)})
        _, report, _ = self.force(drive, FREE)
        self.assertEqual((report.revived, report.lost[:1]), ([i for i in HD144.track_lbas(FREE // 18)],
                                                             [FREE // 18 * 18]))

    def test_greedy_format_without_a_scan(self):
        """The drive erases everything: at least nothing more may be written over the unread tracks."""
        drive = sim({FREE: ("soft", 0)})
        drive.format_wipes_all = True
        _, report, _ = self.force(drive, FREE)
        self.assertIn("was not scanned", " ".join(report.notes))
        self.assertEqual(bytes(drive.image[:36 * SECTOR]), IMAGE[:36 * SECTOR])
        self.assertEqual(set(drive.image[-18 * SECTOR:]), {0xF6})
        self.assertTrue(set(report.lost) <= {FREE})

    def test_force_needs_the_tracks_that_it_works_on(self):
        drive = sim()
        for options in (Options(force=3, only=frozenset([FREE])), Options(force=3), Options(only=frozenset([FREE]))):
            with self.assertRaises(DriveError):
                repair(drive, Scan(HD144), options)
        self.assertEqual(drive.writes, [])

    def test_part_of_an_image_goes_back(self):
        drive = sim(image=bytes(len(IMAGE)))
        write_image(drive, IMAGE, HD144, False, only=[*range(36), 40, *range(1998, 2016)])
        self.assertEqual(sorted(drive.writes), [*range(36), *range(1998, 2016)])


class ImageAndStoreTest(unittest.TestCase):
    def test_write_image_to_blank_disk(self):
        blank = {i: ("header", 0) for i in range(HD144.total)}
        blank[1500] = ("dead", 0)
        drive = sim(blank, image=bytes(HD144.total * SECTOR))
        self.assertEqual(write_image(drive, IMAGE, HD144, True), 1)
        self.assertEqual(len(drive.formatted), 160)
        after = scan_disk(drive, HD144)
        self.assertEqual(after.having(BAD), [1500])
        with self.assertRaises(DriveError):
            write_image(drive, IMAGE[:-512], HD144, False)

    def test_history_roundtrip_and_extract(self):
        bad = BY_NAME["FILE5.DAT"].lbas[1]
        scan = scan_disk(sim({bad: ("data", 0)}), HD144)
        scan.lost = {9}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            store.save(scan, folder)
            store.save(scan, folder)
            entries = store.history(folder)
            self.assertEqual(len(entries), 2)
            back = store.load(entries[0])
            for name in ("geo", "data", "status", "tries", "ms", "errors", "lost", "created"):
                self.assertEqual(getattr(back, name), getattr(scan, name), name)
            count, damaged = store.extract(scan, folder / "out")
            self.assertEqual(count, len(FILES))
            self.assertEqual(len(damaged), 1)
            self.assertEqual((folder / "out/DIR/NOTES.TXT").read_bytes(), FILES["DIR\\NOTES.TXT"])
            store.extract(scan, folder / "out")
            self.assertTrue((folder / "out/FILE0 (2).DAT").exists())

    def test_unsafe_names(self):
        self.assertEqual(store.safe_name("CON.TXT"), "_CON.TXT")
        self.assertEqual(store.safe_name("..\\x"), "_x")
        self.assertEqual(store.safe_name(".."), "_")
        self.assertEqual(store.safe_name("a:b"), "a_b")

    def test_plan_without_filesystem(self):
        scan = scan_disk(sim({5: ("data", 0)}, image=bytes(HD144.total * SECTOR)), HD144)
        self.assertEqual(make_plan(scan).lost, [5])


class FormatPoolTest(unittest.TestCase):
    def format(self, pool, faults=None, geo=HD144, image=IMAGE):
        drive = sim(faults, image, geo)
        before = scan_disk(drive, geo)
        layout, dropped = format_pool(drive, before, pool)
        after = verify_format(drive, before, layout)
        return drive, before, layout, dropped, after

    def check_volume(self, after, pool, layout):
        """Free space is exactly the pool behind the system area; the rest is excluded."""
        vol = after.volume()
        self.assertTrue(vol.boot_ok)
        self.assertEqual(vol.files, [])
        free = {i for i in range(after.geo.total) if vol.cluster_of(i) and
                vol.entry(vol.cluster_of(i)) == 0}
        self.assertEqual(free, {i for i in pool if i >= layout.data_start})
        for i in set(range(1, after.geo.total)) - set(pool):
            self.assertTrue(vol.is_retired(i), i)

    def test_only_the_pool_is_used(self):
        for geo in (HD144, DD720):
            image = make_fat12(geo, {"A.TXT": b"x" * 3000})
            pool = set(range(geo.total)) - {100, 101, 777, geo.total - 1}
            _, before, layout, dropped, after = self.format(pool, geo=geo, image=image)
            self.assertEqual((layout.fat_start, layout.nfats, dropped), (1, 2, []))
            self.check_volume(after, pool, layout)
            changed = {i for i in range(geo.total) if before.sector(i) != after.sector(i)}
            self.assertLessEqual(changed, set(layout.system))

    def test_bad_sectors_at_the_start_move_the_fat(self):
        pool = set(range(HD144.total)) - {5, 30}
        drive, _, layout, _, after = self.format(pool, {5: ("dead", 0), 30: ("dead", 0)})
        self.assertEqual(layout.fat_start, 31)
        self.check_volume(after, pool, layout)

    def test_one_side_of_the_disk(self):
        for side in (0, 1):
            pool = {i for i in range(HD144.total) if HD144.chs(i)[1] == side}
            _, _, layout, _, after = self.format(pool)
            self.assertEqual(layout.nfats, 1)
            self.check_volume(after, pool, layout)

    def test_sector_that_refuses_the_fat_is_dropped(self):
        drive = sim({7: ("dead", 0)})
        before = scan_disk(sim(), HD144)        # scanned before the failure: sector 7 looked good
        layout, dropped = format_pool(drive, before, range(HD144.total))
        self.assertEqual((dropped, layout.fat_start), ([7], 8))
        after = verify_format(drive, before, layout)
        self.check_volume(after, set(range(HD144.total)) - {7}, layout)

    def test_impossible_requests_write_nothing(self):
        for pool, faults, error in ((range(0, 40, 2), {}, DriveError), ({3}, {}, DriveError)):
            drive = sim(faults)
            scan = scan_disk(drive, HD144)
            with self.assertRaises(error):
                format_pool(drive, scan, pool)
            self.assertEqual(bytes(scan_disk(drive, HD144).data), IMAGE)
        other = scan_disk(sim(image=make_fat12(HD144, {"B.TXT": b"y" * 900})), HD144)
        with self.assertRaises(DiskChanged):
            format_pool(sim(), other, range(HD144.total))

    def test_dead_boot_sector_is_reported(self):
        drive = sim({0: ("dead", 0)})
        with self.assertRaisesRegex(DriveError, "Sector 0"):
            format_pool(drive, scan_disk(drive, HD144), range(1, HD144.total))

    def test_pool_can_be_widened_again(self):
        drive, _, _, _, after = self.format(range(500))
        everything = set(range(HD144.total))
        layout, _ = format_pool(drive, after, everything)
        self.check_volume(verify_format(drive, after, layout), everything, layout)


class UnrecognizedDiskTest(unittest.TestCase):
    def test_format_is_found_without_the_system(self):
        for geo in (HD144, HD120, DD720):
            image = make_fat12(geo, {"A.TXT": b"x" * 3000})
            start = {i: ("header", 0) for i in range(geo.spt * 8)}      # cylinders 0-3 are ruined
            drive = sim(start, image, geo)
            drive.recognized = False
            with self.assertRaises(SectorError):
                drive.read(geo.total - 1)
            self.assertEqual(detect_format(drive), (geo, True))
            self.assertEqual(scan_disk(drive, geo).having(BAD), sorted(start))

    def test_blank_disk_is_formatted_from_scratch(self):
        faults = {i: ("header", 0) for i in range(HD144.total)}
        faults |= {i: ("dead", 0) for i in (7, 900, 901)}
        drive = sim(faults)
        drive.recognized = False
        self.assertEqual(detect_format(drive), (HD144, False))
        fresh = low_format(drive, blank_scan(HD144, "x"))
        self.assertEqual(drive.formatted, list(range(HD144.tracks)))
        self.assertEqual(fresh.having(BAD, WEAK), [7, 900, 901])
        layout, dropped = format_pool(drive, fresh, fresh.having(OK))
        vol = verify_format(drive, fresh, layout).volume()
        self.assertEqual((dropped, layout.fat_start), ([], 8))
        self.assertTrue(all(vol.is_retired(i) for i in (7, 900, 901)))

    def test_contrast_refresh_revives_tired_sectors(self):
        tired, dead = {40: ("soft", 0), 2000: ("soft", 0)}, {77: ("dead", 0), 1500: ("header", 0)}
        plain = low_format(sim(tired | dead), Scan(HD144))
        self.assertEqual(plain.having(BAD), [40, 77, 2000])
        drive, written = sim(tired | dead), []
        write = drive.write
        drive.write = lambda lba, data: (written.append((lba, len(data), data[:1])), write(lba, data))
        steps = []
        fresh = low_format(drive, Scan(HD144), progress=lambda part, *_: steps.append(part), refresh=96)
        self.assertEqual(fresh.having(BAD), [77])
        self.assertEqual([p for lba, _, p in written if lba == 0],
                         [b"\xAA", b"\0", b"\x55", b"\xFF"] * 24 + [b"\0"])
        self.assertEqual(steps, sorted(steps))
        self.assertLessEqual(steps[-1], 1)

    def test_stop_during_refresh(self):
        drive = sim()
        with self.assertRaisesRegex(DriveError, "was stopped"):
            low_format(drive, Scan(HD144), refresh=8, cancel=lambda: len(drive.writes) >= 100)
        self.assertEqual(len(drive.formatted), HD144.tracks)
        self.assertLess(len(drive.writes), 100 + 18)        # at most one track write after "Stop"

    def test_refresh_skips_sectors_that_refuse_writes(self):
        drive, write, tried = sim(), None, []
        write = drive.write

        def refusing(lba, data):
            tried.append((lba, len(data) // SECTOR))
            if lba <= 25 < lba + len(data) // SECTOR:
                raise SectorError(29, 25)
            write(lba, data)
        drive.write = refusing
        low_format(drive, Scan(HD144), refresh=8)
        self.assertEqual(tried.count((25, 1)), 1)       # one try, no pointless repeats
        self.assertEqual(tried.count((24, 1)), 9)

    def test_new_disk_can_be_formatted_without_a_scan(self):
        drive = sim({i: ("header", 0) for i in range(HD144.total)})
        fresh = low_format(drive, Scan(HD144))
        self.assertEqual(set(fresh.status), {OK})

    def test_dead_middle_does_not_hide_good_sectors(self):
        dead = set(range(720, 1445))        # the dead area ends in the middle of a track
        scan = scan_disk(sim({i: ("dead", 0) for i in dead}), HD144)
        self.assertEqual(set(scan.having(BAD)), dead)
        self.assertEqual(scan.having(OK), [i for i in range(HD144.total) if i not in dead])

    def test_swapped_disk_is_not_formatted(self):
        other = make_fat12(HD144, {"B.TXT": b"y" * 900})
        for scan in (blank_scan(HD144, "x"), scan_disk(sim(image=other), HD144)):
            drive = sim()
            with self.assertRaises(DiskChanged):
                low_format(drive, scan)
            self.assertEqual((drive.formatted, bytes(drive.image)), ([], IMAGE))

    def test_drive_that_cannot_create_tracks(self):
        """macOS: formatting writes every sector anew."""
        drive = sim({40: ("data", 0), 77: ("dead", 0), 500: ("header", 0)})
        drive.formats_tracks = False
        steps = []
        fresh = low_format(drive, scan_disk(drive, HD144), refresh=4,
                           progress=lambda part, *_: steps.append(part))
        self.assertEqual((fresh.having(BAD), fresh.having(WEAK), steps), ([77, 500], [], sorted(steps)))
        self.assertEqual((drive.formatted, set(fresh.data)), ([], {0}))
        layout, dropped = format_pool(drive, fresh, fresh.having(OK))
        self.assertEqual((dropped, scan_disk(drive, HD144).volume().is_retired(500)), ([], True))
        self.assertEqual(write_image(drive := self.trackless(), IMAGE, HD144, True), 0)
        self.assertEqual(bytes(drive.image), IMAGE)
        drive = self.trackless({FREE: ("header", 0), FREE + 100: ("soft", 0)})
        _, report, after = cycle(drive, force=8)
        self.assertEqual((report.revived, report.defects), ([FREE + 100], [FREE]))
        self.assertEqual((drive.formatted, contents(after)), ([], FILES))

    def trackless(self, faults=None):
        drive = sim(faults)
        drive.formats_tracks = False
        return drive

    def test_stop_while_writing_every_sector_anew(self):
        drive = self.trackless()
        with self.assertRaisesRegex(DriveError, "was stopped"):
            low_format(drive, Scan(HD144), cancel=lambda: len(drive.writes) >= 100)
        self.assertLess(len(drive.writes), 100 + 18)

    def test_disk_without_tracks_needs_another_system(self):
        blank = self.trackless({i: ("header", 0) for i in range(HD144.total)})
        for drive, geo in ((blank, HD144), (self.trackless(), DD720)):
            for work in (lambda: low_format(drive, Scan(geo)),
                         lambda: write_image(drive, bytes(geo.total * 512), geo, True)):
                with self.assertRaisesRegex(DriveError, f"not formatted as {geo.name} yet"):
                    work()
                self.assertEqual(drive.writes, [])

    def test_unsupported_format_is_reported(self):
        drive = sim()
        drive.format_supported = False
        with self.assertRaisesRegex(DriveError, "cannot format"):
            low_format(drive, scan_disk(drive, HD144))


if __name__ == "__main__":
    unittest.main()
