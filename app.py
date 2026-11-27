#!/usr/bin/env python3
"""Paper Watch — local web dashboard + scheduler.

    python app.py                 # open http://localhost:5055
    python app.py --host 0.0.0.0  # let others on the lab network open it (no login!)
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
from datetime import date, timedelta
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from flask import Flask, Response, abort, jsonify, request, send_file

import db
import library
import quartiles
import search
import tools
import watcher

import paths
HERE = paths.RES                                   # static/ lives here (inside PaperWatch.exe too)
APP_VERSION = "1.3.0"                 # major.minor.fix
app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
app.json.sort_keys = False      # keep extracted details in the order the user listed them
app.register_blueprint(tools.bp)  # reports, citation map, writing studio
def _local_tz():
    """Local timezone; tolerates legacy names like Asia/Calcutta that tzlocal rejects."""
    import os
    from zoneinfo import ZoneInfo
    try:
        from tzlocal import get_localzone
        return get_localzone()
    except Exception:
        name = os.getenv("TZ", "").lstrip(":")
        alias = {"Asia/Calcutta": "Asia/Kolkata", "Asia/Katmandu": "Asia/Kathmandu"}
        try:
            return ZoneInfo(alias.get(name, name))
        except Exception:
            return ZoneInfo("Asia/Kolkata")


sched = BackgroundScheduler(timezone=_local_tz(), job_defaults={"coalesce": True, "misfire_grace_time": 6 * 3600})
SECRETS = ("anthropic_api_key", "openai_api_key", "elsevier_api_key", "wiley_tdm_token")
WATCH_FIELDS = ("name", "journals", "keywords", "request", "fields", "freq", "at_time",
                "weekday", "min_score", "lookback_days", "active", "year_from", "year_to")


# ------------------------------------------------------------------ scheduling
def schedule(w):
    jid = f"watch-{w['id']}"
    if sched.get_job(jid):
        sched.remove_job(jid)
    if not w["active"] or w["freq"] == "manual" or db.get_settings().get("role") == "reader":
        return                                         # the home (AI) computer never contacts journals
    hh, mm = (w["at_time"] or "07:00").split(":")
    trig = CronTrigger(hour=int(hh), minute=int(mm), timezone=sched.timezone,
                       day_of_week=str(w["weekday"]) if w["freq"] == "weekly" else "*")
    sched.add_job(watcher.run_watch, trig, args=[w["id"]], id=jid, replace_existing=True)


def catch_up():
    """Run watches that missed their slot while the computer was off."""
    if db.get_settings().get("role") == "reader":
        return
    for w in db.query("SELECT * FROM watches WHERE active=1 AND freq!='manual'"):
        gap = 7 if w["freq"] == "weekly" else 1
        if not w["last_checked"] or date.fromisoformat(w["last_checked"]) <= date.today() - timedelta(days=gap):
            watcher.run_in_background(w["id"])


def next_run(wid):
    j = sched.get_job(f"watch-{wid}")
    return j.next_run_time.isoformat(timespec="minutes") if j and j.next_run_time else None


# ------------------------------------------------------------------ pages
@app.get("/")
def index():
    html = (HERE / "static" / "index.html").read_text(encoding="utf-8").replace("__VERSION__", APP_VERSION)
    return Response(html, mimetype="text/html")


# ------------------------------------------------------------------ phone access (see phone.py)
import phone                                                     # noqa: E402
from datetime import timedelta                                   # noqa: E402
app.secret_key = phone.secret_key()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_NAME="pw_phone",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=365))
PC_ONLY = ("/api/phone/pin", "/api/phone/enable", "/api/phone/status", "/api/phone/signout", "/api/phone/qr",
           "/api/phone/firewall")


@app.before_request
def phone_guard():
    if request.path in PC_ONLY and not phone.is_local():
        return jsonify(error="Only on the PC itself"), 404
    return phone.guard()


@app.get("/phone")
def phone_page():
    return send_file(HERE / "static" / "phone_login.html", mimetype="text/html", max_age=0)


@app.get("/sw.js")
def service_worker():                      # lets Android install Paper Watch as an app (over HTTPS)
    return Response("self.addEventListener('fetch', () => {});", mimetype="text/javascript",
                    headers={"Cache-Control": "no-cache"})


@app.post("/api/phone/login")
def phone_login():
    return phone.login()


@app.get("/ping")
def phone_ping():
    """A tiny test page: if the phone shows this, the network and firewall are fine."""
    return ("<!doctype html><meta name=viewport content='width=device-width'><body style='font:18px sans-serif;padding:24px'>"
            "<h2 style='color:#1d6b63'>&#10003; Paper Watch is reachable</h2><p>The phone can reach the PC. "
            "<a href='/phone'>Open Paper Watch</a></p>")


@app.get("/api/phone/firewall")
def phone_firewall():
    return jsonify(phone.firewall() or {})


@app.post("/api/phone/firewall")
def phone_firewall_allow():
    ok, msg = phone.allow_firewall()
    return jsonify(ok=ok, msg=msg)


@app.get("/api/phone/me")
def phone_me():
    return jsonify(remote=not phone.is_local())


@app.get("/api/phone/status")
def phone_status():
    addrs, ts = phone.addresses()
    return jsonify(**phone.status(), addresses=addrs, tailscale_installed=ts)


@app.post("/api/phone/pin")
def phone_pin():
    try:
        phone.set_pin((request.json or {}).get("pin"))
    except ValueError as e:
        return jsonify(ok=False, msg=str(e)), 400
    return jsonify(ok=True, **phone.status())


@app.post("/api/phone/enable")
def phone_enable():
    on = bool((request.json or {}).get("on"))
    if on and not db.get_settings().get("phone_pin_hash"):
        return jsonify(ok=False, msg="Set a PIN first."), 400
    db.save_settings({"phone_access": 1 if on else 0})
    st = phone.start(app) if on else phone.stop()
    return jsonify(ok=not st["error"], msg=st["error"], **st)


@app.post("/api/phone/signout")
def phone_signout():
    phone.sign_out_all()
    return jsonify(ok=True)


@app.get("/api/phone/qr")
def phone_qr():
    return Response(phone.qr_svg(request.args.get("u", "")), mimetype="image/svg+xml")


@app.get("/api/version")
def version():
    return jsonify(version=APP_VERSION)


@app.after_request
def no_stale_pages(resp):
    """Browsers must re-check the app's own page files, so an update is never mixed with old cached code."""
    if request.path == "/" or request.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


