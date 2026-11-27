"""API routes for reports, citation map and writing studio (registered by app.py)."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from flask import Blueprint, Response, abort, jsonify, request, send_file

import db
import graph
import importer
import jobs
import latex
import library
import quartiles
import research
import search
import watcher
import writer

bp = Blueprint("tools", __name__)
REPORTS = db.DATA / "reports"
DRAFTS = db.DATA / "drafts"
CORPUS = db.DATA / "style_corpus"
for _d in (REPORTS, DRAFTS, CORPUS / "jfm", CORPUS / "pof", db.DATA / "jfm", db.DATA / "pof"):
    _d.mkdir(parents=True, exist_ok=True)


def _papers(d):
    ids = [int(i) for i in d.get("paper_ids") or []]
    ps = graph.library(d.get("watch"), ids or None)
    ps.sort(key=lambda p: (p.get("pub_date") or ""), reverse=False)
    if not ps:
        raise ValueError("No papers selected")
    return ps


def _llm(task="read"):
    """task="write" → the (possibly larger) writing model; "read" → the reading model."""
    s = db.get_settings()
    if s.get("role") == "downloader":
        raise ValueError("This computer is set to 'Finding & downloading only'. Do this on your AI computer "
                         "(or change the setting in Settings).")
    big = watcher.make_writer(s) if task == "write" else watcher.make_llms(s)[0]
    if not big:
        raise ValueError("Set up an AI model in Settings first (Ollama or Claude)")
    return big


@bp.post("/api/watches/<int:wid>/rescreen")
def watch_rescreen(wid):
    everything = bool((request.json or {}).get("all"))
    return jsonify(job=jobs.start("rescreen", lambda progress: watcher.rescreen(wid, everything, progress)))


@bp.post("/api/papers/<int:pid>/keep")
def paper_keep(pid):
    """A filtered-out paper you want after all: back in the list, and fetched at the next check."""
    p = db.one("SELECT * FROM papers WHERE id=?", (pid,)) or abort(404)
    upd = {"score": max(p.get("score") or 0, 10.0), "note": "kept by you", "kept": 1}   # never filtered again
    if p["status"] == "filtered":
        upd.update(status="pdf" if library.locate(p.get("pdf_path")) else "no_pdf", attempts=0)
    db.update("papers", pid, **upd)
    return jsonify(ok=True)


# ------------------------------------------------------------------ download lists (find here, download there)
import dlist                                                      # noqa: E402


def _csv_response(text, name):
    return Response(text, mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.get("/api/watches/<int:wid>/download-list.csv")
def watch_download_list(wid):
    w = db.one("SELECT * FROM watches WHERE id=?", (wid,)) or abort(404)
    which = "all" if request.args.get("which") == "all" else "missing"
    text, _ = dlist.to_csv(dlist.watch_rows(wid, which), w["name"], watcher.filter_phrases(w))
    return _csv_response(text, f"Download list - {_slug(w['name'])}.csv")


@bp.post("/api/search/download-list.csv")
def search_download_list():
    last = search.last() or {}
    picked = set((request.json or {}).get("dois") or [])
    items = [it for it in last.get("items", []) if not picked or it.get("doi") in picked]
    q = last.get("query") or "search"
    text, _ = dlist.to_csv(dlist.search_rows(items), f"Search: {q}", [q])
    return _csv_response(text, f"Download list - {_slug(q)}.csv")


@bp.post("/api/dlist/preview")
def dlist_preview():
    f = request.files.get("file")
    if not f:
        return jsonify(ok=False, msg="Choose a CSV file"), 400
    raw = f.read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    rows = dlist.parse(text)
    if not rows:
        return jsonify(ok=False, msg="No DOIs found in that file."), 400
    have = {r["doi"] for r in db.query("SELECT doi FROM papers WHERE doi!='' AND pdf_path!=''")
            if library.locate(r.get("pdf_path"))}
    (db.DATA / "dlist_pending.json").write_text(json.dumps(rows), encoding="utf-8")
    name = (rows[0].get("list") or Path(f.filename).stem).replace("Download list - ", "")
    return jsonify(ok=True, count=len(rows), have_pdf=sum(1 for r in rows if r["doi"] in have), name=name,
                   with_links=sum(1 for r in rows if r["pdf_links"]),
                   plan=__import__("governor").plan(len(rows) - sum(1 for r in rows if r["doi"] in have)),
                   sample=[{"title": r["title"] or r["doi"], "doi": r["doi"], "year": r["year"]} for r in rows[:8]])


@bp.post("/api/dlist/import")
def dlist_import():
    d = request.json or {}
    rows = json.loads((db.DATA / "dlist_pending.json").read_text(encoding="utf-8"))
    wid = int(d["watch_id"]) if d.get("watch_id") else None
    name = (d.get("name") or "Download list").strip()
    do_download = bool(d.get("download", True)) and db.get_settings().get("role") != "reader"

    def work(progress):
        progress(f"Adding {len(rows)} papers")
        watch_id, need, added = dlist.import_rows(rows, wid, name)
        res = {"watch_id": watch_id, "added": added, "need": len(need), "downloaded": 0, "failed": 0}
        if do_download and need:
            res.update(dlist.download(need, progress))
        return res
    return jsonify(job=jobs.start("dlist", work))


@bp.post("/api/dlist/stop")
def dlist_stop():
    dlist.STOP.set()
    return jsonify(ok=True)


def _vision(d):
    """The author's writing vision, unless this draft/report was asked not to use it."""
    return (db.get_settings().get("writing_vision") or "").strip() if d.get("use_vision", True) else ""


