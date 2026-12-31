"""Picks the floppy drive code for the current system."""
import sys

if sys.platform == "win32":
    from .windows import Drive, list_floppies
elif sys.platform == "darwin":
    from .macos import Drive, list_floppies
else:
    Drive = None

    def list_floppies() -> list[str]:
        """Other systems can only use the simulated disk."""
        return []

__all__ = ["Drive", "list_floppies"]
