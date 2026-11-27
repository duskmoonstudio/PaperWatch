"""Download lists: find papers on a computer WITHOUT journal access, download them on one WITH access.

A download list is a CSV file. Paper Watch writes it from a watch or from "Search all journals"
(title + abstract + keyword matching, no login needed), and reads it back on the institute computer,
where each paper is downloaded through the institute's access and filed in the PDF library.

The importer also accepts DOI lists exported from Scopus, Web of Science, Zotero and similar tools:
any CSV with a DOI column (or DOIs anywhere in a column) works.
"""
from __future__ import annotations

import csv
import io
import re
import threading

import db
import library
from fetch_extract import institutional_candidates

COLS = ["doi", "title", "authors", "journal", "year", "relevance", "matched_keywords", "doi_link",
        "pdf_links", "open_access", "abstract", "list", "watch_uid", "chosen_by"]
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>|,;{}]+", re.I)
STOP = threading.Event()                 # "Stop" button of a running list download


# ------------------------------------------------------------------ writing a list
def pdf_links(p):
    """Open-access copies first, then the publisher's own PDF address (works on a campus network)."""
    oa = [u for u in (p.get("pdf_urls") or []) if u]
    pub = [u for u, _ in institutional_candidates(p["doi"]) if u not in oa] if p.get("doi") else []
    return oa, pub


def matched_keywords(p, phrases):
    import watcher
    return [ph for ph in phrases if watcher.keyword_filter([p], [ph])[0]]


def to_csv(rows, list_name, phrases=()):
    buf = io.StringIO()
    wr = csv.DictWriter(buf, fieldnames=COLS)
    wr.writeheader()
    n = 0
    for p in rows:
        if not p.get("doi"):
            continue
        oa, pub = pdf_links(p)
        wr.writerow({"doi": p["doi"], "title": p.get("title") or "", "authors": "; ".join(p.get("authors") or []),
                     "journal": p.get("journal") or "", "year": (p.get("pub_date") or "")[:4],
                     "relevance": "" if p.get("score") is None else p["score"],
                     "matched_keywords": "; ".join(matched_keywords(p, phrases)) if phrases else "",
                     "doi_link": f"https://doi.org/{p['doi']}", "pdf_links": " | ".join(oa + pub),
                     "open_access": "yes" if oa else "", "abstract": (p.get("abstract") or "")[:3000],
                     "list": p.get("_list") or list_name, "watch_uid": p.get("_watch_uid") or "",
                     "chosen_by": p.get("_chosen_by") or ""})
        n += 1
    return "﻿" + buf.getvalue(), n                # BOM: Excel opens it with the right characters


def watch_rows(watch_id, which="missing"):
    """'missing': relevant papers without a PDF (default); 'all': every relevant paper."""
    rows = db.query("SELECT * FROM papers WHERE watch_id=? AND status!='filtered' ORDER BY COALESCE(score,0) DESC, pub_date DESC",
                    (watch_id,))
    if which == "missing":
        rows = [r for r in rows if not library.locate(r.get("pdf_path"))]
    return rows


def search_rows(items):
    return [{"doi": it.get("doi"), "title": it.get("title"), "authors": it.get("authors") or [],
             "journal": it.get("journal"), "pub_date": it.get("pub_date") or str(it.get("year") or ""),
             "score": it.get("rel"), "abstract": it.get("abstract"), "pdf_urls": it.get("pdf_urls") or []}
            for it in items if it.get("doi")]


# ------------------------------------------------------------------ reading a list
def _norm_doi(v):
    m = DOI_RE.search(v or "")
    return m.group().rstrip(".").lower() if m else ""