@bp.get("/api/writing/vision")
def vision_get():
    return jsonify(vision=db.get_settings().get("writing_vision") or "")


@bp.put("/api/writing/vision")
def vision_put():
    db.save_settings({"writing_vision": (request.json or {}).get("vision", "")[:12000]})
    return jsonify(ok=True)


def _slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", s or "untitled").strip("_")[:40]


# ------------------------------------------------------------------ jobs
@bp.get("/api/jobs/<jid>")
def job(jid):
    j = jobs.get(jid)
    return jsonify(j) if j else abort(404)


@bp.get("/api/jobs")
def job_list():
    return jsonify(jobs.running())


# ------------------------------------------------------------------ reports
def _make_report(progress, d):
    papers = _papers(d)
    progress(f"Fetching BibTeX for {len(papers)} papers")
    keys, bib = latex.bibliography(papers)
    w = db.one("SELECT * FROM watches WHERE id=?", (d["watch"],)) if d.get("watch") else None
    fields = (w or {}).get("fields") or []
    if not fields:                                       # union of extracted field names, in first-seen order
        for p in papers:
            for k in ((p.get("extraction") or {}).get("fields") or {}):
                if k not in fields:
                    fields.append(k)
        fields = fields[:8]
    overview = ""
    st = writer.get_style(d["style_id"]) if d.get("style_id") not in (None, "") else None     # a journal's style
    big = None
    if d.get("synthesis"):
        try:
            big = _llm("write")
            from llm import ai_problem
            if ai_problem(big):
                raise ValueError(ai_problem(big))
        except ValueError as e:                              # no AI here: still make the report, without the synthesis
            progress(f"No synthesis ({e}) — making the report without it")
            big, d["_no_synth"] = None, str(e)
    if big:
        progress("Relating the studies")
        vision = _vision(d)
        plan = writer.relate(big, papers, keys, writer.vision_purpose(d.get("focus") or d.get("title") or "literature report", vision))
        progress("Writing the synthesis" + (f" in '{st['name']}' style" if st else ""))
        how = "Concise technical report. Use \\subsection*{} headings for themes only."
        style = {**st, "guide": st["guide"] + "\n\n" + how} if st else how
        body = writer.write_section(big, "Literature review", papers, keys, style, plan, d.get("focus", ""), 700, vision)
        overview = body + "\n\\subsection*{How the studies relate}\n" + writer.plan_to_tex(plan, set(keys.values()))
    title = d.get("title") or (w["name"] if w else "Literature report")
    numbered = bool(st and st["numbered"])
    tex = latex.report_tex(title, papers, keys, fields, overview,
                           subtitle=f"{len(papers)} papers" + (f" · {st['journal']} style" if st else ""), numbered=numbered)
    folder = REPORTS / f"{datetime.now():%Y%m%d_%H%M%S}_{_slug(title)}"
    latex.write_project(folder, tex, bib, journal=st["journal_key"] if st else "report", numbered=numbered)
    progress("Compiling PDF")
    pdf, log = latex.compile_pdf(folder)
    latex.zip_folder(folder)
    rid = db.insert("reports", title=title, folder=folder.name, paper_ids=[p["id"] for p in papers],
                    has_pdf=int(bool(pdf)), log=log, created=db.now())
    return {"report_id": rid, "has_pdf": bool(pdf), "log": log, "no_synthesis": d.get("_no_synth")}


@bp.post("/api/reports")
def new_report():
    return jsonify(job=jobs.start("report", _make_report, request.json or {}))


@bp.get("/api/reports")
def list_reports():
    return jsonify(db.query("SELECT id,title,folder,paper_ids,has_pdf,log,created FROM reports ORDER BY id DESC"))


_FILES = {"pdf": ("main.pdf", "application/pdf"), "tex": ("main.tex", "text/plain"),
          "bib": ("refs.bib", "text/plain"), "zip": ("latex_source.zip", "application/zip"),
          "body": ("body.tex", "text/plain")}


