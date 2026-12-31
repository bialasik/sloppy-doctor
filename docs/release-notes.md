This version is about **macOS**. The Windows programs change only a little.

**Formatting on macOS works now.** Version 1.0.1 always said that the drive could not format the disk as 1.44 MB, even
when the disk was fine: Apple's drivers for USB floppy drives have no physical formatting. The program now writes every
sector anew, checks the whole disk and creates the file system. The disk must already have the right format, so
a blank one has to be formatted once in Windows.

**One password on macOS.** The system asks for an administrator password once, when the program first opens a disk, and
not every time. The permission covers only floppies in USB drives and ends when you close the program.

**Repair of any sector you pick (macOS and Windows 10 / 11).** *Repair selected* used to work only for bad and weak
sectors. If all the selected sectors are good, it now writes their contents again to refresh them.

| System | File |
|---|---|
| Windows 10 / 11 | `SloppyDoctor-windows.exe` |
| Windows 95 / 98 / Me | `SloppyDoctor-win9x.exe` |
| macOS | `SloppyDoctor-macos.zip` |

The files are unsigned, so current systems show a warning the first time. The README explains how to open them.

**Not tested yet:** the Windows 95/98/Me version on a real computer of that age, and internal floppy drives on any
system. On macOS, formatting and repair were tested with a simulated disk and a RAM disk. Start with a disk that you do
not need.

Reports are welcome, best with the contents of the *Log* tab.
