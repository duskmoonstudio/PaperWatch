"""Topic search across all journals (OpenAlex), ranked by relevance with extra weight for recent and Q1 papers."""
from __future__ import annotations

import json
import re
from datetime import date

import db
import quartiles
import research
from agent import SCREEN_PROMPT, SCREEN_SYS
from papers import http_get
from sources import _inv_abstract

LAST = db.DATA / "last_search.json"
STOP = set("a an and are as at by for from in into is of on or the to with using via study studies effect effects "
           "analysis based new".split())


def _stem(w):
    return w[:6] if len(w) > 6 else w


def _stems_of(text):
    return {_stem(w)[:k] for w in re.findall(r"[a-z0-9]+", (text or "").lower()) for k in range(3, min(len(w), 6) + 1)}


def keyword_scores(items, query, phrases=()):
    """0–10 for each item without AI: how well its title and abstract cover the search words. Rare words
    (e.g. 'venturi') count more than common ones (e.g. 'thermal'), words in the title count extra, and so
    do whole phrases ('thermal effect' as a phrase, not just both words somewhere)."""
    import math
    words = list(dict.fromkeys(_stem(w) for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2 and w not in STOP))
    if not words or not items:
        return [None] * len(items)
    ts = [_stems_of(it.get("title")) for it in items]
    abs_ = [_stems_of(it.get("abstract")) for it in items]
    n = len(items)
    weight = {w: math.log(1 + n / (1 + sum(1 for t, a in zip(ts, abs_) if w in t or w in a))) for w in words}
    total = sum(weight.values()) or 1
    phr = [p.lower().strip() for p in ([query] + list(phrases)) if len(p.split()) > 1]
    out = []
    for it, t, a in zip(items, ts, abs_):
        in_title = sum(weight[w] for w in words if w in t) / total
        in_any = sum(weight[w] for w in words if w in t or w in a) / total
        text = f"{(it.get('title') or '').lower()} {(it.get('abstract') or '').lower()}"
        bonus = min(1.0, 2 * sum(1 for p in phr if p in text) / len(phr)) if phr else 0
        out.append(round(10 * min(1.0, 0.45 * in_any + 0.4 * in_title + 0.15 * bonus), 1))
    return out


def _openalex(query, year_from, year_to, n, email):
    out, page = [], 1
    while len(out) < n and page <= 3:
        r = http_get("https://api.openalex.org/works", params={
            "search": query, "per-page": 100, "page": page, "mailto": email or None,
            "filter": f"from_publication_date:{year_from}-01-01,to_publication_date:{year_to}-12-31,type:article|review",
            "select": "id,doi,title,publication_year,publication_date,authorships,primary_location,"
                      "cited_by_count,abstract_inverted_index,best_oa_location"})
        if r is None or not r.ok:
            raise RuntimeError(f"OpenAlex search failed ({r.status_code if r is not None else 'no response'})")
        res = r.json().get("results", [])
        out += res
        if len(res) < 100:
            break
        page += 1
    return out[:n]


def rank(items, w_recency, w_q1, year_from, year_to):
    """Combine relevance, recency and journal quartile into one 0-100 score."""
    wr, wq = w_recency / 100, w_q1 / 100
    span = max(1, year_to - year_from)
    for it in items:
        it["recency"] = min(1.0, max(0.0, ((it["year"] or year_from) - year_from) / span))
        it["qscore"] = quartiles.q_score(it["quartile"])
        it["final"] = round(100 * ((1 - wr - wq) * it["rel"] / 10 + wr * it["recency"] + wq * it["qscore"]), 1)
    items.sort(key=lambda x: x["final"], reverse=True)
    return items


