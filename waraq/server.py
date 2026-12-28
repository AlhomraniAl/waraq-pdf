"""Private link between the window and the engine. Listens on this computer only, on a random
port, and refuses any request that does not carry this session's secret key."""
import gzip
import hmac
import io
import json
import logging
import mimetypes
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import store
from .engine import NeedPassword, PdfError

UI = Path(__file__).resolve().parent / "ui"
log = logging.getLogger("waraq")
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; frame-src 'self' about:; base-uri 'none'; form-action 'none'")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, api, token=None):
        self.api, self.token = api, token or secrets.token_urlsafe(32)
        # pywebview's bridge (drag and drop paths) evaluates its own snippets; browsers in tests do not need that
        self.csp = CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-eval'") if api.shell.needs_eval else CSP
        super().__init__(("127.0.0.1", 0), Handler)
        self.port = self.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/?k={self.token}"

    def start(self):
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="application/json", cache=None, extra=()):
        if len(body) > 2000 and kind.split(";")[0] in ("application/json", "text/javascript", "text/css", "text/html") \
                and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 1)
            extra = [*extra, ("Content-Encoding", "gzip")]
        self.send_response(code)
        for k, v in [("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", cache or "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", self.server.csp), *extra]:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _allowed(self, q):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.port}":
            return False
        given = self.headers.get("X-Key") or q.get("k", [""])[0]
        if not given:
            for part in self.headers.get("Cookie", "").split(";"):
                if part.strip().startswith("wk="):
                    given = part.strip()[3:]
        return hmac.compare_digest(given.encode(), self.server.token.encode())

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if not self._allowed(q):
            return self._send(403, b"{}")
        try:
            parts = [unquote(p) for p in u.path.strip("/").split("/")]
            if parts[0] == "page":                         # /page/<doc>/<version>/<index>?s=scale
                doc = self.server.api._d(parts[1])
                r = doc.renderer
                if doc.rev.page_ver[int(parts[3])] != parts[2]:     # never cache one version under another's name
                    return self._send(404, b"{}")
                im = r.image(int(parts[3]), max(0.02, min(12, float(q["s"][0]))), annots=q.get("a", ["1"])[0] == "1")
                buf = io.BytesIO()
                if q.get("f", [""])[0] == "png":
                    im.save(buf, "PNG", compress_level=1)
                    kind = "image/png"
                else:
                    im.save(buf, "JPEG", quality=92, subsampling=0)
                    kind = "image/jpeg"
                return self._send(200, buf.getvalue(), kind, "private, max-age=86400")
            if parts[0] == "signature":
                return self._send(200, store.signature_path(parts[1]).read_bytes(), "image/png", "private, max-age=86400")
            f = (UI / (u.path.strip("/") or "index.html")).resolve()
            if UI not in f.parents or not f.is_file():
                return self._send(404, b"{}")
            kind = {".js": "text/javascript"}.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "text/plain"
            extra = [("Set-Cookie", f"wk={self.server.token}; HttpOnly; SameSite=Strict; Path=/")] if f.name == "index.html" else []
            self._send(200, f.read_bytes(), kind + "; charset=utf-8", None, extra)
        except (ConnectionError, BrokenPipeError):
            pass
        except (PdfError, FileNotFoundError, KeyError, IndexError, ValueError):
            self._send(404, b"{}")
        except Exception:
            log.exception("GET %s", u.path)
            self._send(500, b"{}")

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        # A custom header cannot be sent cross-site without permission, so cookies alone never suffice here.
        if not self.headers.get("X-Key") or not self._allowed({}):
            return self._send(403, b"{}")
        name = u.path.rsplit("/", 1)[-1]
        fn = getattr(self.server.api, name, None)
        try:
            if name.startswith("_") or not callable(fn) or name in ("shutdown",):
                raise PdfError("Unknown request.")
            out, code = dict(ok=True, data=fn(**(json.loads(body) if body else {}))), 200
        except NeedPassword as e:
            out, code = dict(ok=False, error=str(e), need="password"), 200
        except PdfError as e:
            out, code = dict(ok=False, error=str(e)), 200
        except MemoryError:
            out, code = dict(ok=False, error="There was not enough memory to do that."), 200
        except Exception as e:
            log.exception("API %s", name)
            out, code = dict(ok=False, error=f"Something went wrong: {type(e).__name__}: {e}"), 200
        try:
            self._send(code, json.dumps(out, ensure_ascii=False, default=_plain).encode("utf-8"))
        except (ConnectionError, BrokenPipeError):
            pass


def _plain(o):
    if hasattr(o, "__float__"):
        return float(o)
    if isinstance(o, (set, tuple)):
        return list(o)
    return str(o)
