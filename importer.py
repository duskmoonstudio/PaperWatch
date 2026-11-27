"""Import a folder of PDFs you already have.

For every PDF: identify the paper (DOI on the first pages → Crossref; else title match on Crossref;
else the model reads the first page), skip duplicates, then add it to a watch/collection, file it in
the PDF library and read it against the research checklist like any downloaded paper.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import re
import shutil
from pathlib import Path

import pymupdf

import db
from papers import http_get

LAST_SCAN = db.DATA / "last_import_scan.json"
UPLOADS = db.DATA / "import_uploads"
_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>{}]+)", re.I)


# ------------------------------------------------------------------ reading a PDF
def file_hash(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _clean_doi(d):
    d = d.rstrip(".,;:)]}>'\"").replace("‐", "-")
    d = re.sub(r"(\.pdf|/full|/abstract|/epdf)$", "", d, flags=re.I)
    return d.lower()


def _title_from_layout(page):
    """The largest text near the top of page 1 is usually the title."""
    try:
        spans = []
        for b in page.get_text("dict")["blocks"]:
            for line in b.get("lines", []):
                for s in line["spans"]:
                    t = s["text"].strip()
                    if len(t) > 2 and s["bbox"][1] < page.rect.height * 0.6:
                        spans.append((round(s["size"], 1), s["bbox"][1], t))
        if not spans:
            return ""
        big = max(sz for sz, _, t in spans if len(t) > 8) if any(len(t) > 8 for _, _, t in spans) else 0
        title = " ".join(t for sz, y, t in sorted(spans, key=lambda x: x[1]) if sz >= big - 0.6)
        return " ".join(title.split())[:300]
    except Exception:
        return ""


def read_pdf(path: Path):
    """→ dict(text, doi, title_guess, pages) — text of the first two pages only."""
    try:
        with pymupdf.open(path) as d:
            meta = d.metadata or {}
            text = "\n".join(d[i].get_text() for i in range(min(2, d.page_count)))
            title_l = _title_from_layout(d[0]) if d.page_count else ""
            pages = d.page_count
    except Exception as e:
        return {"error": f"cannot open ({e.__class__.__name__})"}
    m = _DOI.search(" ".join([meta.get("subject") or "", meta.get("keywords") or ""])) or _DOI.search(text)
    mt = (meta.get("title") or "").strip()
    bad_meta = not mt or len(mt) < 15 or re.search(r"(microsoft word|untitled|\.docx?|\.tex|^doi:)", mt, re.I)
    return {"text": text, "doi": _clean_doi(m.group(1)) if m else "", "pages": pages,
            "title_guess": title_l if bad_meta else mt, "has_text": len(re.findall(r"[A-Za-z]", text)) >= 40}


# ------------------------------------------------------------------ identification
def _crossref_item(it, how):
    issued = (it.get("published") or it.get("issued") or it.get("created") or {}).get("date-parts") or [[None]]
    year = issued[0][0]
    return {"doi": (it.get("DOI") or "").lower(),
            "title": html.unescape(re.sub(r"<[^>]+>", "", (it.get("title") or [""])[0])).strip(),
            "authors": [" ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name", "")
                        for a in it.get("author", [])],
            "journal": (it.get("container-title") or [""])[0], "year": year,
            "pub_date": "-".join(f"{x:02d}" if i else str(x) for i, x in enumerate(issued[0]) if x) if year else "",
            "issn": ",".join(it.get("ISSN") or []),
            "abstract": " ".join(re.sub(r"<[^>]+>", " ", html.unescape(it.get("abstract") or "")).split()).removeprefix("Abstract "),
            "how": how}


def by_doi(doi, email=None):
    r = http_get(f"https://api.crossref.org/works/{doi}", params={"mailto": email or None}, tries=2)
    if r is not None and r.ok:
        return _crossref_item(r.json()["message"], "DOI found in the PDF")
    return None


def _norm(t):
    return re.sub(r"[^a-z0-9 ]", "", (t or "").lower())


def by_title(title, email=None):
    if len(title or "") < 15:
        return None
    r = http_get("https://api.crossref.org/works", tries=2, params={
        "query.bibliographic": title[:250], "rows": 5, "mailto": email or None,
        "select": "DOI,title,author,container-title,published,issued,created,ISSN,abstract"})
    if r is None or not r.ok:
        return None
    best, score = None, 0.0
    for it in r.json()["message"].get("items", []):
        t = (it.get("title") or [""])[0]
        s = difflib.SequenceMatcher(None, _norm(t), _norm(title)).ratio()
        if s > score:
            best, score = it, s
    return _crossref_item(best, f"matched by title ({score:.0%})") if best and score >= 0.82 else None


BIB_SYS = "You extract bibliographic details from the first page of a scientific paper. Never guess."
BIB_PROMPT = """From this first-page text, return JSON:
{{"title": "...", "authors": ["Given Family", ...], "year": 2020 or null, "journal": "..." or null, "doi": "..." or null}}
Use null for anything not shown on the page.

