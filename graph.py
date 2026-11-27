"""Citation network (ResearchRabbit-style) built from OpenAlex.

For every paper in the library we store:
  refs     – works it cites          (OpenAlex referenced_works)
  citing   – works that cite it      (OpenAlex filter=cites:)
  related  – OpenAlex 'related works'
The map links library papers that cite each other and suggests outside papers that
several library papers cite ("earlier work") or that cite several library papers ("later work").
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta

import db
from papers import http_get

OA = "https://api.openalex.org"


def _short(oa_id):
    return (oa_id or "").rsplit("/", 1)[-1]


def _store_work(w):
    src = ((w.get("primary_location") or {}).get("source") or {})
    db.execute("INSERT OR REPLACE INTO works(id, doi, title, year, authors, venue, cited_by, updated) "
               "VALUES(?,?,?,?,?,?,?,?)",
               (_short(w["id"]), (w.get("doi") or "").replace("https://doi.org/", "").lower(),
                w.get("title") or w.get("display_name") or "", w.get("publication_year"),
                [a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")][:12],
                src.get("display_name") or "", w.get("cited_by_count") or 0, db.now()))


WORK_SELECT = "id,doi,title,publication_year,authorships,primary_location,cited_by_count"


def enrich_paper(p, email=None, with_citing=True):
    """Fetch refs / related / citing for one library paper."""
    if not p.get("doi"):
        return False
    r = http_get(f"{OA}/works/doi:{p['doi']}", tries=2, params={
        "mailto": email or None, "select": "id,referenced_works,related_works,cited_by_count"})
    if r is None or not r.ok:
        return False
    w = r.json()
    upd = {"openalex_id": _short(w["id"]), "refs": [_short(x) for x in w.get("referenced_works") or []],
           "related": [_short(x) for x in w.get("related_works") or []],
           "cited_by_count": w.get("cited_by_count") or 0}
    if with_citing and upd["cited_by_count"]:
        rc = http_get(f"{OA}/works", tries=2, params={
            "filter": f"cites:{upd['openalex_id']}", "per-page": 100, "sort": "cited_by_count:desc",
            "select": WORK_SELECT, "mailto": email or None})
        if rc is not None and rc.ok:
            res = rc.json().get("results", [])
            for cw in res:
                _store_work(cw)
            upd["citing"] = [_short(cw["id"]) for cw in res]
    if with_citing:
        upd["graph_updated"] = db.now()          # full update done (refs + citing)
    db.update("papers", p["id"], **upd)
    return True


def fetch_works(ids, email=None):
    """Cache metadata for outside works (50 per request)."""
    have = {r["id"] for r in db.query(
        f"SELECT id FROM works WHERE id IN ({','.join('?' * len(ids))})", list(ids))} if ids else set()
    todo = [i for i in ids if i not in have]
    for i in range(0, len(todo), 50):
        chunk = todo[i:i + 50]
        r = http_get(f"{OA}/works", tries=2, params={
            "filter": "openalex_id:" + "|".join(chunk), "per-page": 50,
            "select": WORK_SELECT, "mailto": email or None})
        if r is not None and r.ok:
            for w in r.json().get("results", []):
                _store_work(w)


def library(watch=None, ids=None):
    sql = "SELECT * FROM papers WHERE status!='filtered'"
    args = []
    if ids:
        sql += f" AND id IN ({','.join('?' * len(ids))})"
        args += list(ids)
    elif watch:
        sql += " AND watch_id=?"
        args.append(int(watch))
    return db.query(sql, args)


def update_network(progress, watch=None, refresh=False):
    s = db.get_settings()
    stale = (datetime.now() - timedelta(days=30)).isoformat()
    papers = [p for p in library(watch) if p["doi"] and (refresh or not p["graph_updated"] or p["graph_updated"] < stale)]
    for i, p in enumerate(papers, 1):
        progress(f"Fetching citations {i}/{len(papers)}: {p['title'][:50]}")
        enrich_paper(p, s["email"])
    progress("Fetching details of suggested papers")
    g = build(watch, suggest=40, fetch_missing=True)
    return {"updated": len(papers), "nodes": len(g["nodes"])}


def build(watch=None, ids=None, suggest=15, fetch_missing=False):
    lib = library(watch, ids)
    by_oa = {p["openalex_id"]: p for p in lib if p.get("openalex_id")}
    nodes, edges = [], []
    for p in lib:
        e = p.get("extraction") or {}
        nodes.append({"id": f"p{p['id']}", "pid": p["id"], "kind": "library", "title": p["title"],
                      "year": int((p["pub_date"] or "0")[:4] or 0) or None, "authors": (p["authors"] or [])[:3],
                      "venue": p["journal"], "doi": p["doi"], "cited_by": p.get("cited_by_count") or 0,
                      "summary": e.get("summary") or "", "watch_id": p["watch_id"], "starred": p["starred"]})
    # citations among library papers
    for p in lib:
        for r in p.get("refs") or []:
            if r in by_oa and by_oa[r]["id"] != p["id"]:
                edges.append({"from": f"p{p['id']}", "to": f"p{by_oa[r]['id']}"})

    # suggestions
    ref_count, cite_count, rel_count = Counter(), Counter(), Counter()
    ref_by, cite_of = defaultdict(list), defaultdict(list)
    for p in lib:
        for r in set(p.get("refs") or []) - by_oa.keys():
            ref_count[r] += 1
            ref_by[r].append(p["id"])
        for c in set(p.get("citing") or []) - by_oa.keys():
            cite_count[c] += 1
            cite_of[c].append(p["id"])
        for r in set(p.get("related") or []) - by_oa.keys():
            rel_count[r] += 1
    min_hits = 2 if len(lib) >= 4 else 1
    earlier = [w for w, n in ref_count.most_common(suggest) if n >= min_hits]
    later = [w for w, n in cite_count.most_common(suggest) if n >= min_hits and w not in earlier]
    similar = [w for w, _ in rel_count.most_common(suggest) if w not in earlier and w not in later]
    if fetch_missing:
        fetch_works(earlier + later + similar, db.get_settings()["email"])
    meta = {w["id"]: w for w in db.query(
        f"SELECT * FROM works WHERE id IN ({','.join('?' * len(earlier + later + similar))})",
        earlier + later + similar)} if earlier + later + similar else {}

    def ext(wid, kind, n):
        w = meta.get(wid)
        if not w:
            return None
        return {"id": wid, "kind": kind, "title": w["title"], "year": w["year"], "authors": (w["authors"] or [])[:3],
                "venue": w["venue"], "doi": w["doi"], "cited_by": w["cited_by"], "hits": n}

    for wid in earlier:
        node = ext(wid, "earlier", ref_count[wid])
        if node:
            nodes.append(node)
            edges += [{"from": f"p{pid}", "to": wid} for pid in ref_by[wid]]
    for wid in later:
        node = ext(wid, "later", cite_count[wid])
        if node:
            nodes.append(node)
            edges += [{"from": wid, "to": f"p{pid}"} for pid in cite_of[wid]]
    similar_nodes = [n for n in (ext(w, "similar", rel_count[w]) for w in similar) if n]
    return {"nodes": nodes, "edges": edges, "similar": similar_nodes,
            "enriched": sum(1 for p in lib if p.get("graph_updated")), "total": len(lib)}


def edges_among(papers):
    """Citation links among a set of library papers, as (citing_id, cited_id)."""
    by_oa = {p.get("openalex_id"): p["id"] for p in papers if p.get("openalex_id")}
    return [(p["id"], by_oa[r]) for p in papers for r in (p.get("refs") or []) if r in by_oa and by_oa[r] != p["id"]]


def add_to_library(work_id, watch_id):
    w = db.one("SELECT * FROM works WHERE id=?", (work_id,))
    if not w:
        raise ValueError("unknown work")
    pid = db.insert("papers", watch_id=watch_id, pkey=w["doi"] or work_id, doi=w["doi"], title=w["title"],
                    authors=w["authors"], journal=w["venue"], pub_date=str(w["year"] or ""),
                    abstract="", landing_url=f"https://doi.org/{w['doi']}" if w["doi"] else "",
                    added=db.now(), score=None, openalex_id=work_id, note="added from citation map")
    return pid
