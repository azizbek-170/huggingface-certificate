"""Rasm biriktirish, to'xtatish, qayta javob, Vikipediya, havola va takroriy eslatma."""

import base64
import threading
from datetime import datetime

import pytest

import tools
import web
import webpages
from fake_llm import FakeLLM, call, say
from history import dump_turn, shorten, split_turns
from llm import ClaudeLLM, SharedLLM
from tools import ToolError, build_tools, run_tool
from webpages import WebError, WebTools, clean_link

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 5000).decode()


def make_app(storage, folder, *replies):
    return web.App(FakeLLM(replies), storage, folder)


# ----- Rasm -----


def test_picture_reaches_the_llm_but_not_the_database(storage, tmp_path):
    app = make_app(storage, tmp_path, *[say("ha")] * 4)
    app.chat("Bu nima?", PNG)
    sent = app.llm.seen[0][0].text
    assert sent[1]["image_url"]["url"] == f"data:image/png;base64,{PNG}"
    assert PNG not in storage.list_turns("oyna")[0]
    assert app.history()[0]["question"] == "Bu nima?\n[Rasm]"

    for text in ("rangi?", "yana?", "oxirgi"):
        app.chat(text)
    assert isinstance(app.llm.seen[1][0].text, list)  # keyingi savolda ham ko'rinadi
    assert app.llm.seen[3][0].text == "Bu nima?\n[Rasm]"  # eskirgach, faqat belgisi


def test_long_picture_does_not_push_out_the_chat(storage, tmp_path):
    app = make_app(storage, tmp_path, say("a"), say("b"), say("c"))
    big = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 60_000).decode()
    app.chat("birinchi")
    app.chat("rasm", big)
    app.chat("keyingi")
    assert len(split_turns(app.llm.seen[2])) == 3


@pytest.mark.parametrize("data", [base64.b64encode(b"<svg>").decode(), base64.b64encode(b"MZ...").decode()])
def test_only_real_pictures(storage, tmp_path, data):
    app = make_app(storage, tmp_path)
    with pytest.raises(web.AppError, match="rasm emas"):
        app.chat("Bu nima?", data)
    assert app.agent.messages == []


def test_picture_is_never_sent_to_the_shared_server(storage, tmp_path):
    app = web.App(SharedLLM(), storage, tmp_path)
    assert app.state()["pictures"] is False
    with pytest.raises(web.AppError, match="kalitingiz kerak"):
        app.chat("Bu nima?", PNG)


def test_claude_gets_its_own_picture_format(storage, tmp_path):
    app = make_app(storage, tmp_path, say("ha"))
    app.chat("Bu nima?", PNG)
    [first, _] = ClaudeLLM._messages(app.agent.messages)
    assert first["content"][1] == {
        "type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG},
    }  # fmt: skip


# ----- To'xtatish va qayta javob -----


class SlowLLM:
    def __init__(self):
        self.started, self.release = threading.Event(), threading.Event()

    def chat(self, system, messages, tools):
        self.started.set()
        self.release.wait(5)
        return call(("1", "add_task", {"text": "kerak emas"}))


def test_stop_returns_at_once_and_runs_nothing(storage, tmp_path):
    llm = SlowLLM()
    app = web.App(llm, storage, tmp_path)
    result = {}
    worker = threading.Thread(target=lambda: result.update(app.chat("vazifa qo'sh")))
    worker.start()
    assert llm.started.wait(2)
    app.stop()
    worker.join(2)
    assert result["answer"] == "To'xtatildi."
    llm.release.set()  # kechikkan javob kelsa ham, tool'i bajarilmaydi
    assert storage.list_tasks() == [] and not app.busy.locked()


def test_stop_while_asking_permission_means_no(storage, tmp_path):
    task = storage.add_task("Qolsin", None)
    app = make_app(storage, tmp_path, call(("1", "delete_task", {"task_id": task})), say("keyingi"))
    result = {}
    worker = threading.Thread(target=lambda: result.update(app.chat("o'chir va tushuntir")))
    worker.start()
    for _ in range(100):
        if app.question:
            break
        threading.Event().wait(0.02)
    app.stop()
    worker.join(3)
    assert result["answer"].startswith("To'xtatildi.") and storage.get_task(task)
    assert app.chat("salom")["answer"] == "keyingi"  # keyingi savol odatdagidek


def test_retry_replaces_the_last_answer(storage, tmp_path):
    app = make_app(storage, tmp_path, say("bir"), say("eski"), say("yangi"))
    app.chat("birinchi")
    app.chat("ikkinchi", PNG)
    assert app.retry()["answer"] == "yangi"
    assert [turn["answer"] for turn in app.history()] == ["bir", "yangi"]
    assert len(app.agent.messages) == 4 and isinstance(app.agent.messages[2].text, list)


