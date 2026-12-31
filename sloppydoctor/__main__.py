import sys

try:
    from sloppydoctor.gui import main
except ImportError as e:            # without a console the reason would stay invisible
    if sys.stderr is None or sys.executable.lower().endswith("pythonw.exe"):
        from tkinter import Tk, messagebox
        Tk().withdraw()
        messagebox.showerror("Sloppy Doctor", str(e))
    raise

if __name__ == "__main__":
    main()
