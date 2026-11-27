"""Two computers, one library — merge Paper Watch data through a shared folder.

The institute computer finds and downloads papers; the home computer reads and writes with AI.
Both point at the same sync folder (a USB drive, or a Google Drive / OneDrive / Dropbox folder).
"Sync" merges in both directions, paper by paper and field by field — it never overwrites one
computer's work with the other's:

  <sync folder>/paperwatch-sync.json        format marker
  <sync folder>/watches/<watch uid>.json    watch definitions (or a deletion marker)
  <sync folder>/papers/<watch uid>/<id>.json one file per paper
  <sync folder>/pdfs/<sha1>.pdf             each PDF once, named by its content
  <sync folder>/research.json               "My research" text and checklist
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from pathlib import Path

import db
import library

FORMAT = 1
STATE = db.DATA / "sync_state.json"
DELETED = db.DATA / "sync_deleted.json"
_lock = threading.Lock()

# fields that travel between computers (paths, file locations and settings stay local)
PAPER_FIELDS = ["doi", "title", "authors", "journal", "pub_date", "abstract", "landing_url", "pdf_urls", "status",
                "score", "extraction", "note", "attempts", "is_read", "starred", "added", "issn", "openalex_id",
                "refs", "related", "citing", "cited_by_count", "graph_updated", "research_summary", "bibkey", "bibtex", "kept"]
WATCH_FIELDS = ["name", "journals", "keywords", "request", "fields", "freq", "at_time", "weekday", "min_score",
                "lookback_days", "active", "last_checked", "year_from", "year_to", "created"]


class SyncError(Exception):
    pass


# ------------------------------------------------------------------ helpers
def _empty(v):
    return v is None or v == "" or v == [] or v == {}


def _canon(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False) if isinstance(v, (dict, list)) else v


def _same(a, b):
    return (_empty(a) and _empty(b)) or _canon(a) == _canon(b)


def _write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)                             # never leaves a half-written file behind


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _pid(pkey):
    return hashlib.sha1(pkey.encode("utf-8")).hexdigest()[:24]


def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def root():
    folder = (db.get_settings().get("sync_folder") or "").strip().strip('"')
    if not folder:
        raise SyncError("No sync folder set — choose one in Settings")
    r = Path(folder).expanduser()
    if not r.exists():
        raise SyncError(f"Sync folder not found: {r} (is the USB drive plugged in / the cloud folder available?)")
    marker = r / "paperwatch-sync.json"
    if not marker.exists():
        _write(marker, {"format": FORMAT, "app": "Paper Watch"})
    return r


def status():
    st = _read(STATE) or {}
    s = db.get_settings()
    try:
        ok = bool(s.get("sync_folder")) and Path(s["sync_folder"]).expanduser().exists()
    except OSError:
        ok = False
    return {**st, "folder": s.get("sync_folder", ""), "available": ok, "role": s.get("role", "all")}


def note_deleted_watch(uid):
    """Called when a watch is deleted, so the other computer deletes it too instead of bringing it back."""
    if uid:
        d = _read(DELETED) or {}
        d[uid] = db.stamp()
        _write(DELETED, d)


# ------------------------------------------------------------------ merging one paper
def _settled_status(merged, remote_newer, remote_status, local_status, has_pdf):
    newer_status = remote_status if remote_newer else local_status
    if newer_status == "filtered" and not merged.get("kept"):     # "Keep anyway" on either computer wins
        return "filtered"
    e = merged.get("extraction") or {}
    if e:
        return "summarized" if e.get("_text_source") == "full text" else "summarized_abstract"
    if has_pdf:
        return "pdf"
    return "no_pdf" if "no_pdf" in (remote_status, local_status) else "new"


def _merge(lp, rp):
    """Field-by-field merge of a remote record into a local one → dict of local changes."""
    newer = (rp.get("updated") or "") > (lp.get("updated") or "")
    ch = {}
    for f in PAPER_FIELDS:
        rv, lv = rp.get(f), lp.get(f)
        if f == "status" or _empty(rv) or _canon(rv) == _canon(lv):
            continue
        if f == "extraction":                         # a full-text reading beats an abstract-only one
            r_full = rv.get("_text_source") == "full text"
            l_full = bool(lv) and lv.get("_text_source") == "full text"
            if _empty(lv) or (r_full and not l_full) or (newer and r_full == l_full):
                ch[f] = rv
        elif f in ("is_read", "kept"):                # read / kept on either computer counts (no clock involved)
            if rv and not lv:
                ch[f] = 1
        elif f == "starred":
            if newer:
                ch[f] = rv
        elif f == "attempts":
            if (rv or 0) > (lv or 0):
                ch[f] = rv
        elif _empty(lv) or newer:
            ch[f] = rv
    return ch, newer


def _take_pdf(r, rp, local, watch, stats):
    """Copy a PDF from the sync folder if this computer doesn't have the paper's PDF yet."""
    h = rp.get("pdf_hash")
    if not h or library.locate(local.get("pdf_path")):
        return
    src = r / "pdfs" / f"{h}.pdf"
    if not src.exists():
        return
    dest = db.DATA / "pdfs" / f"sync_{h[:16]}.pdf"
    shutil.copy2(src, dest)
    db.execute("UPDATE papers SET pdf_path=?, file_hash=? WHERE id=?", (str(dest), h, local["id"]))
    local["pdf_path"], local["file_hash"] = str(dest), h
    library.file_pdf(local, watch)                     # → Firstauthor_et al.(year)_Title.pdf
    stats["pdfs_in"] += 1


# ------------------------------------------------------------------ the sync
def sync_now(progress=lambda m: None):
    with _lock:
        r = root()
        stats = {"watches_in": 0, "watches_out": 0, "papers_new": 0, "papers_updated": 0, "papers_out": 0,
                 "pdfs_in": 0, "pdfs_out": 0, "research": "", "deleted": 0}
        (r / "watches").mkdir(exist_ok=True)
        (r / "papers").mkdir(exist_ok=True)
        (r / "pdfs").mkdir(exist_ok=True)

        # ---- watches: remote → local (newer definition wins; deletions propagate)
        progress("Syncing watches")
        deleted_here = _read(DELETED) or {}
        remote_watches = {}
        for f in (r / "watches").glob("*.json"):
            rw = _read(f)
            if not rw or not rw.get("uid"):
                continue
            remote_watches[rw["uid"]] = rw
            lw = db.one("SELECT * FROM watches WHERE uid=?", (rw["uid"],))
            if rw.get("deleted"):
                if lw:
                    db.execute("DELETE FROM papers WHERE watch_id=?", (lw["id"],))
                    db.execute("DELETE FROM watches WHERE id=?", (lw["id"],))
                    stats["deleted"] += 1
                continue
            if rw["uid"] in deleted_here:
                continue                              # deleted here; the deletion is pushed below
            vals = {k: rw.get(k) for k in WATCH_FIELDS}
            if not lw:
                db.insert("watches", uid=rw["uid"], updated=rw.get("updated") or db.now(), **vals)
                stats["watches_in"] += 1
            elif (rw.get("updated") or "") > (lw.get("updated") or ""):
                db.update("watches", lw["id"], updated=rw["updated"], **vals)
                stats["watches_in"] += 1
        _reschedule()

        # ---- research profile: newer wins
        rr, lr = _read(r / "research.json"), db.one("SELECT * FROM research WHERE id=1")
        if rr and (not lr or (rr.get("updated") or "") > (lr.get("updated") or "")):
            db.execute("INSERT OR REPLACE INTO research(id, study, profile, updated) VALUES(1,?,?,?)",
                       (rr.get("study") or "", json.dumps(rr.get("profile")) if rr.get("profile") else None, rr["updated"]))
            stats["research"] = "received"

        # ---- papers: remote → local
        watches = {w["uid"]: w for w in db.query("SELECT * FROM watches")}
        remote = {}
        files = [(d.name, f) for d in (r / "papers").iterdir() if d.is_dir() for f in d.glob("*.json")]
        for i, (wuid, f) in enumerate(files, 1):
            if i % 50 == 0:
                progress(f"Receiving papers {i}/{len(files)}")
            rp = _read(f)
            if not rp:
                continue
            remote[(wuid, rp["pkey"])] = rp
            w = watches.get(wuid)
            if not w:
                continue
            lp = db.one("SELECT * FROM papers WHERE watch_id=? AND pkey=?", (w["id"], rp["pkey"]))
            if not lp:
                vals = {k: rp.get(k) for k in PAPER_FIELDS}
                vals["status"] = rp.get("status") or "new"
                pid = db.insert("papers", watch_id=w["id"], pkey=rp["pkey"], updated=rp.get("updated") or db.now(), **vals)
                if not pid:
                    continue
                lp = db.one("SELECT * FROM papers WHERE id=?", (pid,))
                _take_pdf(r, rp, lp, w, stats)
                st = _settled_status(lp, True, rp.get("status"), rp.get("status"), bool(library.locate(lp["pdf_path"])))
                db.execute("UPDATE papers SET status=? WHERE id=?", (st, pid))
                stats["papers_new"] += 1
                continue
            ch, newer = _merge(lp, rp)
            had_pdf = bool(library.locate(lp.get("pdf_path")))
            _take_pdf(r, rp, lp, w, stats)
            merged = {**lp, **ch}
            st = _settled_status(merged, newer, rp.get("status"), lp.get("status"), bool(library.locate(lp.get("pdf_path"))))
            if st != lp["status"]:
                ch["status"] = st
            if ch or (not had_pdf and library.locate(lp.get("pdf_path"))):
                merged = {**lp, **ch}
                same_as_remote = all(_canon(merged.get(k)) == _canon(rp.get(k)) or _empty(rp.get(k)) and _empty(merged.get(k))
                                     for k in PAPER_FIELDS if k != "status")
                ch["updated"] = (max(rp.get("updated") or "", lp.get("updated") or "") if same_as_remote else db.stamp())
                db.update("papers", lp["id"], **ch)
                stats["papers_updated"] += 1

        # ---- local → remote
        progress("Sending changes")
        for uid in deleted_here:
            _write(r / "watches" / f"{uid}.json", {"uid": uid, "deleted": True, "updated": deleted_here[uid]})
        _write(DELETED, {})
        for w in db.query("SELECT * FROM watches"):
            rw = remote_watches.get(w["uid"])
            if not rw or (rw.get("deleted") is not True and not all(_same(w.get(k), rw.get(k)) for k in WATCH_FIELDS)):
                _write(r / "watches" / f"{w['uid']}.json",
                       {"uid": w["uid"], "updated": max(w.get("updated") or "", (rw or {}).get("updated") or "") or db.stamp(),
                        **{k: w.get(k) for k in WATCH_FIELDS}})
                stats["watches_out"] += 1
        lr = db.one("SELECT * FROM research WHERE id=1")
        rr = _read(r / "research.json")
        if lr and lr.get("updated") and (not rr or lr["updated"] > (rr.get("updated") or "")):
            _write(r / "research.json", {"study": lr.get("study"), "profile": lr.get("profile"), "updated": lr["updated"]})
            stats["research"] = (stats["research"] + " / sent").strip(" /")
        wuid = {w["id"]: w["uid"] for w in db.query("SELECT id, uid FROM watches")}
        local_papers = db.query("SELECT * FROM papers")
        for i, p in enumerate(local_papers, 1):
            if i % 100 == 0:
                progress(f"Sending papers {i}/{len(local_papers)}")
            u = wuid.get(p["watch_id"])
            if not u:
                continue
            rp = remote.get((u, p["pkey"]))
            # send when the content differs (not by clock — the two computers' clocks may disagree)
            if rp and all(_same(p.get(k), rp.get(k)) for k in PAPER_FIELDS) and \
                    (rp.get("pdf_hash") or not library.locate(p.get("pdf_path"))):
                continue
            rec = {"pkey": p["pkey"], "watch_uid": u, "updated": max(p.get("updated") or "", (rp or {}).get("updated") or "") or db.stamp(),
                   **{k: p.get(k) for k in PAPER_FIELDS}}
            f = library.locate(p.get("pdf_path"))
            if f:
                h = p.get("file_hash") or _sha1(f)
                if not p.get("file_hash"):
                    db.execute("UPDATE papers SET file_hash=? WHERE id=?", (h, p["id"]))   # no timestamp bump
                dest = r / "pdfs" / f"{h}.pdf"
                if not dest.exists():
                    shutil.copy2(f, dest)
                    stats["pdfs_out"] += 1
                rec["pdf_hash"], rec["pdf_name"] = h, f.name
            elif rp and rp.get("pdf_hash"):
                rec["pdf_hash"], rec["pdf_name"] = rp["pdf_hash"], rp.get("pdf_name")
            _write(r / "papers" / u / f"{_pid(p['pkey'])}.json", rec)
            stats["papers_out"] += 1

        try:
            library.write_missing_list()                  # PDFs may have arrived from the other computer
        except Exception:
            pass
        st = {"last_sync": db.now(), "last_stats": stats}
        _write(STATE, st)
        progress("Sync complete")
        return stats


def _reschedule():
    try:
        import app as appmod
        for w in db.query("SELECT * FROM watches"):
            appmod.schedule(w)
    except Exception:
        pass


def sync_and_process(progress=lambda m: None):
    """Sync; on the home (AI) computer, read whatever arrived and send the results straight back."""
    stats = sync_now(progress)
    s = db.get_settings()
    if s.get("role") == "reader" and s.get("auto_process") and (stats["papers_new"] or stats["papers_updated"] or stats["pdfs_in"]):
        import watcher
        res = watcher.process_pending(progress)
        stats["read"] = res["read"]
        if res["read"] or res["screened"]:
            progress("Sending the new summaries back")
            sync_now(progress)
    if s.get("role") == "reader":                      # keep the institute's download request up to date
        try:
            import dlist
            stats["requested"] = dlist.write_requests(progress)
        except Exception as e:
            progress(f"download request not written: {e}")
    return stats


# ------------------------------------------------------------------ finding a cloud folder for the sync folder
def cloud_candidates():
    """Google Drive / OneDrive / Dropbox folders on this computer, each with a suggested sync folder inside."""
    import string
    home = Path.home()
    found, seen = [], set()

    def add(name, base, note=""):
        try:
            base = Path(base)
            if base.is_dir() and str(base).lower() not in seen:
                seen.add(str(base).lower())
                found.append({"name": name, "base": str(base), "folder": str(base / "PaperWatchSync"),
                              "exists": (base / "PaperWatchSync").is_dir(), "note": note})
        except OSError:
            pass

    # Google Drive for desktop: a drive letter (usually G:) holding "My Drive", or "My Drive" in the user folder
    if os.name == "nt":
        for letter in string.ascii_uppercase[3:]:
            for sub in ("My Drive", "Mon Drive", "Meine Ablage"):
                if os.path.isdir(f"{letter}:\\{sub}"):
                    add("Google Drive", f"{letter}:\\{sub}", f"Google Drive for desktop ({letter}:)")
    for sub in ("My Drive", "Google Drive", "GoogleDrive"):
        add("Google Drive", home / sub)
    # OneDrive (personal and work/school)
    for var, label in (("OneDriveConsumer", "OneDrive"), ("OneDriveCommercial", "OneDrive (work/school)"), ("OneDrive", "OneDrive")):
        if os.environ.get(var):
            add(label, os.environ[var])
    add("OneDrive", home / "OneDrive")
    # Dropbox records its folder in info.json
    for base in (os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")):
        if base:
            info = _read(Path(base) / "Dropbox" / "info.json") or {}
            for acct in info.values():
                if isinstance(acct, dict) and acct.get("path"):
                    add("Dropbox", acct["path"])
    add("Dropbox", home / "Dropbox")
    return found


def use_cloud_folder(folder):
    """Create the sync folder (e.g. G:\\My Drive\\PaperWatchSync) and save it in Settings."""
    p = Path(folder)
    p.mkdir(parents=True, exist_ok=True)
    s = db.get_settings()
    s["sync_folder"] = str(p)
    db.save_settings(s)
    return str(p)
