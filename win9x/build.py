"""Builds the Windows 95/98 version with Open Watcom 2 (https://github.com/open-watcom/open-watcom-v2).

    python win9x/build.py [--test]        needs the WATCOM environment variable

Compiles the shared engine together with the window, links them and checks that the program needs
nothing that Windows 95 does not have."""
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent / "engine"
OUT = HERE.parent / "build" / "win9x"
sys.path.insert(1, str(ENGINE.parent))
from engine import build as shared  # noqa: E402

COMMON = [ENGINE / f"{name}.c" for name in shared.MODULES] + [HERE / "vwin32.c", HERE / "store.c"]
PROGRAM = COMMON + [HERE / "map.c", HERE / "gui.c"]
TEST = COMMON + [HERE / "test.c"]


def write_headers(sources: list[Path]):
    shared.write_headers(OUT, sources, "cp1250")
    sine = [str(round(16384 * math.sin(math.pi * i / 360))) for i in range(720)]        # half degrees
    (OUT / "sine.h").write_text("static const short SINE[720] = {\n" + ",\n".join(
        ", ".join(sine[i:i + 12]) for i in range(0, 720, 12)) + "};\n", "ascii")


def run(*command):
    result = subprocess.run([str(c) for c in command], cwd=OUT, capture_output=True, text=True)
    text = (result.stdout + result.stderr).strip()
    if text:
        print(text)
    if result.returncode:
        sys.exit(f"{Path(command[0]).name} failed")


def build(name: str, sources: list[Path], console: bool) -> Path:
    watcom = Path(os.environ["WATCOM"])
    tools = watcom / ("binnt64" if (watcom / "binnt64").is_dir() else "binnt")
    folders = [watcom / "h", watcom / "h" / "nt", OUT, ENGINE, HERE]
    options = ["-q", "-bt=nt", "-bm", "-3r", "-os", "-zq", "-w3", "-we", "-wcd=303", "-dWIN9X"]
    options += [f"-i={folder}" for folder in folders]
    jobs = [subprocess.Popen([str(tools / "wcc386"), *options, f"-fo={OUT / (source.stem + '.obj')}", str(source)],
                             cwd=OUT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for source in sources]
    failed = False
    for job in jobs:
        text = job.communicate()[0].strip()
        if text:
            print(text)
        failed |= job.returncode != 0
    if failed:
        sys.exit("The compiler reported errors")
    exe = OUT / f"{name}.exe"
    script = [f"name '{exe}'", "format windows nt", f"runtime {'console' if console else 'windows'}=4.0",
              f"libpath '{watcom / 'lib386'}'", f"libpath '{watcom / 'lib386' / 'nt'}'",
              "option quiet, map, stack=262144",
              "library kernel32, user32, gdi32, comctl32, comdlg32, shell32, ole32"]
    script += [f"file '{OUT / (source.stem + '.obj')}'" for source in sources]
    (OUT / f"{name}.lnk").write_text("\n".join(script) + "\n", "ascii")
    run(tools / "wlink", f"@{OUT / (name + '.lnk')}")
    if not console:
        run(tools / "wrc", "-q", "-bt=nt", f"-i={watcom / 'h' / 'nt'}", f"-i={HERE}",
            f"-fo={OUT / 'sloppy.res'}", HERE / "sloppy.rc", exe)
    return exe


def imports(path: Path) -> dict[str, list[str]]:
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 60)[0]
    sections, optional = struct.unpack_from("<H12xH", data, pe + 6)
    system = struct.unpack_from("<HH", data, pe + 24 + 48)
    if system != (4, 0):
        sys.exit(f"The program asks for Windows {system[0]}.{system[1]}")
    table = [struct.unpack_from("<8sIIII", data, pe + 24 + optional + 40 * i) for i in range(sections)]

    def at(rva):
        return next(rva - a + p for _, s, a, r, p in table if a <= rva < a + max(s, r))

    def text(rva):
        start = at(rva)
        return data[start:data.index(b"\0", start)].decode("ascii")
    found, entry = {}, at(struct.unpack_from("<I", data, pe + 24 + 104)[0])
    while (row := struct.unpack_from("<5I", data, entry))[3]:
        thunk = at(row[0] or row[4])
        names = found.setdefault(text(row[3]).lower(), [])
        while value := struct.unpack_from("<I", data, thunk)[0]:
            names.append(f"#{value & 0xFFFF}" if value >> 31 else text(value + 2))
            thunk += 4
        entry += 20
    return found


def check(path: Path):
    allowed = {}
    for line in (HERE / "windows95.txt").read_text("ascii").splitlines():
        if line and not line.startswith("#"):
            library, names = line.split(":")
            allowed.setdefault(library, set()).update(names.split())
    wrong = [f"{library}: {name}" for library, names in imports(path).items() for name in names
             if name not in allowed.get(library, ())]
    if wrong:
        sys.exit("Not known to exist in Windows 95:\n" + "\n".join(wrong))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    test = "--test" in sys.argv
    write_headers(TEST if test else PROGRAM)
    if test:
        print(build("sdtest", TEST, True))
        return
    exe = build("SloppyDoctor-win9x", PROGRAM, False)
    check(exe)
    print(exe, exe.stat().st_size)


if __name__ == "__main__":
    main()
