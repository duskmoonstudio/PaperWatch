"""SQLite storage for watches, papers and runs, plus the local settings file."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import paths
DATA = paths.DATA
DATA.mkdir(parents=True, exist_ok=True)
(DATA / "pdfs").mkdir(exist_ok=True)
DB_PATH = DATA / "papers.db"
SETTINGS_PATH = DATA / "settings.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS watches(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, journals TEXT DEFAULT '[]',
  keywords TEXT DEFAULT '', request TEXT DEFAULT '', fields TEXT DEFAULT '[]',
  freq TEXT DEFAULT 'daily', at_time TEXT DEFAULT '07:00', weekday INTEGER DEFAULT 0,
  min_score REAL DEFAULT 6, lookback_days INTEGER DEFAULT 30, active INTEGER DEFAULT 1,
  last_checked TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS papers(
  id INTEGER PRIMARY KEY, watch_id INTEGER, pkey TEXT, doi TEXT, title TEXT,
  authors TEXT DEFAULT '[]', journal TEXT, pub_date TEXT, abstract TEXT,
  landing_url TEXT, pdf_urls TEXT DEFAULT '[]', pdf_path TEXT DEFAULT '',
  status TEXT DEFAULT 'new', score REAL, extraction TEXT, note TEXT DEFAULT '',
  attempts INTEGER DEFAULT 0, is_read INTEGER DEFAULT 0, starred INTEGER DEFAULT 0,
  added TEXT, UNIQUE(watch_id, pkey));
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, watch_id INTEGER, started TEXT, finished TEXT,
  found INTEGER DEFAULT 0, added INTEGER DEFAULT 0, status TEXT, log TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_papers_watch ON papers(watch_id, status);
CREATE TABLE IF NOT EXISTS works(            -- external papers seen in the citation network
  id TEXT PRIMARY KEY, doi TEXT, title TEXT, year INTEGER, authors TEXT DEFAULT '[]',
  venue TEXT, cited_by INTEGER DEFAULT 0, updated TEXT);
CREATE TABLE IF NOT EXISTS styles(
  id INTEGER PRIMARY KEY, name TEXT, guide TEXT, sources TEXT DEFAULT '[]', created TEXT);
CREATE TABLE IF NOT EXISTS drafts(
  id INTEGER PRIMARY KEY, title TEXT, kind TEXT, style_id INTEGER, paper_ids TEXT DEFAULT '[]',
  notes TEXT, plan TEXT, latex TEXT, warnings TEXT DEFAULT '[]', created TEXT);
CREATE TABLE IF NOT EXISTS research(         -- the researcher's own study (single row, id=1)
  id INTEGER PRIMARY KEY, study TEXT DEFAULT '', profile TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS journal_styles(   -- journals the user added for writing (beyond JFM and PoF)
  id INTEGER PRIMARY KEY, name TEXT, match TEXT, citations TEXT DEFAULT 'authoryear', spelling TEXT DEFAULT 'British',
  requirements TEXT DEFAULT '', doc_class TEXT DEFAULT '', class_options TEXT DEFAULT '', created TEXT);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, title TEXT, folder TEXT, paper_ids TEXT DEFAULT '[]',
  has_pdf INTEGER DEFAULT 0, log TEXT, created TEXT);
"""

# columns added after the first release — appended to existing databases on start-up
MIGRATIONS = {"papers": {"openalex_id": "TEXT", "refs": "TEXT", "related": "TEXT", "citing": "TEXT",
                         "cited_by_count": "INTEGER", "bibtex": "TEXT", "bibkey": "TEXT",
                         "graph_updated": "TEXT", "research_summary": "TEXT", "issn": "TEXT",
                         "source_file": "TEXT", "file_hash": "TEXT", "keep_in_place": "INTEGER", "updated": "TEXT",
                         "manual_opened": "TEXT", "kept": "INTEGER"},
              "watches": {"year_from": "INTEGER", "year_to": "INTEGER", "import_folder": "TEXT",
                          "import_recursive": "INTEGER", "import_mode": "TEXT", "uid": "TEXT", "updated": "TEXT"},
              "styles": {"journal": "TEXT", "details": "TEXT"}}

JSON_COLS = {"journals", "fields", "authors", "pdf_urls", "extraction", "refs", "related", "citing",
             "sources", "paper_ids", "plan", "warnings", "profile"}


def backup(keep=7):
    """One safety copy of the database per day in data/backups (the last `keep` days are kept), so a
    disk problem or a bad sync can't take the whole paper list with it."""
    from datetime import date
    try:
        folder = DATA / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"papers-{date.today():%Y-%m-%d}.db"
        if DB_PATH.exists() and not dest.exists():
            src, out = sqlite3.connect(DB_PATH, timeout=30), sqlite3.connect(dest)
            with out:
                src.backup(out)                              # consistent copy, safe while the app is running
            out.close(); src.close()
            for old in sorted(folder.glob("papers-*.db"))[:-keep]:
                old.unlink()
        return dest
    except Exception as e:
        print(f"backup skipped: {e}")
        return None


def connect():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


with connect() as _c:
    _c.executescript(SCHEMA)
    for _t, _cols in MIGRATIONS.items():
        _have = {r[1] for r in _c.execute(f"PRAGMA table_info({_t})")}
        for _name, _type in _cols.items():
            if _name not in _have:
                _c.execute(f"ALTER TABLE {_t} ADD COLUMN {_name} {_type}")
    import uuid as _uuid                                     # every watch gets a stable id for syncing
    for (_wid,) in _c.execute("SELECT id FROM watches WHERE uid IS NULL OR uid=''").fetchall():
        _c.execute("UPDATE watches SET uid=? WHERE id=?", (_uuid.uuid4().hex, _wid))