def parse(text):
    """Rows of a download list, or of any CSV with DOIs (Scopus, Web of Science, Zotero …)."""
    text = text.lstrip("﻿")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rd = csv.DictReader(io.StringIO(text), dialect=dialect)
    cols = {c.lower().strip(): c for c in (rd.fieldnames or [])}
    pick = lambda row, *names: next((row.get(cols[n]) for n in names if n in cols and row.get(cols[n])), "")
    out, seen = [], set()
    for row in rd:
        doi = _norm_doi(pick(row, "doi", "di", "doi_link", "link", "url"))
        if not doi:                                    # a DOI anywhere in the row
            doi = next((_norm_doi(v) for v in row.values() if isinstance(v, str) and _norm_doi(v)), "")
        if not doi or doi in seen:
            continue
        seen.add(doi)
        year = pick(row, "year", "py", "publication year", "pub_date")
        out.append({"doi": doi, "title": pick(row, "title", "ti", "article title", "document title"),
                    "authors": [a.strip() for a in re.split(r";|\|", pick(row, "authors", "au", "author")) if a.strip()],
                    "journal": pick(row, "journal", "source title", "so", "publication title"),
                    "year": (re.search(r"(19|20)\d\d", year) or [""])[0] if year else "",
                    "abstract": pick(row, "abstract", "ab"),
                    "pdf_links": [u.strip() for u in pick(row, "pdf_links", "pdf", "pdf link").split("|") if u.strip().startswith("http")],
                    "relevance": pick(row, "relevance", "score"), "list": pick(row, "list"),
                    "watch_uid": pick(row, "watch_uid")})
    return out


def import_rows(rows, watch_id=None, new_name=None):
    """Add the papers to a watch (an existing one, or a new 'only when I click Run' watch).
    Returns (watch_id, ids of papers that still need a PDF, how many were new)."""
    from papers import http_get
    if not watch_id:
        watch_id = db.insert("watches", name=new_name or "Download list", journals=[], keywords="", request="",
                             fields=[], freq="manual", at_time="07:00", min_score=0, lookback_days=30, created=db.now())
    need, added = [], 0
    for r in rows:
        title = r["title"]
        authors, journal, year = r["authors"], r["journal"], r["year"]
        if not title:                                  # a bare DOI list: look the paper up
            try:
                m = http_get(f"https://api.crossref.org/works/{r['doi']}", tries=2).json()["message"]
                title = " ".join((m.get("title") or [""])[0].split())
                authors = [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in m.get("author", [])]
                journal = (m.get("container-title") or [""])[0]
                dp = ((m.get("published") or m.get("issued") or {}).get("date-parts") or [[None]])[0]
                year = str(dp[0] or "")
            except Exception:
                title = r["doi"]
        rel = None
        try:
            rel = float(r["relevance"]) if r.get("relevance") not in ("", None) else None
        except ValueError:
            pass
        pid = db.insert("papers", watch_id=watch_id, pkey=r["doi"], doi=r["doi"], title=title, authors=authors,
                        journal=journal, pub_date=year, abstract=r.get("abstract") or "",
                        landing_url=f"https://doi.org/{r['doi']}", pdf_urls=r.get("pdf_links") or [],
                        score=rel, added=db.now(), note=f"from download list {r.get('list') or ''}".strip(),
                        **({"kept": 1} if rel is None else {}))      # you chose these: never filtered out
        if pid:
            added += 1
        p = db.one("SELECT * FROM papers WHERE watch_id=? AND pkey=?", (watch_id, r["doi"]))
        if p and not library.locate(p.get("pdf_path")):
            if r.get("pdf_links"):                     # keep the links from the list for the download
                db.update("papers", p["id"], pdf_urls=list(dict.fromkeys((p.get("pdf_urls") or []) + r["pdf_links"])))
            need.append(p["id"])
    return watch_id, need, added


class _Stop(Exception):
    pass


def _tick():
    if STOP.is_set():
        raise _Stop()