# ------------------------------------------------------------------ watches
def watch_payload(w):
    c = db.one("SELECT COUNT(*) n, SUM(is_read=0) unread FROM papers WHERE watch_id=? AND status!='filtered'",
               (w["id"],))
    return {**w, "count": c["n"] or 0, "unread": c["unread"] or 0, "next_run": next_run(w["id"]),
            "running": watcher.is_running(w["id"]), "progress": watcher.PROGRESS.get(w["id"]),
            "state": watcher.run_state(w["id"])}


@app.get("/api/watches")
def list_watches():
    return jsonify([watch_payload(w) for w in db.query("SELECT * FROM watches ORDER BY id")])


def clean_watch(d):
    out = {k: d[k] for k in WATCH_FIELDS if k in d}
    if isinstance(out.get("fields"), str):
        out["fields"] = [f.strip() for f in out["fields"].split(",") if f.strip()]
    for k in ("year_from", "year_to"):                    # typed years; blank = no limit
        if k in out:
            try:
                out[k] = int(out[k]) if str(out[k]).strip() else None
            except ValueError:
                out[k] = None
    if "at_time" in out and not re.fullmatch(r"\d{1,2}:\d{2}", out["at_time"] or ""):
        out["at_time"] = "07:00"
    return out


@app.post("/api/watches")
def create_watch():
    d = clean_watch(request.json or {})
    if not d.get("name"):
        abort(400, "name required")
    wid = db.insert("watches", created=db.now(), **d)
    w = db.one("SELECT * FROM watches WHERE id=?", (wid,))
    schedule(w)
    return jsonify(watch_payload(w))


@app.put("/api/watches/<int:wid>")
def edit_watch(wid):
    db.update("watches", wid, **clean_watch(request.json or {}))
    w = db.one("SELECT * FROM watches WHERE id=?", (wid,))
    schedule(w)
    return jsonify(watch_payload(w))


@app.delete("/api/watches/<int:wid>")
def delete_watch(wid):
    w = db.one("SELECT uid FROM watches WHERE id=?", (wid,))
    if w:
        import sync
        sync.note_deleted_watch(w["uid"])              # so the other computer deletes it too
    if sched.get_job(f"watch-{wid}"):
        sched.remove_job(f"watch-{wid}")
    db.execute("DELETE FROM papers WHERE watch_id=?", (wid,))
    db.execute("DELETE FROM runs WHERE watch_id=?", (wid,))
    db.execute("DELETE FROM watches WHERE id=?", (wid,))
    return jsonify(ok=True)


