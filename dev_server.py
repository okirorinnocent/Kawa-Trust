"""Local development server: serves public/ and the API (SQLite storage). Run: python dev_server.py  ->  http://localhost:3000"""
import mimetypes, os, sys
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse
os.environ.setdefault("DT_ALLOW_OPEN", "1")           # no access code needed locally
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "api"))
import index

class Dev(index.handler):
    def _static(self):
        p = urlparse(self.path).path.lstrip("/") or "index.html"
        f = os.path.normpath(os.path.join(here, "public", p))
        if not f.startswith(os.path.join(here, "public")) or not os.path.isfile(f):
            self.send_response(404); self.end_headers(); return
        data = open(f, "rb").read()
        self.send_response(200); self.send_header("Content-Type", mimetypes.guess_type(f)[0] or "text/plain")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        super().do_GET() if self.path.startswith("/api/") else self._static()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 3000))
    print(f"http://localhost:{port}"); ThreadingHTTPServer(("127.0.0.1", port), Dev).serve_forever()
