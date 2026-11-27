"""Local PDF library: every downloaded paper is kept as  Firstauthor_et al.(year)_Title.pdf"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import db

_BAD = r'[<>:"/\\|?*\x00-\x1f]'          # characters not allowed in Windows/macOS/Linux file names


def _surname(name: str) -> str:
    name = (name or "").strip()
    if "," in name:                         # "Family, Given"
        return name.split(",")[0].strip() or "Anon"
    parts = name.split()
    return parts[-1] if parts else "Anon"


def nice_name(p) -> str:
    """e.g.  Smith_et al.(2024)_Heat transfer in rotating channels.pdf"""
    authors = [a for a in (p.get("authors") or []) if a and a.strip()]
    if not authors and not (p.get("pub_date") or "")[:4]:     # unidentified file: keep its own name
        own = " ".join(re.sub(_BAD, " ", re.sub(r"<[^>]+>", "", p.get("title") or "Untitled")).split())[:150]
        return own.rstrip(" ._-") + ".pdf"
    first = re.sub(_BAD, "", _surname(authors[0])) if authors else "Anon"
    etal = "_et al." if len(authors) > 1 else ""
    year = (p.get("pub_date") or "")[:4] or "n.d."
    title = re.sub(r"<[^>]+>", "", p.get("title") or "Untitled")
    title = " ".join(re.sub(_BAD, " ", title).split())
    name = f"{first}{etal}({year})_{title}"
    if len(name) > 150:                     # keep full paths under Windows' 260-character limit
        name = name[:150]
    return name.rstrip(" ._-") + ".pdf"


def library_dir(watch=None) -> Path:
    s = db.get_settings()
    import paths
    base = Path(s["library_folder"]).expanduser() if s.get("library_folder") else paths.default_library()
    if s.get("library_subfolders") and watch and watch.get("name"):
        base = base / (re.sub(_BAD, "", watch["name"]).strip(" .") or "Watch")
    base.mkdir(parents=True, exist_ok=True)
    return base


def locate(path):
    """Find a stored PDF even after the app/data folder was moved: same file name inside the data
    folder or the library folder. Returns a Path or None."""
    if not path:
        return None
    pth = Path(path)
    if pth.exists():
        return pth
    for base in {db.DATA, library_dir()}:
        hits = list(Path(base).rglob(pth.name))
        if hits:
            return hits[0]
    return None


def file_pdf(p, watch=None):
    """Move a paper's PDF into the library under its readable name. Returns the path (or None)."""
    if p.get("keep_in_place"):              # imported with "leave files where they are": never move them
        return locate(p.get("pdf_path"))
    src = locate(p.get("pdf_path"))
    if src and str(src) != p.get("pdf_path"):
        db.update("papers", p["id"], pdf_path=str(src))
        p["pdf_path"] = str(src)
    if not src or not src.exists():
        return None
    folder = library_dir(watch)
    name = nice_name(p)
    dest = folder / name
    if src.resolve() == dest.resolve():
        return src
    n = 2
    while dest.exists():
        if dest.stat().st_size == src.stat().st_size:      # same paper already filed
            break
        dest = folder / name.replace(".pdf", f" ({n}).pdf")
        n += 1
    try:
        if dest.exists():
            src.unlink()
        else:
            shutil.move(str(src), str(dest))
    except OSError as e:                     # e.g. the PDF is open in a viewer on Windows
        print(f"could not move {src.name}: {e}")
        return src
    db.update("papers", p["id"], pdf_path=str(dest))
    p["pdf_path"] = str(dest)
    return dest


def organise_all(progress=lambda m: None):
    """File every stored PDF that isn't yet in the library under its readable name."""
    watches = {w["id"]: w for w in db.query("SELECT * FROM watches")}
    moved = 0
    for p in db.query("SELECT * FROM papers WHERE pdf_path IS NOT NULL AND pdf_path!='' AND COALESCE(keep_in_place,0)=0"):
        w = watches.get(p["watch_id"])
        if locate(p["pdf_path"]) and Path(p["pdf_path"]) != library_dir(w) / nice_name(p):
            before = p["pdf_path"]
            if str(file_pdf(p, w)) != before:
                moved += 1
                progress(f"Filed {moved}: {Path(p['pdf_path']).name[:70]}")
    return {"moved": moved, "folder": str(library_dir())}


# ------------------------------------------------------------------ papers the app could not download
LIST_NAME = "_Papers to download manually.txt"
INBOX_NAME = "_Inbox - put PDFs you downloaded here"


def inbox_dir():
    p = library_dir() / INBOX_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def missing_papers(watch_id=None):
    """Relevant papers with a DOI whose PDF could not be downloaded automatically."""
    sql = ("SELECT p.*, w.name AS watch_name FROM papers p JOIN watches w ON w.id=p.watch_id "
           "WHERE p.status!='filtered' AND p.doi!=''")
    rows = db.query(sql + (" AND p.watch_id=?" if watch_id else ""), (watch_id,) if watch_id else ())
    out = [r for r in rows if not locate(r.get("pdf_path"))
           and (r["status"] in ("no_pdf", "summarized_abstract") or (r.get("attempts") or 0) > 0)]
    out.sort(key=lambda r: (r["watch_name"].lower(), (r.get("journal") or "").lower(), r.get("pub_date") or ""), reverse=False)
    return out


