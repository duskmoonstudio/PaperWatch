"""Paper record + shared HTTP session with polite retries."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field, asdict

import requests

SESSION = requests.Session()


def set_contact(email: str | None):
    ua = "paper-agent/1.0 (research literature tool"
    ua += f"; mailto:{email})" if email else ")"
    SESSION.headers["User-Agent"] = ua


def http_get(url, params=None, headers=None, timeout=60, tries=4, keep_429=False, **kw):
    """GET with backoff on 429 / 5xx. Returns Response or None (keep_429: hand back a final 429 instead of None)."""
    for i in range(tries):
        try:
            r = SESSION.get(url, params=params, headers=headers, timeout=timeout, **kw)
        except requests.RequestException as e:
            print(f"   ! {url[:70]}... {type(e).__name__}")
            time.sleep(2 ** i)
            continue
        if r.status_code == 429 and keep_429 and i == tries - 1:
            return r
        if r.status_code == 429 or r.status_code >= 500:
            wait = int(r.headers.get("Retry-After", 2 ** (i + 1)))
            time.sleep(min(wait, 30))
            continue
        return r
    return None


@dataclass
class Paper:
    title: str
    year: int | None = None
    authors: list = field(default_factory=list)
    venue: str = ""
    doi: str = ""
    abstract: str = ""
    pdf_url: str = ""
    landing_url: str = ""
    citations: int = 0
    source: str = ""
    score: float | None = None      # LLM screening score 0-10
    pdf_path: str = ""

    def key(self) -> str:
        if self.doi:
            return "doi:" + self.doi.lower().strip()
        return "t:" + re.sub(r"[^a-z0-9]", "", self.title.lower())[:80]

    def slug(self) -> str:
        first = (self.authors[0].split()[-1] if self.authors else "anon")
        words = re.sub(r"[^A-Za-z0-9 ]", "", self.title).split()[:6]
        s = f"{first}_{self.year or 'nd'}_{'_'.join(words)}"
        return re.sub(r"[^A-Za-z0-9_]", "", s)[:90]

    def cite(self) -> str:
        a = self.authors
        who = a[0] if len(a) == 1 else (f"{a[0]} et al." if a else "Anon.")
        doi = f" https://doi.org/{self.doi}" if self.doi else (f" {self.landing_url}" if self.landing_url else "")
        venue = f" {self.venue}." if self.venue else ""
        return f"{who} ({self.year or 'n.d.'}). {self.title}.{venue}{doi}"

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


def merge(a: Paper, b: Paper) -> Paper:
    """Combine two records of the same paper, keeping the richer fields."""
    for f in ("doi", "abstract", "pdf_url", "landing_url", "venue", "year"):
        if not getattr(a, f) and getattr(b, f):
            setattr(a, f, getattr(b, f))
    if len(b.abstract or "") > len(a.abstract or ""):
        a.abstract = b.abstract
    a.citations = max(a.citations or 0, b.citations or 0)
    if b.source not in a.source:
        a.source += f"+{b.source}"
    return a
