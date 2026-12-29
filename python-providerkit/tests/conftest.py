import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

import pytest

from providerkit.api import ApiProvider


@pytest.fixture
def api(monkeypatch):
    """A local API. ``answers`` maps a path to a function of the request."""
    server_state = SimpleNamespace(answers={}, requests=[])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = urlsplit(self.path)
            request = SimpleNamespace(
                path=parts.path,
                query=dict(parse_qsl(parts.query)),
                headers=dict(self.headers),
            )
            server_state.requests.append(request)
            answer = server_state.answers[parts.path]
            status, headers, body = (
                answer(request) if callable(answer) else (200, {}, answer)
            )
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    server_state.url = f"http://127.0.0.1:{server.server_port}"

    def provider(path="/data", secret="", **config):
        return ApiProvider(
            name="test",
            display_name="Test",
            config={"url": server_state.url + path, **config},
            secret=secret,
            trusted_hosts=frozenset({"127.0.0.1"}),
        )

    server_state.provider = provider
    yield server_state
    server.shutdown()
    server.server_close()