def download(ids, progress):
    """Download each paper through this computer's journal access (stops early on Stop).
    The download guard spaces the papers out, rests between batches and keeps to the daily limits."""
    import governor
    import watcher
    STOP.clear()
    s = db.get_settings()
    got = failed = held = 0
    why = []
    progress(governor.plan(len(ids)))
    try:
        for i, pid in enumerate(ids, 1):
            _tick()
            p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
            if not p or library.locate(p.get("pdf_path")):
                continue
            w = db.one("SELECT * FROM watches WHERE id=?", (p["watch_id"],))
            progress(f"Downloading {i}/{len(ids)}: {p['title'][:60]}")
            r = watcher.process_paper(p, w, {**s, "role": "downloader"}, None, progress,   # download + file only
                                      tick=_tick, progress=lambda m, i=i: progress(f"{m} · {i}/{len(ids)}"))
            if r and r.startswith("held"):
                held += 1
                if r[6:] not in why:
                    why.append(r[6:])
                    progress(f"Held back: {r[6:]}")
            elif library.locate(db.one("SELECT pdf_path FROM papers WHERE id=?", (pid,))["pdf_path"]):
                got += 1
            else:
                failed += 1
    except _Stop:
        progress(f"Stopped after {got + failed} of {len(ids)}")
    library.write_missing_list()
    return {"downloaded": got, "failed": failed, "held": held, "held_why": why, "stopped": STOP.is_set()}


# ------------------------------------------------------------------ the AI computer chooses, the institute downloads
# On the AI computer, Paper Watch finds new papers itself (Crossref and OpenAlex need no journal login), lets the
# AI judge them, and writes the chosen ones that still lack a PDF to a "download request" file. The institute
# computer reads that file at each check, looks for each paper in its PDF library first, and downloads the rest
# through the download guard. With a sync folder the file travels by itself (<sync folder>/requests/); otherwise
# carry it by USB or email into the "_Download requests" folder of the institute computer's PDF library.
REQ_DIR = "requests"                                      # inside the sync folder
REQ_LOCAL = "_Download requests"                          # inside the PDF library folder (USB / email route)
REQ_OUT = "_Papers for the institute to download.csv"     # written on the AI computer, in its PDF library
_REQ_LOCK = threading.Lock()


def chosen_rows():
    """Papers the AI chose (relevance at or above the watch's cut-off), or you kept or starred, still without a PDF."""
    out = []
    for w in db.query("SELECT * FROM watches"):
        for p in db.query("SELECT * FROM papers WHERE watch_id=? AND status!='filtered' AND doi!=''", (w["id"],)):
            if library.locate(p.get("pdf_path")):
                continue
            ai = p.get("score") is not None and p["score"] >= (w["min_score"] or 0)
            if ai or p.get("kept") or p.get("starred"):
                out.append({**p, "_list": w["name"], "_watch_uid": w.get("uid") or "",
                            "_chosen_by": "AI" if ai and not (p.get("kept") or p.get("starred")) else "you"})
    return out


def _sync_requests_dir():
    folder = (db.get_settings().get("sync_folder") or "").strip().strip('"')
    if not folder:
        return None
    from pathlib import Path
    root = Path(folder).expanduser()
    return root / REQ_DIR if root.exists() else None


def write_requests(log=lambda m: None):
    """AI computer: write the download-request file (sync folder + PDF library). Returns the number of papers."""
    import socket
    from pathlib import Path
    rows = chosen_rows()
    text, n = to_csv(rows, "Download requests")
    places = [library.library_dir() / REQ_OUT]
    d = _sync_requests_dir()
    if d:
        d.mkdir(parents=True, exist_ok=True)
        host = re.sub(r"[^A-Za-z0-9_-]+", "-", socket.gethostname() or "ai-computer")
        places.append(d / f"from-{host}.csv")
    for path in places:
        try:
            if not Path(path).exists() or Path(path).read_text(encoding="utf-8-sig") != text.lstrip("\ufeff"):
                Path(path).write_text(text, encoding="utf-8")
        except OSError as e:
            log(f"download requests not written to {path}: {e}")
    log(f"{n} chosen paper(s) without a PDF are in the download request for the institute computer")
    return n


