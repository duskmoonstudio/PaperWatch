"""Writing studio: learn a journal's style, relate studies, and draft LaTeX sections.

Three LLM stages:
  1. analyse_style  – read real JFM papers → a concrete style guide (stored, editable)
  2. relate         – map how the selected studies connect (themes, lineage, agreement, conflict, gaps)
  3. write          – draft a section in that style from the map, citing only the given papers
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import db
import graph
from fetch_extract import pdf_text

# Official JFM preparation rules (Cambridge author instructions) + conventions widely seen in JFM papers.
BASELINE_JFM = r"""# Journal of Fluid Mechanics — baseline style guide

## Required by the journal's author instructions
- British spelling (Shorter Oxford English Dictionary); metric units throughout.
- Abstract: one paragraph, at most 250 words, stating aims and main results; no citations.
- Cite with natbib: \citet{key} for narrative ("\citet{brennen1995} showed…"), \citep{key} for parenthetical.
- Refer to figures and tables in lower case: "figure 3(a)", "table 2" ("Figure 3" only at the start of a sentence).
- Define every abbreviation and every variable at first use; no footnotes, glossaries or abbreviation lists.
- Generated text must be declared in the Acknowledgements (JFM generative-AI policy).

## Conventions seen throughout JFM papers
- Numbered sections; cross-references written as \S\,2 or \S\S\,3--4; equations numbered by section, e.g. (2.4).
- Introduction funnels: physical/engineering context → what is established, with citations grouped by approach
  → the specific unresolved question → "In the present study…" aims → a closing outline paragraph
  ("The paper is organised as follows. \S\,2 describes…").
- Prior work is synthesised, not listed: sentences carry a claim and cite several studies that support it;
  disagreement between studies is stated explicitly with possible reasons (parameters, geometry, technique).
- Governing non-dimensional groups are defined explicitly with symbols on first appearance,
  e.g. Reynolds, Prandtl or Strouhal numbers, with the definition written out where first used.
- Measured, precise claims; hedging proportional to evidence ("suggests", "is consistent with").
- Past tense for what specific studies did/found; present tense for established physics and for this paper's figures.
- "We" is acceptable; paragraphs are substantial (4–8 sentences) and each has one clear point.
"""

# AIP Publishing author instructions for Physics of Fluids + conventions widely seen in PoF papers.
BASELINE_POF = r"""# Physics of Fluids — baseline style guide

## Required by AIP Publishing's author instructions
- American English ("good, scientific, American English"); SI units, with a space between number and unit.
- Abstract: one paragraph of at most 250 words; no references, displayed equations or footnotes.
- References are numbered (order of citation in the AIP template); cite with \cite{key}. Article titles
  are preferred in the reference list. Incomplete or outdated bibliographies are a common reason for desk rejection.
- Figures numbered in order of appearance, parts labelled (a), (b); tables numbered with Roman numerals.
- Equations displayed and numbered on the right; define every variable at first use; no footnotes in text.
- Sections after the conclusion: supplementary material, acknowledgments, author declarations (conflict of
  interest, CRediT author contributions), data availability statement.

## Conventions seen throughout Physics of Fluids papers
- Numbered sections in Roman numerals (REVTeX): "Sec.~II", "Secs.~III and IV"; "Fig.~3(a)", "Figs.~4–6";
  "Eq.~(5)"; "Table~I". "Figure" and "Section" spelled out only at the start of a sentence.
- Name authors in the sentence with the number attached: "Ganesh \textit{et al.}\cite{key} showed …";
  several supporting studies are cited together: "\cite{a,b,c}".
- Introductions are often longer and more inclusive than in JFM: broad engineering motivation,
  then a fairly comprehensive survey grouped by approach (experimental, numerical, theoretical), with
  explicit statements of what each group established, then the gap, objectives and a paper outline
  ("The rest of this paper is organized as follows. Section II describes …").
- Experimental papers state uncertainties explicitly; numerical papers include grid/time-step
  independence and validation against experiments.
