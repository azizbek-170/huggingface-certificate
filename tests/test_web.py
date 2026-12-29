"""Brauzer oynasi testlari: haqiqiy server, soxta LLM."""

import base64
import json
import threading
import time
from datetime import date, datetime
from http.client import HTTPConnection

import pytest

import web
from fake_llm import FakeLLM, call, say


class Client:
    def __init__(self, server):
        self.server = server

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        connection.request(method, path, body, headers or {})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data, response.headers

    def post(self, path, **body):
        headers = {"X-Token": self.server.token}
        status, data, _ = self.request("POST", path, json.dumps(body), headers)
        return status, json.loads(data)


@pytest.fixture
def app(storage, tmp_path):
    storage.add_date(date(2030, 6, 15), "Imtihon")
    return web.App(FakeLLM([]), storage, tmp_path)


@pytest.fixture
def client(app):
    server = web.Server(app, port=0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield Client(server)
    server.shutdown()
    server.server_close()


def test_page_and_unknown_files(client):
    status, page, headers = client.request("GET", "/")
    assert status == 200
    assert client.server.token.encode() in page
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    for path in ("/app.js", "/app.css", "/icon.svg"):
        assert client.request("GET", path)[0] == 200
    for path in ("/.env", "/../.env", "/data/agent.db", "/web.py"):
        assert client.request("GET", path)[0] == 404


def test_other_sites_are_blocked(client):
    good = {"X-Token": client.server.token}
    assert client.request("POST", "/api/state", "{}")[0] == 403
    assert client.request("POST", "/api/state", "{}", {"X-Token": "x"})[0] == 403
    evil = good | {"Host": "evil.example"}
    assert client.request("POST", "/api/state", "{}", evil)[0] == 403
    assert client.request("GET", "/", headers={"Host": "evil.example"})[0] == 403
    assert client.server.server_address[0] == "127.0.0.1"


def test_chat_shows_steps(app, client):
    app.llm.replies = [call(("a", "calculate", {"expression": "2+3"})), say("5")]
    status, data = client.post("/api/chat", text="2+3?")
    assert (status, data["result"]["answer"]) == (200, "5")
    [step] = data["result"]["steps"]
    assert (step["tool"], step["result"]) == ("calculate", "2+3 = 5")


@pytest.mark.parametrize("allow", [True, False])
def test_agent_delete_waits_for_button(app, client, storage, allow):
    storage.add_task("Kitob", None)
    app.llm.replies = [call(("d", "delete_task", {"task_id": 1})), say("Bo'ldi")]
    thread = threading.Thread(target=client.post, args=("/api/chat",), kwargs={"text": "O'chir"})
    thread.start()

    deadline = time.monotonic() + 5
    while not (question := client.post("/api/state")[1]["result"]["question"]):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert "Kitob" in question["text"]
    assert storage.get_task(1) is not None  # javobgacha hech narsa o'chmaydi
    assert client.post("/api/chat", text="Yana")[0] == 400  # band
    assert client.post("/api/confirm", id="eski", allow=True)[0] == 400

    assert client.post("/api/confirm", id=question["id"], allow=allow)[0] == 200
    thread.join(5)
    assert (storage.get_task(1) is None) is allow


def test_no_answer_means_no_permission(app, monkeypatch):
    monkeypatch.setattr(web, "CONFIRM_SECONDS", 0.01)
    assert app.ask_permission("O'chirilsinmi?") is False
    assert app.question is None


def test_buttons_use_the_same_checks(client, storage):
    def tool(name, **arguments):
        return client.post("/api/tool", name=name, arguments=arguments)

    assert tool("add_task", text="Dars", due_date="2030-01-05")[0] == 200
    status, data = tool("add_task", text="Dars", due_date="ertaga")
    assert status == 400
    assert "YYYY-MM-DD" in data["error"]
    assert tool("save_note", text="x")[0] == 400  # tugmasi yo'q
    assert tool("complete_task", task_id=1)[0] == 200
    assert storage.get_task(1)["done"] == 1
    assert tool("delete_task", task_id=1)[0] == 200
    assert storage.get_task(1) is None


def test_documents_and_profile(app, client):
    content = base64.b64encode("Sikllar haqida".encode()).decode()
    assert client.post("/api/document/add", name="../dars.txt", content=content)[0] == 200
    assert client.post("/api/document/add", name="a.txt", content="%%%")[0] == 400
    assert client.post("/api/profile", text="Maqsadim: Python")[0] == 200
    assert "Maqsadim: Python" in app.agent.system

    state = client.post("/api/state")[1]["result"]
    [document] = state["documents"]
    assert document["name"] == "dars.txt"
    assert state["profile"] == "Maqsadim: Python"
    assert client.post("/api/document/delete", id=document["id"])[0] == 200
    assert client.post("/api/state")[1]["result"]["documents"] == []


def test_important_dates_from_settings(app, client):
    assert client.post("/api/date/add", date="2030-01-05", name=" Dars  kuni ")[0] == 200
    for day, name in [("ertaga", "x"), ("2030-02-30", "x"), ("2030-01-05", " ")]:
        assert client.post("/api/date/add", date=day, name=name)[0] == 400
    dates = client.post("/api/state")[1]["result"]["dates"]
    assert [d["name"] for d in dates] == ["Dars kuni", "Imtihon"]
    # Agent yangi sanani dastur qayta ochilmasdan biladi.
    assert "2030-01-05: Dars kuni" in app.agent.context()
    assert client.post("/api/date/delete", id=dates[0]["id"])[0] == 200
    assert "Dars kuni" not in app.agent.context()


def test_avatar(app, client):
    status, data, headers = client.request("GET", "/avatar")
    assert (status, headers["Content-Type"]) == (200, "image/svg+xml")  # hali rasm yo'q

    bad = base64.b64encode(b"<svg onload='x()'>").decode()
    assert client.post("/api/avatar", content=bad)[0] == 400

    image = b"\x89PNG\r\n\x1a\n" + b"0" * 10
    good = base64.b64encode(image).decode()
    assert client.post("/api/avatar", content=good)[0] == 200
    status, data, headers = client.request("GET", "/avatar?1")
    assert (data, headers["Content-Type"]) == (image, "image/png")


def test_robot_comes_back_and_photo_is_kept(app, client, tmp_path):
    image = b"\x89PNG\r\n\x1a\n" + b"0" * 10
    assert client.post("/api/avatar", content=base64.b64encode(image).decode())[0] == 200
    assert client.post("/api/avatar/reset")[0] == 200
    status, data, headers = client.request("GET", "/avatar")
    assert (status, headers["Content-Type"]) == (200, "image/svg+xml")
    assert b"<svg" in data
    assert (tmp_path / "avatar-eski").read_bytes() == image  # rasm o'chmadi


def test_due_reminder_can_be_closed(client, storage):
    storage.add_reminder("Dars", datetime(2020, 1, 1, 9, 0))
    state = client.post("/api/state")[1]["result"]
    assert state["due"] == [1]
    client.post("/api/reminder/close", id=1)
    assert client.post("/api/state")[1]["result"]["reminders"] == []


def test_window_opens_without_key(storage, tmp_path):
    app = web.App(web.NoLLM("HF_TOKEN yozilmagan."), storage, tmp_path)
    assert app.state()["llm_problem"] == "HF_TOKEN yozilmagan."
    assert app.chat("Salom")["answer"] == "HF_TOKEN yozilmagan."


@pytest.mark.parametrize("body", ["{", "[]", "{}"])
def test_bad_requests(client, body):
    headers = {"X-Token": client.server.token}
    assert client.request("POST", "/api/chat", body, headers)[0] == 400


def test_corrections_reach_the_voice_and_can_be_removed(client, storage):
    storage.save_correction("talaffuz", "Codify", "Kodifay")
    parts = client.post("/api/speech/parts", text="Codify ochiq.")[1]["result"]
    assert parts == [["uz", "Kodifay ochiq."]]
    [item] = client.post("/api/state")[1]["result"]["corrections"]
    assert client.post("/api/correction/delete", id=item["id"])[0] == 200
    assert storage.list_corrections() == []


def test_note_can_be_deleted_from_memory_page(client, storage):
    storage.save_note("Ortiqcha eslatma", date(2030, 1, 1))
    [note] = storage.search_notes("")
    assert client.post("/api/note/delete", id=note["id"])[0] == 200
    assert storage.search_notes("") == []