@bp.get("/reports/<int:rid>/<kind>")
def report_file(rid, kind):
    r = db.one("SELECT * FROM reports WHERE id=?", (rid,))
    if not r or kind not in _FILES:
        abort(404)
    name, mime = _FILES[kind]
    f = REPORTS / r["folder"] / name
    if not f.exists():
        abort(404)
    return send_file(f, mimetype=mime, as_attachment=kind != "pdf",
                     download_name=f"{_slug(r['title'])}{Path(name).suffix}")


@bp.delete("/api/reports/<int:rid>")
def delete_report(rid):
    db.execute("DELETE FROM reports WHERE id=?", (rid,))
    return jsonify(ok=True)


# ------------------------------------------------------------------ citation map
@bp.get("/api/graph")
def get_graph():
    ids = [int(i) for i in request.args.get("ids", "").split(",") if i.strip().isdigit()]
    return jsonify(graph.build(request.args.get("watch") or None, ids=ids or None,
                               suggest=int(request.args.get("suggest", 15))))


@bp.post("/api/graph/update")
def update_graph():
    d = request.json or {}
    return jsonify(job=jobs.start("graph", graph.update_network, d.get("watch"), bool(d.get("refresh"))))


@bp.post("/api/graph/add")
def add_from_graph():
    d = request.json or {}
    pid = graph.add_to_library(d["work_id"], int(d["watch_id"]))
    if not pid:
        return jsonify(ok=False, msg="Already in that watch")

    def process(progress):
        s = db.get_settings()
        p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
        w = db.one("SELECT * FROM watches WHERE id=?", (p["watch_id"],))
        if p["doi"] and not p["abstract"]:
            p["abstract"] = watcher.openalex_abstract(p["doi"], s["email"])
            db.update("papers", pid, abstract=p["abstract"])
        big, _ = watcher.make_llms(s)
        progress("Downloading and summarising")
        watcher.process_paper(p, w, s, big, progress)
        try:
            graph.enrich_paper(db.one("SELECT * FROM papers WHERE id=?", (pid,)), s["email"])
        except Exception as e:                       # citation data is optional
            progress(f"citation lookup failed: {e}")
        return {"paper_id": pid}
    return jsonify(ok=True, job=jobs.start("add", process))


# ------------------------------------------------------------------ styles
@bp.get("/api/styles")
def styles():
    base = [writer.get_style(p["id"]) for p in writer.presets().values()]
    rows = [writer.get_style(r["id"]) for r in db.query("SELECT id FROM styles ORDER BY id")]
    return jsonify(base + rows)


def _jkey(j):
    return j if j in writer.presets() else "jfm"


@bp.post("/api/styles/upload")
def style_upload():
    j = _jkey(request.args.get("journal", "jfm"))
    (CORPUS / j).mkdir(parents=True, exist_ok=True)
    n = 0
    for f in request.files.getlist("files"):
        data = f.read()
        if data[:5] == b"%PDF-":
            (CORPUS / j / (_slug(Path(f.filename).stem) + ".pdf")).write_bytes(data)
            n += 1
    return jsonify(saved=n, total=len(list((CORPUS / j).glob("*.pdf"))))


@bp.get("/api/styles/corpus")
def style_corpus():
    out = {}
    for j, preset in writer.presets().items():
        lib = [p for p in db.query("SELECT id,title,pdf_path FROM papers WHERE journal LIKE ?", (f"%{preset['match']}%",))
               if p["pdf_path"] and Path(p["pdf_path"]).exists()]
        out[j] = {"name": preset["journal"], "uploaded": [f.name for f in (CORPUS / j).glob("*.pdf")],
                  "library": [{"id": p["id"], "title": p["title"]} for p in lib]}
    return jsonify(out)


@bp.post("/api/styles/analyse")
def style_analyse():
    d = request.json or {}
    j = _jkey(d.get("journal"))
    preset = writer.preset(j)
    details = d.get("details") or []
    if isinstance(details, str):
        details = details.splitlines()
    ids = [int(i) for i in d.get("paper_ids") or []]
    if ids:
        papers = graph.library(ids=ids)
    else:
        papers = db.query("SELECT * FROM papers WHERE journal LIKE ? AND pdf_path!=''", (f"%{preset['match']}%",))
    extra = [str(f) for f in (CORPUS / j).glob("*.pdf")] if d.get("use_uploads", True) else []

    def run(progress):
        return writer.analyse_style(progress, _llm("write"), papers, d.get("name") or f"{preset['journal']} (learned)",
                                    preset["journal"], extra, int(d.get("max", 12)), journal_key=j, details=details)
    return jsonify(job=jobs.start("style", run))


@bp.put("/api/styles/<int:sid>")
def style_save(sid):
    d = request.json or {}
    j = writer._baseline_key(sid)
    if j:                                                # editing a baseline saves a copy
        sid = db.insert("styles", name=d.get("name") or f"{writer.preset(j)['journal']} (edited)",
                        guide=d.get("guide", ""), journal=j, created=db.now())
    else:
        db.update("styles", sid, name=d.get("name"), guide=d.get("guide"))
    return jsonify(writer.get_style(sid))