- Direct, concise sentences; "we" common; results discussed with explicit comparison to prior data.
"""

PRESETS = {
    "jfm": {"id": 0, "name": "JFM baseline", "journal": "Journal of Fluid Mechanics", "guide": BASELINE_JFM,
            "spelling": "British", "match": "Journal of Fluid Mechanics", "numbered": False,
            "cite_rule": "Cite with \\citet{{key}} (narrative) or \\citep{{key1,key2}} (parenthetical) using ONLY the keys listed above.",
            "xref": "\\S\\,2-style section references, equations as (2.1), and \"figure~\\ref{{}}\" in lower case"},
    "pof": {"id": -1, "name": "Physics of Fluids baseline", "journal": "Physics of Fluids", "guide": BASELINE_POF,
            "spelling": "American", "match": "Physics of Fluids", "numbered": True,
            "cite_rule": "Cite with \\cite{{key}} or \\cite{{key1,key2}} (numbered AIP style) using ONLY the keys listed above; "
                         "when naming authors write e.g. Ganesh \\textit{{et al.}}~\\cite{{key}}. Never use \\citet or \\citep.",
            "xref": "\"Sec.~\\ref{{}}\", \"Fig.~\\ref{{}}\", \"Eq.~(\\ref{{}})\" and \"Table~\\ref{{}}\" references"},
}
ID_TO_KEY = {0: "jfm", -1: "pof"}
CUSTOM_BASE = 1000                      # a journal you added (id 7) → its baseline style has id -1007, key "c7"

GENERIC_CONVENTIONS = r"""## General conventions of research papers in this field
- Introduction: context and motivation → what is established (prior work synthesised by theme, not listed)
  → the specific open question → aims of the present study → outline of the paper.
- Each sentence about prior work carries a claim and cites the studies that support it; disagreements
  between studies are stated with likely reasons (conditions, set-up, materials, technique).
- Define every symbol and non-dimensional group at first use; equations numbered.
- Past tense for what specific studies did; present tense for established physics and this paper's figures.
- Measured claims, hedging in proportion to the evidence; substantial paragraphs with one point each.
"""


def custom_preset(row):
    """A journal the user added → the same kind of preset as JFM/PoF."""
    numbered = (row.get("citations") or "authoryear") == "numbered"
    name = row.get("name") or "Journal"
    req = (row.get("requirements") or "").strip()
    guide = (f"# {name} — baseline style guide\n\n## Requirements from the journal's guide for authors\n"
             + (req if req else "- (none entered — paste the journal's 'Guide for authors' rules in Writing styles → Journals)")
             + f"\n- {'Numbered' if numbered else 'Author–year'} citations; {row.get('spelling') or 'British'} spelling.\n\n"
             + GENERIC_CONVENTIONS)
    p = {"id": -(CUSTOM_BASE + row["id"]), "name": f"{name} baseline", "journal": name, "guide": guide,
         "spelling": row.get("spelling") or "British", "match": (row.get("match") or name).strip(), "numbered": numbered,
         "doc_class": (row.get("doc_class") or "").strip(), "class_options": (row.get("class_options") or "").strip(),
         "custom_id": row["id"]}
    if numbered:
        p["cite_rule"] = ("Cite with \\cite{{key}} or \\cite{{key1,key2}} (numbered) using ONLY the keys listed above; "
                          "when naming authors write e.g. Ganesh \\textit{{et al.}}~\\cite{{key}}. Never use \\citet or \\citep.")
    else:
        p["cite_rule"] = PRESETS["jfm"]["cite_rule"]
    p["xref"] = "\"Section~\\ref{{}}\", \"Fig.~\\ref{{}}\", \"Eq.~(\\ref{{}})\" and \"Table~\\ref{{}}\" references"
    return p


def presets():
    """All journals that can be written for: key → preset (built-in JFM and PoF first, then yours)."""
    out = {k: {**v, "doc_class": "", "class_options": ""} for k, v in PRESETS.items()}
    for row in db.query("SELECT * FROM journal_styles ORDER BY id"):
        out[f"c{row['id']}"] = custom_preset(row)
    return out


def preset(key):
    return presets().get(key) or presets()["jfm"]


def _baseline_key(style_id):
    if style_id in ID_TO_KEY:
        return ID_TO_KEY[style_id]
    if style_id <= -CUSTOM_BASE:
        return f"c{-style_id - CUSTOM_BASE}"
    return None

STYLE_SYS = ("You are an expert scientific editor who analyses how papers in a journal are written. "
             "Describe patterns precisely. Never reproduce sentences from the paper; quote at most short "
             "characteristic phrases of six words or fewer.")
STYLE_PROMPT = """Analyse the writing style of this {journal} paper. Return JSON:
{{
 "section_structure": ["section headings in order"],
 "introduction_moves": ["ordered rhetorical moves of the introduction, e.g. 'context', 'gap', ..."],
 "literature_synthesis": "how prior work is grouped, compared and cited (narrative vs parenthetical, citation density, grouping)",
 "paragraphing": "typical paragraph length and structure",
 "voice_and_tense": "use of we/passive, tenses for prior work vs own results",
 "notation": "how variables, non-dimensional groups and equations are introduced and referenced",
 "cross_references": "how figures, tables, sections and equations are referred to",
 "claims_and_hedging": "how strongly results are stated, typical hedging",
 "discussion_moves": ["how results are related to prior studies"],
 "conclusion_moves": ["what the conclusion section does"],
 "characteristic_phrases": ["short phrases ≤ 6 words, max 10"]
}}

