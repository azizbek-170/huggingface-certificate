"""Telegram bot testlari: haqiqiy Telegram'ga ulanmaydi, token kerak emas."""

from datetime import datetime
from pathlib import Path


from telegram_bot import TelegramBot, send_due_reminders, split_text

OWNER = 111
STRANGER = 222


class Response:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class FakeTelegram:
    """Telegram o'rnida turadi: yuborilgan so'rovlarni yozib boradi."""

    def __init__(self, updates=()):
        self.updates = list(updates)
        self.sent = []
        self.calls = []

    def post(self, url, json):
        method = url.rsplit("/", 1)[-1]
        self.calls.append((method, json))
        if method == "getUpdates":
            updates, self.updates = self.updates, []
            return Response({"ok": True, "result": updates})
        if method == "sendMessage":
            self.sent.append((json["chat_id"], json["text"]))
        return Response({"ok": True, "result": {}})


def message(sender, text, update_id=1):
    return {"update_id": update_id, "message": {"text": text, "from": {"id": sender}, "chat": {"id": sender}}}


def bot_with(client, answer=lambda text: f"Javob: {text}"):
    return TelegramBot("TEST-TOKEN", OWNER, answer, client=client)


def test_owner_gets_an_answer():
    client = FakeTelegram([message(OWNER, "Salom")])
    bot_with(client).poll_once()
    assert client.sent == [(OWNER, "Javob: Salom")]


def test_stranger_gets_nothing_and_agent_is_not_called():
    asked = []
    client = FakeTelegram([message(STRANGER, "Menga yordam ber")])
    bot_with(client, lambda text: asked.append(text) or "x").poll_once()
    assert asked == [] and client.sent == []


def test_start_command_greets_owner():
    client = FakeTelegram([message(OWNER, "/start")])
    bot_with(client).poll_once()
    assert client.sent[0][1].startswith("Salom!")


def test_offset_moves_past_handled_updates():
    client = FakeTelegram([message(OWNER, "a", update_id=10), message(OWNER, "b", update_id=11)])
    bot = bot_with(client)
    bot.poll_once()
    assert bot.offset == 12
    assert client.calls[0] == ("getUpdates", {"offset": 0, "timeout": 25})


def test_one_broken_answer_does_not_stop_the_others():
    def answer(text):
        if text == "buzuq":
            raise RuntimeError("ichki xato")
        return f"ok {text}"

    client = FakeTelegram([message(OWNER, "buzuq", 1), message(OWNER, "yaxshi", 2)])
    bot_with(client, answer).poll_once()
    assert client.sent == [(OWNER, "ok yaxshi")]


def test_long_answer_is_split_under_telegram_limit():
    text = ("so'z " * 1500).strip()
    parts = split_text(text)
    assert len(parts) > 1
    assert all(len(part) <= 4000 for part in parts)
    assert " ".join(parts).split() == text.split()


def test_due_reminder_is_sent_once(storage):
    storage.add_reminder("Darsga chiq", datetime(2020, 1, 1, 9, 0))
    sent = []
    assert send_due_reminders(storage, sent.append, lambda: datetime(2030, 1, 1)) == 1
    assert send_due_reminders(storage, sent.append, lambda: datetime(2030, 1, 1)) == 0
    assert sent == ["Eslatma, 09:00: Darsga chiq"]


def test_settings_example_has_names_only():
    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    values = dict(line.split("=", 1) for line in text.splitlines()
                  if "=" in line and not line.startswith("#"))
    assert values["TELEGRAM_BOT_TOKEN"].strip() == "" and values["TELEGRAM_OWNER_ID"].strip() == ""