def missing_text(rows, inbox, unrecognised=()):
    from datetime import datetime
    L = [f"Papers Paper Watch could not download — updated {datetime.now():%d %b %Y, %H:%M}", "",
         "How to add them:",
         "  1. Open each link below (on the institute network, or with the library's remote access).",
         "  2. Save the PDF into this folder:",
         f"       {inbox}",
         "  3. Paper Watch recognises each PDF (by its DOI or title), files it under the right paper with a",
         "     readable name, and reads it — at the next check, or when you press 'Check inbox' in the app.", ""]
    if not rows:
        L += ["Nothing to download — every relevant paper has its PDF."]
    current = None
    for i, r in enumerate(rows, 1):
        if r["watch_name"] != current:
            current = r["watch_name"]
            n = sum(1 for x in rows if x["watch_name"] == current)
            L += ["", f"=== {current} ({n} paper{'s' if n != 1 else ''}) ===", ""]
        a = r.get("authors") or []
        who = (", ".join(a[:3]) + (" et al." if len(a) > 3 else "")) or "Unknown authors"
        L += [f"{i}. {r['title']}",
              f"   {who} — {r.get('journal') or 'journal unknown'} ({(r.get('pub_date') or '')[:4] or 'n.d.'})",
              f"   https://doi.org/{r['doi']}",
              f"   Why it failed: {r.get('note') or 'no PDF access from this network'}", ""]
    if unrecognised:
        L += ["", "=== PDFs in the inbox that could not be matched to a paper ===",
              "    (no DOI or title found — use 'Import my PDFs' in the app to add them as new papers)", ""]
        L += [f"  - {name}" for name in unrecognised]
    return "\n".join(L) + "\n"


def write_missing_list():
    """Keep the text file in the PDF library folder up to date. Returns (path, number of papers)."""
    rows = missing_papers()
    inbox = inbox_dir()
    left = sorted(f.name for f in inbox.rglob("*") if f.suffix.lower() == ".pdf")
    path = library_dir() / LIST_NAME
    text = missing_text(rows, inbox, left)
    with open(path, "w", encoding="utf-8-sig", newline="\r\n" if os.name == "nt" else "\n") as fh:
        fh.write(text)                                  # utf-8 with BOM: opens correctly in Notepad
    return path, len(rows)


def attach_pdf(p, src: Path, move=False, note="PDF added by you"):
    """Give an existing paper its PDF (copied or moved from src) and file it with a readable name."""
    import hashlib
    h = hashlib.sha1(Path(src).read_bytes()).hexdigest()
    dest = db.DATA / "pdfs" / f"added_{h[:16]}.pdf"
    if move:
        shutil.move(str(src), str(dest))
    else:
        shutil.copy2(src, dest)
    upd = {"pdf_path": str(dest), "file_hash": h, "note": note}
    if not p.get("extraction"):
        upd["status"] = "pdf"
    db.update("papers", p["id"], **upd)
    p.update(upd)
    w = db.one("SELECT * FROM watches WHERE id=?", (p["watch_id"],))
    return file_pdf(p, w)


def _norm_title(t):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"<[^>]+>", "", (t or "").lower())).split())


def disk_index():
    """Every PDF in the library folder (any depth), keyed by the title part of its name."""
    idx = {}
    root = library_dir()
    for f in root.rglob("*.pdf"):
        if INBOX_NAME in f.parts:
            continue
        stem = f.stem
        m = re.match(r"^[^_]*(?:_et al\.)?\((?:\d{4}|n\.d\.)\)_(.+)$", stem)
        idx.setdefault(_norm_title(m.group(1) if m else stem), f)
    return idx


def find_on_disk(p, index=None):
    """A PDF of this paper that is already in the library folder (matched by its title), or None."""
    import difflib
    want = _norm_title(p.get("title"))
    if len(want) < 15:
        return None
    index = index if index is not None else disk_index()
    if want in index:
        return index[want]
    for t, f in index.items():
        if len(t) >= 30 and (want.startswith(t) or t.startswith(want)):    # names are cut at 150 characters
            return f
        if abs(len(t) - len(want)) < 15 and difflib.SequenceMatcher(None, t, want).ratio() >= 0.93:
            return f
    return None


def link_existing(p, path):
    """Point a paper at a PDF that already sits in the library, without copying or moving it."""
    upd = {"pdf_path": str(path), "note": "PDF already in your library folder"}
    if not p.get("extraction"):
        upd["status"] = "pdf"
    db.update("papers", p["id"], **upd)
    p.update(upd)


def _waiting_papers():
    return [p for p in db.query("SELECT * FROM papers WHERE status!='filtered'") if not locate(p.get("pdf_path"))]


