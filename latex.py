"""LaTeX + BibTeX generation and PDF compilation."""
from __future__ import annotations

import re
import shutil
import subprocess
import unicodedata
import zipfile
from pathlib import Path

import db
from papers import http_get

# ------------------------------------------------------------------ text → LaTeX
# Unicode that pdflatex can't typeset directly. \ensuremath works in text and in math.
_UNI = {
    "⁻¹": r"\ensuremath{^{-1}}", "⁻²": r"\ensuremath{^{-2}}", "⁻³": r"\ensuremath{^{-3}}",
    "α": r"\ensuremath{\alpha}", "β": r"\ensuremath{\beta}", "γ": r"\ensuremath{\gamma}",
    "δ": r"\ensuremath{\delta}", "ε": r"\ensuremath{\epsilon}", "ζ": r"\ensuremath{\zeta}",
    "η": r"\ensuremath{\eta}", "θ": r"\ensuremath{\theta}", "κ": r"\ensuremath{\kappa}",
    "λ": r"\ensuremath{\lambda}", "μ": r"\ensuremath{\mu}", "µ": r"\ensuremath{\mu}",
    "ν": r"\ensuremath{\nu}", "ξ": r"\ensuremath{\xi}", "π": r"\ensuremath{\pi}",
    "ρ": r"\ensuremath{\rho}", "σ": r"\ensuremath{\sigma}", "τ": r"\ensuremath{\tau}",
    "φ": r"\ensuremath{\phi}", "χ": r"\ensuremath{\chi}", "ψ": r"\ensuremath{\psi}",
    "ω": r"\ensuremath{\omega}", "Γ": r"\ensuremath{\Gamma}", "Δ": r"\ensuremath{\Delta}",
    "Θ": r"\ensuremath{\Theta}", "Λ": r"\ensuremath{\Lambda}", "Π": r"\ensuremath{\Pi}",
    "Σ": r"\ensuremath{\Sigma}", "Φ": r"\ensuremath{\Phi}", "Ψ": r"\ensuremath{\Psi}",
    "Ω": r"\ensuremath{\Omega}", "≈": r"\ensuremath{\approx}", "≤": r"\ensuremath{\leq}",
    "≥": r"\ensuremath{\geq}", "≠": r"\ensuremath{\neq}", "±": r"\ensuremath{\pm}",
    "×": r"\ensuremath{\times}", "·": r"\ensuremath{\cdot}", "→": r"\ensuremath{\rightarrow}",
    "←": r"\ensuremath{\leftarrow}", "∼": r"\ensuremath{\sim}", "∝": r"\ensuremath{\propto}",
    "∞": r"\ensuremath{\infty}", "−": r"\ensuremath{-}", "°": r"\ensuremath{^{\circ}}",
    "∂": r"\ensuremath{\partial}", "∇": r"\ensuremath{\nabla}", "√": r"\ensuremath{\surd}",
    "²": r"\ensuremath{^{2}}", "³": r"\ensuremath{^{3}}", "¹": r"\ensuremath{^{1}}",
    "⁻": r"\ensuremath{^{-}}", "₀": r"\ensuremath{_{0}}", "₁": r"\ensuremath{_{1}}",
    "₂": r"\ensuremath{_{2}}", "∞": r"\ensuremath{\infty}", "≲": r"\ensuremath{\lesssim}",
    "≳": r"\ensuremath{\gtrsim}", "–": "--", "—": "---", "‘": "`", "’": "'", "“": "``", "”": "''",
    "…": r"\ldots{}", " ": "~", " ": r"\,", " ": r"\,",
}


def fix_unicode(s: str) -> str:
    """Map unicode symbols to LaTeX; drop characters pdflatex can't render."""
    for k, v in _UNI.items():
        s = s.replace(k, v)
    return "".join(ch for ch in s if ord(ch) < 0x250 or ch in "\n\t")


def esc(s) -> str:
    """Escape plain text for LaTeX."""
    s = str(s if s is not None else "")
    s = s.replace("\\", "\x00")
    for c in "&%$#_{}":
        s = s.replace(c, "\\" + c)
    s = s.replace("^", r"\textasciicircum{}").replace("~", r"\textasciitilde{}").replace("\x00", r"\textbackslash{}")
    return fix_unicode(s)


