"""Pair of project-specific loopback previews. No startup hooks or PID guessing."""
import argparse
import hmac
import http.server
import json
import os
from pathlib import Path
import secrets
import urllib.request

PORTS = {"public":8792, "local":8793}


def serve(root, role):
    directory = (root / role).resolve(strict=True)
    if not (directory / "index.html").is_file():
        raise ValueError("prepare a complete build first")
    if (directory / "binance-research.json").exists() != (role == "local"):
        raise ValueError("wrong preview role")
    if any(p.is_symlink() for p in directory.rglob("*")):
        raise ValueError("linked content is not allowed")
    port = PORTS[role]
    token = secrets.token_hex(32)
    state = root / f".preview-{role}"
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args):
            super().__init__(*args, directory=str(directory))

        def list_directory(self, path):
            self.send_error(403)

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def do_POST(self):
            if (self.path not in ("/status", "/stop") or
                self.headers.get("Host") != f"127.0.0.1:{port}" or
                not hmac.compare_digest(self.headers.get("X-Preview-Key", ""), token)):
                return self.send_error(403)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(dict(pid=os.getpid(), port=port, root=str(directory))).encode())
            if self.path == "/stop":
                self.server.shutdown()
    with http.server.ThreadingHTTPServer(("127.0.0.1",port), Handler) as server:
        temp = state.with_suffix(".tmp")
        temp.write_text(token)
        temp.replace(state)
        try:
            server.serve_forever()
        finally:
            if state.exists() and state.read_text() == token:
                state.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("start","stop","status"))
    parser.add_argument("role",choices=PORTS)
    parser.add_argument("root",type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == "start":
        serve(root, args.role)
    else:
        key = root / f".preview-{args.role}"
        if not key.is_file():
            raise SystemExit("No managed preview in this directory")
        url = f"http://127.0.0.1:{PORTS[args.role]}/{args.action}"
        request = urllib.request.Request(url, headers={"X-Preview-Key":key.read_text()}, method="POST")
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3) as reply:
            print(reply.read().decode())
