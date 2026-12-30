"""Run the two prebuilt explorers on loopback, without serving the data directory."""
import argparse
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import copyfileobj
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / 'outputs/discovery'
ENGINE = Path(os.environ.get('VIOLET_ENGINE_DIR', ROOT / ('current' if (ROOT/'current').is_dir() else 'engine'))).expanduser()
WORKS = ENGINE / "lex-neighbors-v1/index.html"
RELATED = ENGINE / "lex-similarity-v1/index.html"
PAGES = {"/": WORKS, "/clusters": WORKS, "/related": RELATED,
         "/nav.js": HERE / "nav.js", "/nav.css": HERE / "nav.css"}
NAV = b'<link rel="stylesheet" href="/nav.css"><script defer src="/nav.js"></script>'


class Explorer(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.serve(False)

    def do_GET(self):
        self.serve(True)

    def serve(self, body):
        port = self.server.server_port
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.send_error(403)
        path = PAGES.get(urlsplit(self.path).path)
        if not path or not path.is_file():
            return self.send_error(404)
        mime = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
        with path.open("rb") as src:
            # Keep the original offline files intact and stream their large packed indexes.
            prefix = b""
            if path.suffix == ".html":
                prefix = src.read(8192).replace(b"</head>", NAV + b"</head>", 1)
            length = len(prefix) + path.stat().st_size - src.tell()
            self.send_response(200)
            self.send_header("Content-Type", mime[path.suffix] + "; charset=utf-8")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            if body:
                try:
                    self.wfile.write(prefix)
                    copyfileobj(src, self.wfile, 256 * 1024)
                except (BrokenPipeError, ConnectionResetError):
                    pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()
    for path in set(PAGES.values()):
        if not path.is_file():
            parser.error(f"Missing {path}")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Explorer) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