# ------------------------------------------------------------------ BibTeX
def _ascii(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


_STOP = {"a", "an", "the", "on", "of", "in", "for", "and", "to", "with", "at", "by", "from"}


def make_key(p) -> str:
    first = (p.get("authors") or ["anon"])[0]
    last = re.sub(r"[^a-z]", "", _ascii(first.split()[-1] if first.split() else "anon").lower()) or "anon"
    year = (p.get("pub_date") or "")[:4] or "nd"
    word = next((re.sub(r"[^a-z]", "", _ascii(w).lower()) for w in (p.get("title") or "").split()
                 if re.sub(r"[^a-z]", "", _ascii(w).lower()) not in _STOP | {""}), "paper")
    base, key, n = f"{last}{year}{word}", f"{last}{year}{word}", 0
    while db.one("SELECT id FROM papers WHERE bibkey=? AND id!=?", (key, p["id"])):
        n += 1
        key = base + "abcdefghijklmnopqrstuvwxyz"[min(n - 1, 25)]
    return key


def fetch_bibtex(doi):
    r = http_get(f"https://doi.org/{doi}", headers={"Accept": "application/x-bibtex; charset=utf-8"}, tries=2)
    if r is not None and r.ok and r.text.strip().startswith("@"):
        return r.content.decode("utf-8", "replace").strip()
    return None


def _fallback_bib(p, key):
    authors = " and ".join(esc(a) for a in (p.get("authors") or [])) or "Anonymous"
    f = [f"  author = {{{authors}}}", f"  title = {{{{{esc(p.get('title'))}}}}}",
         f"  journal = {{{esc(p.get('journal'))}}}", f"  year = {{{(p.get('pub_date') or '')[:4]}}}"]
    if p.get("doi"):
        f.append(f"  doi = {{{p['doi']}}}")
    return f"@article{{{key},\n" + ",\n".join(f) + "\n}"


def bib_entry(p) -> tuple[str, str]:
    """(key, bibtex) for a stored paper; fetched from the DOI once and cached."""
    key = p.get("bibkey") or make_key(p)
    bib = p.get("bibtex")
    if not bib:
        bib = (fetch_bibtex(p["doi"]) if p.get("doi") else None) or _fallback_bib(p, key)
    bib = re.sub(r"^(@\w+\s*\{)[^,]*,", lambda m: m.group(1) + key + ",", bib.strip(), count=1)
    bib = fix_unicode(bib)
    if p.get("id") and (p.get("bibkey") != key or p.get("bibtex") != bib):
        db.update("papers", p["id"], bibkey=key, bibtex=bib)
    p["bibkey"], p["bibtex"] = key, bib
    return key, bib


def bibliography(papers) -> tuple[dict, str]:
    keys, entries = {}, []
    for p in papers:
        k, b = bib_entry(p)
        keys[p["id"]] = k
        entries.append(b)
    return keys, "\n\n".join(entries) + "\n"


# ------------------------------------------------------------------ documents
PREAMBLE = r"""\documentclass[11pt,a4paper]{article}
\usepackage[utf8]{inputenc}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage[margin=2cm]{geometry}
\usepackage{amsmath,booktabs,longtable,array,enumitem,xcolor,pdflscape}
\usepackage[round,authoryear]{natbib}
\usepackage[colorlinks,allcolors=teal!50!black]{hyperref}
\providecommand{\todo}[1]{\textcolor{red}{[#1]}}
\setlist{nosep,leftmargin=*}
\setlength{\parskip}{3pt}
"""


TEMPLATE_EXT = (".cls", ".bst", ".sty", ".clo", ".bbx", ".cbx")


def template_dir(journal):
    """Where a journal's own LaTeX files live: data/jfm, data/pof, or data/c<n> for journals you added."""
    return db.DATA / journal


def bib_style(folder: Path, journal="jfm", numbered=None):
    """Copy the journal's template files (.cls/.bst/.sty you added) next to the document and use its .bst;
    otherwise author-year (plainnat) or numbered in citation order (unsrtnat)."""
    d = template_dir(journal)
    files = sorted(f for f in d.iterdir() if f.suffix.lower() in TEMPLATE_EXT) if d.exists() else []
    for f in files:
        shutil.copy(f, Path(folder) / f.name)
    bst = [f for f in files if f.suffix.lower() == ".bst"]
    if bst:
        return bst[0].stem
    if numbered is None:
        numbered = journal == "pof"
    return "unsrtnat" if numbered else "plainnat"


def preamble(numbered=False, doc_class="", class_options=""):
    """The standard preamble, or one built on the journal's own document class (e.g. elsarticle, revtex4-2)."""
    nat = "numbers,sort&compress" if numbered else "round,authoryear"
    if not doc_class:
        return PREAMBLE.replace("[round,authoryear]{natbib}", "[" + nat + "]{natbib}")
    opts = f"[{class_options}]" if class_options else ""
    return "\n".join([
        r"\PassOptionsToPackage{" + nat + "}{natbib}",          # classes that load natbib themselves get our options
        r"\documentclass" + opts + "{" + doc_class + "}",
        r"\usepackage[utf8]{inputenc}", r"\usepackage[T1]{fontenc}",
        r"\usepackage{amsmath,booktabs,array,xcolor}", r"\usepackage{natbib}", r"\usepackage{hyperref}",
        r"\providecommand{\todo}[1]{\textcolor{red}{[#1]}}", ""])


def report_tex(title, papers, keys, fields, overview_tex="", subtitle="", numbered=False):
    L = [preamble(numbered), r"\title{" + esc(title) + "}",
         r"\author{Generated by Paper Watch" + (r"\\ \small " + esc(subtitle) if subtitle else "") + "}",
         r"\date{\today}", r"\begin{document}", r"\maketitle"]
    if overview_tex:                                   # keep the synthesis inside the Overview section
        body = re.sub(r"\\(sub)?section\*?\{", r"\\subsection*{", overview_tex)
        L += [r"\section{Overview}", fix_unicode(body)]

    if fields:                                         # comparison table
        n = len(fields)
        wide = n > 4
        total = 0.97 - 0.022 * (n + 2)                 # leave room for column padding
        col0 = (0.17 if not wide else 0.13) * total / 0.9
        w = (total - col0) / (n + 1)
        rag = ">{\\raggedright\\arraybackslash}"
        spec = f"{rag}p{{{col0:.3f}\\linewidth}}{rag}p{{{w * 0.6:.3f}\\linewidth}}" + "".join(
            f"{rag}p{{{w * (1 + 0.4 / n):.3f}\\linewidth}}" for _ in fields)
        L += [r"\section{Comparison of studies}"]
        if wide:
            L += [r"\begin{landscape}"]
        L += [r"{\footnotesize", r"\begin{longtable}{" + spec + "}", r"\toprule",
              "Study & Source & " + " & ".join(r"\textbf{" + esc(f) + "}" for f in fields) + r" \\",
              r"\midrule\endhead"]
        for p in papers:
            e = p.get("extraction") or {}
            vals = [(e.get("fields") or {}).get(f) for f in fields]
            cells = [esc("—" if v in (None, "") else v) for v in vals]
            src = "full text" if e.get("_text_source") == "full text" else "abstract"
            L.append(r"\citet{" + keys[p["id"]] + "} & " + src + " & " + " & ".join(cells) + r" \\")
        L += [r"\bottomrule", r"\end{longtable}}"]
        if wide:
            L += [r"\end{landscape}"]

    L += [r"\section{Papers}"]
    for p in papers:
        e = p.get("extraction") or {}
        L += [r"\subsection{" + esc(p["title"]) + "}",
              r"\noindent\citet{" + keys[p["id"]] + "}, \\textit{" + esc(p.get("journal")) + "}" +
              (f" (\\href{{https://doi.org/{p['doi']}}}{{doi}})" if p.get("doi") else "") +
              (r" \hfill\textcolor{gray}{\small summarised from the abstract only}" if e.get("_text_source") != "full text" else "")
              + r"\par\medskip"]
        if e.get("summary"):
            L.append(esc(e["summary"]) + r"\par")
        elif p.get("abstract"):
            L.append(r"\textit{Abstract:} " + esc(p["abstract"]) + r"\par")
        if e.get("key_findings"):
            L += [r"\paragraph{Key findings}", r"\begin{itemize}"] + \
                 [r"\item " + esc(x) for x in e["key_findings"]] + [r"\end{itemize}"]
        if e.get("methods"):
            L += [r"\paragraph{Methods} " + esc(e["methods"])]
        if e.get("limitations"):
            L += [r"\paragraph{Limitations} " + esc(e["limitations"])]
        flds = [(k, v) for k, v in (e.get("fields") or {}).items() if v not in (None, "")]
        if flds and not fields:
            L += [r"\paragraph{Extracted details}", r"\begin{itemize}"] + \
                 [r"\item \textbf{" + esc(k) + ":} " + esc(v) for k, v in flds] + [r"\end{itemize}"]
    L += [r"\bibliographystyle{@BST@}", r"\bibliography{refs}", r"\end{document}"]
    return "\n".join(L) + "\n"


def draft_tex(title, body, numbered=False, doc_class="", class_options=""):
    """Stand-alone preview wrapper around a generated section (in the journal's own class when one is set)."""
    pre = preamble(numbered, doc_class, class_options)
    return "\n".join([
        pre, r"\title{" + esc(title) + "}", r"\author{Draft --- generated text, verify every claim}",
        r"\date{\today}", r"\begin{document}", r"\maketitle",
        fix_unicode(body), "", r"\bibliographystyle{@BST@}", r"\bibliography{refs}", r"\end{document}", ""])


# ------------------------------------------------------------------ compile + package
def write_project(folder: Path, tex: str, bib: str, main="main.tex", journal="jfm", numbered=None):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / main).write_text(tex.replace("@BST@", bib_style(folder, journal, numbered)), encoding="utf-8")
    (folder / "refs.bib").write_text(bib, encoding="utf-8")
    return folder / main