def _match(info, waiting, by_doi):
    """Papers (one per watch) that a PDF belongs to, by DOI or else by a near-identical title."""
    import difflib
    targets = by_doi.get((info.get("doi") or "").lower(), [])
    if not targets and info.get("title_guess"):
        norm = lambda t: re.sub(r"[^a-z0-9 ]", "", (t or "").lower())
        best, score = None, 0.0
        for p in waiting:
            r = difflib.SequenceMatcher(None, norm(p["title"]), norm(info["title_guess"])).ratio()
            if r > score:
                best, score = p, r
        if best and score >= 0.85:
            targets = [x for x in waiting if x["title"] == best["title"]]
    return targets


def _attach_files(files, log, info_for=None, label="Inbox"):
    """Attach each PDF to the paper that was missing it. Returns (attached, unrecognised names)."""
    import importer
    waiting = _waiting_papers()
    attached, unrecognised = 0, []
    for f in files:
        if not waiting:
            break
        by_doi = {}
        for p in waiting:
            if p.get("doi"):
                by_doi.setdefault(p["doi"].lower(), []).append(p)
        info = info_for(f) if info_for else importer.read_pdf(f)
        targets = _match(info, waiting, by_doi)
        if not targets:
            unrecognised.append(f.name)
            continue
        try:
            first = attach_pdf(targets[0], f, move=True)
        except OSError as e:                           # still being written, or open in a viewer
            log(f"{label}: {f.name} is busy ({e.__class__.__name__}) — will retry")
            continue
        for other in targets[1:]:                       # same paper in another watch
            attach_pdf(other, first)
        ids = {t["id"] for t in targets}
        waiting = [x for x in waiting if x["id"] not in ids]
        attached += 1
        log(f"{label}: attached {f.name} → {targets[0]['title'][:60]}")
    return attached, unrecognised


def process_inbox(log=print):
    """Attach PDFs the user saved in the inbox to the papers that were missing them (by DOI, else by title)."""
    files = [f for f in inbox_dir().rglob("*") if f.suffix.lower() == ".pdf"]
    if not files:
        return {"attached": 0, "unrecognised": []}
    attached, unrecognised = _attach_files(files, log)
    return {"attached": attached, "unrecognised": unrecognised}


# ------------------------------------------------------------------ the browser's Downloads folder
def downloads_dir():
    """The user's Downloads folder (also when it was moved to another drive on Windows)."""
    s = db.get_settings()
    if s.get("downloads_folder"):
        return Path(s["downloads_folder"]).expanduser()
    if os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders") as k:
                return Path(winreg.QueryValueEx(k, "{374DE290-123F-4565-9164-39C4925E467B}")[0])
        except OSError:
            pass
    return Path.home() / "Downloads"


_SEEN = None                                            # file -> DOI/title read from it, so each PDF is opened once


def process_downloads(log=print, days=14):
    """Pick up PDFs downloaded in the browser that belong to a paper still waiting for its PDF.
    Only matching files are moved; everything else in Downloads is left alone."""
    global _SEEN
    import json
    import time
    import importer
    s = db.get_settings()
    folder = downloads_dir()
    if not s.get("watch_downloads") or not folder.is_dir():
        return {"attached": 0, "folder": str(folder)}
    cache = db.DATA / "downloads_seen.json"
    if _SEEN is None:
        try:
            _SEEN = json.loads(cache.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _SEEN = {}
    cutoff, now = time.time() - days * 86400, time.time()
    files = []
    for f in folder.iterdir():                          # top level only — that is where browsers save
        try:
            st = f.stat()
        except OSError:
            continue
        if f.suffix.lower() == ".pdf" and f.is_file() and cutoff < st.st_mtime < now - 3 and st.st_size > 2000:
            files.append((f, f"{st.st_mtime:.0f}:{st.st_size}"))
    if not files or not _waiting_papers():
        return {"attached": 0, "folder": str(folder)}

    def info_for(f):
        key = dict(files)[f]
        hit = _SEEN.get(str(f))
        if hit and hit.get("key") == key:
            return hit
        i = importer.read_pdf(f)
        _SEEN[str(f)] = {"key": key, "doi": i.get("doi") or "", "title_guess": i.get("title_guess") or ""}
        return _SEEN[str(f)]

    attached, _ = _attach_files([f for f, _ in files], log, info_for, label="Downloads")
    live = {str(f) for f, _ in files if f.exists()}
    _SEEN = {k: v for k, v in _SEEN.items() if k in live}
    try:
        cache.write_text(json.dumps(_SEEN), encoding="utf-8")
    except OSError:
        pass
    return {"attached": attached, "folder": str(folder)}


def next_to_open(n=10, watch_id=None):
    """The next n papers to fetch by hand: never-opened first, then the ones opened longest ago."""
    rows = missing_papers(watch_id)
    rows.sort(key=lambda r: (r.get("manual_opened") or ""))       # stable: keeps the list's order within each group
    return rows[:n], len(rows)
