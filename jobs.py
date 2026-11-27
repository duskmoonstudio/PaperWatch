"""Tiny background-job tracker so long tasks (LLM, LaTeX, OpenAlex) don't block the web page."""
from __future__ import annotations

import threading
import traceback
import uuid

JOBS: dict[str, dict] = {}


def start(kind: str, fn, *args, **kwargs) -> str:
    """Run fn(progress, *args, **kwargs) in a thread; progress(msg) updates the job's status line."""
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": kind, "status": "running", "msg": "Starting…", "result": None, "error": None}

    def progress(msg):
        JOBS[jid]["msg"] = msg
        print(f"[{kind}] {msg}")

    def run():
        try:
            JOBS[jid]["result"] = fn(progress, *args, **kwargs)
            JOBS[jid].update(status="done", msg="Done")
        except Exception as e:
            traceback.print_exc()
            JOBS[jid].update(status="error", error=str(e), msg=f"Failed: {e}")

    threading.Thread(target=run, daemon=True).start()
    return jid


def get(jid):
    return JOBS.get(jid)


def running(kind=None):
    return [j for j in JOBS.values() if j["status"] == "running" and (kind is None or j["kind"] == kind)]
