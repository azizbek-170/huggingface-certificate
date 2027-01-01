"""Telegram bot: faqat egasining xabarlariga javob beradi.

Ishlashi: Telegram'dan yangi xabarlarni so'raydi (getUpdates), agentga beradi,
javobni qaytarib yuboradi. Eslatma vaqti kelganda ham xabar yuboradi.
Token va ID faqat .env faylida turadi.
"""

import logging
import threading
from collections.abc import Callable
from typing import Any

import httpx2

from storage import Storage

API = "https://api.telegram.org/bot{token}/{method}"
POLL_SECONDS = 25  # Telegram shuncha vaqt yangi xabarni kutadi
MAX_TEXT = 4000  # Telegram'ning bitta xabar uchun chegarasi 4096
log = logging.getLogger("telegram")


def split_text(text: str) -> list[str]:
    """Uzun javobni Telegram chegarasidan oshmaydigan qismlarga bo'ladi."""
    parts = []
    while len(text) > MAX_TEXT:
        cut = text.rfind("\n", 0, MAX_TEXT)
        cut = cut if cut > 0 else MAX_TEXT
        parts.append(text[:cut])
        text = text[cut:].lstrip("\n")
    return parts + ([text] if text else [])


class TelegramBot:
    def __init__(
        self,
        token: str,
        owner_id: int,
        answer: Callable[[str], str],
        client: Any = None,
        reset: Callable[[], None] | None = None,
        translate: Callable[[str], str] = str,
        other: Callable[[int, str, str], None] | None = None,
    ):
        self.token = token
        self.owner_id = owner_id  # faqat shu ID'dan kelgan xabarga javob beriladi
        self.answer = answer  # matn -> javob (agent)
        self.client = client or httpx2.Client(timeout=POLL_SECONDS + 10)
        self.reset = reset  # /yangi: suhbatni boshidan boshlaydi
        self.translate = translate  # bot xabarlari ham tanlangan tilda
        self.other = other  # boshqalar yozgani: javob berilmaydi, faqat eslab qolinadi
        self.offset = 0
        self.stop = threading.Event()

    def call(self, method: str, **params: Any) -> Any:
        response = self.client.post(API.format(token=self.token, method=method), json=params)
        data = response.json()
        if not data.get("ok"):
            raise RuntimeError(data.get("description", "Telegram xatosi"))
        return data["result"]

    def send(self, chat_id: int, text: str) -> None:
        for part in split_text(text or "..."):
            self.call("sendMessage", chat_id=chat_id, text=part)

    def handle(self, update: dict[str, Any]) -> None:
        """Bitta yangilanish. Egasi bo'lmagan odamga hech narsa yubormaydi."""
        message = update.get("message") or {}
        text = message.get("text")
        sender = (message.get("from") or {}).get("id")
        if not text:
            return
        if sender != self.owner_id:
            if self.other:
                self.other(message["chat"]["id"], (message.get("from") or {}).get("first_name", ""), text)
            return
        chat_id = message["chat"]["id"]
        if text.strip() == "/start":
            reply = self.translate("Salom! Men Zukkobekman. Savolingizni yozing.")
        elif text.strip() in ("/yangi", "/new") and self.reset:
            self.reset()
            reply = self.translate("Yangi suhbat boshlandi, avvalgisi o'chirildi.")
        else:
            reply = self.answer(text)
        self.send(chat_id, reply)

    def poll_once(self) -> None:
        updates = self.call("getUpdates", offset=self.offset, timeout=POLL_SECONDS)
        for update in updates:
            self.offset = max(self.offset, update["update_id"] + 1)
            try:
                self.handle(update)
            except Exception:  # bitta xato butun botni to'xtatmasin
                log.exception("Xabarga javob berishda xato")

    def run(self) -> None:
        """Fon oqimida ishlaydi. Xato bo'lsa, 10 soniyadan keyin qayta uriniladi."""
        while not self.stop.is_set():
            try:
                self.poll_once()
            except Exception:
                log.warning("Telegram bilan aloqa uzildi, qayta urinaman")
                self.stop.wait(10)


def send_due_reminders(storage: Storage, send: Callable[[str], None], now: Callable[[], Any]) -> int:
    """Vaqti kelgan eslatmalarni yuboradi va yuborilgan deb belgilaydi. Oynada ular ko'rinib turadi."""
    sent = 0
    for reminder in storage.list_reminders(until=now()):
        if reminder["yuborildi"]:
            continue
        send(f"Eslatma, {reminder['at'][11:]}: {reminder['text']}")
        storage.mark_sent(reminder["id"])
        sent += 1
    return sent