def engine_available():
    return bool(shutil.which("pdflatex") or shutil.which("tectonic"))


def compile_pdf(folder: Path, main="main.tex"):
    """Returns (pdf_path or None, log tail)."""
    folder = Path(folder)
    tex = (folder / main).read_text(encoding="utf-8")
    (folder / main).write_text(tex.replace("@BST@", bib_style(folder)), encoding="utf-8")
    stem = Path(main).stem
    pdf = folder / f"{stem}.pdf"
    pdf.unlink(missing_ok=True)
    log = []
    try:
        if shutil.which("pdflatex"):
            steps = [["pdflatex", "-interaction=nonstopmode", main], ["bibtex", stem],
                     ["pdflatex", "-interaction=nonstopmode", main], ["pdflatex", "-interaction=nonstopmode", main]]
        elif shutil.which("tectonic"):
            steps = [["tectonic", "--keep-logs", main]]
        else:
            return None, ("No LaTeX engine found on this computer. Install MiKTeX (Windows) or TeX Live, "
                          "or download the .zip and upload it to Overleaf.")
        for cmd in steps:
            if cmd[0] == "bibtex" and not shutil.which("bibtex"):
                continue
            r = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=180,
                               encoding="utf-8", errors="replace")
            log.append(r.stdout[-3000:])
    except subprocess.TimeoutExpired:
        log.append("LaTeX timed out")
    errors = [l for l in "\n".join(log).splitlines() if l.startswith("!") or "Error" in l]
    return (pdf if pdf.exists() else None), "\n".join(errors[-15:]) or ("ok" if pdf.exists() else "\n".join(log)[-2000:])


def zip_folder(folder: Path, name="latex_source.zip"):
    folder = Path(folder)
    z = folder / name
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in folder.iterdir():
            if (f.suffix in (".tex", ".bib", ".pdf") or f.suffix.lower() in TEMPLATE_EXT) and f.name != name:
                zf.write(f, f.name)
    return z
