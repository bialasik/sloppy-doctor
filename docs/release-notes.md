Internal floppy drives on Windows: version 1.0.0 worked only with USB drives. This version reads the disk through
Windows when a drive does not accept direct commands. It has not been tested with a real internal drive yet, so
reports are welcome. Nothing changes for USB drives.

| System | File |
|---|---|
| Windows 10 / 11 | `SloppyDoctor-windows.exe` |
| macOS | `SloppyDoctor-macos.zip` |

Both files are unsigned, so the system shows a warning the first time. The README explains how to open them.

**macOS:** USB drives only, and not tested with a real one yet. Single tracks cannot be formatted there, and
disks that macOS does not recognize cannot be read. Use Windows if you can.
