"""A server that lies: it stands between the program and the real one, and changes, holds back or cuts off what passes."""

import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from other_side import SERVER

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Cut(Exception):
    """The connection ends here."""


class Between:
    """`before(method, path, body)` runs before the real server is asked, and `after(method, path, status, answer)` gives what the program gets."""

    def __init__(self):
        self.honest()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def handle_one(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                sent = json.loads(body) if body else None
                outer.requests.append((self.command, self.path, sent))
                try:
                    outer.before(self.command, self.path, sent)
                    status, answer = outer.after(self.command, self.path, *self.real(body))
                except Cut:
                    self.close_connection = True
                    return
                raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = handle_one

            def real(self, body):
                request = urllib.request.Request(SERVER + self.path, method=self.command)
                for name in ("Authorization", "Content-Type"):
                    if self.headers.get(name):
                        request.add_header(name, self.headers[name])
                try:
                    with _opener.open(request, body or None, timeout=90) as answer:
                        return answer.status, json.load(answer)
                except urllib.error.HTTPError as error:
                    return error.code, json.load(error)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def honest(self):
        """Forgets what passed, and changes nothing from now on."""
        self.before = lambda method, path, body: None
        self.after = lambda method, path, status, answer: (status, answer)
        self.requests = []
