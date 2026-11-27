"""Search back-ends: OpenAlex, arXiv, Semantic Scholar (+ Unpaywall PDF lookup).

All of these are free, official scholarly APIs, so the agent never scrapes
publisher websites (which breaks their terms and gets IPs blocked).
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET

from papers import Paper, http_get


# ---------------------------------------------------------------- OpenAlex
def _inv_abstract(inv):
    if not inv:
        return ""
    pos = {}
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


def search_openalex(query, n=25, year_from=None, email=None, oa_only=False):
    params = {"search": query, "per-page": min(n, 200)}
    filt = []
    if oa_only:
        filt.append("open_access.is_oa:true")
    if year_from:
        filt.append(f"from_publication_date:{year_from}-01-01")
    filt.append("type:article|preprint|review")
    params["filter"] = ",".join(filt)
    if email:
        params["mailto"] = email
    r = http_get("https://api.openalex.org/works", params=params)
    if not r or not r.ok:
        print(f"   ! OpenAlex failed ({r.status_code if r else 'no response'})")
        return []
    out = []
    for w in r.json().get("results", []):
        best = w.get("best_oa_location") or {}
        prim = w.get("primary_location") or {}
        out.append(Paper(
            title=(w.get("title") or "").strip(),
            year=w.get("publication_year"),
            authors=[a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author")],
            venue=((prim.get("source") or {}).get("display_name") or ""),
            doi=(w.get("doi") or "").replace("https://doi.org/", ""),
            abstract=_inv_abstract(w.get("abstract_inverted_index")),
            pdf_url=best.get("pdf_url") or "",
            landing_url=prim.get("landing_page_url") or w.get("id", ""),
            citations=w.get("cited_by_count") or 0,
            source="openalex",
        ))
    return [p for p in out if p.title]


# ---------------------------------------------------------------- arXiv
_NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def search_arxiv(query, n=25, year_from=None, **_):
    terms = " AND ".join(f"all:{w}" for w in query.split() if len(w) > 2)
    r = http_get("https://export.arxiv.org/api/query",
                 params={"search_query": terms, "max_results": n, "sortBy": "relevance"})
    if not r or not r.ok:
        print("   ! arXiv failed")
        return []
    out = []
    for e in ET.fromstring(r.content).findall("a:entry", _NS):
        year = int(e.findtext("a:published", "0000", _NS)[:4])
        if year_from and year < year_from:
            continue
        pdf = next((l.get("href") for l in e.findall("a:link", _NS) if l.get("title") == "pdf"), "")
        out.append(Paper(
            title=" ".join(e.findtext("a:title", "", _NS).split()),
            year=year,
            authors=[a.findtext("a:name", "", _NS) for a in e.findall("a:author", _NS)],
            venue="arXiv",
            doi=e.findtext("arxiv:doi", "", _NS) or "",
            abstract=" ".join(e.findtext("a:summary", "", _NS).split()),
            pdf_url=pdf,
            landing_url=e.findtext("a:id", "", _NS),
            source="arxiv",
        ))
    return out


# ---------------------------------------------------------------- Semantic Scholar
def search_s2(query, n=25, year_from=None, **_):
    params = {"query": query, "limit": min(n, 100),
              "fields": "title,year,authors,venue,externalIds,openAccessPdf,abstract,citationCount,url"}
    if year_from:
        params["year"] = f"{year_from}-"
    key = os.getenv("S2_API_KEY")
    r = http_get("https://api.semanticscholar.org/graph/v1/paper/search",
                 params=params, headers={"x-api-key": key} if key else None)
    if not r or not r.ok:
        print("   ! Semantic Scholar failed (rate-limited without S2_API_KEY is common)")
        return []
    out = []
    for d in r.json().get("data", []):
        out.append(Paper(
            title=d.get("title") or "",
            year=d.get("year"),
            authors=[a.get("name", "") for a in d.get("authors") or []],
            venue=d.get("venue") or "",
            doi=(d.get("externalIds") or {}).get("DOI", "") or "",
            abstract=d.get("abstract") or "",
            pdf_url=((d.get("openAccessPdf") or {}).get("url") or ""),
            landing_url=d.get("url") or "",
            citations=d.get("citationCount") or 0,
            source="s2",
        ))
    return [p for p in out if p.title]


SEARCHERS = {"openalex": search_openalex, "arxiv": search_arxiv, "s2": search_s2}


# ---------------------------------------------------------------- Unpaywall
def unpaywall_pdfs(doi, email):
    """Return every open-access PDF URL Unpaywall knows for a DOI."""
    if not (doi and email):
        return []
    r = http_get(f"https://api.unpaywall.org/v2/{doi}", params={"email": email}, tries=2)
    if not r or not r.ok:
        return []
    urls = []
    for loc in r.json().get("oa_locations") or []:
        u = loc.get("url_for_pdf")
        if u and u not in urls:
            urls.append(u)
    return urls
