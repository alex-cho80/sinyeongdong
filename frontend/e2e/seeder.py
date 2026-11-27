"""Tiny e2e-only HTTP helper so the Playwright container (no database or docker access) can seed and
clear synthetic consent data around the consent-entry spec:

    POST http://e2e-seeder:8001/seed    -> seed_consents.seed()
    POST http://e2e-seeder:8001/seed-gis -> seed_consents.seed_gis() (map spec: district + 3x3 parcels, no geometry)
    POST http://e2e-seeder:8001/clear   -> seed_consents.clear()

Only started by the `e2e` compose profile, publishes no port, and the seed module refuses to run
against any database whose name does not end in `_e2e`.
"""
import importlib.util
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

spec = importlib.util.spec_from_file_location("seed_consents", "/seed/seed_consents.py")
seed_consents = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seed_consents)
LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        action = self.path.strip("/")
        if action not in ("seed", "seed-land", "seed-gis", "clear"):
            self.send_error(404)
            return
        try:
            with LOCK:
                getattr(seed_consents, action.replace("-", "_"))()
        except BaseException as e:  # SystemExit from the guard too
            self.send_response(500)
            self.end_headers()
            self.wfile.write(f"{type(e).__name__}: {e}".encode())
            return
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def log_message(self, *args):
        print(*args, file=sys.stderr)


ThreadingHTTPServer(("0.0.0.0", 8001), Handler).serve_forever()
