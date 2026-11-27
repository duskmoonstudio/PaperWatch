#!/usr/bin/env python3
"""
paper_agent — find, fetch and summarise journal papers on a topic.

Pipeline
  1. plan     LLM expands the topic into several search queries
  2. search   OpenAlex / arXiv / Semantic Scholar (official APIs, no scraping)
  3. screen   LLM scores each title+abstract for relevance, keeps the top N
  4. fetch    downloads open-access PDFs (direct link, then Unpaywall)
  5. extract  LLM reads each paper and pulls out the fields you asked for
  6. report   CSV/JSON table + a synthesised Markdown review with [n] citations

Every stage is cached in the output folder, so re-running resumes.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
from pathlib import Path

from fetch_extract import download_pdf, local_papers, pdf_text
from llm import LLM
from papers import Paper, merge, set_contact
from sources import SEARCHERS

# --------------------------------------------------------------------- prompts
PLAN_SYS = "You design literature searches for scientific databases."
PLAN_PROMPT = """Topic: {topic}
User's goal: {request}

Write {k} short, distinct search queries (3-7 words each) for OpenAlex/arXiv/Semantic Scholar that
together cover this topic: synonyms, alternative terminology, key methods. Plain keywords, no boolean.
Return JSON: {{"queries": ["...", "..."]}}"""

SCREEN_SYS = "You screen scientific papers for relevance. Be strict and consistent."
SCREEN_PROMPT = """Topic: {topic}
User's goal: {request}

Score each paper 0-10 for how useful it is for this goal (10 = directly on target,
5 = related background, 0 = off-topic). Judge from title and abstract only.
Return JSON: [{{"id": <id>, "score": <0-10>}}, ...]

PAPERS:
{items}"""

EXTRACT_SYS = ("You are a careful research assistant extracting information from scientific papers. "
               "Report only what the paper states. Use null when something is not reported. "
               "Keep numbers with their units and conditions. Never invent values.")
EXTRACT_PROMPT = """USER'S REQUEST:
{request}

{fields_block}
Return JSON exactly in this shape:
{{
  "fields": {{ {fields_json} }},
  "summary": "4-6 sentence summary focused on the user's request",
  "methods": "experimental / numerical approach in 1-2 sentences",
  "key_findings": ["finding with numbers where given", "..."],
  "limitations": "stated or evident limitations, 1-2 sentences",
  "relevance": <0-10>
}}

PAPER: {title} ({year}), {venue}
TEXT SOURCE: {kind}
<<<
{text}
>>>"""

SYNTH_SYS = ("You write rigorous literature reviews for researchers. Every claim must be backed by the "
             "provided paper extractions and cited as [n]. Do not use outside knowledge for specific results.")
SYNTH_PROMPT = """USER'S REQUEST:
{request}

Below are structured extractions from {n} papers, numbered [1]..[{n}].
Write a Markdown report that answers the request. Include:
- a short overview
- a thematic synthesis (group by approach/finding, not paper by paper), citing [n]
- a comparison table of the most important extracted fields
- agreements, contradictions, and open gaps
Papers marked "abstract only" were not read in full; weigh them accordingly.