<<<
{text}
>>>"""


def by_llm(small, text, email=None):
    if not small:
        return None
    try:
        b = small.ask_json(BIB_SYS, BIB_PROMPT.format(text=text[:6000]), max_tokens=800)
    except Exception:
        return None
    if b.get("doi"):
        hit = by_doi(_clean_doi(b["doi"]), email)
        if hit:
            hit["how"] = "DOI read from the first page"
            return hit
    if b.get("title"):
        hit = by_title(b["title"], email)
        if hit:
            return hit
        return {"doi": "", "title": b["title"], "authors": b.get("authors") or [], "journal": b.get("journal") or "",
                "year": b.get("year"), "pub_date": str(b.get("year") or ""), "issn": "", "abstract": "",
                "how": "read from the first page (not found in Crossref)"}
    return None


# ------------------------------------------------------------------ scan (no changes to the library yet)
def scan(progress, folder, recursive=True, small=None, save=True):
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise ValueError(f"Folder not found: {folder}")
    pattern = folder.rglob if recursive else folder.glob
    files = {f.resolve(): f for f in list(pattern("*.pdf")) + list(pattern("*.PDF"))}.values()
    files = sorted(files, key=lambda p: (len(p.relative_to(folder).parts), "copy" in p.name.lower(), str(p).lower()))
    s = db.get_settings()
    have_doi = {r["doi"]: r for r in db.query("SELECT doi, title, watch_id FROM papers WHERE doi!=''")}
    import library
    rows = [r for r in db.query("SELECT doi, pdf_path, status FROM papers WHERE doi!=''") if not library.locate(r["pdf_path"])]
    no_pdf = {r["doi"] for r in rows}
    was_filtered = {r["doi"] for r in rows if r["status"] == "filtered"} - {r["doi"] for r in rows if r["status"] != "filtered"}
    how_attach = lambda doi: ("this paper was filtered out of a watch — since you have its PDF, it will be kept and the PDF added"
                              if doi in was_filtered else
                              "this paper is in your library without its PDF — the PDF will be added to it")
    have_hash = {r["file_hash"]: r["title"] for r in db.query("SELECT file_hash, title FROM papers WHERE file_hash IS NOT NULL")}
    items, seen = [], set()
    for i, f in enumerate(files, 1):
        progress(f"Identifying {i}/{len(files)}: {f.name[:60]}")
        it = {"file": str(f), "name": f.name, "rel": str(f.relative_to(folder)), "size": f.stat().st_size}
        try:
            it["hash"] = file_hash(f)
        except OSError as e:
            items.append({**it, "status": "error", "how": f"cannot read file ({e.__class__.__name__})"})
            continue
        if it["hash"] in seen:
            items.append({**it, "status": "duplicate", "how": "same file appears twice in this folder"})
            continue
        seen.add(it["hash"])
        if it["hash"] in have_hash:
            items.append({**it, "title": have_hash[it["hash"]], "status": "duplicate", "how": "already in your library"})
            continue
        pdf = read_pdf(f)
        if pdf.get("error"):
            items.append({**it, "status": "error", "how": pdf["error"]})
            continue
        if pdf["doi"] and pdf["doi"] in no_pdf:
            items.append({**it, "doi": pdf["doi"], "title": have_doi[pdf["doi"]]["title"], "status": "attach",
                          "how": how_attach(pdf["doi"])})
            continue
        if pdf["doi"] and pdf["doi"] in have_doi:
            items.append({**it, "doi": pdf["doi"], "title": have_doi[pdf["doi"]]["title"], "status": "duplicate",
                          "how": "already in your library (same DOI)"})
            continue
        found = (by_doi(pdf["doi"], s["email"]) if pdf["doi"] else None) or by_title(pdf["title_guess"], s["email"])
        if not found and pdf["has_text"]:
            found = by_llm(small, pdf["text"], s["email"])
        if found and found.get("doi") and found["doi"] in no_pdf:
            items.append({**it, **found, "status": "attach", "how": how_attach(found["doi"])})
            continue
        if found and found.get("doi") and found["doi"] in have_doi:
            items.append({**it, **found, "status": "duplicate", "how": "already in your library (same DOI)"})
            continue
        if found:
            items.append({**it, **found, "status": "identified" if found.get("doi") else "partial"})
        elif not pdf["has_text"]:
            items.append({**it, "title": f.stem, "status": "no_text",
                          "how": "no text layer (scanned image) — can be stored but not read"})
        else:
            items.append({**it, "title": pdf["title_guess"] or f.stem, "status": "unidentified",
                          "how": "not found — will be imported under this title"})
    result = {"folder": str(folder), "recursive": recursive, "items": items,
              "counts": {k: sum(1 for x in items if x["status"] == k) for k in
                         ("identified", "partial", "unidentified", "no_text", "attach", "duplicate", "error")}}
    if not save:
        return result
    LAST_SCAN.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return {"found": len(items), **result["counts"]}


def last_scan():
    return json.loads(LAST_SCAN.read_text(encoding="utf-8")) if LAST_SCAN.exists() else None


# ------------------------------------------------------------------ import
def add_item(it, watch_id, mode="copy"):
    """Add one scanned PDF as a paper. Returns the new paper id (None if it already existed)."""
    src = Path(it["file"])
    if mode == "keep":
        path, keep = str(src), 1
    else:
        dest = db.DATA / "pdfs" / f"import_{it['hash'][:16]}.pdf"
        shutil.copy2(src, dest)
        path, keep = str(dest), 0
    pid = db.insert("papers", watch_id=watch_id, pkey=it.get("doi") or f"file:{it['hash']}", doi=it.get("doi") or "",
                    title=it.get("title") or src.stem, authors=it.get("authors") or [], journal=it.get("journal") or "",
                    pub_date=it.get("pub_date") or "", abstract=it.get("abstract") or "", issn=it.get("issn") or "",
                    landing_url=f"https://doi.org/{it['doi']}" if it.get("doi") else "", pdf_path=path,
                    status="pdf", source_file=str(src), file_hash=it["hash"], keep_in_place=keep,
                    note=f"imported from your folder ({it.get('how', '')})", added=db.now(), score=None)
    if not pid and mode != "keep":
        Path(path).unlink(missing_ok=True)
    return pid


def import_items(progress, items, watch_id, mode="copy", read=True, log=None):
    import graph
    import library
    import watcher
    log = log or progress
    s = db.get_settings()
    w = db.one("SELECT * FROM watches WHERE id=?", (watch_id,))
    big, _ = watcher.make_llms(s) if read else (None, None)
    added, unreadable, reread = [], set(), []
    attached = 0
    for it in [x for x in items if x.get("status") == "attach"]:     # PDFs for papers already in the library
        targets = [p for p in db.query("SELECT * FROM papers WHERE doi=?", (it["doi"],))
                   if not library.locate(p.get("pdf_path"))]
        if any(p["status"] != "filtered" for p in targets):          # prefer the copies that are in use
            targets = [p for p in targets if p["status"] != "filtered"]
        for p in targets:
            if p["status"] == "filtered":                            # your own PDF of it: you want this paper
                db.update("papers", p["id"], status="no_pdf", kept=1, score=max(p.get("score") or 0, 10.0))
                p.update(status="no_pdf", kept=1)
            library.attach_pdf(p, Path(it["file"]), move=False, note="PDF added from your folder")
            reread.append(p["id"])
        attached += bool(targets)
    items = [x for x in items if x.get("status") != "attach"]
    for i, it in enumerate(items, 1):
        progress(f"Adding {i}/{len(items)}: {(it.get('title') or it['name'])[:60]}")
        try:
            pid = add_item(it, watch_id, mode)
        except OSError as e:
            log(f"could not copy {it['name']}: {e}")
            continue
        if pid:
            added.append(pid)
            if it.get("status") == "no_text":
                unreadable.add(pid)
            p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
            library.file_pdf(p, w)                         # → Firstauthor_et al.(year)_Title.pdf (copies only)
    for i, pid in enumerate(added + reread, 1):
        p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
        w = db.one("SELECT * FROM watches WHERE id=?", (p["watch_id"],))
        if big and pid not in unreadable:
            progress(f"Reading {i}/{len(added) + len(reread)} against your checklist: {p['title'][:50]}")
            watcher.process_paper(p, w, s, big, log)
        if p["doi"]:
            try:
                graph.enrich_paper(db.one("SELECT * FROM papers WHERE id=?", (pid,)), s["email"], with_citing=False)
            except Exception:
                pass
    library.write_missing_list()
    return {"added": len(added), "attached": attached, "watch_id": watch_id}


def rescan_watch_folder(w, log, small=None):
    """Called on each scheduled check of a collection that watches a folder: import new PDFs only."""
    folder = w.get("import_folder")
    if not folder or not Path(folder).is_dir():
        return []
    res = scan(lambda m: None, folder, bool(w.get("import_recursive", 1)), small, save=False)
    new = [x for x in res["items"] if x["status"] in ("identified", "partial", "unidentified", "no_text")]
    if not new:
        return []
    log(f"{len(new)} new PDF(s) in {folder}")
    ids = []
    for it in new:
        try:
            pid = add_item(it, w["id"], w.get("import_mode") or "copy")
        except OSError as e:
            log(f"could not copy {it['name']}: {e}")
            continue
        if pid:
            import library
            library.file_pdf(db.one("SELECT * FROM papers WHERE id=?", (pid,)), w)
            ids.append(pid)
    return ids
