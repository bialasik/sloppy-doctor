"""A sample damaged disk for trying the program without hardware."""
import random

from .drive import HD144, SimDrive
from .fat import Fat12, make_fat12


def demo_drive(speed: float = 0.12) -> SimDrive:
    rng = random.Random(1996)

    def text(title: str, lines: int) -> bytes:
        return "".join(f"{title} - line {i}\r\n" for i in range(lines)).encode("ascii")

    files = {
        "README.TXT": text("Demo disk", 60),
        "LETTERS\\MUM.TXT": text("A letter to mum", 400),
        "LETTERS\\OFFICE.TXT": text("A letter to the office", 700),
        "THESIS.DOC": rng.randbytes(148_000),
        "PHOTO.BMP": rng.randbytes(231_478),
        "GAME.EXE": rng.randbytes(312_320),
        "GAME.SAV": rng.randbytes(4_096),
        "BUDGET.XLS": rng.randbytes(61_440),
    }
    image = make_fat12(HD144, files)
    lbas = {f.path: f.lbas for f in Fat12(image, HD144).files}
    faults = {4: ("data", 0.0), 2300: ("data", 0.0), 2301: ("data", 0.0), 2419: ("header", 0.0),
              2600: ("dead", 0.0)}
    for i in lbas["PHOTO.BMP"][100:109]:
        faults[i] = ("weak", 0.45)
    for i in lbas["THESIS.DOC"][60:64]:
        faults[i] = ("data", 0.18)
    for i in (2700, 2701, lbas["GAME.EXE"][500]):
        faults[i] = ("soft", 0.0)
    faults[lbas["GAME.EXE"][300]] = ("dead", 0.3)
    faults[lbas["BUDGET.XLS"][20]] = ("data", 0.0)
    return SimDrive(image, HD144, faults, seed=6, speed=speed)