@bp.delete("/api/styles/<int:sid>")
def style_delete(sid):
    db.execute("DELETE FROM styles WHERE id=?", (sid,))
    return jsonify(ok=True)


# ------------------------------------------------------------------ journals you add for writing
JOURNAL_FIELDS = ("name", "match", "citations", "spelling", "requirements", "doc_class", "class_options")


def _journal_out(row):
    key = f"c{row['id']}"
    d = latex.template_dir(key)
    return {**row, "key": key, "baseline_style": -(writer.CUSTOM_BASE + row["id"]),
            "files": sorted(f.name for f in d.iterdir() if f.suffix.lower() in latex.TEMPLATE_EXT) if d.exists() else []}


@bp.get("/api/journals")
def journals_list():
    builtin = [{"key": k, "name": p["journal"], "builtin": True,
                "files": sorted(f.name for f in latex.template_dir(k).glob("*") if f.suffix.lower() in latex.TEMPLATE_EXT)
                if latex.template_dir(k).exists() else []} for k, p in writer.PRESETS.items()]
    return jsonify(builtin + [_journal_out(r) for r in db.query("SELECT * FROM journal_styles ORDER BY id")])


def _journal_vals(d):
    v = {k: (d.get(k) or "").strip() for k in JOURNAL_FIELDS if k in d}
    if "citations" in v and v["citations"] not in ("authoryear", "numbered"):
        v["citations"] = "authoryear"
    if "spelling" in v and v["spelling"] not in ("British", "American"):
        v["spelling"] = "British"
    if "doc_class" in v:                                 # a class name, not a path
        v["doc_class"] = re.sub(r"[^A-Za-z0-9_-]", "", re.sub(r"\.cls$", "", v["doc_class"]))
    return v


@bp.post("/api/journals")
def journal_add():
    v = _journal_vals(request.json or {})
    if not v.get("name"):
        return jsonify(ok=False, msg="Give the journal's name"), 400
    v.setdefault("match", v["name"])
    jid = db.insert("journal_styles", **v, created=db.now())
    return jsonify(ok=True, **_journal_out(db.one("SELECT * FROM journal_styles WHERE id=?", (jid,))))


@bp.put("/api/journals/<int:jid>")
def journal_edit(jid):
    db.one("SELECT id FROM journal_styles WHERE id=?", (jid,)) or abort(404)
    db.update("journal_styles", jid, **_journal_vals(request.json or {}))
    return jsonify(ok=True, **_journal_out(db.one("SELECT * FROM journal_styles WHERE id=?", (jid,))))


@bp.delete("/api/journals/<int:jid>")
def journal_delete(jid):
    db.execute("DELETE FROM styles WHERE journal=?", (f"c{jid}",))
    db.execute("DELETE FROM journal_styles WHERE id=?", (jid,))
    return jsonify(ok=True)


@bp.post("/api/journals/<key>/files")
def journal_files(key):
    """The journal's LaTeX template files (.cls, .bst, .sty …) from its 'Guide for authors' page."""
    key = _jkey(key)
    d = latex.template_dir(key)
    d.mkdir(parents=True, exist_ok=True)
    saved, skipped = [], []
    for f in request.files.getlist("files"):
        name = Path(f.filename).name
        if Path(name).suffix.lower() in latex.TEMPLATE_EXT:
            (d / name).write_bytes(f.read())
            saved.append(name)
        else:
            skipped.append(name)
    return jsonify(saved=saved, skipped=skipped)


@bp.delete("/api/journals/<key>/files/<name>")
def journal_file_delete(key, name):
    f = latex.template_dir(_jkey(key)) / Path(name).name
    if f.suffix.lower() in latex.TEMPLATE_EXT:
        f.unlink(missing_ok=True)
    return jsonify(ok=True)


# ------------------------------------------------------------------ drafts (writing studio)
def _draft_folder(did):
    return DRAFTS / str(did)


def _build_draft_files(did, title, body, papers, style_id=0):
    keys, bib = latex.bibliography(papers)
    folder = _draft_folder(did)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "body.tex").write_text(body, encoding="utf-8")
    st = writer.get_style(style_id)
    tex = latex.draft_tex(title, body, numbered=st["numbered"], doc_class=st.get("doc_class", ""),
                          class_options=st.get("class_options", ""))
    latex.write_project(folder, tex, bib, journal=st["journal_key"], numbered=st["numbered"])
    pdf, log = latex.compile_pdf(folder)
    if not pdf and st.get("doc_class") and latex.engine_available():    # the journal's class failed: plain layout
        latex.write_project(folder, latex.draft_tex(title, body, numbered=st["numbered"]), bib,
                            journal=st["journal_key"], numbered=st["numbered"])
        pdf, log2 = latex.compile_pdf(folder)
        log = (f"The journal's LaTeX class '{st['doc_class']}' did not compile (is it installed, or uploaded under "
               f"Writing styles → Journals?), so a plain layout was used.\n" + (log or "")[:600] + ("" if pdf else "\n" + log2))
    latex.zip_folder(folder)
    missing, _ = writer.check_citations(body, keys.values())
    return bool(pdf), log, missing