@app.post("/api/watches/<int:wid>/run")
def run_now(wid):
    if watcher.is_running(wid):
        return jsonify(ok=False, msg="already running")
    watcher.run_in_background(wid, resummarize=bool((request.json or {}).get("resummarize")))
    return jsonify(ok=True)


@app.post("/api/watches/<int:wid>/control")
def run_control(wid):
    """Pause, resume or stop a running check."""
    action = (request.json or {}).get("action")
    if action not in ("pause", "resume", "stop"):
        return jsonify(ok=False, msg="unknown action"), 400
    st = watcher.control(wid, action)
    return jsonify(ok=st is not None, state=st, msg=None if st else "not running")


@app.get("/api/watches/<int:wid>/runs")
def runs(wid):
    return jsonify(db.query("SELECT * FROM runs WHERE watch_id=? ORDER BY id DESC LIMIT 20", (wid,)))


# ------------------------------------------------------------------ papers
def _watch_issn(p):
    """ISSN for papers stored before ISSNs were recorded: the watch's matching journal."""
    w = db.one("SELECT journals FROM watches WHERE id=?", (p["watch_id"],))
    js = (w or {}).get("journals") or []
    if len(js) == 1:
        return js[0].get("issn")
    norm = lambda t: re.sub(r"[^a-z]", "", (t or "").lower())
    for j in js:
        a, b = norm(j.get("name")), norm(p.get("journal"))
        if a and b and (a == b or a.startswith(b) or b.startswith(a)):
            return j.get("issn")
    words = lambda t: [x[:3] for x in re.findall(r"[a-z]+", (t or "").lower()) if x not in ("of", "the", "and", "j")]
    for j in js:                                       # abbreviations: "Int. J. Multiphase Flow"
        if words(p.get("journal")) and all(w in words(j.get("name")) for w in words(p.get("journal"))):
            return j.get("issn")
    return None


@app.get("/api/papers")
def papers():
    sql, args = "SELECT * FROM papers WHERE 1=1", []
    if (request.args.get("watch") or "").isdigit():      # anything else (missing, "all") = every watch
        sql += " AND watch_id=?"
        args.append(int(request.args["watch"]))
    f = request.args.get("filter", "all")
    sql += {"unread": " AND is_read=0 AND status!='filtered'", "starred": " AND starred=1",
            "nopdf": " AND status IN ('no_pdf','summarized_abstract')", "filtered": " AND status='filtered'"
            }.get(f, " AND status!='filtered'")
    if q := request.args.get("q", "").strip():
        sql += " AND (title LIKE ? OR abstract LIKE ? OR extraction LIKE ? OR authors LIKE ?)"
        args += [f"%{q}%"] * 4
    sql += " ORDER BY COALESCE(pub_date,'') DESC, id DESC LIMIT 500"
    rows = db.query(sql, args)
    for r in rows:
        found = library.locate(r["pdf_path"])
        if found and str(found) != r["pdf_path"]:          # data folder was moved: repair the stored path
            db.update("papers", r["id"], pdf_path=str(found))
            r["pdf_path"] = str(found)
        r["has_pdf"] = bool(found)
        r["pdf_name"] = Path(r["pdf_path"]).name if r["has_pdf"] else ""
        r["quartile"] = quartiles.quartile(r.get("issn") or _watch_issn(r), r.get("journal"))
    if request.args.get("sort") == "best" and rows:    # relevance + recency + journal quartile
        s = db.get_settings()
        years = [int(r["pub_date"][:4]) for r in rows if (r["pub_date"] or "")[:4].isdigit()]
        items = []
        for r in rows:
            e = r["extraction"] or {}
            rel = (e.get("research_relevance") or {}).get("score") or r["score"] or e.get("relevance") or 5
            items.append({**r, "rel": float(rel), "year": int(r["pub_date"][:4]) if (r["pub_date"] or "")[:4].isdigit() else None})
        rows = search.rank(items, s["weight_recency"], s["weight_q1"], min(years or [2000]), max(years or [2000]))
        r.pop("pdf_path", None)
        r.pop("pdf_urls", None)
    return jsonify(rows)


