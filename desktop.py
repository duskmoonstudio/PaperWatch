r"""Paper Watch as a desktop app.

Two cooperating processes:
  • the main process runs the server, the scheduled journal checks and the tray icon;
  • the window runs in a separate process (Microsoft Edge WebView2 on Windows).
If the window cannot start or crashes, Paper Watch says so in the log and opens in your web
browser instead, so it never fails silently. Everything is logged to data\paperwatch.log.

    pythonw desktop.py              normal start (no console window)
    pythonw desktop.py --hidden     start in the tray only (used by "Start with Windows")
    python  desktop.py --diagnose   check the installation, then start with messages shown
    python  desktop.py --install    create Desktop + Start Menu shortcuts
    python  desktop.py --uninstall  remove the shortcuts (your data is kept)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

import paths
HERE = paths.APP_DIR                               # the folder the user sees
RES = paths.RES                                    # icons and web files (inside the .exe when frozen)
PORT = int(os.getenv("PAPER_WATCH_PORT", "5055"))
URL = f"http://127.0.0.1:{PORT}/"
ICON_ICO = RES / "static" / "icon.ico"
ICON_PNG = RES / "static" / "icon.png"
TITLE = "Paper Watch"
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
DATA = paths.DATA
LOG = DATA / "paperwatch.log"
WINDOW_TIMEOUT = int(os.getenv("PAPER_WATCH_WINDOW_TIMEOUT", "60"))   # seconds for the window to load before falling back to the browser
ROLE = "app"
_logf = None


# ------------------------------------------------------------------ logging (works with pythonw, which has no console)
def setup_logging(role):
    global _logf, ROLE
    ROLE = role
    DATA.mkdir(parents=True, exist_ok=True)
    _logf = open(LOG, "a", buffering=1, encoding="utf-8", errors="replace")
    has_console = sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)()
    if not has_console:
        sys.stdout = sys.stderr = _logf
    import faulthandler                                   # even hard crashes leave a trace in the log
    faulthandler.enable(_logf)
    log(f"starting — Python {sys.version.split()[0]} ({sys.executable})")


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} [{ROLE}] {msg}"
    if _logf:
        _logf.write(line + "\n")
    if sys.stdout is not None and sys.stdout is not _logf:
        print(line, flush=True)


def alert(msg, title=TITLE):
    """Message box on Windows (there is no console under pythonw), print elsewhere."""
    log(f"message: {msg}")
    if IS_WIN:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg, title, 0x40 | 0x10000)      # info icon, foreground
    elif IS_MAC:
        q = lambda t: t.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(["osascript", "-e", f'display dialog "{q(msg)}" with title "{q(title)}" buttons {{"OK"}} '
                        'default button 1 with icon note'], capture_output=True)
    else:
        print(f"{title}: {msg}")


def open_path(path):
    path = str(path)
    if IS_WIN:
        os.startfile(path)                                # default PDF viewer / Explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ------------------------------------------------------------------ the window: Paper Watch's own window first
def webview2_version():
    """Version of Microsoft's WebView2 runtime (part of Windows 10/11), or None. Windows only."""
    if not IS_WIN:
        return None
    try:
        import winreg
    except ImportError:
        return None
    guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive, key in ((winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
                      (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
                      (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}")):
        try:
            with winreg.OpenKey(hive, key) as h:
                v = winreg.QueryValueEx(h, "pv")[0]
                if v and v != "0.0.0.0":
                    return v
        except OSError:
            pass
    return None


def webview_available():
    try:
        import importlib.util
        return importlib.util.find_spec("webview") is not None
    except Exception:
        return False


def window_choice():
    """'webview' = Paper Watch's own window (WebView2 on Windows, WebKit on a Mac); 'app' = Edge/Chrome app window.
    Settings → 'How Paper Watch opens' (window_mode) or PAPER_WATCH_WINDOW can force one."""
    forced = os.getenv("PAPER_WATCH_WINDOW")
    if not forced:
        try:
            forced = json.loads((DATA / "settings.json").read_text(encoding="utf-8")).get("window_mode")
        except Exception:
            forced = None
    if forced in ("app", "webview"):
        return forced
    if IS_MAC:
        return "webview"
    if IS_WIN and webview_available() and webview2_version():
        return "webview"
    return "app"


# ------------------------------------------------------------------ the fallback window: Edge/Chrome "app mode"
def find_app_browser():
    """Microsoft Edge (built into Windows 10/11) or Google Chrome, used as a stand-alone app window."""
    forced = os.getenv("PAPER_WATCH_BROWSER")
    if forced:
        return forced if (Path(forced).exists() or shutil.which(forced)) else None
    cands = []
    if IS_WIN:
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
            if base:
                cands += [Path(base) / "Microsoft/Edge/Application/msedge.exe",
                          Path(base) / "Google/Chrome/Application/chrome.exe"]
        try:
            import winreg
            for exe in ("msedge.exe", "chrome.exe"):
                for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                    try:
                        with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                            cands.append(Path(winreg.QueryValue(k, None)))
                    except OSError:
                        pass
        except ImportError:
            pass
    elif sys.platform == "darwin":
        cands += [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
                  Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")]
    for c in cands:
        if c and c.exists():
            return str(c)
    for name in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def app_window_cmd(browser):
    return [browser, f"--app={URL}", f"--user-data-dir={DATA / 'window-profile'}", "--no-first-run",
            "--no-default-browser-check", "--disable-session-crashed-bubble", "--hide-crash-restore-bubble",
            "--window-size=1380,900", "--disable-features=Translate"]


def bring_to_front():
    """Raise the existing Paper Watch window (Windows). Returns True if found."""
    if not IS_WIN:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            n = u.GetWindowTextLengthW(hwnd)
            if n and u.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(n + 1)
                u.GetWindowTextW(hwnd, buf, n + 1)
                if buf.value.startswith(TITLE):
                    found.append(hwnd)
            return True
        u.EnumWindows(each, 0)
        if found:
            u.ShowWindow(found[0], 9)                     # SW_RESTORE
            u.SetForegroundWindow(found[0])
            return True
    except Exception as e:
        log(f"bring to front failed: {e}")
    return False


_pick_lock = threading.Lock()


def pick_folder_dialog():
    """Native 'choose folder' dialog, shown on top of everything."""
    with _pick_lock:
        if IS_MAC:                                        # macOS: Finder's own dialog (tk can't run off the main thread)
            try:
                r = subprocess.run(["osascript", "-e", 'tell application "System Events" to activate', "-e",
                                    'POSIX path of (choose folder with prompt "Choose the folder with your PDFs")'],
                                   capture_output=True, text=True, timeout=600)
                return r.stdout.strip().rstrip("/") if r.returncode == 0 else ""
            except Exception as e:
                log(f"mac folder dialog failed: {e!r}")
                return ""
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            root.update()
            path = filedialog.askdirectory(parent=root, title="Choose the folder with your PDFs", mustexist=True)
            root.destroy()
            return os.path.normpath(path) if path else ""
        except Exception as e:
            log(f"tk folder dialog failed: {e!r}")
        if IS_WIN:                                        # fallback: Windows' own dialog through PowerShell
            try:
                ps = ("Add-Type -AssemblyName System.Windows.Forms; $f = New-Object System.Windows.Forms.FolderBrowserDialog;"
                      "$f.Description = 'Choose the folder with your PDFs'; $o = New-Object System.Windows.Forms.Form;"
                      "$o.TopMost = $true; if ($f.ShowDialog($o) -eq 'OK') { $f.SelectedPath }")
                r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True,
                                   text=True, timeout=600, creationflags=0x08000000)
                return r.stdout.strip()
            except Exception as e:
                log(f"PowerShell folder dialog failed: {e!r}")
        return ""


# ------------------------------------------------------------------ talking to a running copy (never through a proxy)
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def local(path, method="GET", timeout=2.0):
    req = urllib.request.Request(URL + path, method=method, data=b"" if method == "POST" else None)
    with _LOCAL.open(req, timeout=timeout) as r:
        return json.load(r)


def running_version():
    try:
        return local("api/version", timeout=1.5).get("version")
    except Exception:
        return None


def port_busy():
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", PORT)) == 0


# ------------------------------------------------------------------ Windows shortcuts
def _ps(script):
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                   check=True, capture_output=True, creationflags=0x08000000)   # no console flash


def _q(p):                                                   # quote for a PowerShell single-quoted string
    return str(p).replace("'", "''")


def shortcut(folder, args="", remove=False):
    """folder: 'Desktop', 'Programs' (Start Menu) or 'Startup'."""
    lnk = f"(Join-Path ([Environment]::GetFolderPath('{folder}')) 'Paper Watch.lnk')"
    if remove:
        _ps(f"$l={lnk}; if (Test-Path $l) {{ Remove-Item $l }}")
        return
    exe = Path(sys.executable)
    if paths.FROZEN:                                         # PaperWatch.exe: the shortcut points straight at it
        target, arguments, icon = exe, args, f"{exe},0"
    else:
        pyw = exe.with_name("pythonw.exe")
        target = pyw if pyw.exists() else exe
        arguments, icon = f'"{HERE / "desktop.py"}" {args}', str(ICON_ICO)
    _ps(f"$l={lnk}; $s=(New-Object -ComObject WScript.Shell).CreateShortcut($l);"
        f"$s.TargetPath='{_q(target)}'; $s.Arguments='{_q(arguments)}';"
        f"$s.WorkingDirectory='{_q(HERE)}'; $s.IconLocation='{_q(icon)}';"
        f"$s.Description='Paper Watch - journal alerts and paper summaries'; $s.Save()")


def ensure_shortcuts():
    """PaperWatch.exe: create the Desktop + Start Menu shortcuts on first start, and again if the
    program was moved to another folder (the shortcuts would point at the old place)."""
    if paths.INSTALLED:                                       # the installer made (and will remove) them
        return
    mark = DATA / "shortcuts.txt"
    here = str(Path(sys.executable).resolve())
    try:
        if mark.exists() and mark.read_text(encoding="utf-8").strip() == here:
            return
        for folder in ("Desktop", "Programs"):
            shortcut(folder)
        if autostart_enabled():
            set_autostart(True)                                # repoint "Start with Windows" too
        mark.write_text(here, encoding="utf-8")
        log(f"shortcuts created for {here}")
    except Exception as e:
        log(f"could not create shortcuts: {e}")


def startup_link():
    if IS_MAC:                                            # a LaunchAgent starts it at login, in the menu bar
        return Path.home() / "Library/LaunchAgents/in.arunvt.paperwatch.plist"
    return Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Paper Watch.lnk"


def autostart_enabled():
    return (IS_WIN or (IS_MAC and paths.FROZEN)) and startup_link().exists()


def set_autostart(on):
    if IS_MAC:
        f = startup_link()
        if on:
            import plistlib
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(f, "wb") as fh:
                plistlib.dump({"Label": "in.arunvt.paperwatch", "ProgramArguments": [sys.executable, "--hidden"],
                               "RunAtLoad": True, "ProcessType": "Interactive"}, fh)
        else:
            f.unlink(missing_ok=True)
        return
    shortcut("Startup", "--hidden", remove=not on)


# ------------------------------------------------------------------ main process: server + tray + window supervisor
class DesktopApp:
    def __init__(self, hidden=False):
        self.hidden = hidden
        self.tray = None
        self.server = None
        self.child = None
        self.lock = threading.Lock()
        self.quitting = False
        self.want_show = False
        self.window_ok = False
        self.window_failed = False
        self.webview_failed = False           # own window didn't work → Edge/Chrome app window
        self.told_about_tray = False
        self.done = threading.Event()
        self.mode = None
        self.browser = None

    def notify(self, msg):
        log(f"notify: {msg}")
        if self.tray:
            try:
                self.tray.notify(msg, TITLE)
            except Exception:
                pass

    # ---- server
    def start_server(self):
        import app as appmod
        import db
        import library
        self.appmod = appmod

        @appmod.app.get("/api/desktop")
        def desktop_info():
            if self.child is not None:
                self.window_ok = True                     # the window's page has loaded
            return {"desktop": True, "picker": True, "log": str(LOG), "window": self.mode,
                    "own_window_possible": IS_MAC or (IS_WIN and webview_available() and bool(webview2_version()))}

        @appmod.app.post("/api/desktop/pick_folder")
        def desktop_pick_folder():
            return {"ok": True, "folder": pick_folder_dialog()}

        @appmod.app.post("/api/desktop/show")             # a second launch brings Paper Watch forward
        def desktop_show():
            self.show()
            return {"ok": True}

        @appmod.app.post("/api/desktop/quit")             # used by the troubleshooter to stop a stuck copy
        def desktop_quit():
            threading.Timer(0.5, self.quit).start()
            return {"ok": True}

        @appmod.app.get("/api/desktop/poll")              # the window process asks what to do
        def desktop_poll():
            show, self.want_show = self.want_show, False
            return {"show": show, "quit": self.quitting}

        @appmod.app.post("/api/desktop/loaded")           # the window process reports the page has loaded
        def desktop_loaded():
            self.window_ok = True
            log("window loaded the page")
            return {"ok": True}

        @appmod.app.post("/api/desktop/open_pdf/<int:pid>")
        def desktop_open_pdf(pid):
            p = db.one("SELECT pdf_path FROM papers WHERE id=?", (pid,))
            f = library.locate(p["pdf_path"]) if p else None
            if not f:
                return {"ok": False, "msg": "PDF not found"}, 404
            open_path(f)
            return {"ok": True}

        @appmod.app.post("/api/desktop/open/<what>")      # the to-download list or the inbox folder
        def desktop_open(what):
            if what == "list":
                path, _ = library.write_missing_list()
            elif what == "inbox":
                path = library.inbox_dir()
            elif what == "data":                          # where paperwatch.log is (for bug reports)
                path = DATA
            else:
                return {"ok": False}, 404
            open_path(path)
            return {"ok": True, "path": str(path)}

        @appmod.app.post("/api/desktop/open_folder")
        def desktop_open_folder():
            open_path(library.library_dir())
            return {"ok": True, "folder": str(library.library_dir())}

        from werkzeug.serving import make_server
        self.server = make_server("127.0.0.1", PORT, appmod.app, threaded=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        appmod.start_background(catch_up_missed=True)
        log(f"server running at {URL} (data: {db.DATA})")

    # ---- tray
    def start_tray(self):
        try:
            import pystray
            from PIL import Image
        except Exception as e:                           # any tray problem: carry on without it
            log(f"tray unavailable: {e!r}")
            return
        M = pystray.MenuItem
        items = [M("Open Paper Watch", lambda *_: self.show(), default=True),
                 M("Open in web browser", lambda *_: webbrowser.open(URL)),
                 M("Open PDF folder", lambda *_: self.open_pdf_folder()),
                 pystray.Menu.SEPARATOR]
        if IS_WIN or (IS_MAC and paths.FROZEN):
            items.append(M("Start with Windows" if IS_WIN else "Open at login", lambda *_: self.toggle_autostart(),
                           checked=lambda item: autostart_enabled()))
        items.append(M("Quit Paper Watch", lambda *_: self.quit()))
        try:
            self.tray = pystray.Icon("PaperWatch", Image.open(ICON_PNG), "Paper Watch — checking your journals",
                                     pystray.Menu(*items))
            if not IS_MAC:                               # macOS: the menu-bar icon must run on the main thread (run())
                self.tray.run_detached()
            log("tray icon running")
        except Exception as e:
            log(f"tray unavailable: {e}")
            self.tray = None

    def open_pdf_folder(self):
        import library
        open_path(library.library_dir())

    def toggle_autostart(self):
        try:
            set_autostart(not autostart_enabled())
            if self.tray:
                self.tray.update_menu()
            where = "Windows" if IS_WIN else "your Mac"
            self.notify(f"Paper Watch will start when you sign in to {where}." if autostart_enabled()
                        else f"Paper Watch will no longer start with {where}.")
        except Exception as e:
            alert(f"Could not change the startup setting:\n{e}")

    # ---- window process
    def spawn_window(self):
        with self.lock:
            if self.child and self.child.poll() is None:
                if self.mode == "app":
                    if not bring_to_front():
                        subprocess.Popen(app_window_cmd(self.browser))   # opens in the running window profile
                else:
                    self.want_show = True                # the pywebview window polls for this
                return
            self.window_ok = False
            # Paper Watch's own window (WebView2 / WebKit); Edge or Chrome in app mode if that isn't possible
            want = "app" if self.webview_failed else window_choice()
            self.browser = None if want == "webview" else find_app_browser()
            if self.browser:
                self.mode = "app"
                self.child = subprocess.Popen(app_window_cmd(self.browser), cwd=str(HERE),
                                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                log(f"app window started with {Path(self.browser).name} (pid {self.child.pid})")
            else:
                self.mode = "webview"
                flags = 0x08000000 if IS_WIN and (paths.FROZEN or Path(sys.executable).name.lower() == "pythonw.exe") else 0
                cmd = [sys.executable, "--window"] if paths.FROZEN else [sys.executable, str(HERE / "desktop.py"), "--window"]
                self.child = subprocess.Popen(cmd, cwd=str(HERE),
                                              env=os.environ.copy(), creationflags=flags)
                log(f"window process started (pid {self.child.pid})")
            threading.Thread(target=self.supervise, args=(self.child,), daemon=True).start()

    def supervise(self, proc):
        start = time.time()
        while proc.poll() is None:
            if not self.window_ok and time.time() - start > WINDOW_TIMEOUT and not self.quitting:
                log(f"window did not load within {WINDOW_TIMEOUT} s — stopping it")
                proc.kill()
                break
            time.sleep(0.5)
        code = proc.wait()
        log(f"window process ended (exit code {code})")
        if self.quitting:
            return
        if code == 0 and not self.window_ok and self.mode == "app":
            for _ in range(30):                          # the page may still load in a hand-over process
                if self.window_ok:
                    break
                time.sleep(0.5)
            if self.window_ok and time.time() - start < 20:
                log("app window is running in another browser process")
                return
        if (code != 0 or not self.window_ok) and self.mode == "webview" and not self.webview_failed and find_app_browser():
            self.webview_failed = True
            log("Paper Watch's own window could not run → using an Edge/Chrome app window instead")
            self.spawn_window()
            return
        if code != 0 or not self.window_ok:
            self.window_failed = True
            log("window could not run → opening Paper Watch in the web browser")
            webbrowser.open(URL)
            if self.tray:
                self.notify("The Paper Watch window couldn't open, so it opened in your web browser instead. "
                            "Details are in data\\paperwatch.log.")
            else:
                alert("The Paper Watch window couldn't open, so Paper Watch is running in your web browser.\n\n"
                      "Close this message to stop Paper Watch.\n\nDetails: " + str(LOG))
                self.quit()
        elif not self.tray:
            self.quit()                                  # window closed and no tray → stop
        elif not self.told_about_tray:
            self.told_about_tray = True
            self.notify("Paper Watch is still running in the menu bar and will check your journals on schedule. "
                        "Click its icon there to open it again or quit." if IS_MAC else
                        "Paper Watch is still running in the tray and will check your journals on schedule. "
                        "Right-click the tray icon to quit.")

    def show(self):
        if self.window_failed:
            webbrowser.open(URL)
        else:
            self.spawn_window()

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        log("quitting")
        try:
            if self.child and self.child.poll() is None:
                if self.mode == "app":
                    self.child.terminate()
                try:
                    self.child.wait(timeout=3)            # the pywebview window sees "quit" on its next poll
                except subprocess.TimeoutExpired:
                    self.child.kill()
            if self.tray:
                self.tray.stop()
            if self.server:
                self.server.shutdown()
            self.appmod.sched.shutdown(wait=False)
        except Exception as e:
            log(f"while quitting: {e}")
        self.done.set()

    def run(self):
        if IS_WIN:
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PaperWatch.Desktop")
            except Exception:
                pass
        self.start_server()
        self.start_tray()
        if not self.hidden:
            self.spawn_window()
        elif not self.tray:
            webbrowser.open(URL)
        if IS_MAC and self.tray:
            try:
                self.tray.run()                           # menu-bar icon on the main thread until Quit
            except Exception as e:
                log(f"menu-bar icon stopped: {e}")
                self.tray = None
        self.done.wait()
        log("stopped")


# ------------------------------------------------------------------ window process
def run_window():
    setup_logging("window")
    if IS_WIN:
        try:                                              # own taskbar button + icon, not Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PaperWatch.Desktop")
        except Exception:
            pass
    try:
        import webview
    except Exception as e:
        log(f"cannot load the window library: {e!r}")
        sys.exit(2)

    class Api:                                            # called from the page via window.pywebview.api
        def pick_folder(self):
            kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
            res = win.create_file_dialog(kind)
            return (res[0] if isinstance(res, (list, tuple)) else res) if res else ""

    def on_loaded():
        try:
            local("api/desktop/loaded", "POST")
        except Exception as e:
            log(f"could not report load: {e}")
        if not getattr(on_loaded, "started", False):
            on_loaded.started = True
            threading.Thread(target=poll, daemon=True).start()

    def on_shown():
        if not IS_WIN:
            return
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PaperWatch.Desktop")
            u = ctypes.windll.user32
            hwnd = u.FindWindowW(None, TITLE)
            for size, which in ((32, 1), (16, 0)):
                h = u.LoadImageW(None, str(ICON_ICO), 1, size, size, 0x10)
                if hwnd and h:
                    u.SendMessageW(hwnd, 0x0080, which, h)
        except Exception:
            pass

    def poll():
        misses = 0
        while True:
            time.sleep(1.2)
            try:
                r = local("api/desktop/poll", timeout=3)
                misses = 0
            except Exception:
                misses += 1
                if misses > 10:                           # main process is gone
                    log("lost contact with Paper Watch — closing the window")
                    win.destroy()
                    return
                continue
            if r.get("quit"):
                win.destroy()
                return
            if r.get("show"):
                win.show()
                win.restore()

    webview.settings["ALLOW_DOWNLOADS"] = True           # .tex / .zip / CSV downloads
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    win = webview.create_window(TITLE, URL, js_api=Api(), width=1380, height=900, min_size=(900, 620),
                                background_color="#f6f4ef", text_select=True)
    win.events.loaded += on_loaded
    win.events.shown += on_shown
    try:
        opts = dict(private_mode=False, storage_path=str(DATA / "webview"), icon=str(ICON_PNG))
        if IS_WIN:
            opts["gui"] = "edgechromium"                  # WebView2 only: never the old Internet Explorer engine
            log(f"own window with WebView2 {webview2_version() or '(version unknown)'}")
        webview.start(**opts)
    except Exception:
        log("window failed:\n" + traceback.format_exc())
        sys.exit(1)
    log("window closed by the user")


# ------------------------------------------------------------------ troubleshooting
def diagnose():
    import platform
    import socket
    ok, bad = "  OK  ", "  !!  "
    print("\n  Paper Watch — checking the installation\n")
    print(f"{ok}Windows/OS: {platform.platform()}")
    print(f"{ok}Python {sys.version.split()[0]} ({platform.architecture()[0]}) at {sys.executable}")
    if sys.version_info < (3, 10):
        print(f"{bad}Python 3.10 or newer is needed. Install it from python.org and run 'Install Paper Watch.bat' again.")
    print(f"{ok}Paper Watch folder: {HERE}")
    try:
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / ".write_test").write_text("x")
        (DATA / ".write_test").unlink()
        print(f"{ok}Data folder is writable: {DATA}")
    except Exception as e:
        print(f"{bad}Cannot write to the data folder {DATA}: {e}\n        Move the Paper Watch folder somewhere you own (e.g. Documents).")
    for mod, pip_name in [("flask", "flask"), ("apscheduler", "apscheduler"), ("pymupdf", "pymupdf"),
                          ("anthropic", "anthropic"), ("requests", "requests"), ("pystray", "pystray"),
                          ("PIL", "pillow"), ("tkinter", "tkinter (folder dialog)")]:
        try:
            m = __import__(mod)
            print(f"{ok}{pip_name} {getattr(m, '__version__', '')}")
        except Exception as e:
            print(f"{bad}{pip_name} cannot be loaded: {e.__class__.__name__}: {str(e)[:160]}")
    if IS_WIN:
        wv = webview2_version()
        print(f"{ok}Microsoft Edge WebView2 runtime {wv}" if wv else
              f"{bad}Microsoft Edge WebView2 runtime not found. Paper Watch will use an Edge/Chrome window instead.\n"
              "        For Paper Watch's own window, install the 'Evergreen Bootstrapper' from "
              "https://developer.microsoft.com/microsoft-edge/webview2/")
        print(f"{ok}Window library (pywebview) available" if webview_available() else
              f"{bad}Window library (pywebview) missing. Paper Watch will use an Edge/Chrome window instead.")
    print(f"{ok}Window used: " + ("Paper Watch's own window" if window_choice() == "webview" else "Edge/Chrome app window"))
    b = find_app_browser()
    print(f"{ok}Fallback window: {Path(b).name} app mode ({b})" if b else
          f"{bad}Neither Microsoft Edge nor Google Chrome found — Paper Watch will try another window or your browser.")
    proxies = {k: v for k, v in urllib.request.getproxies().items() if k in ("http", "https")}
    print(f"{ok}Network proxy: {proxies or 'none'} (Paper Watch talks to itself without it)")
    v = running_version()
    if v:
        print(f"{bad}A Paper Watch (version {v}) is already running — probably stuck in the background.")
        try:
            local("api/desktop/quit", "POST")
            time.sleep(2)
            print(f"{ok}Stopped it.")
        except Exception:
            print("        It doesn't respond to a stop request. Close its window, or end 'pythonw.exe' in Task Manager.")
    elif port_busy():
        print(f"{bad}Another program is using port {PORT}. Close it or restart the computer.")
    else:
        print(f"{ok}Port {PORT} is free")
    if LOG.exists():
        lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]
        print("\n  Last lines of data\\paperwatch.log:\n" + "\n".join("    " + l for l in lines))
    print("\n  Starting Paper Watch with all messages shown in this window …\n")


def main():
    ap = argparse.ArgumentParser(description="Paper Watch desktop app")
    ap.add_argument("--hidden", action="store_true", help="start in the tray without opening the window")
    ap.add_argument("--window", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--diagnose", action="store_true", help="check the installation and start with messages shown")
    ap.add_argument("--install", action="store_true", help="create Desktop and Start Menu shortcuts")
    ap.add_argument("--uninstall", action="store_true", help="remove shortcuts (keeps your data)")
    a = ap.parse_args()

    if a.window:
        return run_window()
    if a.install or a.uninstall:
        if not IS_WIN:
            print("Shortcuts are only created on Windows.")
            return
        for folder in ("Desktop", "Programs"):
            shortcut(folder, remove=a.uninstall)
        if a.uninstall:
            set_autostart(False)
        print("Shortcuts removed." if a.uninstall else "Shortcuts created on the Desktop and in the Start Menu.")
        return
    if a.diagnose:
        if IS_WIN and paths.FROZEN and sys.stdout is None:    # PaperWatch.exe has no console: open one
            import ctypes
            ctypes.windll.kernel32.AllocConsole()
            sys.stdout = sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        diagnose()

    setup_logging("app")
    if IS_WIN and paths.FROZEN and not a.hidden:
        ensure_shortcuts()
    v = running_version()
    if v:                                                 # already running → bring it forward
        log(f"Paper Watch {v} is already running — asking it to show itself")
        try:
            local("api/desktop/show", "POST", timeout=3)
        except Exception:
            webbrowser.open(URL)                          # it is the browser version (start_windows.bat)
        return
    if port_busy():
        alert(f"Another program is using port {PORT}, so Paper Watch can't start.\n"
              "Close it (or restart the computer) and try again.")
        return
    try:
        DesktopApp(hidden=a.hidden).run()
    except Exception as e:
        log("stopped by an error:\n" + traceback.format_exc())
        alert(f"Paper Watch stopped because of an error:\n\n{e}\n\nDetails are in {LOG}")
    finally:
        os._exit(0)


if __name__ == "__main__":
    main()