def _make_draft(progress, d):
    papers = _papers(d)
    big = _llm("write")
    progress(f"Fetching BibTeX for {len(papers)} papers")
    keys, _ = latex.bibliography(papers)
    style = writer.get_style(int(d.get("style_id") or 0))
    kind = d.get("kind") or "Literature review"
    purpose = d.get("notes") or d.get("title") or kind
    notes = d.get("notes", "")
    me = research.get()
    if me.get("study"):                                  # the researcher's own study as background
        notes = (notes + "\n\nBACKGROUND — the author's research (from 'My research'):\n" + me["study"][:4000]).strip()
    vision = _vision(d)
    progress("Relating the studies (themes, lineage, agreements, contradictions)")
    plan = writer.relate(big, papers, keys, writer.vision_purpose(purpose, vision))
    progress(f"Writing the {kind.lower()} in '{style['name']}' style" + (", following your vision" if vision else ""))
    body = writer.write_section(big, kind, papers, keys, style, plan, notes, int(d.get("words") or 900), vision)
    title = d.get("title") or f"{kind} — {datetime.now():%d %b %Y}"
    did = db.insert("drafts", title=title, kind=kind, style_id=style["id"], paper_ids=[p["id"] for p in papers],
                    notes=d.get("notes", ""), plan=plan, latex=body, created=db.now())
    progress("Compiling PDF")
    has_pdf, log, missing = _build_draft_files(did, title, body, papers, style["id"])
    warns = []
    if missing:
        warns.append("Citation keys not in your library (remove or replace): " + ", ".join(missing))
    abs_only = [keys[p["id"]] for p in papers if (p.get("extraction") or {}).get("_text_source") != "full text"]
    if abs_only:
        warns.append(f"{len(abs_only)} paper{'s were' if len(abs_only) != 1 else ' was'} read from the abstract only: "
                     + ", ".join(abs_only))
    if "\\todo" in body:
        n_todo = body.count(chr(92) + "todo")
        warns.append(f"{n_todo} place{'s need' if n_todo != 1 else ' needs'} your input (marked in red).")
    if log.startswith("The journal's LaTeX class"):
        warns.append(log.splitlines()[0])
    if not has_pdf:
        warns.append("PDF not compiled: " + log[:300])
    db.update("drafts", did, warnings=warns)
    return {"draft_id": did}


@bp.post("/api/drafts")
def new_draft():
    return jsonify(job=jobs.start("draft", _make_draft, request.json or {}))


@bp.get("/api/drafts")
def list_drafts():
    return jsonify(db.query("SELECT id,title,kind,style_id,paper_ids,created FROM drafts ORDER BY id DESC"))


@bp.get("/api/drafts/<int:did>")
def get_draft(did):
    d = db.one("SELECT * FROM drafts WHERE id=?", (did,)) or abort(404)
    papers = graph.library(ids=d["paper_ids"]) if d["paper_ids"] else []
    d["keys"] = [{"key": p.get("bibkey"), "title": p["title"], "year": (p["pub_date"] or "")[:4]} for p in papers]
    d["has_pdf"] = (_draft_folder(did) / "main.pdf").exists()
    return jsonify(d)


@bp.put("/api/drafts/<int:did>")
def save_draft(did):
    d = db.one("SELECT * FROM drafts WHERE id=?", (did,)) or abort(404)
    body = (request.json or {}).get("latex", d["latex"])
    papers = graph.library(ids=d["paper_ids"])
    has_pdf, log, missing = _build_draft_files(did, d["title"], body, papers, d.get("style_id") or 0)
    warns = [w for w in (d["warnings"] or []) if not w.startswith(("Citation keys", "PDF not", "The journal's LaTeX class"))]
    if missing:
        warns.insert(0, "Citation keys not in your library (remove or replace): " + ", ".join(missing))
    if log.startswith("The journal's LaTeX class"):
        warns.append(log.splitlines()[0])
    if not has_pdf:
        warns.append("PDF not compiled: " + log[:300])
    db.update("drafts", did, latex=body, warnings=warns)
    return jsonify(has_pdf=has_pdf, log=log, warnings=warns)


@bp.get("/drafts/<int:did>/<kind>")
def draft_file(did, kind):
    d = db.one("SELECT title FROM drafts WHERE id=?", (did,))
    if not d or kind not in _FILES:
        abort(404)
    name, mime = _FILES[kind]
    f = _draft_folder(did) / name
    if not f.exists():
        abort(404)
    return send_file(f, mimetype=mime, as_attachment=kind != "pdf",
                     download_name=f"{_slug(d['title'])}{'_body' if kind == 'body' else ''}{Path(name).suffix}")


