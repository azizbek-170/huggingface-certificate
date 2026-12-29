"""Hamma testlar uchun umumiy tayyorgarlik."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import webbrowser

from storage import Storage
from tools import build_tools


@pytest.fixture(autouse=True)
def opened(monkeypatch):
    """Testlarda haqiqiy brauzer ochilmaydi. Ro'yxat: ochilmoqchi bo'lgan manzillar."""
    addresses = []

    def fake_open(address):
        addresses.append(address)
        return True

    monkeypatch.setattr(webbrowser, "open", fake_open)
    return addresses


@pytest.fixture
def storage():
    """Vaqtinchalik baza. Haqiqiy data/ papkasiga tegmaydi."""
    storage = Storage(":memory:")
    yield storage
    storage.close()


@pytest.fixture
def all_tools(storage):
    return build_tools(storage)


@pytest.fixture
def server():
    """Shu kompyuterdagi soxta LLM xizmati.

    replies: (HTTP kod, javob) juftliklari. requests: kelgan so'rovlar.
    """

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            http.requests.append(json.loads(body))
            http.paths.append(self.path)
            status, reply = http.replies.pop(0)
            data = json.dumps(reply).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    http.replies, http.requests, http.paths = [], [], []
    http.url = f"http://127.0.0.1:{http.server_port}"
    threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True).start()
    yield http
    http.shutdown()
    http.server_close()
