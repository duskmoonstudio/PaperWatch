"""Scheduled journal watch: find new papers → screen → download → summarise → store."""
from __future__ import annotations

import html
import re
import threading
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import db
import library
import research
from agent import EXTRACT_PROMPT, EXTRACT_SYS, SCREEN_PROMPT, SCREEN_SYS
from fetch_extract import download_institutional, pdf_text
from llm import LLM, ai_problem, text_budget
from papers import http_get, set_contact
from sources import _inv_abstract

PROGRESS: dict[int, str] = {}          # watch_id → live status text for the UI


# ------------------------------------------------------------------ pause / resume / stop a running check
class Stopped(Exception):
    """Raised at the next safe point after the user pressed Stop."""


_CTRL: dict = {}                        # watch_id → {"go": Event (cleared = paused), "stop": bool}


def control(watch_id, action):
    c = _CTRL.get(watch_id)
    if not c:
        return None
    if action == "pause":
        c["go"].clear()
    elif action == "resume":
        c["go"].set()
    elif action == "stop":
        c["stop"] = True
        c["go"].set()                      # wake a paused run so it can stop
    return run_state(watch_id)


def run_state(watch_id):
    c = _CTRL.get(watch_id)
    if not c:
        return None
    return "stopping" if c["stop"] else "paused" if not c["go"].is_set() else "running"


def checkpoint(watch_id):
    """Called between steps: waits while paused, raises Stopped after Stop."""
    c = _CTRL.get(watch_id)
    if not c:
        return
    if c["stop"]:
        raise Stopped()
    if not c["go"].is_set():
        was = PROGRESS.get(watch_id, "")
        PROGRESS[watch_id] = f"Paused at: {was}" if was else "Paused"
        while not c["go"].wait(0.5):
            pass
        if c["stop"]:
            raise Stopped()
        PROGRESS[watch_id] = was
_LOCKS: dict[int, threading.Lock] = {}


# ------------------------------------------------------------------ discovery (Crossref)
def search_journals(q, email=None):
    r = http_get("https://api.crossref.org/journals", params={"query": q, "rows": 12, "mailto": email or None})
    if not r or not r.ok:
        return []
    out = []
    for j in r.json()["message"]["items"]:
        issns = j.get("ISSN") or []
        if issns:
            out.append({"name": j.get("title"), "issn": issns[0], "publisher": j.get("publisher", ""),
                        "issns": issns})
    return out


def _date(parts):
    try:
        p = (parts.get("date-parts") or [[]])[0]
        return "-".join(f"{x:02d}" if i else str(x) for i, x in enumerate(p))
    except Exception:
        return ""


def _clean_abstract(a):
    a = re.sub(r"<[^>]+>", " ", a or "")
    a = re.sub(r"^\s*Abstract\s*", "", html.unescape(a))
    return " ".join(a.split())


def crossref_new(issn, since: date | None, email=None, cap=600, year_from=None, year_to=None, query=None):
    """Articles a journal registered with Crossref since a date (includes online-first),
    optionally limited to a range of publication years. since=None → whole year range (back-fill).
    query: words to rank by (the most relevant come first), so a back-fill over many years of a big
    journal brings the papers that matter instead of the first few hundred it published."""
    filt = ["type:journal-article"]
    if since:
        filt.append(f"from-created-date:{since.isoformat()}")
    if year_from:
        filt.append(f"from-pub-date:{int(year_from)}-01-01")
    if year_to:
        filt.append(f"until-pub-date:{int(year_to)}-12-31")
    items, cursor = [], "*"
    while len(items) < cap:
        params = {"filter": ",".join(filt), "rows": 100, "cursor": cursor, "mailto": email or None,
                  "select": "DOI,title,author,container-title,published,created,abstract,URL,link,ISSN"}
        if query:
            params["query.bibliographic"] = query
        r = http_get(f"https://api.crossref.org/journals/{issn}/works", params=params)
        if not r or not r.ok:
            raise RuntimeError(f"Crossref error for ISSN {issn}: {r.status_code if r else 'no response'}")
        msg = r.json()["message"]
        batch = msg.get("items", [])
        items += batch
        cursor = msg.get("next-cursor")
        if len(batch) < 100 or not cursor:
            break
    out = []
    for it in items:
        title = " ".join((it.get("title") or [""])[0].split())
        if not title:
            continue
        out.append({
            "doi": it["DOI"].lower(),
            "title": html.unescape(re.sub(r"<[^>]+>", "", title)),
            "authors": [" ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name", "")
                        for a in it.get("author", [])],
            "journal": (it.get("container-title") or [""])[0],
            "pub_date": _date(it.get("published") or it.get("created") or {}),
            "abstract": _clean_abstract(it.get("abstract")),
            "landing_url": it.get("URL", ""),
            "issn": ",".join(it.get("ISSN") or []) or issn,
            "pdf_urls": [l["URL"] for l in it.get("link", [])
                         if "pdf" in (l.get("content-type") or "") or "api.elsevier" in l.get("URL", "")],
        })
    return out