@bp.delete("/api/drafts/<int:did>")
def delete_draft(did):
    db.execute("DELETE FROM drafts WHERE id=?", (did,))
    return jsonify(ok=True)


# ------------------------------------------------------------------ my research
@bp.get("/api/research")
def get_research():
    return jsonify(research.get())


@bp.put("/api/research")
def put_research():
    d = request.json or {}
    return jsonify(research.save(d.get("study"), d.get("profile")))


@bp.post("/api/research/build")
def build_research():
    study = (request.json or {}).get("study", "").strip()
    if len(study) < 40:
        abort(400, "Describe your study in a few sentences first")
    research.save(study=study)
    return jsonify(job=jobs.start("research", lambda progress: research.build_profile(progress, _llm("write"), study)))


@bp.post("/api/research/reapply")
def reapply_research():
    """Re-read every stored paper with the checklist (uses API credits)."""
    def run(progress):
        ws = db.query("SELECT id, name FROM watches")
        for i, w in enumerate(ws, 1):
            progress(f"Re-reading '{w['name']}' ({i}/{len(ws)})")
            watcher.run_watch(w["id"], resummarize=True)
        return {"watches": len(ws)}
    return jsonify(job=jobs.start("reapply", run))


@bp.post("/api/papers/<int:pid>/research_summary")
def make_research_summary(pid):
    def run(progress):
        p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
        s = db.get_settings()
        if p["pdf_path"] and Path(p["pdf_path"]).exists():
            text, kind = latex_free_text(p, s), "full text"
        else:
            text, kind = p.get("abstract") or "", "abstract only"
        progress(f"Reading {p['title'][:50]}")
        md = research.research_summary(_llm(), p, text, kind, research.active())
        db.update("papers", pid, research_summary=md)
        return {"paper_id": pid}
    return jsonify(job=jobs.start("summary", run))


def latex_free_text(p, s):
    from fetch_extract import pdf_text
    from llm import text_budget
    return pdf_text(Path(p["pdf_path"]), text_budget(s))


# ------------------------------------------------------------------ topic search
@bp.post("/api/search")
def run_search():
    d = request.json or {}
    q = (d.get("query") or "").strip()
    if not q:
        abort(400, "Enter search words")
    yt = int(d.get("year_to") or datetime.now().year)
    yf = int(d.get("year_from") or yt - 10)
    s = db.get_settings()

    def run(progress):
        _, small = watcher.make_llms(s)
        return search.topic_search(progress, small if d.get("score", True) else None, q, min(yf, yt), max(yf, yt),
                                   int(d.get("n") or 100), bool(d.get("q1_only")),
                                   int(d.get("w_recency", s["weight_recency"])), int(d.get("w_q1", s["weight_q1"])))
    return jsonify(job=jobs.start("search", run))


@bp.get("/api/search/last")
def last_search():
    return jsonify(search.last() or {})


@bp.get("/api/requests")
def requests_status():
    """Download requests: on the AI computer how many papers are chosen; on the institute computer which files wait."""
    import csv as _csv
    import io as _io
    from datetime import datetime as _dt
    s = db.get_settings()
    out = {"role": s.get("role"), "files": [], "local_dir": str(library.library_dir() / dlist.REQ_LOCAL)}
    d = dlist._sync_requests_dir()
    out["sync_dir"] = str(d) if d else ""
    if s.get("role") == "reader":
        out["chosen"] = len(dlist.chosen_rows())
    else:
        for f in dlist.request_files():
            try:
                n = sum(1 for _ in _csv.reader(_io.StringIO(f.read_text(encoding="utf-8-sig", errors="replace")))) - 1
            except OSError:
                n = 0
            out["files"].append({"name": f.name, "papers": max(0, n), "date": _dt.fromtimestamp(f.stat().st_mtime).strftime("%d %b %H:%M")})
    return jsonify(out)


@bp.post("/api/requests/write")
def requests_write():
    return jsonify(papers=dlist.write_requests())


@bp.post("/api/requests/run")
def requests_run():
    return jsonify(job=jobs.start("requests", lambda progress: dlist.process_requests(progress, progress=progress)))


@bp.get("/api/downloads/guard")
def guard_status():
    import governor
    return jsonify(governor.status())


@bp.post("/api/downloads/guard/resume")
def guard_resume():
    import governor
    governor.resume((request.json or {}).get("publisher"))
    return jsonify(ok=True)


