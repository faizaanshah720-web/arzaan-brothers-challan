#!/usr/bin/env python3
"""Arzaan Brothers Challan cloud sync server backed by Supabase PostgreSQL."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse
from http.cookies import SimpleCookie
import os, json, secrets, hashlib, hmac, threading

import psycopg
from psycopg.types.json import Jsonb

BASE = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORT", os.environ.get("CHALLAN_PORT", "8765")))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USER = os.environ.get("CHALLAN_USER", "").strip()
PASSWORD = os.environ.get("CHALLAN_PASSWORD", "")
SECURE_COOKIE = os.environ.get("CHALLAN_SECURE_COOKIE", "false").lower() in ("1", "true", "yes")
SESSIONS = {}
LOCK = threading.RLock()

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL environment variable is required.")
if not USER or not PASSWORD:
    raise RuntimeError("Set CHALLAN_USER and CHALLAN_PASSWORD environment variables.")

AUTH_SALT = secrets.token_bytes(16)
AUTH_HASH = hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), AUTH_SALT, 240000)

def db():
    return psycopg.connect(DATABASE_URL, connect_timeout=15)

def authenticated(handler):
    cookie = SimpleCookie()
    try:
        cookie.load(handler.headers.get("Cookie", ""))
    except Exception:
        pass
    morsel = cookie.get("challan_session")
    token = morsel.value if morsel else ""
    with LOCK:
        return SESSIONS.get(token)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE), **kwargs)

    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.log_date_time_string(), fmt % args))

    def send_json(self, status, obj, extra=None):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length > 8_000_000:
            raise ValueError("Request too large")
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/index.html")
            self.end_headers()
            return
        if path.endswith("/") or Path(path).name in {"sync-server.py", ".env", "requirements.txt"} or path.endswith((".py", ".sqlite", ".sqlite3", ".db")):
            return self.send_error(404)
        if path == "/api/auth/session":
            user = authenticated(self)
            return self.send_json(200, {"required": True, "authenticated": bool(user), "user": user or None})
        if path == "/api/health":
            try:
                with db() as con:
                    con.execute("SELECT 1")
                return self.send_json(200, {"ok": True, "service": "Arzaan Challan Sync", "database": "connected"})
            except Exception:
                return self.send_json(503, {"ok": False, "database": "unavailable"})
        if path == "/functions/v1/app/api/challans":
            if not authenticated(self):
                return self.send_json(401, {"error": "Login required"})
            try:
                with db() as con:
                    challans = con.execute("SELECT id, no, challan_date, updated_at, deleted, payload FROM public.challans").fetchall()
                    parties = con.execute("SELECT id, updated_at, deleted, payload FROM public.parties").fetchall()
                def cv(r):
                    return {"id": r[0], "no": r[1], "challan_date": r[2] or "", "updated_at": r[3].isoformat(), "deleted": r[4], "payload": r[5] or {}}
                def pv(r):
                    return {"id": r[0], "updated_at": r[1].isoformat(), "deleted": r[2], "payload": r[3] or {}}
                return self.send_json(200, {"items": [cv(r) for r in challans], "parties": [pv(r) for r in parties]})
            except Exception as exc:
                print("Database read failed:", repr(exc))
                return self.send_json(503, {"error": "Database read failed"})
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/auth/login":
            try:
                data = self.body()
                username = str(data.get("username", "")).strip()
                password = str(data.get("password", ""))
                digest = hashlib.pbkdf2_hmac("sha256", password.encode(), AUTH_SALT, 240000)
                if username.casefold() != USER.casefold() or not hmac.compare_digest(digest, AUTH_HASH):
                    return self.send_json(401, {"error": "Invalid username or password"})
                token = secrets.token_urlsafe(32)
                with LOCK:
                    SESSIONS[token] = USER
                cookie = f"challan_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
                if SECURE_COOKIE:
                    cookie += "; Secure"
                return self.send_json(200, {"user": USER}, {"Set-Cookie": cookie})
            except Exception:
                return self.send_json(400, {"error": "Invalid request"})
        if path == "/api/auth/logout":
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except Exception:
                pass
            morsel = cookie.get("challan_session")
            if morsel:
                with LOCK:
                    SESSIONS.pop(morsel.value, None)
            expired = "challan_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"
            if SECURE_COOKIE:
                expired += "; Secure"
            return self.send_json(200, {"ok": True}, {"Set-Cookie": expired})
        return self.send_json(404, {"error": "Not found"})

    def do_PUT(self):
        path = urlparse(self.path).path
        if path not in ("/functions/v1/app/api/challans", "/functions/v1/app/api/parties"):
            return self.send_json(404, {"error": "Not found"})
        if not authenticated(self):
            return self.send_json(401, {"error": "Login required"})
        try:
            data = self.body()
            ident = str(data.get("id", ""))
            stamp = str(data.get("updatedAt", ""))
            if not ident or not stamp:
                return self.send_json(400, {"error": "Missing id or updatedAt"})
            deleted = bool(data.get("deleted"))
            payload = data.get("payload") or {}
            with db() as con:
                if path.endswith("/challans"):
                    con.execute("""
                        INSERT INTO public.challans (id, no, challan_date, updated_at, deleted, payload)
                        VALUES (%s, %s, %s, %s::timestamptz, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                          no = EXCLUDED.no, challan_date = EXCLUDED.challan_date,
                          updated_at = EXCLUDED.updated_at, deleted = EXCLUDED.deleted,
                          payload = EXCLUDED.payload
                        WHERE EXCLUDED.updated_at > public.challans.updated_at
                    """, (ident, str(data.get("no", "")), str(data.get("date", "")), stamp, deleted, Jsonb(payload)))
                else:
                    con.execute("""
                        INSERT INTO public.parties (id, updated_at, deleted, payload)
                        VALUES (%s, %s::timestamptz, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                          updated_at = EXCLUDED.updated_at, deleted = EXCLUDED.deleted,
                          payload = EXCLUDED.payload
                        WHERE EXCLUDED.updated_at > public.parties.updated_at
                    """, (ident, stamp, deleted, Jsonb(payload)))
            return self.send_json(200, {"ok": True, "id": ident})
        except Exception as exc:
            print("Database write failed:", repr(exc))
            return self.send_json(400, {"error": "Could not save record; check data and database connection."})

if __name__ == "__main__":
    print("Arzaan Brothers Challan Sync — Supabase PostgreSQL")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
