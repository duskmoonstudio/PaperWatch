"""Download open-access PDFs and turn them into clean text."""
from __future__ import annotations

import re
import time
from pathlib import Path

import pymupdf

from papers import Paper, http_get
from sources import unpaywall_pdfs


def download_pdf(p: Paper, outdir: Path, email=None, delay=1.0) -> Path | None:
    path = outdir / f"{p.slug()}.pdf"
    if path.exists() and path.stat().st_size > 5000:
        return path
    tried, candidates = set(), [p.pdf_url]
    for attempt in range(2):
        for url in candidates:
            if not url or url in tried:
                continue
            tried.add(url)
            r = http_get(url, timeout=90, tries=2, allow_redirects=True)
            time.sleep(delay)                     # be polite to hosts
            if r is not None and r.ok and r.content[:5] == b"%PDF-":
                path.write_bytes(r.content)
                return path
        if attempt == 0:                          # fall back to Unpaywall
            candidates = unpaywall_pdfs(p.doi, email)
    return None


# ------------------------------------------------------------------ institutional access
# On a campus network, publishers grant access by IP address. These routes ask the
# publisher for the PDF directly; ScienceDirect and Wiley block scripted page access,
# so for them we use their official text-and-data-mining APIs (free keys).
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_PUBLISHER_PDF = {      # DOI prefix → direct PDF URL pattern
    "10.1007/": "https://link.springer.com/content/pdf/{doi}.pdf",
    "10.1063/": "https://pubs.aip.org/doi/pdf/{doi}",
    "10.1115/": "https://asmedigitalcollection.asme.org/doi/pdf/{doi}",
    "10.1017/": "https://www.cambridge.org/core/services/aop-cambridge-core/content/view/{doi}",
    "10.1080/": "https://www.tandfonline.com/doi/pdf/{doi}",
    "10.1088/": "https://iopscience.iop.org/article/{doi}/pdf",
    "10.1021/": "https://pubs.acs.org/doi/pdf/{doi}",
    "10.1002/": "https://onlinelibrary.wiley.com/doi/pdfdirect/{doi}",
    "10.1177/": "https://journals.sagepub.com/doi/pdf/{doi}",
    "10.2514/": "https://arc.aiaa.org/doi/pdf/{doi}",
    "10.1103/": "https://link.aps.org/pdf/{doi}",            # every APS journal (PRL, PRE, PR Fluids, PR Applied …)
    "10.3390/": "https://www.mdpi.com/{doi}/pdf",
}
_META_PDF = re.compile(r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)', re.I)


def _pdf_ok(data: bytes, min_pages=2) -> bool:
    """Real PDF and more than a first-page preview (Elsevier returns 1 page when not entitled)."""
    if data[:5] != b"%PDF-":
        return False
    try:
        with pymupdf.open(stream=data, filetype="pdf") as d:
            return d.page_count >= min_pages
    except Exception:
        return False


def institutional_candidates(doi, extra_urls=(), elsevier_key="", wiley_token=""):
    """Ordered list of (url, headers) to try for a paywalled DOI."""
    from urllib.parse import quote
    c = []
    if doi.startswith("10.1016/") and elsevier_key:
        c.append((f"https://api.elsevier.com/content/article/doi/{doi}?httpAccept=application/pdf",
                  {"X-ELS-APIKey": elsevier_key, "Accept": "application/pdf"}))
    if wiley_token and doi.startswith(("10.1002/", "10.1111/")):
        c.append((f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{quote(doi, safe='')}",
                  {"Wiley-TDM-Client-Token": wiley_token}))
    for prefix, pattern in _PUBLISHER_PDF.items():
        if doi.startswith(prefix):
            c.append((pattern.format(doi=doi), BROWSER_HEADERS))
    for u in extra_urls:                       # links Crossref lists for the article
        if "api.elsevier.com" in u:
            if elsevier_key:
                c.append((u, {"X-ELS-APIKey": elsevier_key, "Accept": "application/pdf"}))
        elif "api.wiley.com" in u:
            if wiley_token:
                c.append((u, {"Wiley-TDM-Client-Token": wiley_token}))
        else:
            c.append((u, BROWSER_HEADERS))
    c.append((f"https://doi.org/{doi}", BROWSER_HEADERS))     # landing page → citation_pdf_url
    return c


