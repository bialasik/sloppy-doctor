**Repairs no longer stop with a false "this is not the disk that was scanned".** macOS writes its own files to a floppy
every time it mounts one, and the program mistook that for another disk. It now compares your files instead. If only the
system's files have changed, it reads those places again, updates the saved copy and goes on with the repair.

**Force mode without a scan.** If you know which spot is bad, choose the disk type, select the sectors on the empty map
and click *Force mode*. The program first reads their tracks and the start of the disk and saves a copy, so only the
sectors that cannot be read lose their contents.

**Worn sectors are reported honestly.** A sector that was overwritten with zeros could later be shown as good. It is now
marked as *working, contents lost*.

**Windows 95 / 98 / Me: important fixes.** The program has now been run on Windows 98 SE in an emulator, and that
showed errors. If you use version 1.0.1 or 1.0.2, please update:

- After a repair Windows could answer from its memory instead of reading the disk, so dead sectors passed for repaired.
- Blank disks could not be formatted.
- When the first sector is unreadable, Windows 98 refuses to read the whole disk. The program took such a disk for
  a blank one and suggested formatting it. Now it explains the problem, and repair and force mode write nothing.
- Formatting a scanned disk could crash the program.

A repair now starts a few seconds later, because the program checks the disk more carefully first.

| System | File |
|---|---|
| Windows 10 / 11 | `SloppyDoctor-windows.exe` |
| Windows 95 / 98 / Me | `SloppyDoctor-win9x.exe` |
| macOS | `SloppyDoctor-macos.zip` |

The files are unsigned, so current systems show a warning the first time. The README explains how to open them.

**Not tested yet:** the changes in this version with a real floppy drive (they were tested with simulated disks and in
an emulator), the Windows 95/98/Me version on a real computer of that age, and internal floppy drives on current
systems. Start with a disk that you do not need.

Reports are welcome, best with the contents of the *Log* tab.