def now():
    return datetime.now().isoformat(timespec="seconds")


def stamp():
    """Change time for syncing — microseconds, so changes made within one second still order correctly."""
    return datetime.now().isoformat(timespec="microseconds")


def _decode(row):
    d = dict(row)
    for k in JSON_COLS & d.keys():
        if isinstance(d[k], str) and d[k]:
            try:
                d[k] = json.loads(d[k])
            except json.JSONDecodeError:
                pass
    return d


def _encode(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v


def query(sql, args=()):
    with connect() as c:
        return [_decode(r) for r in c.execute(sql, args).fetchall()]


def one(sql, args=()):
    r = query(sql, args)
    return r[0] if r else None


def execute(sql, args=()):
    with connect() as c:
        cur = c.execute(sql, [_encode(a) for a in args])
        return cur.lastrowid


STAMPED = ("papers", "watches")      # rows carry an 'updated' time so two computers can merge changes


def update(table, row_id, **fields):
    if not fields:
        return
    if table in STAMPED and "updated" not in fields:
        fields["updated"] = stamp()
    cols = ", ".join(f"{k}=?" for k in fields)
    execute(f"UPDATE {table} SET {cols} WHERE id=?", [*fields.values(), row_id])


def insert(table, **fields):
    if table in STAMPED:
        fields.setdefault("updated", stamp())
    if table == "watches":
        import uuid
        fields.setdefault("uid", uuid.uuid4().hex)
    cols = ", ".join(fields)
    marks = ", ".join("?" * len(fields))
    with connect() as c:
        cur = c.execute(f"INSERT OR IGNORE INTO {table}({cols}) VALUES({marks})",
                        [_encode(v) for v in fields.values()])
        return cur.lastrowid if cur.rowcount == 1 else None      # None = already existed


# ------------------------------------------------------------------ settings
DEFAULT_SETTINGS = {
    "email": "",                       # Crossref / Unpaywall polite pool
    "role": "all",                     # all | downloader (institute: no AI) | reader (home: AI, no downloads)
    "backend": "ollama",               # ollama (free, local: the default) | anthropic | openai (any OpenAI-compatible server)
    "ollama_url": "http://localhost:11434",
    "ollama_model": "",                # reading + writing, e.g. qwen2.5:14b
    "ollama_screen_model": "",         # quick relevance screening (blank = same model)
    "ollama_write_model": "",          # writing studio, reports, style learning (blank = reading model)
    "write_model": "",                 # same, for Claude / OpenAI-compatible (blank = reading model)
    "ollama_ctx": 32768,               # context window in tokens — long enough for a full paper
    "sync_folder": "",                 # shared folder (USB drive, Google Drive, OneDrive…) for two computers
    "auto_sync": 1,                    # sync on start-up, after every check and every 30 minutes
    "auto_process": 1,                 # reader: read newly synced papers automatically
    "anthropic_api_key": "",
    "model": "claude-sonnet-5-5",      # reading + summarising
    "screen_model": "claude-haiku-5-5",
    "base_url": "",                    # for backend=openai
    "openai_api_key": "",
    "elsevier_api_key": "",            # dev.elsevier.com — needed for ScienceDirect PDFs
    "wiley_tdm_token": "",             # Wiley text-and-data-mining token
    "max_chars": 120000,
    "library_folder": "",              # where renamed PDFs are kept (default: data/library)
    "library_subfolders": 1,           # one sub-folder per watch
    "watch_downloads": 1,              # pick up PDFs for missing papers from the browser's Downloads folder
    "downloads_folder": "",            # blank = the user's Downloads folder
    "writing_vision": "",              # how the author wants their paper written (writing studio)
    "phone_access": 0,                 # let a phone connect on port 5056 (needs the PIN)
    "phone_pin_hash": "", "phone_pin_salt": "", "phone_epoch": "", "phone_secret": "",
    "weight_recency": 30,              # % weight of recency in search ranking
    "weight_q1": 20,                   # % weight of journal quartile in search ranking
    "download_delay": 3,               # seconds between publisher requests
    "dl_gap": 20, "dl_batch": 10, "dl_rest": 5,          # download guard (governor.py): spacing and batches
    "dl_per_publisher": 80, "dl_per_day": 250, "dl_cooldown": 6,
    "window_mode": "auto",
    "dl_source": "ai",                 # institute computer: download the AI computer's choices ("ai") or search itself ("keywords")
    "reader_finds": 1,                 # AI computer: also look for new papers and choose them with the AI             # desktop window: auto (own window) | app (Edge/Chrome app window)
}


def get_settings():
    s = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.exists():
        s.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
    return s


def save_settings(new: dict):
    s = get_settings()
    for k, v in new.items():
        if k not in DEFAULT_SETTINGS or v == "••••":       # masked secrets left unchanged
            continue
        if isinstance(DEFAULT_SETTINGS[k], int):
            try:
                s[k] = int(float(v))
            except (TypeError, ValueError):
                pass
        else:
            s[k] = str(v or "").strip()
    SETTINGS_PATH.write_text(json.dumps(s, indent=2), encoding="utf-8")
    return s