def test_retry_never_repeats_an_action(storage, tmp_path):
    app = make_app(storage, tmp_path, call(("1", "add_task", {"text": "Kitob"})))
    app.chat("vazifa qo'sh: Kitob")
    with pytest.raises(web.AppError):
        app.retry()
    assert len(storage.list_tasks()) == 1 and len(app.history()) == 1
    with pytest.raises(web.AppError):
        make_app(tools_storage(tmp_path), tmp_path).retry()


def tools_storage(folder):
    from storage import Storage

    return Storage(folder / "bosh.db")


# ----- Internet -----


def test_link_keeps_its_own_bracket():
    assert clean_link("https://a.uz/X_(Toshkent)") == "https://a.uz/X_(Toshkent)"
    assert clean_link("https://a.uz/x).") == "https://a.uz/x"


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8020/", "http://localhost/", "http://[::1]/", "http://169.254.169.254/x",
            "http://192.168.1.1/", "https://a.uz:22/", "file:///c:/x", "http://"],
)  # fmt: skip
def test_inner_addresses_are_never_opened(url, monkeypatch):
    monkeypatch.setattr(webpages.httpx2, "stream", lambda *a, **k: pytest.fail("ulanmasligi kerak"))
    with pytest.raises(WebError):
        webpages.load(url)


def test_redirect_to_inner_address_is_refused(monkeypatch):
    class Moved:
        status_code, is_redirect, headers = 302, True, {"location": "http://127.0.0.1/"}
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *a: None  # noqa: E731

    monkeypatch.setattr(webpages.httpx2, "stream", lambda *a, **k: Moved())
    monkeypatch.setattr(
        webpages.socket, "getaddrinfo",
        lambda host, *a, **k: [(0, 0, 0, "", ("127.0.0.1" if host == "127.0.0.1" else "93.184.216.34", 0))],
    )  # fmt: skip
    with pytest.raises(WebError, match="ichki tarmoqda"):
        webpages.load("https://a.uz/")


def test_only_links_from_the_user_open_without_asking(storage, monkeypatch):
    monkeypatch.setattr(webpages, "load", lambda url: ("text/html", b"<h1>Dars</h1><p>For sikli haqida matn.</p>"))
    pages = WebTools()
    all_tools = build_tools(storage, pages=pages)
    with pytest.raises(ToolError, match="ruxsat bermadi"):  # sahifa ichidagi begona havola
        run_tool(all_tools, "read_page", {"url": "https://yomon.uz/?q=sirli"})
    pages.allow_links("o'qib ber: https://a.uz/dars.")
    assert "For sikli" in run_tool(all_tools, "read_page", {"url": "https://a.uz/dars"})


def test_wikipedia_shows_the_source(storage, monkeypatch):
    page = {"title": "Python", "extract": "Dasturlash tili.", "fullurl": "https://uz.wikipedia.org/wiki/Python"}
    monkeypatch.setattr(webpages, "find_articles", lambda query, lang: [page])
    result = run_tool(build_tools(storage), "search_wikipedia", {"query": "Python", "lang": "uz"})
    assert "Dasturlash tili." in result and "Manba: https://uz.wikipedia.org/wiki/Python" in result


# ----- Vaqt va uyg'otish -----


@pytest.fixture
def clock(monkeypatch):
    def set_time(text):
        moment = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=tools.TIMEZONE)
        monkeypatch.setattr(tools, "now", lambda: moment)
        monkeypatch.setattr(web, "now", lambda: moment)
        return moment

    return set_time


def test_time_until_counts_hours(clock, storage):
    clock("2026-12-31 11:24")
    result = run_tool(build_tools(storage), "time_until", {"target": "2027-01-01 00:00"})
    assert result == "2027-01-01 00:00 gacha 12 soat 36 daqiqa qoldi."