def request_files():
    files = []
    d = _sync_requests_dir()
    if d and d.exists():
        files += sorted(d.glob("*.csv"))
    loc = library.library_dir() / REQ_LOCAL
    loc.mkdir(parents=True, exist_ok=True)
    files += sorted(f for f in loc.glob("*.csv"))
    return files


def _watch_for(row, cache):
    """The local watch a requested paper belongs to: same watch (synced id), else same name, else a new one."""
    key = (row.get("watch_uid") or "", row.get("list") or "")
    if key in cache:
        return cache[key]
    w = None
    if row.get("watch_uid"):
        w = db.one("SELECT * FROM watches WHERE uid=?", (row["watch_uid"],))
    if not w and row.get("list"):
        w = db.one("SELECT * FROM watches WHERE name=?", (row["list"],))
    wid = w["id"] if w else import_rows([], None, row.get("list") or "Download requests")[0]
    cache[key] = wid
    return wid


def process_requests(log, tick=None, watch_id=None, progress=None):
    """Institute computer: read the request files, find each paper in the library or download it."""
    import watcher
    if not _REQ_LOCK.acquire(blocking=False):
        log("Download requests are already being processed")
        return {"requested": 0, "found": 0, "downloaded": 0, "failed": 0, "held": 0}
    try:
        files = request_files()
        rows, seen = [], set()
        for f in files:
            try:
                for r in parse(f.read_text(encoding="utf-8-sig", errors="replace")):
                    if r["doi"] not in seen:
                        seen.add(r["doi"])
                        rows.append(r)
            except OSError as e:
                log(f"could not read {f.name}: {e}")
        if not files:
            log("No download request found yet. On your AI computer, run a check (it writes the request); "
                "with a sync folder it arrives by itself, otherwise copy it into "
                f"'{REQ_LOCAL}' in this computer's PDF library")
        cache, by_watch = {}, {}
        for r in rows:
            by_watch.setdefault(_watch_for(r, cache), []).append(r)
        if watch_id is not None:
            by_watch = {k: v for k, v in by_watch.items() if k == watch_id}
        need = []
        for wid, rs in by_watch.items():
            need += import_rows(rs, wid)[1]
        n_req = sum(len(v) for v in by_watch.values())
        try:
            library.process_inbox(log)                      # PDFs saved by hand in the inbox
        except Exception:
            pass
        s = db.get_settings()
        found = got = failed = held = 0
        why = []
        index = library.disk_index()
        for i, pid in enumerate(need, 1):
            if tick:
                tick()
            p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
            if not p or library.locate(p.get("pdf_path")):
                continue
            hit = library.find_on_disk(p, index)
            if hit:                                         # already in the PDF library: just link it
                library.link_existing(p, hit)
                found += 1
                log(f"Already in your library: {hit.name}")
                continue
            if (p.get("attempts") or 0) >= 3:               # tried three times: it is on the manual list
                continue
            if progress:
                progress(f"Downloading requested paper {i}/{len(need)}")
            w = db.one("SELECT * FROM watches WHERE id=?", (p["watch_id"],))
            r = watcher.process_paper(p, w, {**s, "role": "downloader"}, None, log, tick=tick,
                                      progress=(lambda m, i=i: progress(f"{m} · requested paper {i}/{len(need)}")) if progress else None)
            if r and r.startswith("held"):
                held += 1
                if r[6:] not in why:
                    why.append(r[6:])
                    log(f"Download guard: {r[6:]}")
            elif library.locate(db.one("SELECT pdf_path FROM papers WHERE id=?", (pid,))["pdf_path"]):
                got += 1
            else:
                failed += 1
        log(f"Download requests: {n_req} paper(s) requested, {found} already in your library, {got} downloaded"
            + (f", {failed} could not be downloaded (see the manual list)" if failed else "")
            + (f", {held} wait for a later check (download guard)" if held else ""))
        library.write_missing_list()
        return {"requested": n_req, "found": found, "downloaded": got, "failed": failed, "held": held}
    finally:
        _REQ_LOCK.release()