PAPER TEXT:
<<<
{text}
>>>"""

DETAILS_BLOCK = """

THE AUTHOR ALSO ASKED YOU TO STUDY THESE DETAILS. Add a key "requested_details" to the JSON: an object
with one entry per detail below, saying exactly what this paper does (numbering, capitalisation, punctuation,
wording pattern, placement), with a short schematic example such as "FIG. 3. <what is shown>; (a) ..., (b) ...".
Never copy whole sentences. If the paper text shows nothing about a detail, say "not visible in this paper".
DETAILS:
{details}"""

AGG_DETAILS = """

THE AUTHOR ASKED ABOUT THESE DETAILS. End the guide with a section "## Details you asked about": one bullet per
detail giving the journal's convention (the majority pattern across the papers, noting any variation) and a short
schematic example. Details: {details}"""

AGG_SYS = "You write precise, practical style guides for scientific authors."
AGG_PROMPT = """Below are style analyses of {n} papers from {journal}, plus the journal's official requirements.
Merge them into ONE practical style guide (Markdown, ≤ 1000 words) that a writer can follow to produce
text indistinguishable in structure and tone from these papers. Be concrete: give the typical order of
moves for an introduction, a literature review and a discussion; how citations are woven into sentences;
paragraph shape; notation and cross-referencing conventions; tense and voice; hedging.
Keep the official requirements section verbatim at the top.

OFFICIAL REQUIREMENTS AND BASELINE:
{baseline}

ANALYSES:
{analyses}"""

RELATE_SYS = ("You are a senior researcher mapping how a set of studies relate to each other. "
              "Use only the information provided. Refer to papers only by their citation keys.")
RELATE_PROMPT = """Topic / purpose: {purpose}

Map how these studies relate. Return JSON:
{{
 "themes": [{{"title": "...", "keys": ["key", ...], "summary": "what this group establishes, 2-3 sentences"}}],
 "lineage": [{{"from": "key", "to": "key", "relation": "how the later study builds on / challenges the earlier"}}],
 "agreements": [{{"claim": "...", "keys": ["..."]}}],
 "contradictions": [{{"issue": "...", "keys": ["..."], "possible_reasons": "differences in conditions, parameters, materials or systems, technique..."}}],
 "gaps": ["open questions not answered by these studies"],
 "narrative": ["ordered outline points for a write-up, each naming the keys it draws on"]
}}

KNOWN CITATION LINKS (citing → cited): {links}

STUDIES:
{items}"""

SECTION_GUIDE = {
    "Introduction": "A full introduction: context → established knowledge synthesised by theme → specific gap → "
                    "aims of the present study (use the author's notes) → outline paragraph of the paper.",
    "Literature review": "A background / previous-work section that synthesises the studies by theme, compares "
                         "findings and conditions, states disagreements with possible reasons, and ends with the gap.",
    "Discussion vs literature": "Discussion paragraphs relating the AUTHOR'S results (given in the notes) to the "
                                "studies: where they agree, where they differ and why, and what is new.",
    "Related-work paragraph": "One or two dense paragraphs positioning the author's work among these studies.",
    "Abstract": "A single-paragraph abstract (≤ 250 words, no citations, no displayed equations) based on the author's notes.",
    "Conclusions": "A conclusions section summarising the author's findings (from the notes) and placing them "
                   "in the context of the literature, with outlook.",
    "Custom": "Follow the author's instructions in the notes.",
}

WRITE_SYS = ("You are an expert author of research papers in the field of {journal}, writing for that journal. You write "
             "original prose (never copy sentences from sources) and you never invent results, numbers or "
             "citations.")
WRITE_PROMPT = """Write: {kind}
Purpose: {guide}
Target length: about {words} words.

