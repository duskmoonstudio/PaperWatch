# PyInstaller recipe for PaperWatch.exe — run "Build PaperWatch.exe.bat" (Windows) instead of calling this directly.
import sys
import importlib.util
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

modules = ["app", "tools", "db", "paths", "phone", "dlist", "governor", "jobs", "watcher", "library", "importer", "sync", "graph", "latex",
           "writer", "research", "search", "quartiles", "llm", "fetch_extract", "sources", "papers", "agent"]
hidden = modules + collect_submodules("apscheduler") + ["segno", "tzlocal", "tkinter", "tkinter.filedialog"]
binaries, wv_datas = [], []
if sys.platform == "win32":
    hidden += ["pystray._win32", "pystray._util", "pystray._util.win32", "pystray._base"]
    if importlib.util.find_spec("webview"):                # Paper Watch's own window (WebView2); skipped if not installed
        hidden += ["webview", "webview.platforms.winforms", "webview.platforms.edgechromium", "clr", "clr_loader",
                   "pythonnet", "proxy_tools", "bottle"]
        for pkg in ("webview", "pythonnet", "clr_loader"):
            if importlib.util.find_spec(pkg):
                wv_datas += collect_data_files(pkg)
                binaries += collect_dynamic_libs(pkg)
elif sys.platform == "darwin":                             # menu-bar icon + native (WebKit) window
    hidden += ["pystray._darwin", "pystray._base", "webview", "webview.platforms.cocoa"]
else:
    hidden += ["pystray._xorg", "pystray._appindicator", "pystray._gtk", "pystray._base"]
try:
    hidden += collect_submodules("tzdata")
except Exception:
    pass
datas = [("static", "static")] + copy_metadata("apscheduler") + wv_datas      # APScheduler finds its triggers through package metadata

a = Analysis(["desktop.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["matplotlib", "numpy.tests", "IPython", "pytest"] if sys.platform == "win32" else [],
             noarchive=False)
# shown in the .exe's Properties → Details on Windows
import re
from datetime import date as _date
_year = _date.today().year
_v = re.search(r'APP_VERSION = "(\d+)\.(\d+)\.(\d+)', open("app.py", encoding="utf-8").read()).groups()
open(".version_info.txt", "w", encoding="utf-8").write(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({_v[0]}, {_v[1]}, {_v[2]}, 0), prodvers=({_v[0]}, {_v[1]}, {_v[2]}, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Arun V T'),
    StringStruct('FileDescription', 'Paper Watch - journal alerts and paper summaries'),
    StringStruct('FileVersion', '{".".join(_v)}'),
    StringStruct('InternalName', 'PaperWatch'),
    StringStruct('LegalCopyright', 'Copyright (c) {_year} Arun V T'),
    StringStruct('OriginalFilename', 'PaperWatch.exe'),
    StringStruct('ProductName', 'Paper Watch'),
    StringStruct('ProductVersion', '{".".join(_v)}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""")

_full = re.search(r'APP_VERSION = "([^"]+)"', open("app.py", encoding="utf-8").read()).group(1)
open(".app_version.iss", "w", encoding="utf-8").write(               # read by installer.iss
    f'#define AppVersion "{_full}"\n#define AppVersionNum "{".".join(_v)}.0"\n')

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="PaperWatch",
          icon="static/icon.icns" if sys.platform == "darwin" else "static/icon.ico",
          console=False,                                   # no black console window
          version=".version_info.txt" if sys.platform == "win32" else None,
          upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="PaperWatch", upx=False)

if sys.platform == "darwin":                               # macOS: "Paper Watch.app", living in the menu bar
    app = BUNDLE(coll, name="Paper Watch.app", icon="static/icon.icns", bundle_identifier="in.arunvt.paperwatch",
                 version=_full, info_plist={
                     "CFBundleName": "Paper Watch", "CFBundleDisplayName": "Paper Watch",
                     "CFBundleShortVersionString": _full, "CFBundleVersion": ".".join(_v),
                     "NSHumanReadableCopyright": f"Copyright © {_year} Arun V T",
                     "LSUIElement": True,                  # menu-bar app: no second Dock icon for the window
                     "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True,
                     "NSAppleEventsUsageDescription": "Paper Watch uses Finder to let you choose a folder of PDFs."})