def test_daily_alarm_comes_back_every_day(clock, storage, tmp_path):
    clock("2026-12-31 11:00")
    app = make_app(storage, tmp_path)
    arguments = {"text": "Uyg'onish", "remind_at": "2027-01-01 07:00", "repeat": "kunlik"}
    assert "Har kuni" in run_tool(app.tools, "add_reminder", arguments)
    assert app.state()["due"] == []

    clock("2027-01-01 07:00")
    state = app.state()
    assert len(state["due"]) == 1 and len(state["reminders"]) == 2
    assert app.state()["due"] == state["due"]  # har so'rovda ko'paymaydi
    storage.close_reminder(state["due"][0])
    assert [r["at"] for r in app.state()["reminders"]] == ["2027-01-02 07:00"]

    clock("2027-01-05 08:00")  # kompyuter bir necha kun o'chiq edi: bitta signal, keyingisi ertaga
    state = app.state()
    assert len(state["due"]) == 1
    assert [r["at"] for r in state["reminders"]] == ["2027-01-02 07:00", "2027-01-06 07:00"]
    clock("2027-01-06 07:00")  # kechagisi ko'rilmagan bo'lsa ham, to'planmaydi
    assert len(app.state()["due"]) == 1


def test_weekday_alarm_skips_the_weekend(clock, storage):
    storage.add_reminder("Dars", clock("2027-01-01 07:00"), "ish_kunlari")  # juma
    storage.roll_reminders(clock("2027-01-01 07:00"))
    assert [r["at"] for r in storage.list_reminders()] == ["2027-01-01 07:00", "2027-01-04 07:00"]


def test_alarm_is_cancelled_only_with_permission(clock, storage):
    storage.add_reminder("Uyg'onish", clock("2027-01-01 07:00"), "kunlik")
    all_tools = build_tools(storage)
    with pytest.raises(ToolError, match="ruxsat bermadi"):
        run_tool(all_tools, "cancel_reminders", {"query": "uyg'on"})
    assert run_tool(all_tools, "cancel_reminders", {"query": "UYG‘ON"}, lambda q: True).startswith("Bekor")
    assert storage.list_reminders() == []


def test_shorten_and_dump_accept_plain_questions(storage, tmp_path):
    app = make_app(storage, tmp_path, say("ha"))
    app.chat("salom")
    assert shorten(app.agent.messages) == app.agent.messages and "salom" in dump_turn(app.agent.messages)


def test_alarm_rings_until_seen(clock, storage, monkeypatch, tmp_path):
    import alarm

    seconds = [0.0]
    monkeypatch.setattr(alarm.time, "monotonic", lambda: seconds[0])
    bell = alarm.Alarm(storage, lambda: tools.now())
    storage.add_reminder("Uyg'onish", clock("2027-01-01 07:00"), "kunlik")
    clock("2027-01-01 06:59")
    assert not bell.is_ringing()
    clock("2027-01-01 07:00")
    assert bell.is_ringing()
    seconds[0] = 121  # hech kim bosmasa, ikki daqiqadan keyin jim bo'ladi
    assert not bell.is_ringing()

    clock("2027-01-02 07:00")
    assert bell.is_ringing()
    for reminder in storage.list_reminders(until=tools.now()):
        storage.close_reminder(reminder["id"])
    assert not bell.is_ringing()

    clock("2027-01-03 09:00")  # kompyuter kech yoqildi: eslatma bor, signal yo'q
    assert not bell.is_ringing() and storage.list_reminders(until=tools.now())
    alarm.make_sound(tmp_path / "s.wav")
    assert (tmp_path / "s.wav").stat().st_size > 60_000


WAKE = {"text": "Uyg'onish", "remind_at": "2027-01-01 07:00", "repeat": "kunlik"}


def test_empty_promise_is_caught(clock, storage, tmp_path):
    clock("2026-12-31 11:00")
    app = make_app(storage, tmp_path, say("Albatta, sizni soat 7 da uyg‘otaman."), call(("1", "add_reminder", WAKE)))
    app.chat("har kuni 7 da uyg'ot")
    assert [r["at"] for r in storage.list_reminders()] == ["2027-01-01 07:00"]
    assert "uyg‘otaman" not in str(app.agent.messages)  # quruq va'da suhbatda qolmaydi


def test_repeated_empty_promise_is_told_honestly(storage, tmp_path):
    app = make_app(storage, tmp_path, say("Uyg'otaman."), say("Eslatib qo'yaman."))
    assert "yangi eslatma yozilmadi" in app.chat("har kuni 7 da uyg'ot")["answer"]


@pytest.mark.parametrize("text", ["Soat nechada uyg'otay?", "Signal chalib uyg'ota olaman.", "Eslatma nima?", "Bu voqeani eslatadi."])
def test_ordinary_answers_are_not_promises(text):
    from agent import is_promise

    assert not is_promise(text)


@pytest.mark.parametrize("text", ["Eslatma qo'ydim.", "Я разбужу вас в 7.", "I'll wake you at 7.", "Ertaga eslataman."])
def test_promises_in_three_languages(text):
    from agent import is_promise

    assert is_promise(text)