STYLE GUIDE TO FOLLOW:
{style}
{vision}
RELATIONSHIP MAP OF THE STUDIES (use it to structure the argument):
{plan}

AUTHOR'S NOTES (their own study, results, emphasis):
{notes}

STUDIES (cite ONLY these keys):
{items}

RULES
- Output LaTeX body text only: no preamble, no \\begin{{document}}, no Markdown, no code fences.
- Use \\section{{...}}/\\subsection{{...}} only if the section type needs them.
- {cite_rule}
- Every specific finding or number must come from the studies or the author's notes. If the argument
  needs something you do not have (e.g. the author's own value), insert \\todo{{what is needed}}.
- Relate studies to each other: compare conditions and results, explain disagreements, show lineage.
- Write equations in LaTeX math; use {xref} placeholders as needed.
- {spelling} spelling."""


# ------------------------------------------------------------------ helpers
def items_block(papers, keys, abstract_chars=1200):
    out = []
    for p in papers:
        e = p.get("extraction") or {}
        d = {"key": keys[p["id"]], "title": p["title"], "year": (p.get("pub_date") or "")[:4],
             "journal": p.get("journal"), "read_from": e.get("_text_source", "abstract only")}
        if e:
            d.update({k: e.get(k) for k in ("summary", "methods", "key_findings", "limitations", "fields")})
            if (e.get("research_relevance") or {}).get("how"):
                d["relevance_to_author_study"] = e["research_relevance"]["how"]
        if not e.get("summary"):
            d["abstract"] = (p.get("abstract") or "")[:abstract_chars]
        out.append(json.dumps(d, ensure_ascii=False))
    return "\n".join(out)


def check_citations(text, keys):
    """Return any cited keys that are not in the bibliography (hallucination check)."""
    used = set()
    for m in re.finditer(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]*)\}", text):
        used |= {k.strip() for k in m.group(1).split(",") if k.strip()}
    return sorted(used - set(keys)), sorted(used & set(keys))


def strip_fences(t):
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t.strip())
    return re.sub(r"\s*```$", "", t).strip()


# ------------------------------------------------------------------ 1. style analysis
def analyse_style(progress, llm, papers, name="JFM (learned)", journal="Journal of Fluid Mechanics",
                  extra_pdfs=(), max_papers=12, journal_key="jfm", details=()):
    """details: things the author wants studied specifically, e.g. "figure captions", "table titles"."""
    details = [d.strip() for d in details if d and d.strip()][:15]
    dblock = DETAILS_BLOCK.format(details="\n".join(f"- {d}" for d in details)) if details else ""
    sources = [(p["title"], Path(p["pdf_path"])) for p in papers if p.get("pdf_path") and Path(p["pdf_path"]).exists()]
    sources += [(Path(f).stem, Path(f)) for f in extra_pdfs]
    sources = sources[:max_papers]
    if not sources:
        raise ValueError(f"No PDFs to analyse. Add {journal} papers with PDFs to your library, or upload some.")
    analyses = []
    for i, (title, path) in enumerate(sources, 1):
        progress(f"Analysing style {i}/{len(sources)}: {title[:50]}")
        from llm import text_budget
        text = pdf_text(path, max_chars=min(60_000, text_budget(db.get_settings())))
        try:
            a = llm.ask_json(STYLE_SYS, STYLE_PROMPT.format(journal=journal, text=text) + dblock, max_tokens=3000)
            analyses.append(a)
        except Exception as e:
            progress(f"skipped {title[:40]}: {e}")
    progress("Writing the style guide")
    guide = llm.ask(AGG_SYS, AGG_PROMPT.format(
        n=len(analyses), journal=journal, baseline=preset(journal_key)["guide"],
        analyses="\n\n".join(json.dumps(a, ensure_ascii=False) for a in analyses))
        + (AGG_DETAILS.format(details="; ".join(details)) if details else ""), max_tokens=4500)
    sid = db.insert("styles", name=name, guide=strip_fences(guide), sources=[t for t, _ in sources],
                    journal=journal_key, details="\n".join(details), created=db.now())
    return {"style_id": sid, "analysed": len(analyses)}


def get_style(style_id):
    """Style dict with its journal rules. 0 = JFM baseline, -1 = Physics of Fluids baseline,
    -1000-n = baseline of a journal you added, positive = a learned or edited style."""
    style_id = int(style_id or 0)
    all_p = presets()
    key = _baseline_key(style_id)
    if key:
        return {**all_p[key], "journal_key": key} if key in all_p else get_style(0)
    row = db.one("SELECT * FROM styles WHERE id=?", (style_id,))
    if not row:
        return get_style(0)
    key = row.get("journal") if row.get("journal") in all_p else "jfm"
    return {**all_p[key], **{k: v for k, v in row.items() if v is not None}, "journal_key": key,
            "journal": all_p[key]["journal"]}


# ------------------------------------------------------------------ 2 + 3. relate and write
def relate(llm, papers, keys, purpose):
    links = [f"{keys[a]} → {keys[b]}" for a, b in graph.edges_among(papers)]
    plan = llm.ask_json(RELATE_SYS, RELATE_PROMPT.format(
        purpose=purpose, links=", ".join(links) or "none known", items=items_block(papers, keys)), max_tokens=5000)
    if isinstance(plan, list):                      # some models answer with just the list of themes
        plan = {"themes": [t for t in plan if isinstance(t, dict)]}
    return plan if isinstance(plan, dict) else {}


VISION_BLOCK = """
THE AUTHOR'S OWN VISION FOR HOW THIS PAPER IS WRITTEN (follow it closely: storyline, emphasis, tone, structure,
things to avoid). Where it conflicts with the style guide's general conventions, the author's vision wins; it never
overrides the journal's hard requirements or the RULES below on citations and facts.
<<<
{vision}
>>>
"""


def vision_purpose(purpose, vision):
    """Steer the relationship map toward the author's intended storyline."""
    return purpose + ("\n\nThe author's intended storyline and emphasis:\n" + vision[:2500] if vision else "")


