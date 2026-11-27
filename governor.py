"""Download guard: keeps bulk downloading slow and spread out, so a journal never sees a burst from the institute.

Every PDF download in Paper Watch (scheduled checks, Check now, download lists, "Add, download & read" from
search or the citation map) asks this guard first. It

  * spaces downloads from the same publisher (a minimum gap, plus a random extra so it doesn't look robotic),
  * works in batches: after a batch it rests for a few minutes,
  * caps how many papers are taken per publisher per day, and in total per day,
  * watches the publishers' answers: "too many requests" or a captcha/robot page means slow down, so that
    publisher is left alone for a few hours (the rest carry on),
  * keeps a log of today's downloads, shown in Settings.

Papers that are held back are not lost: they stay waiting and are downloaded at the next check (or tomorrow).
"""
from __future__ import annotations

import json
import random
import threading
import time
from datetime import date, datetime

import db

LOG = db.DATA / "download_guard.json"
_LOCK = threading.Lock()

DEFAULTS = {"dl_gap": 20,            # seconds between two papers from the same publisher (+ up to 50 % random)
            "dl_batch": 10,          # papers per batch …
            "dl_rest": 5,            # … then rest this many minutes
            "dl_per_publisher": 80,  # papers per publisher per day
            "dl_per_day": 250,       # papers per day in total
            "dl_cooldown": 6}        # hours to leave a publisher alone after it pushes back

PUBLISHERS = {"10.1016/": "Elsevier", "10.1063/": "AIP Publishing", "10.1017/": "Cambridge University Press",
              "10.1007/": "Springer Nature", "10.1038/": "Springer Nature", "10.1186/": "Springer Nature",
              "10.1002/": "Wiley", "10.1111/": "Wiley", "10.1103/": "American Physical Society",
              "10.1021/": "ACS Publications", "10.1080/": "Taylor & Francis", "10.1115/": "ASME",
              "10.2514/": "AIAA", "10.1088/": "IOP Publishing", "10.1039/": "Royal Society of Chemistry",
              "10.1109/": "IEEE", "10.1177/": "SAGE", "10.1093/": "Oxford University Press", "10.1098/": "Royal Society",
              "10.3390/": "MDPI", "10.1515/": "De Gruyter", "10.1142/": "World Scientific", "10.1137/": "SIAM",
              "10.1364/": "Optica", "10.1155/": "Hindawi", "10.1061/": "ASCE", "10.1149/": "Electrochemical Society"}


class Held(Exception):
    """This paper must wait (daily limit, or the publisher is cooling down). It is tried again later."""


def publisher(doi):
    doi = (doi or "").lower()
    for k, v in PUBLISHERS.items():
        if doi.startswith(k):
            return v
    return doi.split("/")[0] if "/" in doi else "other"


def settings():
    s = db.get_settings()
    out = {}
    for k, v in DEFAULTS.items():
        try:
            out[k] = max(0, float(s.get(k, v)))
        except (TypeError, ValueError):
            out[k] = v
    return out


# ------------------------------------------------------------------ state (today's counts survive a restart)
_state = {"day": "", "count": {}, "total": 0, "cooldown": {}, "warn": {}, "last": {}, "batch": 0, "events": []}


def _load():
    if _state["day"]:
        return
    try:
        _state.update(json.loads(LOG.read_text(encoding="utf-8")))
    except Exception:
        pass
    _state.setdefault("events", [])