@app.patch("/api/papers/<int:pid>")
def patch_paper(pid):
    d = request.json or {}
    db.update("papers", pid, **{k: int(bool(d[k])) for k in ("is_read", "starred") if k in d})
    return jsonify(ok=True)


@app.post("/api/papers/mark_read")
def mark_all_read():
    wid = (request.json or {}).get("watch")
    db.execute("UPDATE papers SET is_read=1, updated=? WHERE is_read=0 AND watch_id=?" if wid
               else "UPDATE papers SET is_read=1, updated=? WHERE is_read=0", (db.stamp(), wid) if wid else (db.stamp(),))
    return jsonify(ok=True)


@app.get("/pdf/<int:pid>")
def pdf(pid):
    p = db.one("SELECT pdf_path, doi FROM papers WHERE id=?", (pid,))
    f = library.locate(p["pdf_path"]) if p else None
    if not f:
        abort(404)
    return send_file(f, mimetype="application/pdf", download_name=f.name)


@app.post("/api/papers/<int:pid>/upload")
def upload(pid):
    """Attach a PDF you downloaded yourself, then re-summarise from the full text."""
    p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
    f = request.files.get("file")
    if not p or not f:
        abort(400)
    data = f.read()
    if data[:5] != b"%PDF-":
        abort(400, "not a PDF")
    dest = db.DATA / "pdfs" / f"upload_{pid}.pdf"
    dest.write_bytes(data)
    db.update("papers", pid, pdf_path=str(dest), status="pdf", note="uploaded")
    p["pdf_path"] = str(dest)
    library.file_pdf(p, db.one("SELECT * FROM watches WHERE id=?", (p["watch_id"],)))
    try:
        library.write_missing_list()
    except Exception:
        pass
    _resummarize_async(pid)
    return jsonify(ok=True)


def _resummarize_async(pid):
    import threading

    def job():
        p = db.one("SELECT * FROM papers WHERE id=?", (pid,))
        w = db.one("SELECT * FROM watches WHERE id=?", (p["watch_id"],))
        s = db.get_settings()
        big, _ = watcher.make_llms(s)
        watcher.process_paper(p, w, s, big, lambda m: print(m), force=True)
    threading.Thread(target=job, daemon=True).start()


@app.post("/api/papers/<int:pid>/resummarize")
def resummarize(pid):
    _resummarize_async(pid)
    return jsonify(ok=True)


@app.get("/api/export.csv")
def export_csv():
    wid = request.args.get("watch")
    w = db.one("SELECT * FROM watches WHERE id=?", (wid,)) if wid else None
    rows = db.query("SELECT * FROM papers WHERE status!='filtered'" + (" AND watch_id=?" if wid else "")
                    + " ORDER BY pub_date DESC", (int(wid),) if wid else ())
    fields = (w or {}).get("fields") or sorted({k for r in rows for k in ((r["extraction"] or {}).get("fields") or {})})
    buf = io.StringIO()
    cols = ["title", "authors", "journal", "pub_date", "doi", "score", "text_source"] + fields + \
           ["summary", "key_findings", "methods", "limitations"]
    wr = csv.DictWriter(buf, fieldnames=cols)
    wr.writeheader()
    for r in rows:
        e = r["extraction"] or {}
        row = {"title": r["title"], "authors": "; ".join(r["authors"] or []), "journal": r["journal"],
               "pub_date": r["pub_date"], "doi": r["doi"], "score": r["score"],
               "text_source": e.get("_text_source"), "summary": e.get("summary"),
               "key_findings": " | ".join(map(str, e.get("key_findings") or [])),
               "methods": e.get("methods"), "limitations": e.get("limitations")}
        for f in fields:
            v = (e.get("fields") or {}).get(f)
            row[f] = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
        wr.writerow(row)
    name = re.sub(r"[^A-Za-z0-9]+", "_", (w or {}).get("name", "papers"))
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}.csv"})


# ------------------------------------------------------------------ journals + settings
@app.get("/api/journals/search")
def journal_search():
    return jsonify(watcher.search_journals(request.args.get("q", ""), db.get_settings()["email"]))


@app.get("/api/settings")
def get_settings():
    import paths
    s = db.get_settings()
    out = {k: ("••••" if k in SECRETS and v else v) for k, v in s.items()
           if not k.startswith("phone_") or k == "phone_access"}          # never send the PIN hash or keys
    out["_library_default"] = str(paths.default_library())          # shown as the folder box's placeholder
    return jsonify(out)


