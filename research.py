"""The researcher's own study: profile → checklist, research-aware reading, on-demand research summaries."""
from __future__ import annotations

import json

import db

# ------------------------------------------------------------------ profile
PROFILE_SYS = ("You are a senior researcher helping a PhD student read the literature efficiently. "
               "You know exactly which details in a paper matter for a given study.")
PROFILE_PROMPT = """A researcher has described their study below. Build a reading guide for screening and
reading papers for this study. Be specific to their subject: the systems or materials, conditions and
parameter ranges, techniques and models they actually work with — generic items like "methodology" are
useless. Return JSON:
{{
 "focus": "3-4 sentence restatement of the research focus and what the researcher needs from the literature",
 "keywords": ["8-14 search phrases (2-5 words) that would find relevant papers"],
 "checklist": [
   {{"item": "short name",
     "look_for": "exactly what to find in a paper: quantities with units, operating conditions, techniques, models",
     "why": "why it matters for this study (compare, validate, adopt method, explain mechanism...)",
     "priority": "high | medium | low"}}
 ],
 "fields": ["8-14 short column names for a comparison table, e.g. 'method', 'material or system', 'test conditions'"],
 "relevance_rules": "how to judge relevance: what makes a paper directly relevant vs useful background vs irrelevant"
}}
Give 12-20 checklist items, most important first.

RESEARCHER'S DESCRIPTION:
<<<
{study}
>>>"""


def get():
    r = db.one("SELECT * FROM research WHERE id=1")
    return r or {"id": 1, "study": "", "profile": None, "updated": None}


def save(study=None, profile=None):
    cur = get()
    study = cur["study"] if study is None else study
    profile = cur["profile"] if profile is None else profile
    db.execute("INSERT OR REPLACE INTO research(id, study, profile, updated) VALUES(1,?,?,?)",
               (study, profile, db.stamp()))
    return get()


def build_profile(progress, llm, study):
    progress("Reading your description and building the checklist")
    prof = llm.ask_json(PROFILE_SYS, PROFILE_PROMPT.format(study=study), max_tokens=5000)
    return save(study, prof)


def active():
    """The profile if the researcher has built one, else None."""
    p = get().get("profile")
    return p if p and p.get("checklist") else None


def profile_block(prof, max_items=20):
    lines = [f"RESEARCHER'S STUDY: {prof.get('focus', '')}",
             f"RELEVANCE RULES: {prof.get('relevance_rules', '')}", "CHECKLIST (what to look for):"]
    for c in (prof.get("checklist") or [])[:max_items]:
        lines.append(f"- [{c.get('priority', 'medium')}] {c.get('item')}: {c.get('look_for')}")
    return "\n".join(lines)


def merged_fields(watch_fields, prof):
    out = list(watch_fields or [])
    for f in (prof or {}).get("fields") or []:
        if f.lower() not in {x.lower() for x in out}:
            out.append(f)
    return out


# ------------------------------------------------------------------ research-aware reading (one call per paper)
READ_SYS = ("You are a careful research assistant reading a paper for a specific researcher. Report only what "
            "the paper states; use null when something is not reported; keep numbers with units and conditions; "
            "never invent values.")
READ_PROMPT = """{profile}

WATCH FOCUS: {request}

Read the paper and return JSON exactly in this shape:
{{
  "fields": {{ {fields_json} }},
  "summary": "4-6 sentence summary focused on what matters for the researcher's study",
  "methods": "experimental / numerical approach in 1-2 sentences",
  "key_findings": ["finding with numbers where given", "..."],
  "limitations": "stated or evident limitations, 1-2 sentences",
  "relevance": <0-10>,
  "research_relevance": {{
     "score": <0-10, using the relevance rules>,
     "how": "2-4 sentences: how this paper relates to the researcher's study and what they can use it for",
     "use_for": ["e.g. comparison data", "method to adopt", "mechanism explanation", "validation case", "background"]
  }},
  "checklist": [{{"item": "<checklist item name>", "found": true/false, "detail": "what the paper reports (numbers, units, conditions) or null"}}]
}}
Cover every checklist item.

PAPER: {title} ({year}), {venue}
TEXT SOURCE: {kind}
<<<
{text}
>>>"""


def read_paper(llm, paper, watch, text, kind, prof):
    fields = merged_fields(watch.get("fields"), prof)
    out = llm.ask_json(READ_SYS, READ_PROMPT.format(
        profile=profile_block(prof), request=watch.get("request") or watch.get("keywords") or watch.get("name"),
        fields_json=", ".join(f'"{f}": ...' for f in fields), title=paper["title"],
        year=(paper.get("pub_date") or "")[:4], venue=paper.get("journal", ""), kind=kind, text=text),
        max_tokens=5000)
    out["_text_source"] = kind
    return out


# ------------------------------------------------------------------ on-demand research summary
SUMMARY_SYS = ("You write precise research digests for a PhD researcher. Report only what the paper states, "
               "with numbers, units and conditions, and say where in the paper (figure/table/section) when you can. "
               "Never invent data. Write in Markdown.")
SUMMARY_PROMPT = """{profile}

Write a research digest of the paper below for this researcher. Use these Markdown sections:
## Why it matters for your study
(how it is relevant, what to use it for, how its conditions differ from the researcher's)
## Set-up and conditions
(a Markdown table: parameter | value — the system or material, operating or test conditions with units, key
parameters and non-dimensional groups, instruments and techniques, sample sizes, numerical models and settings…)
## Data relevant to your research
(every quantitative result relevant to the checklist, with units, conditions and the figure/table it comes from)
## Key findings and mechanisms
## Methods worth noting
## Limitations and caveats
## Checklist
(one line per checklist item: ✓ or ✗, item, what the paper reports)
## How to cite it
(1-2 sentences on what claims this paper can support in the researcher's own write-up)

{abstract_note}
PAPER: {title} ({year}), {venue}
<<<
{text}
>>>"""


def research_summary(llm, paper, text, kind, prof):
    note = ("NOTE: only the abstract is available — say so at the top and do not guess missing data."
            if kind != "full text" else "")
    md = llm.ask(SUMMARY_SYS, SUMMARY_PROMPT.format(
        profile=profile_block(prof) if prof else "RESEARCHER'S STUDY: (not described — write a general digest)",
        abstract_note=note, title=paper["title"], year=(paper.get("pub_date") or "")[:4],
        venue=paper.get("journal", ""), text=text), max_tokens=6000)
    return md.strip()
