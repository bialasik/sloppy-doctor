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

Use Windows if you can. It gives the program more control over the drive than macOS does:

| | Windows | macOS |
|---|---|---|
| Scan, rescue, rewrite sectors, format as FAT12 | yes | yes |
| Read disks that the system does not recognize | USB drives only | no |
| Format a single track | yes | no, only the whole disk |
| USB floppy drive | yes, tested with a Sony drive | should work, **not tested** |
| Internal drive on a floppy controller | should work from version 1.0.1, **not tested** | no |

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
     See [how it works](#how-force-mode-works).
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

A raw image has no header, so the file must be exactly 1,474,560, 737,280 or 1,228,800 bytes long.

## Good to know

- A PC drive returns only finished sectors. Disks from an Amiga or a C64, Macintosh 400/800 KB disks and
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
