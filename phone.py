"""Phone access: a second door into Paper Watch, for a phone on the same Wi-Fi or on Tailscale.

The PC itself uses 127.0.0.1:5055, which only the PC can reach. Phones use port 5056 on all
networks, and every request there needs the PIN (a sign-in cookie that lasts a year). Settings,
API keys and the papers are never shown before the PIN is entered.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import shutil
import socket
import subprocess
import threading
import time

from flask import jsonify, redirect, request, session

import db

PHONE_PORT = int(os.getenv("PAPER_WATCH_PHONE_PORT", "5056"))
_server = None
_error = ""
_fails: dict = {}                       # ip → (count, first failure time): slows down PIN guessing


# ------------------------------------------------------------------ PIN
def _hash(pin, salt):
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()


def set_pin(pin):
    pin = (pin or "").strip()
    if len(pin) < 6:
        raise ValueError("Use at least 6 characters (digits or letters).")
    salt = secrets.token_hex(16)
    s = db.get_settings()
    s.update(phone_pin_salt=salt, phone_pin_hash=_hash(pin, salt), phone_epoch=secrets.token_hex(8))  # signs out old phones
    db.save_settings(s)


def check_pin(pin):
    s = db.get_settings()
    if not s.get("phone_pin_hash"):
        return False
    return hmac.compare_digest(_hash((pin or "").strip(), s["phone_pin_salt"]), s["phone_pin_hash"])


def sign_out_all():
    s = db.get_settings()
    s["phone_epoch"] = secrets.token_hex(8)
    db.save_settings(s)


def secret_key():
    s = db.get_settings()
    if not s.get("phone_secret"):
        s["phone_secret"] = secrets.token_hex(32)
        db.save_settings(s)
    return s["phone_secret"]


# ------------------------------------------------------------------ who is asking
def via_phone_door():
    return str(request.environ.get("SERVER_PORT")) == str(PHONE_PORT)


def is_local():
    """The PC itself: the main port, from this computer."""
    return not via_phone_door() and request.remote_addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1")


def signed_in():
    s = db.get_settings()
    return bool(s.get("phone_epoch")) and session.get("ph") == s.get("phone_epoch")


OPEN_PATHS = ("/phone", "/api/phone/login", "/sw.js", "/static/", "/ping")


def guard():
    """Flask before_request: everything from outside the PC needs phone access switched on + the PIN."""
    if is_local():
        return None
    p = request.path
    if p.startswith("/api/desktop") or p in ("/api/phone/qr",):   # PC-only actions (quit, open files on the PC …)
        return jsonify(error="Only on the PC itself"), 404
    if p == "/" or p.startswith(OPEN_PATHS):
        if p == "/" and not signed_in():
            return redirect("/phone")
        return None
    if not db.get_settings().get("phone_access"):
        return jsonify(error="Phone access is switched off on the PC"), 403
    if not signed_in():
        return jsonify(error="Enter the PIN first", login="/phone"), 401
    return None


def login():
    ip = request.remote_addr or "?"
    n, t0 = _fails.get(ip, (0, time.time()))
    if time.time() - t0 > 300:
        n, t0 = 0, time.time()
    if n >= 5:
        return jsonify(ok=False, msg="Too many wrong PINs. Wait 5 minutes and try again."), 429
    s = db.get_settings()
    if not s.get("phone_access"):
        return jsonify(ok=False, msg="Phone access is switched off. Turn it on in Settings on the PC."), 403
    if not check_pin((request.json or {}).get("pin")):
        _fails[ip] = (n + 1, t0)
        time.sleep(1)
        return jsonify(ok=False, msg="Wrong PIN."), 401
    _fails.pop(ip, None)
    session.permanent = True
    session["ph"] = s["phone_epoch"]
    return jsonify(ok=True)


# ------------------------------------------------------------------ the phone door (second server)
def start(app):
    """Open port 5056 for phones (when switched on). Safe to call again."""
    global _server, _error
    if _server or not db.get_settings().get("phone_access"):
        return status()
    try:
        from werkzeug.serving import make_server
        _server = make_server("0.0.0.0", PHONE_PORT, app, threaded=True)
        threading.Thread(target=_server.serve_forever, daemon=True).start()
        _error = ""
        print(f"phone access open on port {PHONE_PORT}")
    except OSError as e:
        _server = None
        _error = f"Port {PHONE_PORT} is in use by another program ({e.strerror or e})."
    return status()


def stop():
    global _server
    if _server:
        srv, _server = _server, None
        threading.Thread(target=srv.shutdown, daemon=True).start()
    return status()


# ------------------------------------------------------------------ addresses to type / scan on the phone
def _primary_ip():
    """The address of the network card Windows uses for the internet: almost always the one the phone needs."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))          # no packet is sent; picks the main network card
            return s.getsockname()[0]
    except OSError:
        return None