@bp.post("/api/search/add")
def add_search_results():
    d = request.json or {}
    last = search.last() or {}
    chosen = [it for it in last.get("items", []) if (it["doi"] or it["openalex_id"]) in set(d.get("keys") or [])]
    wid = int(d["watch_id"])
    ids = search.add_to_watch(chosen, wid)

    def run(progress):
        s = db.get_settings()
        w = db.one("SELECT * FROM watches WHERE id=?", (wid,))
        big, _ = watcher.make_llms(s)
        held = 0
        for i, pid in enumerate(ids, 1):
            progress(f"Downloading and reading {i}/{len(ids)}")
            p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
            r = watcher.process_paper(p, w, s, big, progress, progress=lambda m, i=i: progress(f"{m} · {i}/{len(ids)}"))
            if r and r.startswith("held"):
                held += 1
                progress(f"Held back: {r[6:]}")
            try:
                graph.enrich_paper(db.one("SELECT * FROM papers WHERE id=?", (pid,)), s["email"], with_citing=False)
            except Exception:
                pass
        return {"added": len(ids), "held": held}
    import governor
    return jsonify(ok=True, added=len(ids), plan=governor.plan(len(ids)), job=jobs.start("add", run) if ids else None)


# ------------------------------------------------------------------ quartiles + PDF library
@bp.get("/api/quartiles")
def quartile_status():
    return jsonify(quartiles.status())


@bp.post("/api/quartiles/download")
def quartile_download():
    try:
        return jsonify(ok=True, **quartiles.download())
    except Exception as e:
        return jsonify(ok=False, msg=str(e))


@bp.post("/api/quartiles/upload")
def quartile_upload():
    f = request.files.get("file")
    try:
        return jsonify(ok=True, **quartiles.save_csv(f.read()))
    except Exception as e:
        return jsonify(ok=False, msg=str(e))


@bp.post("/api/library/organise")
def organise_library():
    return jsonify(job=jobs.start("library", library.organise_all))


# ------------------------------------------------------------------ import a folder of PDFs
@bp.post("/api/import/scan")
def import_scan():
    d = request.json or {}
    folder = (d.get("folder") or "").strip().strip('"')
    if not folder or not Path(folder).expanduser().is_dir():
        return jsonify(ok=False, msg=f"Folder not found: {folder or '(empty)'}"), 400
    s = db.get_settings()

    def run(progress):
        _, small = watcher.make_llms(s) if d.get("use_llm", True) else (None, None)
        return importer.scan(progress, folder, bool(d.get("recursive", True)), small)
    return jsonify(job=jobs.start("scan", run))