def topic_search(progress, small, query, year_from, year_to, n=100, q1_only=False,
                 w_recency=30, w_q1=20, use_profile=True):
    s = db.get_settings()
    progress(f"Searching OpenAlex for '{query}' ({year_from}–{year_to})")
    raw = _openalex(query, year_from, year_to, n, s["email"])
    have = {r["doi"] for r in db.query("SELECT doi FROM papers WHERE doi!=''")}
    items = []
    for i, w in enumerate(raw):
        src = ((w.get("primary_location") or {}).get("source") or {})
        issn = ",".join(src.get("issn") or []) or (src.get("issn_l") or "")
        q = quartiles.quartile(issn, src.get("display_name"))
        if q1_only and q != "Q1":
            continue
        doi = (w.get("doi") or "").replace("https://doi.org/", "").lower()
        items.append({"openalex_id": (w.get("id") or "").rsplit("/", 1)[-1], "doi": doi,
                      "title": w.get("title") or "", "year": w.get("publication_year"),
                      "pub_date": w.get("publication_date") or str(w.get("publication_year") or ""),
                      "authors": [a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")][:15],
                      "journal": src.get("display_name") or "", "issn": issn, "quartile": q,
                      "cited_by": w.get("cited_by_count") or 0,
                      "abstract": _inv_abstract(w.get("abstract_inverted_index")),
                      "in_library": doi in have, "rel": 10 * (1 - i / max(1, len(raw))), "rel_source": "search rank",
                      "pdf_urls": [u for u in [(w.get("best_oa_location") or {}).get("pdf_url")] if u]})
    prof = research.active() if use_profile else None
    from llm import ai_problem
    problem = ai_problem(small) if small else "AI scoring switched off"
    if problem and items:                              # no AI: score by how well the papers match your words
        progress(f"Scoring by your search words ({problem})")
        phrases = (prof.get("keywords") or []) if prof else []
        for it, kw in zip(items, keyword_scores(items, query, phrases)):
            if kw is not None:                         # mostly the word match, a little of OpenAlex's own ranking
                it["rel"] = round(0.85 * kw + 0.15 * it["rel"], 1)
                it["rel_source"] = "keyword match"
    if small and items and not problem:
        goal = (research.profile_block(prof) if prof else f"Papers relevant to: {query}")
        for i in range(0, len(items), 25):
            progress(f"Scoring relevance {min(i + 25, len(items))}/{len(items)}")
            batch = items[i:i + 25]
            txt = "\n\n".join(f"id={j}: {p['title']} ({p['year']})\n{(p['abstract'] or '[no abstract]')[:1000]}"
                              for j, p in enumerate(batch))
            try:
                for r in small.ask_json(SCREEN_SYS, SCREEN_PROMPT.format(topic=query, request=goal, items=txt)):
                    batch[int(r["id"])]["rel"] = float(r["score"])
                    batch[int(r["id"])]["rel_source"] = "your research" if prof else "query"
            except Exception as e:
                progress(f"relevance scoring failed for a batch: {e}")
    rank(items, w_recency, w_q1, year_from, year_to)
    result = {"query": query, "year_from": year_from, "year_to": year_to, "q1_only": q1_only,
              "w_recency": w_recency, "w_q1": w_q1, "items": items, "date": date.today().isoformat(),
              "quartiles_loaded": quartiles.status()["loaded"]}
    LAST.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return {"count": len(items)}


def last():
    return json.loads(LAST.read_text(encoding="utf-8")) if LAST.exists() else None


def add_to_watch(items, watch_id):
    ids = []
    for it in items:
        pid = db.insert("papers", watch_id=watch_id, pkey=it["doi"] or it["openalex_id"], doi=it["doi"],
                        title=it["title"], authors=it["authors"], journal=it["journal"], pub_date=it["pub_date"],
                        abstract=it["abstract"], landing_url=f"https://doi.org/{it['doi']}" if it["doi"] else "",
                        issn=it["issn"], openalex_id=it["openalex_id"], score=it.get("rel"),
                        added=db.now(), note="added from search")
        if pid:
            ids.append(pid)
    return ids
