"""Servidor local do escritório de agentes MC-."""

from __future__ import annotations

import json
import sys
import threading
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from collector import STATUS_DONE, STATUS_FAILED, STATUS_NEEDS_YOU, collect_office, demo_office
from notify_windows import notify

STATIC = ROOT / "static"
HOST = "127.0.0.1"
PORT = 8765

_last_status: dict[str, str] = {}
_bootstrapped = False
_lock = threading.Lock()


def _watch_and_notify() -> None:
    global _bootstrapped
    while True:
        try:
            snapshot = collect_office()
            with _lock:
                current = {job["id"]: job for job in snapshot["jobs"]}
                if not _bootstrapped:
                    _last_status.clear()
                    _last_status.update({job_id: job["status"] for job_id, job in current.items()})
                    _bootstrapped = True
                else:
                    for job_id, job in current.items():
                        previous = _last_status.get(job_id)
                        status = job["status"]
                        if previous == status:
                            continue
                        name = job["name"]
                        if status == STATUS_NEEDS_YOU:
                            notify("Escritório MC", f"{name} precisa de você.")
                        elif status == STATUS_DONE and previous in {None, "working", STATUS_NEEDS_YOU}:
                            notify("Escritório MC", f"{name} terminou.")
                        elif status == STATUS_FAILED:
                            notify("Escritório MC", f"{name} parou com erro.")
                    _last_status.clear()
                    _last_status.update({job_id: job["status"] for job_id, job in current.items()})
        except Exception:
            pass
        time.sleep(2)


class OfficeHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def log_message(self, format, *args):
        return

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/office":
            query = parse_qs(parsed.query)
            payload = demo_office() if query.get("demo") == ["1"] else collect_office()
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if parsed.path in {"/", "/index.html"}:
            self.path = "/index.html"
        return super().do_GET()


def main() -> None:
    STATIC.mkdir(parents=True, exist_ok=True)
    watcher = threading.Thread(target=_watch_and_notify, daemon=True)
    watcher.start()
    server = ThreadingHTTPServer((HOST, PORT), OfficeHandler)
    url = f"http://{HOST}:{PORT}/"
    print(f"Escritório MC em {url}")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    server.serve_forever()


if __name__ == "__main__":
    main()
