"""The Studio on your Mac: serves the editing site at http://127.0.0.1:8765 and saves your edits.

Listens on this computer only (127.0.0.1). Saving needs a custom header that other websites
cannot send without permission, so a web page you visit cannot change your data.
After each save it builds drafts and sends approved posts in the background, as the cloud
version's Actions did.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import writer
from .common import DATA_DIR, IMAGES_DIR, ROOT, load_library, load_settings, locked, save_library

SITE = ROOT / "site"
STATIC = {"/": SITE / "index.html", "/index.html": SITE / "index.html", "/app.js": SITE / "app.js",
          "/style.css": SITE / "style.css", "/config/journals.yaml": ROOT / "config" / "journals.yaml"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css",
         ".json": "application/json", ".jpg": "image/jpeg", ".png": "image/png", ".yaml": "text/plain; charset=utf-8"}
JOBS = ["scan", "draft", "cfp"]
running: dict[str, float] = {}
pending_followup = threading.Event()
_jobs_lock = threading.Lock()


def run_job(name: str) -> None:
    with _jobs_lock:
        if name in running:
            return
        running[name] = time.time()
    try:
        subprocess.run([sys.executable, "-m", "erd", name], cwd=ROOT, check=False)
    finally:
        with _jobs_lock:
            running.pop(name, None)


def start_job(name: str) -> None:
    threading.Thread(target=run_job, args=(name,), daemon=True).start()


def followup_loop() -> None:
    """After saves, wait a few seconds for more edits, then build drafts."""
    while True:
        pending_followup.wait()
        time.sleep(4)
        pending_followup.clear()
        run_job("draft")


class Handler(BaseHTTPRequestHandler):
    server_version = "ERDStudio/1.0"

    def log_message(self, fmt, *args):  # quieter log
        if not self.path.startswith(("/images/", "/api/ping")):
            sys.stderr.write("%s %s\n" % (self.command, self.path))

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"{}")
        path = self.path.split("?", 1)[0]
        if path == "/api/ping":
            s = load_settings()
            return self._json(200, {"ok": True, "mode": "local", "running": sorted(running),
                                    "writer": s["writing"].get("provider"), "claude": bool(writer.claude_exe())})
        if path == "/api/library":
            with locked():
                return self._json(200, load_library())
        if path in STATIC:
            f = STATIC[path]
        elif re.fullmatch(r"/data/(library|cfp)\.json", path):
            f = DATA_DIR / Path(path).name
        elif re.fullmatch(r"/images/(uploads/)?[A-Za-z0-9._-]+\.(jpg|png)", path):
            f = ROOT / path.lstrip("/")
        else:
            return self._send(404, b"{}")
        if not f.exists():
            return self._send(404, b"{}")
        self._send(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

    def do_POST(self):
        if not self._host_ok() or self.headers.get("X-ERD") != "1":
            return self._send(403, b"{}")
        n = int(self.headers.get("Content-Length") or 0)
        if n > 25_000_000:
            return self._send(413, b"{}")
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, b"{}")
        path = self.path.split("?", 1)[0]
        if path == "/api/library":
            with locked():
                cur = load_library()
                if body.get("base") != cur.get("updated"):
                    return self._json(409, {"lib": cur})
                lib = body.get("lib")
                if not isinstance(lib, dict) or "papers" not in lib:
                    return self._send(400, b"{}")
                save_library(lib)
                new = load_library()
            pending_followup.set()
            return self._json(200, {"updated": new.get("updated")})
        if path == "/api/upload":
            rel = str(body.get("path", ""))
            if not re.fullmatch(r"images/uploads/[a-z0-9-]{1,80}\.jpg", rel):
                return self._send(400, b"{}")
            data = base64.b64decode(body.get("content", ""), validate=True)
            if not data.startswith(b"\xff\xd8"):
                return self._send(400, b"{}")
            (IMAGES_DIR / "uploads").mkdir(parents=True, exist_ok=True)
            (ROOT / rel).write_bytes(data)
            return self._json(200, {"path": rel})
        m = re.fullmatch(r"/api/run/(\w+)", path)
        if m and m.group(1) in JOBS:
            start_job(m.group(1))
            return self._json(202, {"started": m.group(1)})
        self._send(404, b"{}")


def main() -> None:
    port = int(load_settings().get("studio_port", 8765))
    threading.Thread(target=followup_loop, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Educational Research Digest Studio: http://127.0.0.1:{port}")
    srv.serve_forever()
