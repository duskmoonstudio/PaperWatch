"""Where Paper Watch's files are, both when run from source (python desktop.py) and as PaperWatch.exe."""
from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))                 # True inside PaperWatch.exe (PyInstaller)
# read-only program files (static/, icons)
RES = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
# the folder the user sees: next to PaperWatch.exe, or the source folder
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent
# installed with PaperWatch-Setup.exe (the installer leaves this marker next to the program)
MAC_APP = FROZEN and sys.platform == "darwin"              # "Paper Watch.app" (its own folder isn't for data)
INSTALLED = MAC_APP or (FROZEN and (APP_DIR / "installed.txt").exists())
USER_DATA = (Path.home() / "Library" / "Application Support" / "Paper Watch" / "data" if sys.platform == "darwin"
             else Path(os.getenv("LOCALAPPDATA") or Path.home()) / "PaperWatch" / "data")


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        t = d / ".write_test"
        t.write_text("x")
        t.unlink()
        return True
    except OSError:
        return False


def _data_dir() -> Path:
    if os.getenv("PAPER_AGENT_DATA"):
        return Path(os.environ["PAPER_AGENT_DATA"])
    d = APP_DIR / "data"                                       # next to the program (keeps an older install's data)
    if not FROZEN:
        return d
    if INSTALLED:                       # papers stay in the user's own folder; the uninstaller asks before deleting them
        return USER_DATA
    # PaperWatch.exe built inside an older Paper Watch folder (…\Paper Watch\PaperWatch\PaperWatch.exe):
    # keep using that install's papers, settings and PDFs
    if not (d / "papers.db").exists() and (APP_DIR.parent / "data" / "papers.db").exists():
        return APP_DIR.parent / "data"
    if _writable(d):
        return d
    # e.g. the program was put in C:\Program Files — keep the data in the user's own folder instead
    return USER_DATA


DATA = _data_dir()


def documents_dir() -> Path:
    """The user's Documents folder (also when Windows moved it into OneDrive)."""
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders") as k:
                return Path(winreg.QueryValueEx(k, "Personal")[0])
        except OSError:
            pass
    return Path.home() / "Documents"


def default_library() -> Path:
    """Where renamed PDFs go when no folder is set in Settings: easy to find for an installed program."""
    return documents_dir() / "Paper Watch library" if INSTALLED else DATA / "library"