def _lan_ips():
    """All usable addresses of this PC, the main network card first."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    main = _primary_ip()
    good = lambda i: i and not i.startswith("127.") and not i.startswith("169.254.")
    rest = sorted(i for i in ips if good(i) and i != main)
    return ([main] if good(main) else []) + rest


_TS_NET = ipaddress.ip_network("100.64.0.0/10")


def _tailscale():
    """(ip, https name) of this PC on Tailscale, if Tailscale is installed and signed in."""
    exe = shutil.which("tailscale") or next((p for p in (r"C:\Program Files\Tailscale\tailscale.exe",
                                                        "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
                                             if os.path.exists(p)), None)
    ip = next((i for i in _lan_ips() if ipaddress.ip_address(i) in _TS_NET), None)
    name = None
    if exe:
        try:
            out = subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=4,
                                 creationflags=0x08000000 if os.name == "nt" else 0).stdout
            me = json.loads(out).get("Self") or {}
            name = (me.get("DNSName") or "").rstrip(".") or None
            ip = ip or next((i for i in me.get("TailscaleIPs") or [] if ":" not in i), None)
        except Exception:
            pass
    return ip, name, bool(exe)


def addresses():
    out = []
    ts_ip, ts_name, ts_installed = _tailscale()
    main = _primary_ip()
    for ip in _lan_ips():
        if ts_ip and ip == ts_ip:
            continue
        label = ("Same Wi-Fi / network as this PC" if ip == main else
                 "Another network card on this PC (VPN, WSL or a virtual machine): try only if the first one fails")
        out.append({"kind": "wifi" if ip == main else "other", "label": label, "url": f"http://{ip}:{PHONE_PORT}/"})
    if ts_ip:
        out.append({"kind": "tailscale", "label": "Anywhere, through Tailscale", "url": f"http://{ts_ip}:{PHONE_PORT}/"})
    if ts_name:
        out.append({"kind": "tailscale-https", "label": "Anywhere, as a full-screen app (after 'tailscale serve', see below)",
                    "url": f"https://{ts_name}/"})
    return out, ts_installed


# ------------------------------------------------------------------ Windows Firewall (the usual reason a phone sees nothing)
FW_RULE = "Paper Watch (phone)"
_NOWIN = 0x08000000 if os.name == "nt" else 0


def firewall():
    """Windows only: is our rule there, and is the current network marked Public or Private?"""
    if os.name != "nt":
        return None
    info = {"rule": False, "profiles": []}
    try:
        r = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={FW_RULE}"],
                           capture_output=True, text=True, timeout=6, creationflags=_NOWIN)
        info["rule"] = r.returncode == 0 and FW_RULE in (r.stdout or "")
    except Exception:
        pass
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-NetConnectionProfile | ForEach-Object { $_.Name + '|' + $_.NetworkCategory }"],
                           capture_output=True, text=True, timeout=8, creationflags=_NOWIN)
        info["profiles"] = [dict(zip(("name", "category"), ln.strip().split("|", 1)))
                            for ln in (r.stdout or "").splitlines() if "|" in ln]
    except Exception:
        pass
    return info


def allow_firewall():
    """Adds an inbound rule for the phone port. Windows shows its 'allow changes?' (administrator) prompt."""
    if os.name != "nt":
        return False, "Only needed on Windows."
    args = (f'advfirewall firewall add rule name="{FW_RULE}" dir=in action=allow protocol=TCP '
            f'localport={PHONE_PORT} profile=private,public,domain')
    cmd = f"Start-Process netsh -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '{args}'"
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", cmd], timeout=120, creationflags=_NOWIN)
    except Exception as e:
        return False, f"Could not change the firewall: {e}"
    ok = (firewall() or {}).get("rule")
    return ok, ("Phone access is now allowed through Windows Firewall." if ok else
                "The firewall was not changed (the Windows prompt was declined, or this account is not an administrator).")


def status():
    s = db.get_settings()
    return {"on": bool(s.get("phone_access")), "running": _server is not None, "error": _error,
            "pin_set": bool(s.get("phone_pin_hash")), "port": PHONE_PORT}


def qr_svg(text):
    import segno
    import io
    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="svg", scale=6, border=2, dark="#111", light="#fff", xmldecl=False)
    svg = buf.getvalue().decode("utf-8")
    import re
    m = re.search(r'width="(\d+)" height="(\d+)"', svg)
    if m and "viewBox" not in svg:                     # lets the page scale the code to any size
        svg = svg.replace(m.group(0), f'{m.group(0)} viewBox="0 0 {m.group(1)} {m.group(2)}"', 1)
    return svg
