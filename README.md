<img src="assets/icon.svg" width="96" align="right" alt="">

# Sloppy Doctor

Checks and repairs PC floppy disks in an ordinary **floppy drive**, USB or internal (`A:`), and shows the state
of the disk before and after.

![Comparison of a disk before and after a repair](docs/before-after.png)
*A real disk: 20 bad and weak sectors before, all 2880 readable after. The one purple sector works again, but its old
contents could not be recovered.*

- **See the disk as it really is.** Every sector is drawn where it lies on the disk, side by side for both sides.
- **Rescue data** from sectors that read only once in a while.
- **Repair single sectors** without formatting the disk.
- **Force mode** keeps rewriting worn sectors until they hold data again.
- **Format as FAT12** using only the sectors you select, so the system ignores the damaged rest.
- **Compare** any two scans of a disk.
- **Raw IMG files:** read a disk to an image, write an image to a disk, or open one without a disk.

It handles 1.44 MB, 720 KB and 1.2 MB PC disks and runs on Windows 10 and 11, macOS, and
[Windows 95, 98 and Me](#windows-95-98-and-me). The interface is in English and Polish.

## Download

Get the latest version from [Releases](../../releases/latest):

| System | File | How to start it |
|---|---|---|
| Windows 10 / 11 | `SloppyDoctor-windows.exe` | Run it; there is nothing to install. |
| macOS | `SloppyDoctor-macos.zip` | Unpack it and open `Sloppy Doctor.app`. |
| Windows 95 / 98 / Me | `SloppyDoctor-win9x.exe` (from version 1.0.1) | Copy it to the hard disk and run it. |

The programs are not signed, so current systems warn you the first time:

- **Windows:** in the SmartScreen window choose *More info*, then *Run anyway*.
- **macOS:** try to open the app once, then go to *System Settings → Privacy & Security* and choose *Open Anyway*.

No floppy drive at hand? Pick **Demo (simulated disk)** from the drive list and try everything without hardware.

### Which system?

Use Windows if you can. It gives the program more control over the drive than macOS does:

| | Windows 10 / 11 | Windows 95 / 98 / Me | macOS |
|---|---|---|---|
| Scan, rescue, rewrite sectors, format as FAT12 | yes | yes | yes |
| Read disks that the system does not recognize | USB drives only | internal drives only, if the first sector is readable | no |
| Physical formatting (new tracks) | yes | yes | no, [sectors are written anew instead](#formatting) |
| USB floppy drive | version 1.0.0 tested with a Sony drive | may work if it has a driver, **not tested** | scanning tested with a Sony drive |
| Internal drive on a floppy controller | should work from version 1.0.1, **not tested** | tested only in an emulator | no |

On macOS only scanning has been tried with a real drive so far. Repairing and formatting have been tested with the
simulated disk and with a RAM disk the size of a floppy. Whether a particular USB floppy drive works at all depends
on the version of macOS. The system asks for an administrator password once, when the program first opens a disk, and
the permission lasts until you close the program. A drive appears on the list only while it holds a disk: insert one
and click ⟳. Reports are welcome.

Force mode without a scan and the new check for a swapped disk (both from version 1.0.3) have been tested only with
simulated disks and in the emulator described below.

### Windows 95, 98 and Me

![The Windows 95/98 version with a scan of the demo disk](docs/windows-9x.png)
*The Windows 95/98 version, started here on Windows 11.*

This is a separate, small program (one file, under 200 KB) that needs no installation and no extra libraries. It has
the same functions and gives the same results, because it is built on [the same engine](#one-engine). It is made
for 640×480 screens and up, also with 256 colors.

**It has not been run on a real computer with Windows 95 or 98 yet.** It has been tested on Windows 98 SE in the 86Box
emulator, with damaged 1.44 MB disks in an internal drive: scanning, repair, force mode and formatting. USB drives,
Windows 95 and Me have not been tried. Start with the demo, then scan a disk that you do not need. Reports are
welcome, best with the contents of the *Log* tab.

- Copy the program to the hard disk before you start it. Scans go to the `History` folder next to it, about 1.5 MB
  each. If that place cannot be written to, they go to `C:\SloppyDoctor`.
- Those scans can be moved to the `SloppyDoctor` folder of the version for current systems, and the other way round.
- Close other programs that use the floppy drive. The program locks the disk while it writes.
- If the first sector of a disk is unreadable, Windows 98 refuses to read all the others too, so the whole disk looks
  bad. Do not format it if it may hold anything you need: try to scan it on a newer Windows or on a Mac first.
- On current versions of Windows this program works only with the demo and with IMG files.

## How to use it

![A scan of a damaged disk](docs/disk-status.png)

1. **Scan** reads the whole disk and saves a copy of it on your computer. It changes nothing on the disk.
2. **Rescue data** tries the bad sectors many more times. It only reads as well.
3. **Repair** writes to the disk. Choose the gentlest option that works:
   - **Repair selected** rewrites only the sectors you selected on the map or in the *Bad sectors* list, even
     a single one. If all of them are good, it writes their contents again to refresh them (not in the
     Windows 95/98 version).
   - **Repair all** rewrites every bad and weak sector. If that does not help, it formats the track and
     puts its contents back.
   - **Force mode** is for sectors that accept a write but do not keep it. It formats and overwrites their
     track with different bit patterns, 24 writes per round, until they come back to life. The rest of the
     track is restored from the copy, but the old contents of the unread sectors are lost.
     See [how it works](#how-force-mode-works). It also works [without a scan](#force-mode-without-a-scan).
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

## How force mode works

A worn sector often accepts a write without an error and then reads back wrong. One more write rarely helps, so
force mode treats the whole track many times. One round takes about 8 seconds:

| Step | What the program does | Why |
|---|---|---|
| 1 | Formats the track | Creates new sector headers and gaps |
| 2 | Writes the whole track 24 times, each time with a different pattern than before | Changes the magnetization over and over |
| 3 | Moves the head away and back, then reads the bad sectors and the whole track, 3 times each | One lucky read is not enough |
| 4 | If everything holds, writes the real contents back and reads it all again, 5 times each | The real data must hold too, not only the pattern |

If a sector fails step 3 or 4, the next round begins. You set the maximum number of rounds.

### Force mode without a scan

If you already know which spot is bad, you do not have to scan the whole disk. Choose the disk type, select the
sectors on the empty map and click *Force mode*. The program first reads their tracks and the start of the disk and
saves a copy, so only the sectors that cannot be read lose their contents.

Without a scan the tracks are not formatted, unless you tick *Also format these tracks* (not available on macOS).
Some drives may erase other tracks while formatting, and there would be no copy to restore them from.

### The patterns

A floppy drive does not store bits directly. It stores changes of magnetization, and the MFM code decides how far
apart they are. The program picks bytes that produce the extremes:

| Bytes (hex) | Bits | Distance between changes | What it is for |
|---|---|---|---|
| `AA`, `55` | `1010…`, `0101…` | 4 µs | The sparsest changes possible, so the strongest signal |
| `00`, `FF` | `0000…`, `1111…` | 2 µs | The densest changes possible, the hardest to read back |
| `92 49 24` | `100100…` | 3 µs | The middle distance |
| `6D B6 DB` | `011011…` | 2 and 4 µs in turn | Constant jumps between dense and sparse |
| `F6`, `4E` | `11110110`, `01001110` | mixed | The bytes that formatting normally leaves behind |

The times are for 1.44 MB disks. On 720 KB disks they are twice as long.

**Why not simply all ones and then all zeros?** In MFM both give almost the same thing: equally dense changes, only
shifted by half a bit. The real contrast is between `AA`/`55` and `00`/`FF`. That is why the order is
`AA → 00 → 55 → FF`, so that sparse and dense changes always alternate.

- **All patterns** uses all eight in turn, three times per round. Each round starts with the next one.
- **Strong contrast only** repeats `AA → 00 → 55 → FF` six times per round.
- **Surface refresh** during formatting uses the same four, then ends with `00`, which makes the final check stricter.

**How well does it work?** On the first test disk one sector came back after about 100 writes, while another
still failed after 480. It is not known how much of the effect is magnetic and how much is simply the head rubbing
dirt off the surface. A scratch will not heal, so if a sector keeps failing, clean the drive head first.

## Formatting

**Format FAT** creates an empty FAT12 file system.

- **On selected sectors only:** the *Select* menu picks, for example, all good sectors. Everything outside the
  selection is marked as bad in the FAT, so the system never stores anything there. Sector 0 is always used,
  because the system starts reading there.
- **From scratch:** every track gets new sectors, the program checks them all, and the file system uses only
  those that hold data. This also works for blank disks, disks whose beginning is ruined, and disks from other
  systems.
- **From scratch on macOS:** Apple's drivers for USB floppy drives cannot create tracks. The program erases every
  sector by writing it instead, then checks the disk in the same way. This repairs sectors with damaged data, but not
  those with a damaged header, and the disk must already have the right format. Format blank disks in Windows first.
- **With a surface refresh:** before the check, each track is written many times with the
  [strong contrast patterns](#the-patterns). It is a gentler force mode for the whole disk.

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

The program also keeps copies from incomplete scans, for example from force mode without a scan. As long as such an
image lies next to its `.json` file, *Write IMG to disk* writes only the tracks that were read and leaves the rest of
the disk alone.

A raw image has no header, so the file must be exactly 1,474,560, 737,280 or 1,228,800 bytes long.

## Good to know

- A PC drive returns only finished sectors. Disks from an Amiga or a C64, Macintosh 400/800 KB disks and
  copy-protected disks cannot be read here. They can be formatted for PC, but that erases them for good.
- Repairing restores the disk, not data that the drive never managed to read. The exceptions are the FAT, which
  has a second copy, and the boot sector.
- Sectors with unrecovered contents are left alone unless you say otherwise, because other hardware might still
  read them.
- Before it writes, the program checks that the disk in the drive is the one you scanned. It compares your files, not
  the places that the system changes by itself (macOS does that every time it mounts a disk). If only those have
  changed, the program reads them again and updates the copy before the repair. On a badly damaged disk it may not be
  able to tell. Then it writes nothing and asks you to scan the disk again.
- If force mode does not help, there is usually dirt or a scratch in that spot. Clean the drive head and try again.
- Copies and scans are kept in the `SloppyDoctor` folder in your home directory (on Windows 95/98/Me in `History`
  next to the program): `.img` is a plain disk image, `.json` describes its sectors.

## Running from source

You need Python 3.12 or newer with Tk (the python.org installers include it) and a C compiler. The easiest one to
get is Zig, which installs like any Python package. If you already have clang or gcc, skip the first line:

```
pip install ziglang
python -m sloppydoctor
python -m unittest discover -s tests -t .
```

The first start compiles the engine. On Windows you can also double-click `Sloppy Doctor.pyw`.

The Windows 95/98 version needs [Open Watcom 2](https://github.com/open-watcom/open-watcom-v2), with the `WATCOM`
variable pointing to its folder:

```
python win9x/build.py
python win9x/build.py --test
python win9x/check.py
```

The last two lines compare it with the version for current systems.

### One engine

Everything that decides what happens to a disk is written once, in C, and shared by all versions:

| Folder | What it holds |
|---|---|
| `engine/` | Scanning, rescue, repair, force mode, formatting, FAT12, comparison, history files, the simulated disk |
| `sloppydoctor/` | The window for Windows 10/11 and macOS (Python and Tk), and access to the drive on those systems |
| `win9x/` | The window for Windows 95/98/Me (plain Win32), and access to the drive through `VWIN32.VXD` |

The Python version loads the engine as a library. The Windows 95/98 version has it compiled in. The texts of both
come from `sloppydoctor/polish.py`.

Every push to `main` builds all three programs on GitHub Actions. A tag such as `v1.0.0` also publishes them as a release.

🇵🇱 [Instrukcja po polsku](README.pl.md)
