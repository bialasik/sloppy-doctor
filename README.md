<img src="assets/icon.svg" width="96" align="right" alt="">

# Sloppy Doctor

Checks and repairs PC floppy disks in an ordinary **USB floppy drive**, and shows the state of the disk
before and after.

![Comparison of a disk before and after repairing two sectors](docs/before-after.png)
*A real disk before and after repairing two sectors (Polish interface, earlier version).*

- **See the disk as it really is.** Every sector is drawn where it lies on the disk, side by side for both sides.
- **Rescue data** from sectors that read only once in a while.
- **Repair single sectors** without formatting the disk.
- **Force mode** keeps rewriting worn sectors until they hold data again.
- **Format as FAT12** using only the sectors you select, so the system ignores the damaged rest.
- **Compare** any two scans of a disk.
- **Raw IMG files:** read a disk to an image, write an image to a disk, or open one without a disk.

It handles 1.44 MB, 720 KB and 1.2 MB PC disks. The interface is in English and Polish.

## Download

Get the latest version from [Releases](../../releases/latest):

| System | File | How to start it |
|---|---|---|
| Windows 10 / 11 | `SloppyDoctor-windows.exe` | Run it; there is nothing to install. |
| macOS | `SloppyDoctor-macos.zip` | Unpack it and open `Sloppy Doctor.app`. |

The programs are not signed, so the system warns you the first time:

- **Windows:** in the SmartScreen window choose *More info*, then *Run anyway*.
- **macOS:** try to open the app once, then go to *System Settings → Privacy & Security* and choose *Open Anyway*.

No floppy drive at hand? Pick **Demo (simulated disk)** from the drive list and try everything without hardware.

### Windows or macOS?

Use Windows if you can. It lets the program send commands straight to the drive, and macOS does not:

| | Windows | macOS |
|---|---|---|
| Scan, rescue, rewrite sectors, format as FAT12 | yes | yes |
| Read disks that the system does not recognize | yes | no |
| Format a single track | yes | no, only the whole disk |
| Tested with a real floppy drive | yes (Sony USB drive) | **not yet** |

On macOS the program has been tested only with the simulated disk and with a RAM disk the size of a floppy.
Whether a particular USB floppy drive works at all depends on the version of macOS. The system asks for
an administrator password whenever the program opens the disk. Reports are welcome.

## How to use it

![A scan of a damaged disk](docs/disk-status.png)

1. **Scan** reads the whole disk and saves a copy of it on your computer. It changes nothing on the disk.
2. **Rescue data** tries the bad sectors many more times. It only reads as well.
3. **Repair** writes to the disk. Choose the gentlest option that works:
   - **Repair selected** rewrites only the sectors you selected on the map or in the *Bad sectors* list.
   - **Repair all** rewrites every bad and weak sector. If that does not help, it formats the track and
     puts its contents back.
   - **Force mode** is for sectors that accept a write but do not keep it. It formats and overwrites their
     track with different bit patterns, 24 writes per round, until they come back to life. The rest of the
     track is restored from the copy, but the old contents of the unread sectors are lost.
4. After a repair the program checks the disk and opens the before / after comparison.

If the data matters, rescue it first (step 2) and save it with *IMG and files → Extract files*. Repair the
disk only after that.

### What the states mean

| State | Meaning |
|---|---|
| good | read without problems |
| weak | read only after several tries, only sometimes, or suspiciously slowly |
| bad | could not be read |
| working, contents lost | the sector works again, but its old data was not recovered (it holds zeros) |
| not used | marked as bad in the FAT, so the system avoids it |

### Selecting sectors

Click, <kbd>Ctrl</kbd>+click or drag on the map. <kbd>Shift</kbd>+drag selects whole tracks. Starting a drag
with <kbd>Ctrl</kbd> or <kbd>Shift</kbd> on a selected sector deselects instead. The mouse wheel zooms, and
the right button moves the picture. On a Mac use <kbd>Cmd</kbd> instead of <kbd>Ctrl</kbd>.

## Formatting

**Format FAT** creates an empty FAT12 file system.

- **On selected sectors only:** the *Select* menu picks, for example, all good sectors. Everything outside the
  selection is marked as bad in the FAT, so the system never stores anything there. Sector 0 is always used,
  because the system starts reading there.
- **From scratch:** every track gets new sectors, the program checks them all, and the file system uses only
  those that hold data. This also works for blank disks, disks whose beginning is ruined, and disks from other
  systems.
- **With a surface refresh:** before the check, each track is written many times with alternating
  `AA` / `00` / `55` / `FF` patterns. It is a gentler force mode for the whole disk.

Formatting the disk with your system's own tool later removes the selection.

## IMG files

The **IMG and files** menu works with raw sector images (`.img`, `.ima`), the kind that emulators and most
floppy tools use:

- **Read disk to IMG** scans the disk and saves every sector, whatever file system it holds. Sectors that could
  not be read are filled with zeros, and the program tells you how many there are.
- **Write IMG to disk** copies an image to the disk, formats it first if you want, and compares the result with
  the file.
- **Open IMG** shows an image as if it were a scanned disk, so you can look at its files and extract them.
- **Save this scan as IMG** saves the scan on the screen, for example after *Rescue data*.

A raw image has no header, so the file must be exactly 1,474,560, 737,280 or 1,228,800 bytes long.

## Good to know

- A USB drive returns only finished sectors. Disks from an Amiga or a C64, Macintosh 400/800 KB disks and
  copy-protected disks cannot be read here. They can be formatted for PC, but that erases them for good.
- Repairing restores the disk, not data that the drive never managed to read. The exceptions are the FAT, which
  has a second copy, and the boot sector.
- Sectors with unrecovered contents are left alone unless you say otherwise, because other hardware might still
  read them.
- If force mode does not help, there is usually dirt or a scratch in that spot. Clean the drive head and try again.
- Copies and scans are kept in the `SloppyDoctor` folder in your home directory: `.img` is a plain disk image,
  `.json` describes its sectors.

## Running from source

You need Python 3.12 or newer with Tk (the python.org installers include it), and nothing else:

```
python -m sloppydoctor
python -m unittest discover -s tests -t .
```

On Windows you can also double-click `Sloppy Doctor.pyw`.

Every push builds both programs on GitHub Actions. A tag such as `v1.0.0` also publishes them as a release.

🇵🇱 [Instrukcja po polsku](README.pl.md)