_ROBOT = re.compile(r"captcha|unusual traffic|are you a robot|verify (that )?you are (a )?human|cf-chl|"
                    r"access to this page has been denied|too many requests|automated (access|requests)", re.I)


def download_institutional(doi, dest: Path, extra_urls=(), email=None,
                           elsevier_key="", wiley_token="", delay=3.0, signals=None):
    """Try open-access copies first, then the publisher via campus IP access.
    Returns (path or None, note). Warning signs from the publisher (HTTP 429, a captcha or robot-check page)
    are appended to `signals` as 'slow-down' or 'robot'; on one, the remaining addresses are not tried."""
    signals = signals if signals is not None else []
    if dest.exists() and dest.stat().st_size > 5000:
        return dest, "cached"
    tried = set()

    def grab(url, headers):
        if url in tried:
            return None
        tried.add(url)
        if signals:                            # the publisher already pushed back: stop knocking
            return None
        r = http_get(url, headers=headers, timeout=90, tries=1 if headers else 2, keep_429=True, allow_redirects=True)
        time.sleep(delay)
        if r is not None and r.status_code == 429:
            signals.append("slow-down")
            return None
        if r is not None and "html" in r.headers.get("Content-Type", "") and _ROBOT.search(r.text[:60_000]):
            signals.append("robot")
            return None
        if r is None or not r.ok:
            return None
        if _pdf_ok(r.content):
            return r.content
        m = _META_PDF.search(r.text[:300_000]) if "html" in r.headers.get("Content-Type", "") else None
        if m:                                  # landing page advertises its PDF
            r2 = http_get(m.group(1).replace("&amp;", "&"), headers={**headers, "Referer": r.url},
                          timeout=90, tries=2)
            time.sleep(delay)
            if r2 is not None and r2.ok and _pdf_ok(r2.content):
                return r2.content
        return None

    for u in unpaywall_pdfs(doi, email):
        if (data := grab(u, None)):
            dest.write_bytes(data)
            return dest, "open access"
    for u, h in institutional_candidates(doi, extra_urls, elsevier_key, wiley_token):
        if (data := grab(u, h)):
            dest.write_bytes(data)
            return dest, "institutional"
    if signals:
        return None, "the publisher asked us to slow down; tried again later"
    hint = " (ScienceDirect needs an Elsevier API key in Settings)" if doi.startswith("10.1016/") and not elsevier_key else ""
    return None, "no PDF access from this network" + hint


_REF_HEAD = re.compile(r"\n\s*(?:\d+\.?\s*)?(References|REFERENCES|Bibliography|BIBLIOGRAPHY|Literature Cited)\s*\n")


def pdf_text(path: Path, max_chars=120_000) -> str:
    doc = pymupdf.open(path)
    text = "\n".join(page.get_text() for page in doc)
    doc.close()
    refs = list(_REF_HEAD.finditer(text))           # drop the reference list
    if refs and refs[-1].start() > 0.5 * len(text):
        text = text[: refs[-1].start()]
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)      # de-hyphenate
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > max_chars:                       # keep intro/method + conclusions
        head = int(max_chars * 0.75)
        text = text[:head] + "\n\n[... middle truncated ...]\n\n" + text[-(max_chars - head):]
    return text


def local_papers(pdf_dir: Path) -> list[Paper]:
    """Wrap PDFs you already have (e.g. via institutional access) as Paper records."""
    out = []
    for f in sorted(Path(pdf_dir).glob("*.pdf")):
        meta = {}
        try:
            with pymupdf.open(f) as d:
                meta = d.metadata or {}
        except Exception:
            continue
        title = (meta.get("title") or "").strip() or f.stem.replace("_", " ")
        author = (meta.get("author") or "").strip()
        m = re.search(r"(19|20)\d{2}", meta.get("creationDate") or "")
        out.append(Paper(title=title, authors=[author] if author else [],
                         year=int(m.group()) if m else None,
                         source="local", pdf_path=str(f.resolve())))
    return out