@app.put("/api/settings")
def put_settings():
    db.save_settings({k: v for k, v in (request.json or {}).items() if not k.startswith("phone_")})  # see /api/phone/*
    return get_settings()


@app.get("/api/status")
def status():
    return jsonify(running={wid: msg for wid, msg in watcher.PROGRESS.items()},
                   states={wid: watcher.run_state(wid) for wid in list(watcher.PROGRESS)},
                   jobs=[{"id": j.id, "next": j.next_run_time.isoformat(timespec="minutes")}
                         for j in sched.get_jobs() if j.next_run_time])


# ------------------------------------------------------------------ main
def start_background(catch_up_missed=True):
    """Scheduler, PDF filing and missed checks — shared by the browser launcher and the desktop app."""
    import threading
    db.backup()                                            # a dated safety copy of the paper list
    sched.add_job(db.backup, "interval", hours=6, id="backup", replace_existing=True)
    for w in db.query("SELECT * FROM watches"):
        schedule(w)
    if not sched.running:
        sched.start()
    threading.Thread(target=library.organise_all, daemon=True).start()   # readable names for older PDFs
    if catch_up_missed:
        catch_up()
    # two-computer sync: at start-up and every 30 minutes (does nothing until a sync folder is set)
    sched.add_job(auto_sync, "interval", minutes=30, id="auto-sync", replace_existing=True)
    threading.Thread(target=auto_sync, daemon=True).start()
    # PDFs the user downloads in the browser for papers that are still missing theirs
    phone.start(app)                                       # the phone door, when switched on in Settings
    sched.add_job(check_downloads, "interval", minutes=1, id="downloads", replace_existing=True,
                  max_instances=1, coalesce=True)
    # institute computer: download what the AI computer chose (hourly; the download guard keeps it slow)
    sched.add_job(download_requests, "interval", minutes=60, id="requests", replace_existing=True,
                  max_instances=1, coalesce=True)


def download_requests(log=print):
    s = db.get_settings()
    if s.get("role") != "downloader" or s.get("dl_source", "ai") != "ai":
        return None
    import dlist
    try:
        return dlist.process_requests(log)
    except Exception as e:
        print(f"download requests skipped: {e}")
        return None


_DL_BUSY = False


def check_downloads():
    """Every minute: move PDFs for missing papers out of the Downloads folder and read them."""
    global _DL_BUSY
    if _DL_BUSY:
        return
    _DL_BUSY = True
    try:
        s = db.get_settings()
        if not s.get("watch_downloads"):
            return
        if library.process_downloads(lambda m: print(m))["attached"]:
            library.write_missing_list()
            if s.get("role") != "downloader":
                import watcher
                watcher.process_pending(lambda m: None)
    except Exception as e:
        print(f"downloads check skipped: {e}")
    finally:
        _DL_BUSY = False


def auto_sync():
    s = db.get_settings()
    try:                                                   # PDFs saved by hand in the inbox + the to-download list
        if library.process_inbox(lambda m: print(m))["attached"] and s.get("role") != "downloader":
            import watcher
            watcher.process_pending(lambda m: None)
        library.write_missing_list()
    except Exception as e:
        print(f"inbox check skipped: {e}")
    if not (s.get("sync_folder") and s.get("auto_sync")):
        return
    try:
        import sync
        sync.sync_and_process(lambda m: None)
    except Exception as e:
        print(f"auto-sync skipped: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5055)
    ap.add_argument("--no-catch-up", action="store_true")
    a = ap.parse_args()
    import socket                                      # refuse to start a second copy on the same port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if probe.connect_ex(("127.0.0.1" if a.host in ("127.0.0.1", "0.0.0.0") else a.host, a.port)) == 0:
            print(f"\n  Paper Watch (or another program) is already running on port {a.port}.\n"
                  f"  Close the other Paper Watch window first, then start this one again.\n")
            raise SystemExit(1)
    start_background(catch_up_missed=not a.no_catch_up)
    print(f"\n  Paper Watch running → http://{'localhost' if a.host == '127.0.0.1' else a.host}:{a.port}\n"
          f"  Data folder: {db.DATA}\n  Keep this window open for scheduled checks.\n")
    app.run(host=a.host, port=a.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