def _save():
    try:
        LOG.write_text(json.dumps(_state, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


def _roll():
    """A new day: daily counts start again (cool-downs keep their own end time)."""
    today = date.today().isoformat()
    if _state["day"] != today:
        _state.update(day=today, count={}, total=0, batch=0, warn={})
        _state["events"] = [e for e in _state["events"] if e.get("t", "")[:10] == today][-50:]


def _event(text):
    _state["events"].append({"t": datetime.now().isoformat(timespec="seconds"), "msg": text})
    _state["events"] = _state["events"][-50:]


# ------------------------------------------------------------------ the gate
def _wait(seconds, log, tick, why):
    """Sleep in small steps, so Pause and Stop still work while resting."""
    end = time.time() + seconds
    if seconds >= 60 and log:
        log(why)
    while True:
        left = end - time.time()
        if left <= 0:
            return
        if tick:
            tick()
        time.sleep(min(1.0, left))


def before(doi, log=None, tick=None, progress=None):
    """Call right before downloading one paper. Waits as needed; raises Held if it must wait for a later run."""
    cfg = settings()
    pub = publisher(doi)
    with _LOCK:
        _load()
        _roll()
        until = _state["cooldown"].get(pub, 0)
        if until > time.time():
            raise Held(f"{pub} asked us to slow down; downloads from it resume after "
                       f"{datetime.fromtimestamp(until).strftime('%d %b %H:%M')}")
        if cfg["dl_per_day"] and _state["total"] >= cfg["dl_per_day"]:
            raise Held(f"today's limit of {cfg['dl_per_day']:g} downloads is reached; the rest continue tomorrow")
        if cfg["dl_per_publisher"] and _state["count"].get(pub, 0) >= cfg["dl_per_publisher"]:
            raise Held(f"today's limit of {cfg['dl_per_publisher']:g} papers from {pub} is reached; the rest continue tomorrow")
        rest = cfg["dl_batch"] and _state["batch"] >= cfg["dl_batch"]
        if rest:
            _state["batch"] = 0
        gap = cfg["dl_gap"] * (1 + 0.5 * random.random())
        wait_gap = max(0.0, _state["last"].get(pub, 0) + gap - time.time())
    if rest and cfg["dl_rest"]:
        mins = cfg["dl_rest"] * (1 + 0.3 * random.random())
        if progress:
            progress(f"Resting {mins:.0f} min after {cfg['dl_batch']:g} downloads (keeps the journals happy)")
        _wait(mins * 60, log, tick, f"Resting {mins:.0f} min after a batch of {cfg['dl_batch']:g} downloads, "
                                    "so the journals don't see a burst from the institute")
    if wait_gap > 0:
        _wait(wait_gap, log, tick, f"Waiting {wait_gap:.0f} s before the next {pub} download")
    with _LOCK:                      # reserve the slot now, so two checks running at once still keep the gap
        _state["last"][pub] = time.time()


def after(doi, got, signal=""):
    """Call after the attempt. signal: '' | 'slow-down' (HTTP 429) | 'robot' (captcha / unusual-traffic page)."""
    cfg = settings()
    pub = publisher(doi)
    with _LOCK:
        _load()
        _roll()
        _state["last"][pub] = time.time()
        _state["batch"] += 1
        if got:
            _state["count"][pub] = _state["count"].get(pub, 0) + 1
            _state["total"] += 1
            _state["warn"][pub] = 0
        if signal:
            n = _state["warn"].get(pub, 0) + 1
            _state["warn"][pub] = n
            if signal == "slow-down" or n >= 2:
                _state["cooldown"][pub] = time.time() + cfg["dl_cooldown"] * 3600
                _state["warn"][pub] = 0
                _event(f"{pub} pushed back ({'too many requests' if signal == 'slow-down' else 'robot check'}); "
                       f"left alone for {cfg['dl_cooldown']:g} h")
                _save()
                return f"{pub} asked us to slow down, so Paper Watch leaves it alone for {cfg['dl_cooldown']:g} hours"
        _save()
    return ""


def resume(pub=None):
    """Lift a cool-down by hand (Settings → Safe downloading → Resume)."""
    with _LOCK:
        _load()
        if pub:
            _state["cooldown"].pop(pub, None)
        else:
            _state["cooldown"] = {}
        _event(f"cool-down lifted by you{' for ' + pub if pub else ''}")
        _save()


def status():
    cfg = settings()
    with _LOCK:
        _load()
        _roll()
        now = time.time()
        cool = {p: datetime.fromtimestamp(t).strftime("%d %b %H:%M") for p, t in _state["cooldown"].items() if t > now}
        return {"settings": cfg, "today": _state["total"], "by_publisher": dict(sorted(_state["count"].items(), key=lambda x: -x[1])),
                "cooling": cool, "events": _state["events"][-8:]}


def plan(n):
    """A plain estimate for a bulk download of n papers (shown before it starts)."""
    cfg = settings()
    n = int(n)
    if n <= 0:
        return ""
    gap = cfg["dl_gap"] * 1.25 + 15                  # average gap + the download itself
    batches = max(0, (n - 1) // int(cfg["dl_batch"] or n))
    secs = n * gap + batches * cfg["dl_rest"] * 1.15 * 60
    hrs = secs / 3600
    took = "about %d min" % max(1, round(secs / 60)) if hrs < 1.5 else "about %.1f hours" % hrs
    msg = (f"{n} papers are downloaded one at a time, in batches of {cfg['dl_batch']:g} with a {cfg['dl_rest']:g}-minute rest "
           f"in between: {took} if they come from one publisher (less when they are spread over several).")
    with _LOCK:
        _load()
        _roll()
        left = cfg["dl_per_day"] - _state["total"] if cfg["dl_per_day"] else None
    if left is not None and n > left:
        msg += f" Today's limit allows {max(0, int(left))} more; the rest continue tomorrow by themselves."
    return msg
