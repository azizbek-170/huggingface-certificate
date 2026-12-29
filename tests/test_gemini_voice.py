"""Gemini ovozi testlari: soxta aloqa bilan, internetsiz."""

import base64
import json
import threading

import pytest

from voice import gemini as gemini_voice
import web
from fake_llm import FakeLLM
from voice.pronounce import speech_text
from test_web import Client

ANSWER = """Inglizcha "I know my neighbours"

**O'qilishi:**
Ay nou may neybars.
Deyr riyli nays.

**Tarjimasi:**
Qo'shnilarimni bilaman."""


def sound(data):
    part = {"inlineData": {"data": base64.b64encode(data).decode()}}
    return {"serverContent": {"modelTurn": {"parts": [part]}}}


class FakeSocket:
    def __init__(self, replies):
        self.replies = [{"setupComplete": {}}, *replies]
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def send(self, message):
        self.sent.append(json.loads(message))

    def recv(self, timeout):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)


@pytest.fixture
def socket(monkeypatch):
    def use(*replies):
        fake = FakeSocket(replies)
        monkeypatch.setattr(gemini_voice, "connect", lambda url, **options: fake)
        return fake

    return use


@pytest.fixture
def app(storage, tmp_path):
    app = web.App(FakeLLM([]), storage, tmp_path)
    app.voice_key = "AQ.x"
    return app


def test_reads_until_the_end(socket):
    fake = socket(sound(b"ab"), sound(b"cd"), {"serverContent": {"turnComplete": True}})
    assert list(gemini_voice.read_aloud("Salom", "AQ.x")) == [b"ab", b"cd"]
    assert fake.sent[1]["realtimeInput"]["text"] == "<read>Salom</read>"


def test_stream_reaches_the_window(app, socket):
    fake = socket(sound(b"ab"), sound(b"cd"), {"serverContent": {"turnComplete": True}})
    app.storage.save_correction("talaffuz", "list", "lyst")
    server = web.Server(app, port=0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    client = Client(server)
    body = json.dumps({"text": "Bu list."})
    path = "/api/speech/stream"
    token = {"X-Token": server.token}
    assert client.request("POST", path, body, token)[:2] == (200, b"abcd")
    assert client.request("POST", path, body)[0] == 403
    server.shutdown()
    server.server_close()
    assert "Bu lyst." in fake.sent[1]["realtimeInput"]["text"]


def test_empty_stream_means_spare_voice(app, socket, capsys):
    socket(TimeoutError())
    assert list(app.speech_stream("Salom")) == []
    assert "Gemini ovozi ishlamadi" in capsys.readouterr().out
    app.voice_key = ""
    assert list(app.speech_stream("Salom")) == []


@pytest.mark.parametrize(
    "text",
    [
        ANSWER,
        ANSWER.replace("**", ""),
        ANSWER.replace("O'qilishi:**\n", "O‘qilishi:** "),
    ],
)
def test_written_pronunciation_is_not_read(text):
    spoken = speech_text(text)
    assert "neybars" not in spoken
    assert "I know my neighbours" in spoken
    assert "Tarjimasi: Qo'shnilarimni bilaman." in spoken


def test_only_the_same_line_is_skipped():
    text = '- "book": kitob\n- O\'qilishi: buk\n- Misol: "I read a book."'
    assert "buk" not in speech_text(text)
    assert "I read a book" in speech_text(text)