def write_section(llm, kind, papers, keys, style, plan, notes, words, vision=""):
    """style: a dict from get_style() (or a plain guide string → JFM rules). vision: the author's own
    description of how they want the paper written (optional)."""
    if isinstance(style, str):
        style = {**PRESETS["jfm"], "guide": style}
    text = llm.ask(WRITE_SYS.format(journal=style["journal"]), WRITE_PROMPT.format(
        kind=kind, guide=SECTION_GUIDE.get(kind, SECTION_GUIDE["Custom"]), words=words, style=style["guide"],
        vision=VISION_BLOCK.format(vision=vision.strip()[:6000]) if (vision or "").strip() else "",
        cite_rule=style["cite_rule"].format(), xref=style["xref"].format(), spelling=style["spelling"],
        plan=json.dumps(plan, ensure_ascii=False, indent=1) if plan else "(none)",
        notes=notes or "(none given)", items=items_block(papers, keys)), max_tokens=8000)
    return strip_fences(text)


def plan_to_tex(plan, keys_present):
    """Readable LaTeX appendix of the relationship map (for reports)."""
    from latex import esc

    def cites(ks):
        ks = [k for k in ks or [] if k in keys_present]
        return r"\citep{" + ",".join(ks) + "}" if ks else ""
    L = []
    for t in plan.get("themes", []):
        L += [r"\subsection*{" + esc(t.get("title")) + "}", esc(t.get("summary")) + " " + cites(t.get("keys"))]
    if plan.get("contradictions"):
        L += [r"\subsection*{Points of disagreement}", r"\begin{itemize}"] + [
            r"\item " + esc(c.get("issue")) + " " + cites(c.get("keys")) +
            (r" \textit{Possible reasons:} " + esc(c.get("possible_reasons")) if c.get("possible_reasons") else "")
            for c in plan["contradictions"]] + [r"\end{itemize}"]
    if plan.get("gaps"):
        L += [r"\subsection*{Open questions}", r"\begin{itemize}"] + [r"\item " + esc(g) for g in plan["gaps"]] + [r"\end{itemize}"]
    return "\n".join(L)
