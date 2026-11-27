"""Journal quartiles (Q1–Q4) from SCImago Journal Rank's free CSV (scimagojr.com)."""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime

import db
from fetch_extract import BROWSER_HEADERS
from papers import http_get

QFILE = db.DATA / "scimago.csv"
SCIMAGO_URL = "https://www.scimagojr.com/journalrank.php?out=xls"
_CACHE = None


def _issn(s):
    return re.sub(r"[^0-9X]", "", (s or "").upper())


def _title(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower().replace("&", "and"))


def _parse(text):
    head = text[:3000]
    rd = csv.DictReader(io.StringIO(text), delimiter=";" if head.count(";") > head.count(",") else ",")
    cols = rd.fieldnames or []
    qcol = next((c for c in cols if "quartile" in c.lower()), None)
    icol = next((c for c in cols if c.strip().lower() == "issn"), None)
    tcol = next((c for c in cols if c.strip().lower() == "title"), None)
    if not qcol or not (icol or tcol):
        raise ValueError("Not a SCImago journal-rank CSV (no 'SJR Best Quartile' / 'Issn' columns)")
    by_issn, by_title = {}, {}
    for row in rd:
        q = (row.get(qcol) or "").strip().upper()
        if q not in ("Q1", "Q2", "Q3", "Q4"):
            continue
        for i in (row.get(icol) or "").split(","):
            if len(_issn(i)) == 8:
                by_issn[_issn(i)] = q
        if tcol and row.get(tcol):
            by_title.setdefault(_title(row[tcol]), q)
    return by_issn, by_title


def load():
    global _CACHE
    if _CACHE is None:
        _CACHE = ({}, {})
        if QFILE.exists():
            try:
                _CACHE = _parse(QFILE.read_text(encoding="utf-8", errors="replace"))
            except ValueError as e:
                print(f"quartiles: {e}")
    return _CACHE


def quartile(issn=None, title=None):
    by_issn, by_title = load()
    for i in re.split(r"[,; ]+", issn or ""):
        if _issn(i) in by_issn:
            return by_issn[_issn(i)]
    return by_title.get(_title(title)) if title else None


def save_csv(data: bytes):
    global _CACHE
    text = data.decode("utf-8", errors="replace")
    by_issn, by_title = _parse(text)                # validates before saving
    QFILE.write_text(text, encoding="utf-8")
    _CACHE = (by_issn, by_title)
    return status()


def download():
    r = http_get(SCIMAGO_URL, headers=BROWSER_HEADERS, timeout=180, tries=2)
    if r is None or not r.ok or "Quartile" not in r.text[:3000]:
        raise RuntimeError("SCImago blocked the automatic download. Download the CSV from "
                           "scimagojr.com/journalrank.php (button 'Download data') and upload it here.")
    return save_csv(r.content)


def status():
    by_issn, by_title = load()
    return {"loaded": bool(by_title or by_issn), "journals": len(by_title),
            "updated": datetime.fromtimestamp(QFILE.stat().st_mtime).isoformat(timespec="minutes") if QFILE.exists() else None}


Q_SCORE = {"Q1": 1.0, "Q2": 0.6, "Q3": 0.3, "Q4": 0.1}


def q_score(q):
    return Q_SCORE.get(q, 0.35)                      # unknown journals sit between Q2 and Q3