def openalex_query(phrases):
    """Your keywords as one OpenAlex search: cryogenic OR "venturi cavitation" OR ..."""
    terms = []
    for p in dict.fromkeys(x.strip() for x in phrases if x and x.strip()):
        p = re.sub(r'["()]', " ", p).strip()
        terms.append(f'"{p}"' if " " in p else p)
    return " OR ".join(terms[:30])


def openalex_backfill(issn, phrases, year_from=None, year_to=None, email=None, cap=2000):
    """First check of a watch: the journal's papers whose TITLE OR ABSTRACT matches your keywords, over the
    chosen years, most relevant first — with their abstracts. Same shape as crossref_new()."""
    yf = int(year_from) if year_from else 1900
    yt = int(year_to) if year_to else date.today().year
    out, cursor = [], "*"
    while cursor and len(out) < cap:
        r = http_get("https://api.openalex.org/works", params={
            "search": openalex_query(phrases),
            "filter": f"publication_year:{yf}-{yt},primary_location.source.issn:{issn}",
            "per-page": 200, "cursor": cursor, "mailto": email or None,
            "select": "doi,title,publication_date,authorships,primary_location,best_oa_location,abstract_inverted_index,type"})
        if r is None or not r.ok:
            raise RuntimeError(f"OpenAlex error {r.status_code if r is not None else 'no response'}")
        d = r.json()
        for w in d.get("results", []):
            doi = (w.get("doi") or "").replace("https://doi.org/", "").lower()
            title = " ".join((w.get("title") or "").split())
            if not doi or not title or w.get("type") in ("paratext", "erratum", "retraction"):
                continue
            loc = w.get("primary_location") or {}
            pdfs = [u for u in ((w.get("best_oa_location") or {}).get("pdf_url"), loc.get("pdf_url")) if u]
            out.append({"doi": doi, "title": html.unescape(re.sub(r"<[^>]+>", "", title)),
                        "authors": [a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")],
                        "journal": (loc.get("source") or {}).get("display_name") or "",
                        "pub_date": w.get("publication_date") or "", "abstract": _inv_abstract(w.get("abstract_inverted_index")),
                        "landing_url": loc.get("landing_page_url") or f"https://doi.org/{doi}", "issn": issn,
                        "pdf_urls": list(dict.fromkeys(pdfs))})
        cursor = (d.get("meta") or {}).get("next_cursor")
        if not d.get("results"):
            break
    return out[:cap]


def openalex_abstracts(dois, email=None):
    """Abstracts for many papers at once (50 per request) → {doi: abstract}."""
    out = {}
    dois = [d for d in dict.fromkeys(x.lower() for x in dois if x)]
    for i in range(0, len(dois), 50):
        chunk = dois[i:i + 50]
        r = http_get("https://api.openalex.org/works", params={
            "filter": "doi:" + "|".join(chunk), "per-page": 50, "mailto": email or None,
            "select": "doi,abstract_inverted_index"}, tries=2)
        if r is None or not r.ok:
            continue
        for w in r.json().get("results", []):
            a = _inv_abstract(w.get("abstract_inverted_index"))
            if a:
                out[(w.get("doi") or "").replace("https://doi.org/", "").lower()] = a
    return out


def openalex_abstract(doi, email=None):
    r = http_get(f"https://api.openalex.org/works/doi:{doi}", params={"mailto": email or None}, tries=2)
    if r is not None and r.ok:
        return _inv_abstract(r.json().get("abstract_inverted_index"))
    return ""


# ------------------------------------------------------------------ LLM helpers
def make_llms(s):
    import os
    if s.get("role") == "downloader":                 # institute computer: never uses an AI model
        return None, None
    if s["backend"] == "ollama":
        if not s.get("ollama_model"):
            return None, None
        big = LLM("ollama", s["ollama_model"], s.get("ollama_url"), s.get("ollama_ctx"))
        small = LLM("ollama", s.get("ollama_screen_model") or s["ollama_model"], s.get("ollama_url"), s.get("ollama_ctx"))
        return big, small
    if s["backend"] == "anthropic":
        if not (s["anthropic_api_key"] or os.getenv("ANTHROPIC_API_KEY")):
            return None, None
        if s["anthropic_api_key"]:
            os.environ["ANTHROPIC_API_KEY"] = s["anthropic_api_key"]
    else:
        if s["openai_api_key"]:
            os.environ["OPENAI_API_KEY"] = s["openai_api_key"]
    big = LLM(s["backend"], s["model"] or None, s["base_url"] or None)
    small = LLM(s["backend"], s["screen_model"] or s["model"] or None, s["base_url"] or None)
    return big, small


def has_criteria(w):
    """Is there anything to judge relevance against: the watch's keywords or request, or My research?"""
    return bool((w.get("keywords") or "").strip() or (w.get("request") or "").strip() or research.active())


def _score(v):
    """8, "8", "8/10", "score: 8" → 8.0 (clamped to 0–10); None when there is no number."""
    m = re.search(r"-?\d+(?:\.\d+)?", str(v)) if v is not None else None
    return max(0.0, min(10.0, float(m.group()))) if m else None


def screen_papers(small, rows, watch, tick=None, log=None):
    """Give each paper a 0–10 relevance score. A batch the model fails on is tried again once (in halves);
    papers still without a score keep score=None and are NOT treated as relevant. Returns how many."""
    topic = (watch.get("keywords") or "").strip() or watch["name"]
    goal = watch["request"] or f"Papers relevant to: {topic}"
    prof = research.active()
    if prof:                                          # judge against the researcher's own study too
        goal += "\n\n" + research.profile_block(prof, max_items=12)

    def run(batch):
        items = "\n\n".join(f"id={j}: {p['title']}\n{(p['abstract'] or '[no abstract]')[:1200]}"
                            for j, p in enumerate(batch))
        res = small.ask_json(SCREEN_SYS, SCREEN_PROMPT.format(topic=topic, request=goal, items=items))
        if isinstance(res, dict):                     # {"papers": [...]} or {"0": 7, ...}
            res = next((v for v in res.values() if isinstance(v, list)), None) or \
                [{"id": k, "score": v} for k, v in res.items()]
        for r in res or []:
            m = re.search(r"\d+", str(r.get("id"))) if isinstance(r, dict) else None
            if not m:
                continue
            j = int(m.group())
            sc = _score(r.get("score")) if isinstance(r, dict) else None
            if 0 <= j < len(batch) and sc is not None:
                batch[j]["score"] = sc

    for i in range(0, len(rows), 20):
        if tick:
            tick()
        batch = rows[i:i + 20]
        for attempt in (batch, batch[:10], batch[10:]):
            todo = [p for p in attempt if p.get("score") is None]
            if not todo:
                continue
            try:
                run(todo)
            except Stopped:
                raise
            except Exception as e:
                if log:
                    log(f"screening: the model didn't answer properly ({str(e)[:80]}) — trying again")
    left = sum(1 for p in rows if p.get("score") is None)
    if left and log:
        log(f"{left} paper(s) could not be screened this time — they wait for the next check (not downloaded)")
    return left


def make_writer(s):
    """The model for writing tasks (writing studio, report synthesis, style learning, checklist building).
    Falls back to the reading model when no separate writing model is set."""
    big, _ = make_llms(s)
    if not big:
        return None
    if s["backend"] == "ollama" and s.get("ollama_write_model") and s["ollama_write_model"] != s.get("ollama_model"):
        return LLM("ollama", s["ollama_write_model"], s.get("ollama_url"), s.get("ollama_ctx"))
    if s["backend"] in ("anthropic", "openai") and s.get("write_model") and s["write_model"] != s.get("model"):
        return LLM(s["backend"], s["write_model"], s.get("base_url") or None)
    return big


# ------------------------------------------------------------------ keyword pre-filter (no AI)
def _stems(phrase):
    return [w[:6] if len(w) > 6 else w for w in re.findall(r"[a-z0-9]+", phrase.lower()) if len(w) > 2]


def keyword_filter(rows, phrases):
    """Keep a paper if every word of at least one phrase appears (word starts) in its title/abstract.
    'oscillation' also matches 'oscillating'; used on the institute computer instead of AI screening."""
    pats = [st for st in (_stems(p) for p in phrases) if st]
    keep, drop = [], []
    for p in rows:
        words = set()
        for w in re.findall(r"[a-z0-9]+", f"{p.get('title', '')} {p.get('abstract', '')}".lower()):
            words.update(w[:k] for k in range(3, min(len(w), 6) + 1))
        (keep if any(all(t[:6] in words for t in st) for st in pats) else drop).append(p)
    return keep, drop


def filter_phrases(w):
    """Phrases for the no-AI keyword filter: the watch's own keywords when it has them (they are the
    precise ones); otherwise the search phrases from My research."""
    ph = [x.strip() for x in (w.get("keywords") or "").split(",") if x.strip()]
    if not ph:
        prof = research.active()
        ph = list(prof.get("keywords") or []) if prof else []
    return ph


def summarise(big, paper, watch, max_chars):
    if paper.get("pdf_path") and Path(paper["pdf_path"]).exists():
        text, kind = pdf_text(Path(paper["pdf_path"]), max_chars), "full text"
    elif paper.get("abstract"):
        text, kind = paper["abstract"], "abstract only"
    else:
        return None
    prof = research.active()
    if prof:                                          # checklist-driven reading
        return research.read_paper(big, paper, watch, text, kind, prof)
    fields = watch["fields"] or []
    request = watch["request"] or f"Summarise this paper for a researcher following: {watch['keywords'] or watch['name']}"
    out = big.ask_json(EXTRACT_SYS, EXTRACT_PROMPT.format(
        request=request,
        fields_block=("Extract these fields:\n" + "\n".join(f"- {f}" for f in fields) + "\n") if fields else "",
        fields_json=", ".join(f'"{f}": ...' for f in fields),
        title=paper["title"], year=(paper.get("pub_date") or "")[:4], venue=paper.get("journal", ""),
        kind=kind, text=text), max_tokens=3000)
    out["_text_source"] = kind
    return out


# ------------------------------------------------------------------ one paper
def process_paper(p, watch, s, big, log, force=False, download=True, tick=None, progress=None):
    """Download (if needed) then summarise one stored paper row.
    Returns 'held: <reason>' when the download guard says this paper must wait for a later run."""
    import governor
    pid = p["id"]
    if download and s.get("role") == "reader":
        download = False                             # home computer: PDFs come from the institute via sync
    if download and not p["pdf_path"] and p["doi"]:
        try:
            governor.before(p["doi"], log, tick, progress)   # spacing, batches and daily limits per publisher
        except governor.Held as e:
            db.update("papers", pid, note=f"waiting to download: {e}")
            return f"held: {e}"
        slug = re.sub(r"[^A-Za-z0-9]+", "_", p["doi"])[:80]
        signals = []
        path, note = download_institutional(
            p["doi"], db.DATA / "pdfs" / f"{slug}.pdf", p.get("pdf_urls") or [], s["email"],
            s["elsevier_api_key"], s["wiley_tdm_token"], s["download_delay"], signals=signals)
        warning = governor.after(p["doi"], bool(path), signals[0] if signals else "")
        if warning:
            log("⚠ " + warning)
        if signals and not path:                      # pushed back: leave the paper as it was, try it later
            db.update("papers", pid, note=f"waiting to download: {note}")
            return f"held: {warning or note}"
        p["pdf_path"] = str(path) if path else ""
        db.update("papers", pid, pdf_path=p["pdf_path"], note=note, attempts=(p["attempts"] or 0) + 1,
                  status="pdf" if path else "no_pdf")
        if path:
            library.file_pdf(p, watch)             # → Firstauthor_et al.(year)_Title.pdf
        log(f"{'PDF ' if path else 'no PDF'} ({note}): {p['title'][:70]}")
        if not path and p.get("extraction") and not force:
            return                         # still no PDF and abstract already summarised
    if big:
        try:
            ext = summarise(big, p, watch, text_budget(s))
            if ext:
                db.update("papers", pid, extraction=ext,
                          status="summarized" if p["pdf_path"] else "summarized_abstract")
        except Exception as e:
            log(f"summary failed: {p['title'][:60]}: {e}")


# ------------------------------------------------------------------ the scheduled job
def run_watch(watch_id: int, resummarize=False):
    lock = _LOCKS.setdefault(watch_id, threading.Lock())
    if not lock.acquire(blocking=False):
        return "already running"
    w = db.one("SELECT * FROM watches WHERE id=?", (watch_id,))
    _CTRL[watch_id] = {"go": threading.Event(), "stop": False}
    _CTRL[watch_id]["go"].set()
    tick = lambda: checkpoint(watch_id)
    run_id = db.insert("runs", watch_id=watch_id, started=db.now(), status="running")
    lines = []

    def log(msg):
        line = f"{datetime.now():%H:%M:%S}  {msg}"
        lines.append(line)
        PROGRESS[watch_id] = msg
        print(f"[watch {watch_id}] {msg}")

    found = added = 0
    try:
        s = db.get_settings()
        set_contact(s["email"])
        big, small = make_llms(s)
        ai_list = s.get("role") == "downloader" and s.get("dl_source", "ai") == "ai"
        if ai_list:
            log("Institute mode: downloading the papers your AI computer chose (download request); "
                "no searching or keyword filtering here")
        elif s.get("role") == "downloader":
            log("Institute mode: finding papers with your keywords and downloading them — papers are read on your AI computer")
        elif not big:
            log("No AI model set up in Settings — papers will be listed and downloaded but not summarised")
        else:
            problem = ai_problem(small) or ai_problem(big)
            if problem:                                   # don't let an unreachable model keep every paper
                log(f"AI model not available: {problem}. Filtering with your keywords instead; "
                    "the papers are screened and read once the AI is available.")
                big = small = None

        if ai_list and not resummarize:                   # institute computer: the AI computer chose the papers
            import dlist
            res = dlist.process_requests(log, tick, watch_id=None,
                                         progress=lambda m: PROGRESS.__setitem__(watch_id, m))
            added = res["downloaded"] + res["found"]
            db.update("watches", watch_id, last_checked=date.today().isoformat())
        elif s.get("role") == "reader" and not resummarize and (not big or not s.get("reader_finds", 1)):
            if not big:
                log("No AI model is available here, so no new papers are looked for (they would be unscreened); "
                    "reading what arrived from the institute computer instead")
            res = process_pending(log, [watch_id], s, big, small, tick=tick)
            added = res["read"]
        elif resummarize:
            rows = db.query("SELECT * FROM papers WHERE watch_id=? AND status!='filtered'", (watch_id,))
            for i, p in enumerate(rows, 1):
                tick()
                PROGRESS[watch_id] = f"Re-summarising {i}/{len(rows)}"
                process_paper(p, w, s, big, log, force=True)
        else:
            today = date.today()
            yf, yt = w.get("year_from"), w.get("year_to")
            if w["last_checked"]:
                since = date.fromisoformat(w["last_checked"]) - timedelta(days=2)
            elif yf:
                since = None                                  # first check: back-fill the chosen years
            else:
                since = today - timedelta(days=w["lookback_days"] or 30)
            new_ids = []
            # first check over a year range: ask for the papers that match the topic, most relevant first
            phrases = filter_phrases(w) if since is None else []
            query = " ".join(dict.fromkeys(phrases))[:300] or None
            for j in w["journals"] or []:
                tick()
                span = f"published {yf or '…'}–{yt or 'now'}" if since is None else f"since {since}"
                log(f"Checking {j['name']} ({span})" + (" for papers matching your topic" if query else ""))
                cap = 600 if since else 2000
                got = None
                if query:                                 # title AND abstract search on OpenAlex, all chosen years
                    try:
                        got = openalex_backfill(j["issn"], phrases, yf, yt, s["email"], cap=cap)
                        log(f"{j['name']}: {len(got)} papers whose title or abstract matches your topic")
                    except Exception as e:
                        log(f"OpenAlex search unavailable ({e}) — searching titles on Crossref instead")
                if got is None:
                    got = crossref_new(j["issn"], since, s["email"], cap=cap, year_from=yf, year_to=yt, query=query)
                if len(got) >= cap and not query:
                    log(f"{j['name']}: stopped at {cap} papers before reaching the end of the years — "
                        "add topic keywords so the first check asks the journal only for matching papers")
                for c in got:
                    tick()
                    found += 1
                    pid = db.insert("papers", watch_id=watch_id, pkey=c["doi"], doi=c["doi"],
                                    title=c["title"], authors=c["authors"], journal=c["journal"] or j["name"],
                                    pub_date=c["pub_date"], abstract=c["abstract"], issn=c.get("issn") or j["issn"],
                                    landing_url=c["landing_url"], pdf_urls=c["pdf_urls"], added=db.now())
                    if pid:
                        new_ids.append(pid)
            new = [db.one("SELECT * FROM papers WHERE id=?", (i,)) for i in new_ids]
            new = [p for p in new if p and p["status"] == "new"]
            added = len(new)
            log(f"{found} papers found, {added} new")
            # papers found by an earlier check that was stopped before it got to them
            ids = {p["id"] for p in new}
            left = [p for p in db.query(
                "SELECT * FROM papers WHERE watch_id=? AND status='new' AND COALESCE(attempts,0)=0 "
                "AND extraction IS NULL AND doi!='' AND (source_file IS NULL OR source_file='')", (watch_id,))
                if p["id"] not in ids]
            if left:
                log(f"Carrying on with {len(left)} paper(s) left over from an earlier check (stopped, or held back by the download guard)")
                new = new + left

            missing = [p for p in new if not p["abstract"] and p.get("doi")]
            if missing:                                    # the keyword filter and the AI read abstracts too
                tick()
                PROGRESS[watch_id] = f"Fetching abstracts for {len(missing)} papers"
                found_abs = openalex_abstracts([p["doi"] for p in missing], s["email"])
                for p in missing:
                    if found_abs.get(p["doi"].lower()):
                        p["abstract"] = found_abs[p["doi"].lower()]
                        db.update("papers", p["id"], abstract=p["abstract"])
                log(f"Abstracts: {len(new) - len(missing) + len(found_abs)} of {len(new)} papers have one "
                    "(titles are used for the rest)")

            keep = new
            if small and new and has_criteria(w) and (w["min_score"] or 0) > 0:
                PROGRESS[watch_id] = f"Screening {len(new)} papers"
                screen_papers(small, [p for p in new if p.get("score") is None], w, tick, log)
                keep, waiting = [], 0
                for p in new:
                    if p.get("score") is None:            # the model didn't score it: don't download, retry next time
                        waiting += 1
                        db.update("papers", p["id"], note="waiting for AI screening")
                        continue
                    ok = p["score"] >= w["min_score"]
                    db.update("papers", p["id"], score=p["score"], status="new" if ok else "filtered",
                              note="" if ok else f"relevance {p['score']:g}/10 is below your minimum {w['min_score']:g}")
                    if ok:
                        keep.append(p)
                if waiting and filter_phrases(w):       # model failed on some: let the keywords decide those
                    unscored = [p for p in new if p.get("score") is None]
                    _, drop = keyword_filter(unscored, filter_phrases(w))
                    for p in drop:
                        db.update("papers", p["id"], status="filtered", note="no keyword match (AI screening failed)")
                    waiting -= len(drop)
                log(f"{len(keep)} relevant (score ≥ {w['min_score']:g}), {len(new) - len(keep) - waiting} filtered out"
                    + (f", {waiting} waiting for screening" if waiting else ""))
            elif not small and new and (w["min_score"] or 0) > 0 and filter_phrases(w):
                keep, drop = keyword_filter(new, filter_phrases(w))
                for p in drop:
                    db.update("papers", p["id"], status="filtered", note="no keyword match (AI screening not used here)")
                log(f"{len(keep)} match your keywords, {len(drop)} filtered out (keyword filter, because no AI model "
                    "is available on this computer; AI screening happens wherever the AI runs)")

            # retry earlier papers that had no PDF (e.g. machine was off-campus)
            retry = db.query("SELECT * FROM papers WHERE watch_id=? AND status IN ('no_pdf','summarized_abstract') "
                             "AND attempts<3 AND pdf_path=''", (watch_id,))
            retry = [p for p in retry if p["id"] not in {k["id"] for k in keep}]
            if w.get("import_folder"):                   # a collection that watches a folder on this computer
                import importer
                ids = importer.rescan_watch_folder(w, log, small)
                keep = keep + [db.one("SELECT * FROM papers WHERE id=?", (i,)) for i in ids]
                added += len(ids)
            todo = keep + retry
            held, held_why = 0, []
            for i, p in enumerate(todo, 1):
                tick()
                PROGRESS[watch_id] = f"Downloading & summarising {i}/{len(todo)}"
                p = db.one("SELECT * FROM papers WHERE id=?", (p["id"],))
                if p["status"] == "summarized_abstract" and not big:
                    continue
                r = process_paper(p, w, s, big, log, tick=tick,
                                  progress=lambda m, i=i: PROGRESS.__setitem__(watch_id, f"{m} · paper {i}/{len(todo)}"))
                if r and r.startswith("held"):
                    held += 1
                    if r not in held_why:
                        held_why.append(r)
                        log(f"Download guard: {r[6:]}")
            if held:
                log(f"{held} paper(s) wait for a later check (download guard). Nothing is lost; "
                    "they are downloaded automatically at the next check.")
            for i, p in enumerate(keep, 1):               # add new papers to the citation map
                tick()
                PROGRESS[watch_id] = f"Linking citations {i}/{len(keep)}"
                try:
                    import graph
                    graph.enrich_paper(p, s["email"], with_citing=False)
                except Exception as e:
                    log(f"citation lookup failed: {e}")
            db.update("watches", watch_id, last_checked=today.isoformat())
            if s.get("role") == "reader":                 # also read whatever PDFs arrived from the institute
                process_pending(log, [watch_id], s, big, small, tick=tick)
        tick()
        status = "ok"
        if s.get("role") == "reader":                     # the AI's choices → download request for the institute
            try:
                import dlist
                dlist.write_requests(log)
            except Exception as e:
                log(f"download request not written: {e}")
        try:                                              # PDFs the user downloaded by hand → attach + read
            res = library.process_inbox(log)
            if res["attached"] and big:
                process_pending(log, [watch_id], s, big, small)
            path, n = library.write_missing_list()
            if n:
                log(f"{n} paper(s) need downloading by hand — see '{path.name}' in your PDF library")
        except Exception as e:
            log(f"manual-download list not updated: {e}")
        if s.get("sync_folder") and s.get("auto_sync"):    # hand the results to the other computer
            try:
                import sync
                st = sync.sync_now(lambda m: None)
                log(f"Synced: {st['papers_out']} papers and {st['pdfs_out']} PDFs sent, {st['papers_new']} received")
            except Exception as e:
                log(f"sync skipped: {e}")
    except Stopped:
        log("Stopped by you. Click Check now to carry on where it left off.")
        status = "stopped"
        try:
            library.write_missing_list()
        except Exception:
            pass
    except Exception as e:
        log(f"ERROR: {e}")
        traceback.print_exc()
        status = "error"
    finally:
        _CTRL.pop(watch_id, None)
        db.update("runs", run_id, finished=db.now(), found=found, added=added, status=status, log="\n".join(lines))
        PROGRESS.pop(watch_id, None)
        lock.release()
    return status


def run_in_background(watch_id, resummarize=False):
    t = threading.Thread(target=run_watch, args=(watch_id, resummarize), daemon=True)
    t.start()


def is_running(watch_id):
    lk = _LOCKS.get(watch_id)
    return bool(lk and lk.locked())


def rescreen(watch_id, everything, log):
    """Check relevance again for a watch's papers: those without a score, or (everything=True) all of them
    except starred and imported ones, e.g. after changing keywords, My research or the minimum score."""
    w = db.one("SELECT * FROM watches WHERE id=?", (watch_id,))
    if everything:
        for p in db.query("SELECT id,status,pdf_path FROM papers WHERE watch_id=? AND COALESCE(starred,0)=0 "
                          "AND COALESCE(kept,0)=0 AND (source_file IS NULL OR source_file='')", (watch_id,)):
            upd = {"score": None}
            if p["status"] == "filtered":            # may come back if it now passes
                upd.update(status="no_pdf" if not p["pdf_path"] else "pdf", attempts=0, note="")
            db.update("papers", p["id"], **upd)
    before = db.one("SELECT COUNT(*) n FROM papers WHERE watch_id=? AND status!='filtered'", (watch_id,))["n"]
    s = db.get_settings()
    big, small = make_llms(s)
    problem = ai_problem(small)
    if problem:                                           # no AI here: the keywords decide
        phrases = filter_phrases(w)
        if not phrases:
            raise ValueError(f"No AI model available ({problem}) and this watch has no keywords to filter with.")
        rows = db.query("SELECT * FROM papers WHERE watch_id=? AND status!='filtered' AND score IS NULL "
                        "AND COALESCE(starred,0)=0 AND COALESCE(kept,0)=0 "
                        "AND (source_file IS NULL OR source_file='')", (watch_id,))
        _, drop = keyword_filter(rows, phrases)
        for p in drop:
            db.update("papers", p["id"], status="filtered", note="no keyword match")
        log(f"No AI model here ({problem}) — used your keywords: {len(drop)} of {len(rows)} filtered out")
        res = {"screened": 0, "filtered": len(drop), "read": 0, "mode": "keywords"}
    else:
        res = process_pending(log, [watch_id], s, big, small)
    after = db.one("SELECT COUNT(*) n FROM papers WHERE watch_id=? AND status!='filtered'", (watch_id,))["n"]
    log(f"'{w['name']}': {after} relevant papers (was {before})")
    return {**res, "before": before, "after": after}


# ------------------------------------------------------------------ home computer: read what arrived
def process_pending(log, watch_ids=None, s=None, big=None, small=None, tick=None):
    """Screen unscreened papers and read unread ones (or ones whose PDF arrived after an abstract-only read)."""
    s = s or db.get_settings()
    if big is None:
        big, small = make_llms(s)
    if not big:
        log("No AI model set up — nothing to read")
        return {"screened": 0, "filtered": 0, "read": 0}
    problem = ai_problem(small) or ai_problem(big)
    if problem:
        log(f"AI model not available: {problem}. Nothing was screened or read.")
        return {"screened": 0, "filtered": 0, "read": 0, "problem": problem}
    ws = db.query("SELECT * FROM watches" + (f" WHERE id IN ({','.join('?' * len(watch_ids))})" if watch_ids else ""),
                  list(watch_ids or []))
    screened = filtered = read = 0
    for w in ws:
        screens = bool(small) and has_criteria(w) and (w["min_score"] or 0) > 0
        # every paper without a relevance score (also ones read before screening worked); never your starred ones
        todo = db.query("SELECT * FROM papers WHERE watch_id=? AND score IS NULL AND status!='filtered' "
                        "AND COALESCE(starred,0)=0 AND COALESCE(kept,0)=0 AND (source_file IS NULL OR source_file='')",
                        (w["id"],))
        if screens and todo:
            log(f"Screening {len(todo)} papers in '{w['name']}'")
            PROGRESS[w["id"]] = f"Screening {len(todo)} papers"
            screen_papers(small, todo, w, tick, log)
            for p in todo:
                if p.get("score") is None:
                    continue
                out = p["score"] < w["min_score"]
                db.update("papers", p["id"], score=p["score"],
                          **({"status": "filtered", "note": f"relevance {p['score']:g}/10 is below your minimum "
                                                            f"{w['min_score']:g}"} if out else {}))
                filtered += out
                screened += 1
        rows = db.query("SELECT * FROM papers WHERE watch_id=? AND status!='filtered'", (w["id"],))
        if screens:                                       # read only papers that passed (or that you chose to keep)
            rows = [p for p in rows if p.get("score") is not None or p.get("starred") or p.get("source_file")]
        need = []
        for p in rows:
            e = p.get("extraction") or {}
            has_pdf = bool(library.locate(p.get("pdf_path")))
            if (not e and (has_pdf or p.get("abstract"))) or (e and e.get("_text_source") != "full text" and has_pdf):
                need.append(p)
        for i, p in enumerate(need, 1):
            if tick:
                tick()
            log(f"Reading {i}/{len(need)} in '{w['name']}': {p['title'][:50]}")
            PROGRESS[w["id"]] = f"Reading {i}/{len(need)}"
            p["pdf_path"] = str(library.locate(p.get("pdf_path")) or "")
            process_paper(p, w, s, big, log, force=True, download=False)
            read += 1
        PROGRESS.pop(w["id"], None)
    log(f"Done: {screened} screened ({filtered} filtered out), {read} read")
    return {"screened": screened, "filtered": filtered, "read": read}