EXTRACTIONS:
{items}"""


# --------------------------------------------------------------------- helpers
def jdump(obj, path):
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def jload(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:50]


# --------------------------------------------------------------------- stages
def plan_queries(llm, a):
    if a.no_expand:
        return [a.topic]
    try:
        q = llm.ask_json(PLAN_SYS, PLAN_PROMPT.format(topic=a.topic, request=a.request, k=a.n_queries))["queries"]
        return [a.topic] + [x for x in q if x.lower() != a.topic.lower()]
    except Exception as e:
        print(f"   ! query planning failed ({e}); using topic only")
        return [a.topic]


def search_all(queries, a):
    pool: dict[str, Paper] = {}
    for q in queries:
        for name in a.sources:
            hits = SEARCHERS[name](q, n=a.per_query, year_from=a.year_from, email=a.email, oa_only=a.oa_only)
            print(f"   {name:9s} {len(hits):3d}  ← {q}")
            for p in hits:
                k = p.key()
                pool[k] = merge(pool[k], p) if k in pool else p
    return list(pool.values())


def screen(llm, papers, a):
    todo = [p for p in papers if p.score is None]
    for i in range(0, len(todo), 25):
        batch = todo[i:i + 25]
        items = "\n\n".join(f"id={j}: {p.title} ({p.year})\n{(p.abstract or '[no abstract]')[:1200]}"
                            for j, p in enumerate(batch))
        try:
            res = llm.ask_json(SCREEN_SYS, SCREEN_PROMPT.format(topic=a.topic, request=a.request, items=items))
            for r in res:
                batch[int(r["id"])].score = float(r["score"])
        except Exception as e:
            print(f"   ! screening batch failed ({e})")
        print(f"   screened {min(i + 25, len(todo))}/{len(todo)}")
    for p in papers:
        if p.score is None:
            p.score = 5.0 if p.source == "local" else 0.0
    return papers


def extract_one(llm, p, a, cache: Path):
    f = cache / f"{p.slug()}.json"
    if f.exists():
        return jload(f)
    if p.pdf_path:
        text, kind = pdf_text(Path(p.pdf_path), a.max_chars), "full text"
    elif p.abstract:
        text, kind = p.abstract, "abstract only"
    else:
        return None
    fields_block = ("Extract these fields:\n" + "\n".join(f"- {x}" for x in a.fields) + "\n") if a.fields else ""
    fields_json = ", ".join(f'"{x}": ...' for x in a.fields)
    out = llm.ask_json(EXTRACT_SYS, EXTRACT_PROMPT.format(
        request=a.request, fields_block=fields_block, fields_json=fields_json,
        title=p.title, year=p.year, venue=p.venue, kind=kind, text=text), max_tokens=3000)
    out["_text_source"] = kind
    jdump(out, f)
    return out


def write_table(rows, out: Path, fields):
    jdump(rows, out / "extractions.json")
    cols = ["n", "title", "year", "venue", "doi", "text_source", "screen_score", "relevance"] + fields + \
           ["summary", "key_findings", "methods", "limitations", "pdf"]
    with open(out / "extractions.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            e = r["extraction"]
            row = {"n": r["n"], "title": r["paper"]["title"], "year": r["paper"]["year"],
                   "venue": r["paper"]["venue"], "doi": r["paper"]["doi"],
                   "text_source": e.get("_text_source"), "screen_score": r["paper"]["score"],
                   "relevance": e.get("relevance"), "summary": e.get("summary"),
                   "key_findings": " | ".join(map(str, e.get("key_findings") or [])),
                   "methods": e.get("methods"), "limitations": e.get("limitations"),
                   "pdf": r["paper"]["pdf_path"]}
            for fld in fields:
                v = (e.get("fields") or {}).get(fld)
                row[fld] = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
            w.writerow(row)


# --------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--topic", required=True, help="what to search for")
    ap.add_argument("--request", default=None, help="what you want summarised / answered (default: general review)")
    ap.add_argument("--fields", default="", help="comma-separated fields to extract per paper")
    ap.add_argument("--max-papers", type=int, default=15, help="papers to read in depth")
    ap.add_argument("--min-score", type=float, default=6, help="screening cut-off (0-10)")
    ap.add_argument("--per-query", type=int, default=25, help="results per query per source")
    ap.add_argument("--n-queries", type=int, default=4)
    ap.add_argument("--no-expand", action="store_true", help="search the topic text only")
    ap.add_argument("--sources", default="openalex,arxiv,s2")
    ap.add_argument("--year-from", type=int, default=None)
    ap.add_argument("--oa-only", action="store_true", help="only keep open-access works (OpenAlex)")
    ap.add_argument("--require-pdf", action="store_true", help="skip papers with no downloadable PDF")
    ap.add_argument("--pdf-dir", default=None, help="folder of PDFs you already have, added to the pool")
    ap.add_argument("--max-chars", type=int, default=120_000, help="text sent to the LLM per paper")
    ap.add_argument("--email", default=os.getenv("PAPER_AGENT_EMAIL"), help="for OpenAlex/Unpaywall polite pool")
    ap.add_argument("--backend", default="anthropic", choices=["anthropic", "openai"])
    ap.add_argument("--model", default=None, help="model for extraction + synthesis")
    ap.add_argument("--screen-model", default=None, help="cheaper model for planning/screening")
    ap.add_argument("--base-url", default=None, help="OpenAI-compatible URL (e.g. Ollama)")
    ap.add_argument("--out", default=None, help="output folder (default runs/<topic>)")
    a = ap.parse_args()

    a.request = a.request or f"Give a structured literature review of: {a.topic}"
    a.fields = [f.strip() for f in a.fields.split(",") if f.strip()]
    a.sources = [s.strip() for s in a.sources.split(",") if s.strip() in SEARCHERS]
    if not a.email:
        print("Tip: set --email or PAPER_AGENT_EMAIL — Unpaywall needs it to find PDFs.")
    set_contact(a.email)

    out = Path(a.out or f"runs/{slugify(a.topic)}")
    (out / "pdfs").mkdir(parents=True, exist_ok=True)
    (out / "extracted").mkdir(exist_ok=True)

    big = LLM(a.backend, a.model, a.base_url)
    if a.screen_model:
        small = LLM(a.backend, a.screen_model, a.base_url)
    elif a.backend == "anthropic" and not a.model:
        small = LLM(a.backend, "claude-haiku-5-5")
    else:
        small = big

    # 1-2 plan + search (cached)
    cand_file = out / "candidates.json"
    cached = jload(cand_file)
    if cached:
        papers = [Paper.from_dict(d) for d in cached]
        print(f"[search] {len(papers)} candidates loaded from cache")
    else:
        print("[plan] expanding topic into queries")
        queries = plan_queries(small, a)
        jdump(queries, out / "queries.json")
        print("[search]")
        papers = search_all(queries, a)
        print(f"   → {len(papers)} unique candidates")
    if a.pdf_dir:
        have = {p.key() for p in papers}
        new = [p for p in local_papers(Path(a.pdf_dir)) if p.key() not in have]
        papers += new
        print(f"[local] added {len(new)} PDFs from {a.pdf_dir}")

    # 3 screen
    print(f"[screen] scoring relevance with {small.model}")
    papers = screen(small, papers, a)
    jdump([p.to_dict() for p in papers], cand_file)
    ranked = sorted((p for p in papers if p.score >= a.min_score),
                    key=lambda p: (p.score, p.citations or 0), reverse=True)
    print(f"   {len(ranked)} papers scored ≥ {a.min_score}")

    # 4 fetch
    print("[fetch] downloading open-access PDFs")
    chosen = []
    for p in ranked:
        if len(chosen) >= a.max_papers:
            break
        if not p.pdf_path:
            path = download_pdf(p, out / "pdfs", a.email)
            p.pdf_path = str(path) if path else ""
        if a.require_pdf and not p.pdf_path:
            continue
        if not p.pdf_path and not p.abstract:
            continue
        chosen.append(p)
        print(f"   {'PDF' if p.pdf_path else 'abs'}  [{p.score:.0f}] {p.title[:80]}")
    jdump([p.to_dict() for p in papers], cand_file)
    if not chosen:
        print("Nothing to read — try a broader topic or lower --min-score.")
        return

    # 5 extract
    print(f"[extract] reading {len(chosen)} papers with {big.model}")
    rows = []
    for i, p in enumerate(chosen, 1):
        try:
            e = extract_one(big, p, a, out / "extracted")
        except Exception as ex:
            print(f"   ! {p.title[:60]}: {ex}")
            continue
        if e:
            rows.append({"n": len(rows) + 1, "paper": p.to_dict(), "extraction": e})
            print(f"   {i}/{len(chosen)} done")
    write_table(rows, out, a.fields)

    # 6 synthesise
    print("[report] writing synthesis")
    items = "\n\n".join(
        f"[{r['n']}] {r['paper']['title']} ({r['paper']['year']}) — {r['extraction'].get('_text_source')}\n"
        + json.dumps({k: v for k, v in r["extraction"].items() if not k.startswith("_")}, ensure_ascii=False)
        for r in rows)
    review = big.ask(SYNTH_SYS, SYNTH_PROMPT.format(request=a.request, n=len(rows), items=items), max_tokens=8000)
    refs = "\n".join(f"{r['n']}. {Paper.from_dict(r['paper']).cite()}" for r in rows)
    (out / "review.md").write_text(f"# {a.topic}\n\n*Request:* {a.request}\n\n{review}\n\n## References\n\n{refs}\n",
                                   encoding="utf-8")
    print(f"\nDone → {out.resolve()}\n   review.md | extractions.csv | extractions.json | pdfs/")


if __name__ == "__main__":
    main()