@bp.post("/api/import/upload")
def import_upload():
    """Browser folder upload: files arrive in small batches and are saved under data/import_uploads/<batch>/."""
    batch = re.sub(r"[^A-Za-z0-9_-]", "", request.args.get("batch", "")) or "upload"
    base = importer.UPLOADS / batch
    paths = request.form.getlist("paths")
    n = 0
    for i, f in enumerate(request.files.getlist("files")):
        rel = Path(paths[i] if i < len(paths) else f.filename)
        parts = [re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", x) for x in rel.parts if x not in ("", ".", "..")]
        if not parts or not parts[-1].lower().endswith(".pdf"):
            continue
        dest = base.joinpath(*parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        f.save(dest)
        n += 1
    return jsonify(saved=n, folder=str(base))


@bp.get("/api/import/last")
def import_last():
    return jsonify(importer.last_scan() or {})


@bp.post("/api/import/run")
def import_run():
    d = request.json or {}
    scan = importer.last_scan() or {}
    want = set(d.get("hashes") or [])
    ok_status = ("identified", "partial", "unidentified", "no_text", "attach")
    items, seen = [], set()
    for x in scan.get("items", []):                     # 1. one paper per file, never the duplicates
        if x.get("hash") in want and x["status"] in ok_status and x["hash"] not in seen:
            seen.add(x["hash"])
            items.append(x)
    if not items:
        return jsonify(ok=False, msg="Nothing selected"), 400
    uploaded = str(scan.get("folder", "")).startswith(str(importer.UPLOADS))
    mode = "copy" if uploaded else (d.get("mode") if d.get("mode") in ("copy", "keep") else "copy")
    follow = bool(d.get("watch_folder")) and not uploaded
    if d.get("new_name"):
        wid = db.insert("watches", name=d["new_name"].strip()[:80], journals=[], keywords="", request="",
                        fields=[], freq="daily" if follow else "manual", at_time="07:00", weekday=0,
                        min_score=0, lookback_days=30, active=1, created=db.now())
    elif str(d.get("watch_id") or "").isdigit() and db.one("SELECT id FROM watches WHERE id=?", (int(d["watch_id"]),)):
        wid = int(d["watch_id"])
    else:
        return jsonify(ok=False, msg="Choose a watch to add the papers to, or give a name for a new one."), 400
    if follow:
        db.update("watches", wid, import_folder=scan["folder"], import_recursive=int(bool(scan.get("recursive"))),
                  import_mode=mode)
        w = db.one("SELECT * FROM watches WHERE id=?", (wid,))
        if w["freq"] == "manual":
            db.update("watches", wid, freq="daily")
        try:
            import app as appmod
            appmod.schedule(db.one("SELECT * FROM watches WHERE id=?", (wid,)))
        except Exception:
            pass

    def run(progress):
        res = importer.import_items(progress, items, wid, mode, bool(d.get("read", True)))
        if uploaded:
            shutil.rmtree(scan["folder"], ignore_errors=True)
        return res
    return jsonify(ok=True, watch_id=wid, job=jobs.start("import", run))


# ------------------------------------------------------------------ two computers: sync + reading what arrived
@bp.post("/api/sync")
def sync_route():
    import sync

    def run(progress):
        try:
            return sync.sync_and_process(progress)
        except sync.SyncError as e:
            raise RuntimeError(str(e))
    return jsonify(job=jobs.start("sync", run))


@bp.get("/api/sync/status")
def sync_status():
    import sync
    return jsonify({**sync.status(), "ai_set": bool(watcher.make_llms(db.get_settings())[0])})


@bp.post("/api/process")
def process_route():
    wid = (request.json or {}).get("watch")
    return jsonify(job=jobs.start("process", lambda progress: watcher.process_pending(progress, [int(wid)] if wid else None)))


# ------------------------------------------------------------------ Ollama (local AI) helpers for Settings
@bp.get("/api/ollama/models")
def ollama_models_route():
    import llm
    try:
        return jsonify(ok=True, models=llm.ollama_models(request.args.get("url") or None))
    except Exception as e:
        return jsonify(ok=False, msg=f"Can't reach Ollama at {request.args.get('url') or llm.OLLAMA_DEFAULT}: {e.__class__.__name__}")


@bp.post("/api/ollama/test")
def ollama_test_route():
    import time
    import llm
    d = request.json or {}
    t0 = time.time()
    try:
        m = llm.LLM("ollama", d.get("model"), d.get("url"), d.get("ctx") or 32768)
        out = m.ask_json("You answer in JSON.", 'Return {"ok": true, "word": "<one word describing science>"}', max_tokens=50)
        return jsonify(ok=True, seconds=round(time.time() - t0, 1), reply=out)
    except Exception as e:
        return jsonify(ok=False, msg=str(e)[:300])



@bp.get("/api/sync/candidates")
def sync_candidates():
    import sync
    return jsonify(sync.cloud_candidates())


@bp.post("/api/sync/use")
def sync_use():
    import sync
    folder = (request.json or {}).get("folder", "")
    try:
        return jsonify(ok=True, folder=sync.use_cloud_folder(folder))
    except OSError as e:
        return jsonify(ok=False, msg=f"Could not create {folder}: {e}")



# ------------------------------------------------------------------ papers to download by hand
@bp.get("/api/missing")
def missing_info():
    rows = library.missing_papers(request.args.get("watch") or None)
    inbox = library.inbox_dir()
    s = db.get_settings()
    return jsonify(count=len(rows), list_path=str(library.library_dir() / library.LIST_NAME), inbox=str(inbox),
                   waiting_in_inbox=sum(1 for f in inbox.rglob("*") if f.suffix.lower() == ".pdf"),
                   not_opened=sum(1 for r in rows if not r.get("manual_opened")),
                   watch_downloads=bool(s.get("watch_downloads")), downloads=str(library.downloads_dir()))


@bp.post("/api/missing/open")
def missing_open():
    """Open the next few papers' links in the computer's default browser (the one with the institute login)."""
    import time
    import webbrowser
    b = request.get_json(silent=True) or {}
    n = max(1, min(int(b.get("n") or 10), 25))
    rows, total = library.next_to_open(n, b.get("watch") or None)
    opened = 0
    for r in rows:
        url = f"https://doi.org/{r['doi']}"
        try:
            if os.name == "nt":
                os.startfile(url)                       # the default browser, not the app window
            else:
                webbrowser.open_new_tab(url)
        except Exception:
            continue
        db.execute("UPDATE papers SET manual_opened=? WHERE doi=?", (db.stamp(), r["doi"]))
        opened += 1
        time.sleep(0.4)                                 # let the browser open tabs in order
    return jsonify(opened=opened, total=total, links=[f"https://doi.org/{r['doi']}" for r in rows])


@bp.get("/api/missing.txt")
def missing_txt():
    rows = library.missing_papers(request.args.get("watch") or None)
    text = library.missing_text(rows, library.inbox_dir())
    from flask import Response
    return Response("\ufeff" + text, mimetype="text/plain",
                    headers={"Content-Disposition": "attachment; filename=Papers_to_download_manually.txt"})


@bp.post("/api/inbox/check")
def inbox_check():
    def run(progress):
        res = library.process_inbox(progress)
        res["attached"] += library.process_downloads(progress)["attached"]
        s = db.get_settings()
        if res["attached"] and s.get("role") != "downloader":
            watcher.process_pending(progress)
        library.write_missing_list()
        return res
    return jsonify(job=jobs.start("inbox", run))
