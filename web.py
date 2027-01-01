"""Agentning brauzer oynasi.

Ishga tushirish: python web.py
Oyna faqat shu kompyuterda ochiladi (127.0.0.1), tarmoqdan ko'rinmaydi.
"""

import argparse
import base64
import binascii
import json
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import urllib.request
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dotenv import dotenv_values, set_key

import autostart
import backup
import news
from agent import Agent
from history import dump_turn, load_chat, load_turn, split_turns
from i18n import has_right_letters, translate, words
from documents import MAX_FILE_SIZE, DocumentError, read_document
from settings import VOICES, SettingsError, load_settings, save_settings, style_prompt
from desktop import is_first, open_window, prepare, show_error, use_log_file
from llm import (
    DEFAULT_MODELS,
    EFFORTS,
    KEYS,
    LLM,
    MODELS,
    SHARED,
    LLMError,
    LLMReply,
    Message,
    ToolResults,
    UserMessage,
    SharedLLM,
    create_llm,
)
from main import (
    build_system_prompt,
    load_profile,
    parse_important_dates,
)
from paths import DATA, ENV_FILE, INSTALLED, ROOT
from storage import Storage
from tools import ToolError, build_tools, check_iso_date, current_context, deny, now, run_tool, today
from telegram_account import TelegramAccount
from alarm import Alarm, watch
from webpages import WebTools
from telegram_bot import TelegramBot, send_due_reminders
from social import CLIENT_ID, ENV, NAMES, Social, SocialError
from voice import my_voice
from voice.gemini import GeminiVoiceError, read_aloud
from voice.local import VoiceError, make_speech, original_speech, warm_up
from voice.pronounce import speech_text, split_languages

WEB = ROOT / "web"
PORT = 8040 if INSTALLED else 8020  # ikkalasi birga ochilsa ham aralashmaydi
TELEGRAM_RETRY = 30  # soniya: internet bo'lmasa, shuncha kutib qayta uriniladi
TELEGRAM_LOCK_PORT = 47291  # faqat bitta jarayon Telegram botini ushlab turadi
MAX_BODY = MAX_FILE_SIZE * 4 // 3 + 10_000  # base64 faylni uchdan birga kattalashtiradi
CHAT = "oyna"  # hozirgi suhbat. Eskilari "oyna:2026-12-31 11:26:05" kabi nomda saqlanadi
CONFIRM_SECONDS = 120  # shu vaqtda javob bo'lmasa, ruxsat yo'q deb hisoblanadi

# Faqat shu fayllar beriladi, boshqasini so'rab bo'lmaydi.
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/lang.js": ("tarjima.json", "text/javascript; charset=utf-8"),  # tanlangan til lug'ati
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/robot.svg": ("robot.svg", "image/svg+xml"),
}
# Avatar bo'la oladigan rasm turlari: faylning birinchi baytlari bo'yicha.
IMAGES = {
    rb"\xff\xd8\xff": "image/jpeg",
    rb"\x89PNG\r\n\x1a\n": "image/png",
    rb"RIFF....WEBP": "image/webp",
}
# Oynadagi tugmalar ishlata oladigan tool'lar.
BUTTON_TOOLS = {"add_task", "complete_task", "delete_task", "update_task", "add_reminder"}


class AppError(Exception):
    """Oynada ko'rsatiladigan xato."""


def image_kind(data: bytes) -> str | None:
    """Rasm turi. Rasm bo'lmasa, None."""
    for start, kind in IMAGES.items():
        if re.match(start, data, re.DOTALL):
            return kind
    return None


class NoLLM:
    """Kalit yozilmagan bo'lsa ham oyna ochiladi, faqat suhbat ishlamaydi."""

    def __init__(self, problem: str):
        self.problem = problem

    def chat(self, system: str, messages: list, tools: list) -> LLMReply:
        raise LLMError(self.problem)


QUOTA_ZONE = ZoneInfo("America/Los_Angeles")  # Gemini limiti u yerda yarim tunda yangilanadi


def quota_day(model: str) -> str:
    """So'rov qaysi kunning limitiga kiradi."""
    return (now().astimezone(QUOTA_ZONE) if model.startswith("gemini") else now()).date().isoformat()


def quota_reset() -> str:
    """Gemini limiti yangilanadigan soat, Toshkent vaqtida."""
    tomorrow = now().astimezone(QUOTA_ZONE).date() + timedelta(days=1)
    midnight = datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=QUOTA_ZONE)
    return f"{midnight.astimezone(now().tzinfo):%H:%M}"


class App:
    """Oynaning hamma amallari. HTTP haqida hech narsa bilmaydi."""

    def __init__(
        self,
        llm: LLM,
        storage: Storage,
        folder: Path,
        account: TelegramAccount | None = None,
        env_file: Path | None = None,
        social: Social | None = None,
    ):
        self.storage = storage
        self._set_llm(llm)
        self.folder = folder  # profile.md turadigan papka
        self.env_file = env_file or folder / ".env"  # oynada kiritilgan kalit shu yerga yoziladi
        self.closed = threading.Event()  # "Zukkobekni yopish" bosildi
        self.voice_key = ""  # GEMINI_API_KEY bo'lsa, javoblarni Gemini ovozi o'qiydi
        self.telegram_on = False  # start_telegram ishga tushirganda True bo'ladi
        self.bot_name = ""  # masalan @mening_botim
        self.bot: TelegramBot | None = None
        self.telegram_lock: socket.socket | None = None
        self.social = social or Social()
        self.account = account or TelegramAccount()
        self.pages = WebTools()
        self.tools = build_tools(storage, getattr(llm, "see", None), self.account, self.pages, self.social)
        self.busy = threading.Lock()  # bir vaqtda bitta savol
        self.question: dict[str, str] | None = None  # kutilayotgan ruxsat savoli
        self.answered = threading.Event()
        self.allowed = False
        self.new_chat()

    # ----- Model va limit -----

    def _set_llm(self, llm: LLM) -> None:
        """Yangi "miya". Har so'rovi sanab boriladi."""
        self.llm = llm
        llm.on_use = lambda model, tokens: self.storage.add_usage(quota_day(model), model, tokens)
        llm.on_limit = lambda model, daily: self.storage.finish_limit(quota_day(model), model, daily)

    def models(self) -> dict[str, Any]:
        """Model menyusi: tanlash mumkin bo'lganlari va bugun qancha ishlatilgani."""
        current = getattr(self.llm, "model", "")
        shared = isinstance(self.llm, SharedLLM)
        choices = [] if shared else next((m for m in MODELS.values() if current in [n for n, *_ in m]), None)
        if choices is None:  # .env da yozilgan boshqa model
            provider = "gemini" if current.startswith("gemini") else "claude" if current.startswith("claude") else ""
            choices = [(current, current, ""), *MODELS.get(provider, [])] if current else []
        return {
            "current": current,
            "effort": getattr(self.llm, "effort", ""),
            "resets": quota_reset() if current.startswith("gemini") else "",
            "choices": [
                {"id": model, "name": name, "about": about}
                | self.storage.get_usage(quota_day(model), model)
                for model, name, about in choices
            ],
        }

    def choose_model(self, model: str, effort: str) -> None:
        """Tanlovni .env ga yozadi. Suhbat davom etadi."""
        if model not in {choice["id"] for choice in self.models()["choices"]} or effort not in EFFORTS:
            raise AppError("Modelni ro'yxatdan tanlang.")
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            new = {"LLM_MODEL": model, "LLM_EFFORT": effort}
            llm = create_llm({**dotenv_values(self.env_file), **new})
            for field, value in new.items():
                set_key(self.env_file, field, value)
            self._use_llm(llm)
        except LLMError as error:
            raise AppError(str(error)) from error
        finally:
            self.busy.release()

    def _use_llm(self, llm: LLM) -> None:
        self._set_llm(llm)
        self._rebuild_tools()
        self.new_chat()

    def _rebuild_tools(self) -> None:
        see = getattr(self.llm, "see", None)
        self.tools = build_tools(self.storage, see, self.account, self.pages, self.social)

    def system_prompt(self) -> str:
        """Qoidalar, profil va tanlangan muomala uslubi."""
        settings = load_settings(self.folder)
        prompt = build_system_prompt(load_profile(self.folder), settings["name"], settings["lang"])
        return prompt + style_prompt(settings["style"])

    @property
    def lang(self) -> str:
        return load_settings(self.folder)["lang"]

    def translate(self, text: str) -> str:
        """Dastur xabarini foydalanuvchi tanlagan tilga o'giradi."""
        return translate(text, self.lang)

    def is_readable(self, text: str) -> bool:
        return has_right_letters(text, self.lang)

    def set_language(self, lang: str) -> None:
        """Oyna, javoblar, ovoz va yangiliklar tilini almashtiradi. Suhbat saqlanib qoladi."""
        settings = load_settings(self.folder)
        self.save_settings(settings["voice"], settings["style"], lang=lang)

    def new_chat(self) -> None:
        news.use_language(self.lang)
        self.agent = Agent(
            self.llm,
            self.tools,
            self.system_prompt(),
            self.ask_permission,
            context=self.context,
            translate=self.translate,
            ready_answers=self.lang == "uz",
            is_readable=self.is_readable,
        )
        self.agent.messages = load_chat(self.storage, CHAT)  # saqlangan suhbat davom etadi

    def context(self) -> str:
        """Har savolda LLM ko'radigan ma'lumot, Telegram holati bilan."""
        bot = (
            f"sening Telegram boting {self.bot_name} ishlayapti, foydalanuvchi telefonidan "
            "ham sen bilan shu bot orqali gaplashadi. Bot faqat unga javob beradi"
            if self.telegram_on
            else "bu oynada Telegram bot ishlamayapti"
        )
        account = (
            "ulangan, send_telegram kontaktlarga yozadi"
            if self.account.ready
            else "bu versiyada ulab bo'lmaydi"
            if INSTALLED
            else "hali ulanmagan. Xabar yozish so'ralsa, terminalda "
            "`python telegram_account.py` ni bir marta ishga tushirish kerakligini ayt"
        )
        return (
            f"{current_context(self.storage)}\n\n"
            f"Telegram bot: {bot}.\nFoydalanuvchining Telegram akkaunti: {account}."
        )

    # ----- Suhbat -----

    def chat(self, text: str, picture: str = "") -> dict[str, Any]:
        """picture: rasm fayli base64 ko'rinishida."""
        if not text.strip():
            raise AppError("Savolni yozing.")
        address = self._picture_address(picture) if picture else ""
        if not self.busy.acquire(blocking=False):
            raise AppError("Avvalgi savolga javob tayyorlanmoqda. Biroz kuting.")
        try:
            return self._answer(text.strip(), address)
        finally:
            self.busy.release()

    def _answer(self, text: str, picture: str) -> dict[str, Any]:
        start = len(self.agent.messages)
        self.pages.allow_links(text)
        try:
            answer = self.agent.ask(text, picture)
            turn = self.agent.messages[start:]
            self.storage.add_turn(CHAT, dump_turn(turn))
            model = getattr(self.llm, "model", "")
            used = getattr(self.llm, "answered_by", model)
            return {"answer": answer, "steps": self._steps(turn), "backup": used if used != model else ""}
        except Exception:
            del self.agent.messages[start:]  # javobsiz savol keyingi suhbatni buzmasin
            raise

    def _picture_address(self, picture: str) -> str:
        if isinstance(self.llm, SharedLLM):
            raise AppError(
                "Rasmni tushunish uchun o'z bepul kalitingiz kerak. Uni Sozlamalar sahifasida qo'shing."
            )
        data = base64.b64decode(picture, validate=True)
        kind = image_kind(data)
        if kind is None:
            raise AppError("Bu rasm emas. JPG, PNG yoki WEBP tanlang.")
        return f"data:{kind};base64,{picture}"

    def retry(self) -> dict[str, Any]:
        """Oxirgi savolga yangi javob. Amal bajarilgan bo'lsa, takrorlanmaydi: vazifa ikki marta yozilardi."""
        if not self.busy.acquire(blocking=False):
            raise AppError("Avvalgi savolga javob tayyorlanmoqda. Biroz kuting.")
        try:
            turns = split_turns(self.agent.messages)
            if not turns or any(isinstance(m, ToolResults) for m in turns[-1]):
                raise AppError("Bu javobni takrorlab bo'lmaydi. Savolni qayta yozing.")
            question = turns[-1][0].text
            picture = ""
            if isinstance(question, list):
                picture, question = question[1]["image_url"]["url"], question[0]["text"]
            del self.agent.messages[-len(turns[-1]) :]
            try:
                result = self._answer(question, picture)
            except Exception:
                self.agent.messages += turns[-1]
                raise
            self.storage.delete_turn_before_last(CHAT)
            return result
        finally:
            self.busy.release()

    def stop(self) -> None:
        """Javobni to'xtatadi. Ruxsat kutilayotgan bo'lsa, "yo'q" deb hisoblanadi."""
        self.agent.stopping.set()
        self.allowed = False
        self.answered.set()

    # ----- Eski suhbatlar -----

    def chats(self) -> list[dict[str, str]]:
        """Saqlab qo'yilgan suhbatlar: birinchi savoli va sanasi."""
        result = []
        for row in self.storage.list_chats(f"{CHAT}:"):
            try:
                title = load_turn(row["messages"])[0].text
            except (ValueError, KeyError, TypeError, IndexError, AttributeError):
                title = "..."
            result.append({"id": row["chat"], "title": title[:80], "at": row["chat"].partition(":")[2][:16]})
        return result

    def _put_away(self) -> None:
        """Hozirgi suhbatni ro'yxatga olib qo'yadi."""
        self.storage.rename_chat(CHAT, f"{CHAT}:{now():%Y-%m-%d %H:%M:%S.%f}")

    def _check_chat(self, chat: str) -> None:
        if chat not in {row["chat"] for row in self.storage.list_chats(f"{CHAT}:")}:
            raise AppError("Bu suhbat topilmadi.")

    def open_chat(self, chat: str) -> None:
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            self._check_chat(chat)
            self._put_away()
            self.storage.rename_chat(chat, CHAT)
            self.new_chat()
        finally:
            self.busy.release()

    def delete_chat(self, chat: str) -> None:
        self._check_chat(chat)
        self.storage.clear_turns(chat)

    def history(self) -> list[dict[str, Any]]:
        """Saqlangan suhbat, oyna ochilganda ko'rsatish uchun."""
        return [
            {"question": turn[0].text, "answer": turn[-1].text, "steps": self._steps(turn)}
            for turn in split_turns(load_chat(self.storage, CHAT))
        ]

    def _steps(self, turn: list[Message]) -> list[dict[str, Any]]:
        """Shu javob uchun bajarilgan amallar va ularning natijalari."""
        steps: list[dict[str, Any]] = []
        calls: dict[str, Any] = {}
        for message in turn:
            if isinstance(message, LLMReply):
                calls = {call.id: call.arguments for call in message.tool_calls}
            elif isinstance(message, ToolResults):
                for r in message.results:
                    steps.append(
                        {
                            "tool": r.name,
                            "arguments": calls.get(r.call_id),
                            "result": self.translate(r.content),
                            "failed": r.is_error,
                        }
                    )
        return steps

    def ask_permission(self, question: str) -> bool:
        """Savolni oynaga chiqaradi va tugma bosilishini kutadi."""
        self.allowed = False
        self.answered.clear()
        self.question = {"id": secrets.token_hex(8), "text": self.translate(question)}
        try:
            return self.answered.wait(CONFIRM_SECONDS) and self.allowed
        finally:
            self.question = None

    def answer_permission(self, question_id: str, allow: bool) -> None:
        question = self.question
        if question is None or question["id"] != question_id:
            raise AppError("Bu savol eskirgan.")
        self.allowed = allow is True
        self.answered.set()

    def restart_chat(self) -> None:
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            self._put_away()
            self.new_chat()
        finally:
            self.busy.release()

    # ----- Ma'lumotlar -----

    def state(self) -> dict[str, Any]:
        """Oynada ko'rinadigan hamma narsa."""
        self.storage.roll_reminders(now())
        return {
            "today": today().isoformat(),
            "llm_problem": getattr(self.llm, "problem", ""),
            "model": getattr(self.llm, "model", ""),
            "models": self.models(),
            "shared": isinstance(self.llm, SharedLLM),  # kalitsiz, umumiy limit bilan
            "pictures": getattr(self.llm, "pictures", False),
            "question": self.question,
            "dates": [
                dict(r) | {"days": (date.fromisoformat(r["date"]) - today()).days}
                for r in self.storage.list_dates()
            ],
            "tasks": [dict(r) for r in self.storage.list_tasks()],
            "reminders": [dict(r) for r in self.storage.list_reminders()],
            "due": [r["id"] for r in self.storage.list_reminders(until=now())],
            "notes": [dict(r) for r in self.storage.search_notes("")],
            "corrections": [dict(r) for r in self.storage.list_corrections()],
            "documents": [dict(r) for r in self.storage.list_documents()],
            "own_voice": self.own_voice() is not None,
            "profile": load_profile(self.folder),
            "settings": load_settings(self.folder),
            "voices": list(VOICES),
            "connections": self.connections(),
            "social": self.social.status(),
            "youtube_client": CLIENT_ID,
            "installed": INSTALLED,
            "autostart": autostart.is_on(),
            "backup": (backup.list_backups(self.folder) or [""])[-1],
        }

    def connections(self) -> dict[str, bool]:
        """Ulanishlar holati. Kalitlarning o'zi ko'rsatilmaydi, faqat bor-yo'qligi."""
        return {
            "ai": not isinstance(self.llm, NoLLM),
            "voice": bool(self.voice_key),
            "telegram": self.telegram_on,
            "account": self.account.ready,
        }

    def connect(self, provider: str, key: str, name: str | None = None) -> None:
        """Oynada kiritilgan kalitni sinaydi va .env ga yozadi. Kalit qaytarib ko'rsatilmaydi."""
        if provider != SHARED and provider not in KEYS:
            raise AppError("AI xizmatini ro'yxatdan tanlang.")
        key = key.strip()
        if provider != SHARED and (
            not re.fullmatch(r"[A-Za-z0-9._-]{20,300}", key) or not key.startswith(KEYS[provider][1])
        ):
            raise AppError("Bu kalitga o'xshamaydi. Uni to'liq, bo'sh joysiz nusxalang.")
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            new = {"LLM_PROVIDER": provider}
            if provider != SHARED:
                new |= {"LLM_MODEL": DEFAULT_MODELS[provider], "LLM_EFFORT": "", KEYS[provider][0]: key}
            llm = create_llm(new)
            llm.chat("Bitta so'z bilan javob ber.", [UserMessage("Salom")], [])
            if name is not None:
                settings = load_settings(self.folder)
                save_settings(self.folder, settings["voice"], settings["style"], name)
            self.env_file.parent.mkdir(parents=True, exist_ok=True)
            for field, value in new.items():
                set_key(self.env_file, field, value)
            if provider == "gemini":
                self.voice_key = key
            self._use_llm(llm)
        except (LLMError, SettingsError) as error:
            raise AppError(str(error)) from error
        finally:
            self.busy.release()

    # ----- Ijtimoiy tarmoqlar -----

    def connect_social(self, service: str, token: str, owner: str = "") -> str:
        """Token'ni sinaydi va .env ga yozadi. Token oynaga qaytarilmaydi."""
        if service not in ENV:
            raise AppError("Xizmatni ro'yxatdan tanlang.")
        owner = owner.strip()
        if service == "telegram" and not re.fullmatch(r"[0-9]{4,15}", owner):
            raise AppError("Telegram ID'ingiz raqam bo'ladi.")
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            name = self.social.check(service, token)
            new = {ENV[service]: token.strip()}
            if service == "telegram":
                self.stop_telegram()
                new["TELEGRAM_OWNER_ID"] = owner
            self.env_file.parent.mkdir(parents=True, exist_ok=True)
            for field, value in new.items():
                set_key(self.env_file, field, value)
            self.social.tokens[service] = token.strip()
            if service == "telegram":
                start_telegram(new, self)
            self._tools_changed()
            return name
        except SocialError as error:
            raise AppError(str(error)) from error
        finally:
            self.busy.release()

    def connect_youtube(self, token: str, seconds: int) -> None:
        try:
            self.social.set_youtube(token, seconds)
        except SocialError as error:
            raise AppError(str(error)) from error
        self._tools_changed()

    def disconnect_social(self, service: str) -> None:
        if service not in NAMES:
            raise AppError("Xizmatni ro'yxatdan tanlang.")
        if service == "telegram":
            self.stop_telegram()
        if service in ENV and self.env_file.exists():
            set_key(self.env_file, ENV[service], "")
        self.social.disconnect(service)
        self._tools_changed()

    def stop_telegram(self) -> None:
        if self.bot:
            self.bot.stop.set()
        if self.telegram_lock:
            self.telegram_lock.close()
        self.bot, self.telegram_lock, self.telegram_on = None, None, False

    def _tools_changed(self) -> None:
        """Suhbat uzilmaydi, keyingi savol yangi tool'lar bilan ketadi."""
        self._rebuild_tools()
        self.agent.tools = self.tools

    def save_settings(
        self, voice: str, style: str, name: str | None = None, lang: str | None = None
    ) -> None:
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            save_settings(self.folder, voice, style, name, lang)
            self.new_chat()
        except SettingsError as error:
            raise AppError(str(error)) from error
        finally:
            self.busy.release()

    def use_tool(self, name: str, arguments: Any) -> str:
        """Tugma bosilganda o'sha tool ishlaydi, tekshiruvlar ham o'sha."""
        if name not in BUTTON_TOOLS:
            raise AppError("Bu amalga ruxsat yo'q.")
        # Bu yerda foydalanuvchining o'zi tugmani bosib tasdiqlagan.
        return run_tool(self.tools, name, arguments, confirm=lambda question: True)

    def add_date(self, day: str, name: str) -> None:
        """Muhim sana. Agent uni keyingi savoldan boshlab biladi."""
        name = " ".join(name.split())
        if not name or len(name) > 100:
            raise AppError("Voqea nomini yozing, 100 belgidan oshmasin.")
        try:
            self.storage.add_date(check_iso_date(day), name)
        except ValueError as error:
            raise AppError("Sanani tanlang.") from error

    def delete_note(self, note_id: int) -> None:
        self.storage.delete_note(note_id)

    def add_document(self, name: str, content: str) -> None:
        name = Path(name.replace("\\", "/")).name[:120]
        data = base64.b64decode(content, validate=True)
        self.storage.add_document(name, today(), read_document(name, data))

    def avatar(self) -> tuple[bytes, str]:
        """Foydalanuvchi rasmi. Yuklanmagan bo'lsa, robot yuzi."""
        path = self.folder / "avatar"
        if path.exists():
            data = path.read_bytes()
            if kind := image_kind(data):
                return data, kind
        name, kind = FILES["/robot.svg"]
        return (WEB / name).read_bytes(), kind

    def reset_avatar(self) -> None:
        """Rasmni o'chirmaydi: avatar-eski nomiga ko'chiradi, robot qaytadi."""
        path = self.folder / "avatar"
        if path.exists():
            path.replace(self.folder / "avatar-eski")

    def save_avatar(self, content: str) -> None:
        data = base64.b64decode(content, validate=True)
        if len(data) > MAX_FILE_SIZE or image_kind(data) is None:
            raise AppError("JPG, PNG yoki WEBP rasm tanlang, 10 MB gacha.")
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "avatar").write_bytes(data)

    def save_profile(self, text: str) -> None:
        if len(text) > 4000:
            raise AppError("Profil 4000 belgidan oshmasin.")
        # Profil system prompt'ga kiradi, shuning uchun agent qayta yaratiladi.
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / "profile.md"
            path.write_text(text.strip(), encoding="utf-8")
            self.new_chat()
        finally:
            self.busy.release()

    def news(self) -> list[dict[str, str]]:
        return [
            {
                "title": a.title,
                "link": a.link,
                "source": a.source,
                "time": f"{a.time:%Y-%m-%d %H:%M}",
            }
            for a in news.get_articles()[:25]
        ]

    def speech_parts(self, text: str) -> list[tuple[str, str]]:
        """O'qiladigan bo'laklar. Tuzatilgan talaffuzlar ham hisobga olinadi."""
        return split_languages(text, self.learned_words(), self.lang)

    def learned_words(self) -> dict[str, str]:
        learned = self.storage.list_corrections("talaffuz")
        return {c["wrong"]: c["right"] for c in learned}

    def speech_stream(self, text: str) -> Iterator[bytes]:
        """Gemini ovozi. Bo'sh bo'lsa, oyna kompyuterdagi ovozlarga o'tadi."""
        text = speech_text(text, self.learned_words(), self.lang)
        if self.voice_key and text and self.own_voice() is None:
            try:
                yield from read_aloud(text, self.voice_key, load_settings(self.folder)["voice"])
            except GeminiVoiceError as error:
                print(f"Gemini ovozi ishlamadi: {error}")

    def speech(self, lang: str, text: str) -> str:
        """WAV ovoz, JSON ichida yuborish uchun base64 ko'rinishida."""
        return base64.b64encode(make_speech(lang, text, self.own_voice())).decode()

    def own_voice(self) -> my_voice.Voice | None:
        """Foydalanuvchining ovozi. Yozilmagan bo'lsa, None."""
        return my_voice.load(self.folder / "voice.npz")

    def save_voice(self, content: str) -> None:
        audio = my_voice.read_recording(base64.b64decode(content, validate=True))
        try:
            voice = my_voice.get_voice(audio)
        except Exception as error:  # model yuklanmadi yoki xotira yetmadi
            raise VoiceError(
                "Ovoz modeli ishlamadi. Birinchi marta u internetdan yuklanadi (450 MB): "
                "internetni, diskdagi joyni tekshiring va keraksiz dasturlarni yoping."
            ) from error
        self.folder.mkdir(parents=True, exist_ok=True)
        my_voice.save(voice, self.folder / "voice.npz")
        (self.folder / "voice.bin").unlink(missing_ok=True)  # eski versiya fayli

    def original_voice(self) -> str:
        voice = self.own_voice()
        if voice is None:
            raise AppError("Avval ovozingizni yozing.")
        return base64.b64encode(original_speech(voice)).decode()

    def delete_voice(self) -> None:
        for name in ("voice.npz", "voice.bin"):  # ikkinchisi eski versiyadan
            (self.folder / name).unlink(missing_ok=True)

    def handle(self, path: str, body: dict[str, Any]) -> Any:
        """So'rovni kerakli amalga yo'naltiradi."""
        match path:
            case "/api/state":
                return self.state()
            case "/api/chat":
                return self.chat(str(body["text"]), str(body.get("picture") or ""))
            case "/api/model":
                return self.choose_model(str(body["model"]), str(body.get("effort") or ""))
            case "/api/retry":
                return self.retry()
            case "/api/stop":
                return self.stop()
            case "/api/chats":
                return self.chats()
            case "/api/chats/open":
                return self.open_chat(str(body["id"]))
            case "/api/chats/delete":
                return self.delete_chat(str(body["id"]))
            case "/api/confirm":
                return self.answer_permission(str(body["id"]), body["allow"])
            case "/api/history":
                return self.history()
            case "/api/autostart":
                return autostart.switch(body["on"] is True)
            case "/api/restart":
                return self.restart_chat()
            case "/api/tool":
                return self.use_tool(str(body["name"]), body["arguments"])
            case "/api/reminder/close":
                return self.storage.close_reminder(int(body["id"]))
            case "/api/date/add":
                return self.add_date(str(body["date"]), str(body["name"]))
            case "/api/date/delete":
                return self.storage.delete_date(int(body["id"]))
            case "/api/note/delete":
                return self.delete_note(int(body["id"]))
            case "/api/document/add":
                return self.add_document(str(body["name"]), str(body["content"]))
            case "/api/document/delete":
                return self.storage.delete_document(int(body["id"]))
            case "/api/correction/delete":
                return self.storage.delete_correction(int(body["id"]))
            case "/api/avatar/reset":
                return self.reset_avatar()
            case "/api/avatar":
                return self.save_avatar(str(body["content"]))
            case "/api/voice/save":
                return self.save_voice(str(body["content"]))
            case "/api/voice/original":
                return self.original_voice()
            case "/api/voice/delete":
                return self.delete_voice()
            case "/api/profile":
                return self.save_profile(str(body["text"]))
            case "/api/settings":
                name = body.get("name")
                return self.save_settings(
                    str(body["voice"]),
                    str(body.get("style", "")),
                    None if name is None else str(name),
                )
            case "/api/language":
                return self.set_language(str(body["lang"]))
            case "/api/connect":
                name = body.get("name")
                return self.connect(
                    str(body["provider"]), str(body["key"]), None if name is None else str(name)
                )
            case "/api/social/connect":
                return self.connect_social(
                    str(body["service"]), str(body["token"]), str(body.get("owner", ""))
                )
            case "/api/social/youtube":
                return self.connect_youtube(str(body["token"]), int(body["seconds"]))
            case "/api/social/disconnect":
                return self.disconnect_social(str(body["service"]))
            case "/api/quit":
                return self.closed.set()
            case "/api/speech":
                return self.speech(str(body["lang"]), str(body["text"]))
            case "/api/speech/parts":
                return self.speech_parts(str(body["text"]))
            case "/api/news":
                return self.news()
        raise AppError("Bunday amal yo'q.")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows'da True bo'lsa, ikki dastur bitta portni egallab olishi mumkin.
    allow_reuse_address = os.name != "nt"

    def __init__(self, app: App, port: int = PORT):
        super().__init__(("127.0.0.1", port), Handler)
        self.app = app
        # Boshqa saytlar bizning nomimizdan so'rov yubora olmasligi uchun maxfiy belgi.
        self.token = secrets.token_urlsafe(32)
        self.hosts = {f"{h}:{self.server_port}" for h in ("127.0.0.1", "localhost")}


class Handler(BaseHTTPRequestHandler):
    server: Server

    def do_GET(self) -> None:
        if self.headers.get("Host") not in self.server.hosts:
            return self._send(403, b"", "text/plain")
        path = self.path.partition("?")[0]
        if path == "/avatar":
            data, kind = self.server.app.avatar()
            return self._send(200, data, kind)
        if path not in FILES:
            return self._send(404, b"", "text/plain")
        name, kind = FILES[path]
        if path == "/lang.js":
            text = json.dumps(words(self.server.app.lang), ensure_ascii=False)
            return self._send(200, f"const WORDS = {text};".encode(), kind)
        data = (WEB / name).read_bytes()
        if name == "index.html":
            data = data.replace(b"{{TOKEN}}", self.server.token.encode())
            data = data.replace(b"{{LANG}}", self.server.app.lang.encode())
        self._send(200, data, kind)

    def do_POST(self) -> None:
        token = self.headers.get("X-Token", "")
        if self.headers.get("Host") not in self.server.hosts or not (
            secrets.compare_digest(token.encode(), self.server.token.encode())
        ):
            return self._error(403, "Sahifani yangilang.")
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= MAX_BODY:
                raise AppError("Fayl juda katta. 10 MB dan kichik fayl tanlang.")
            body = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(body, dict):
                raise AppError("So'rov noto'g'ri.")
            if self.path == "/api/speech/stream":
                return self._stream(self.server.app.speech_stream(str(body["text"])))
            self._json(200, {"result": self.server.app.handle(self.path, body)})
        except (
            AppError,
            ToolError,
            DocumentError,
            VoiceError,
            news.NewsError,
            my_voice.RecordingError,
            autostart.AutostartError,
        ) as error:
            self._error(400, str(error))
        except (KeyError, ValueError, TypeError, binascii.Error):
            self._error(400, "So'rov noto'g'ri.")
        except ConnectionError:
            pass  # sahifa yopilgan: javobni kutayotgan odam yo'q
        except Exception as error:  # masalan, disk to'lgan yoki baza band
            print(f"Kutilmagan xato ({self.path}): {type(error).__name__}: {error}")
            place = "zukkobek.log" if INSTALLED else "terminal"
            self._error(500, f"Kutilmagan xato bo'ldi. Tafsiloti: {place}.")

    def _stream(self, pieces: Iterator[bytes]) -> None:
        """Ovozni kelishi bilan yuboradi. Uzunligi oldindan noma'lum."""
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            for piece in pieces:
                self.wfile.write(piece)
        except ConnectionError:
            pass  # foydalanuvchi ovozni to'xtatdi
        except Exception as error:  # sarlavha ketgan, endi xato javobini yuborib bo'lmaydi
            print(f"Ovoz uzildi: {type(error).__name__}")
        finally:
            pieces.close()  # Google bilan aloqa ham uziladi

    def _error(self, status: int, text: str) -> None:
        self._json(status, {"error": self.server.app.translate(text)})

    def _json(self, status: int, value: Any) -> None:
        data = json.dumps(value, ensure_ascii=False).encode()
        self._send(status, data, "application/json; charset=utf-8")

    def _send(self, status: int, data: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            # accounts.google.com: faqat YouTube'ga ruxsat berish oynasi uchun
            "default-src 'self'; script-src 'self' https://accounts.google.com/gsi/client; "
            "connect-src 'self' https://accounts.google.com/gsi/; frame-src https://accounts.google.com/gsi/; "
            "img-src 'self' blob:; media-src blob:; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: Any) -> None:
        pass  # har bir so'rovni terminalga yozmaymiz


def start_telegram(env: Mapping[str, str | None], app: App) -> bool:
    """Botni fon oqimida ishga tushiradi. Internet hali yo'q bo'lsa, kutib turadi.

    True: bot ishlayapti yoki internetni kutyapti.
    """
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    owner = (env.get("TELEGRAM_OWNER_ID") or "").strip()
    if not token and not owner:
        return False  # sozlanmagan: bot o'chiq
    if not token or not owner.isdigit():
        print("Telegram: .env da TELEGRAM_BOT_TOKEN va TELEGRAM_OWNER_ID (raqam) to'liq bo'lishi kerak.")
        return False
    # Bitta token bilan faqat bitta bot ishlasin: ikkinchi oyna uchun port band bo'ladi.
    try:
        lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        lock.bind(("127.0.0.1", TELEGRAM_LOCK_PORT))
    except OSError:
        print("Telegram boshqa oynada allaqachon ishlayapti.")
        return False
    app.telegram_lock = lock  # jarayon tugaguncha ochiq turadi

    # Telegram xabarlari uchun alohida agent: tasdiq so'raydigan amal (o'chirish) rad etiladi.
    agent = Agent(
        app.llm,
        app.tools,
        app.system_prompt(),
        deny,
        translate=app.translate,
        is_readable=app.is_readable,
        context=lambda: app.context()
        + "\nHozir foydalanuvchi telefondan yozyapti: tasdiq so'raydigan amallar (xabar yuborish, "
        "ekranga qarash, o'chirish, ilova ochish, qoida saqlash) faqat kompyuterdagi oynada bajariladi.",
    )
    agent.messages = load_chat(app.storage, "telegram")
    lock = threading.Lock()

    def answer(text: str) -> str:
        with lock:
            start = len(agent.messages)
            # Sozlamalardagi o'zgarish (kalit, ism, uslub) darrov ishlasin.
            agent.llm, agent.tools, agent.system = app.llm, app.tools, app.system_prompt()
            agent.ready_answers = app.lang == "uz"
            app.pages.allow_links(text)
            reply = agent.ask(text.strip())
            app.storage.add_turn("telegram", dump_turn(agent.messages[start:]))
            return reply

    def reset() -> None:
        with lock:
            app.storage.clear_turns("telegram")
            agent.messages = []

    bot = TelegramBot(token, int(owner), answer, reset=reset, translate=app.translate)
    bot.other = lambda *message: app.social.inbox.append(message)
    bot.stop = stop = threading.Event()  # "Uzish" bosilsa, bot va eslatmalar to'xtaydi
    app.bot = bot

    def remind() -> None:
        while not stop.is_set():
            try:
                app.storage.roll_reminders(now())
                send_due_reminders(app.storage, lambda text: bot.send(int(owner), app.translate(text)), now)
            except Exception:
                pass  # tarmoq uzilsa, keyingi urinishda yana yuboriladi
            threading.Event().wait(30)

    def connect() -> bool | None:
        """True: ulandi. False: token noto'g'ri. None: internet yo'q."""
        try:
            app.bot_name = "@" + bot.call("getMe").get("username", "")
        except RuntimeError:  # Telegram javob berdi, lekin rad etdi
            print("Telegram: token ishlamadi. BotFather'dan yangi token oling va .env ga yozing.")
            return False
        except Exception:
            return None
        app.telegram_on = True
        threading.Thread(target=bot.run, daemon=True).start()
        threading.Thread(target=remind, daemon=True).start()
        print("Telegram bot ishga tushdi: faqat sizning hisobingizga javob beradi.")
        return True

    def keep_trying() -> None:
        while not stop.is_set() and connect() is None:
            threading.Event().wait(TELEGRAM_RETRY)

    connected = connect()
    if connected is None:
        print("Telegram: internet yo'q, ulanishni kutyapman.")
        threading.Thread(target=keep_trying, daemon=True).start()
    return connected is not False


def keep_backups(storage: Storage, folder: Path) -> None:
    """Fon oqimi: har kuni bitta zaxira nusxa. Xato agentni to'xtatmaydi."""
    while True:
        try:
            backup.make_backup(storage, folder, today())
        except (OSError, sqlite3.Error) as error:
            print(f"Zaxira nusxa olinmadi: {error}")
        threading.Event().wait(3600)


def is_open(port: int) -> bool:
    """Shu portda Zukkobek allaqachon ochiqmi?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as page:
            return b"<title>Zukkobek</title>" in page.read(5000)
    except (OSError, ValueError):
        return False


def show_open_window() -> None:
    """Dastur ikkinchi marta bosildi: ishlab turganining oynasini ochadi."""
    for _ in range(10):  # birinchisi hali ishga tushayotgan bo'lishi mumkin
        for port in range(PORT, PORT + 3):
            if is_open(port):
                return open_window(f"http://127.0.0.1:{port}")
        threading.Event().wait(1)
    show_error("Zukkobek ochilyapti, lekin javob bermayapti. Birozdan keyin yana urinib ko'ring.")


def main() -> int:
    if INSTALLED:
        if not prepare():
            return 0
        if not is_first():
            show_open_window()
            return 0
        use_log_file()
    parser = argparse.ArgumentParser(description="Zukkobek: brauzer oynasi")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--no-browser", action="store_true", help="brauzerni o'zi ochmasin"
    )
    parser.add_argument(
        "--telegram",
        action="store_true",
        help="faqat Telegram botni ishga tushiradi, oyna ochilmaydi",
    )
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if not args.telegram and is_open(args.port):
        url = f"http://127.0.0.1:{args.port}"
        print(f"Zukkobek allaqachon ochiq: {url}\nQayta ishga tushirish uchun avval uning terminal oynasini yoping.")
        if not args.no_browser:
            open_window(url)
        return 0

    env = dotenv_values(ENV_FILE)
    try:
        dates = parse_important_dates(env.get("IMPORTANT_DATES") or "")
    except ValueError as error:
        show_error(f"Sozlamada xato: {error}")
        return 1
    try:
        llm: LLM = create_llm(env)
    except LLMError as error:
        print(f"Suhbat hozircha ishlamaydi: {error}")
        llm = NoLLM(str(error))

    try:
        storage = Storage(DATA / "agent.db")
    except sqlite3.DatabaseError as error:
        show_error(f"Baza ochilmadi: {error}\nZaxira nusxalar: {DATA / 'zaxira'}")
        return 1
    storage.import_dates(dates)
    try:
        app = App(llm, storage, DATA, TelegramAccount.from_env(env), ENV_FILE, Social(env))
        app.voice_key = (env.get("GEMINI_API_KEY") or "").strip()
        telegram = start_telegram(env, app)
    except OSError:
        show_error("Telegram yoki ma'lumotlar bilan xato bo'ldi.")
        storage.close()
        return 1

    threading.Thread(target=keep_backups, args=(storage, DATA), daemon=True).start()
    threading.Thread(target=watch, args=(Alarm(storage, now), DATA), daemon=True).start()

    if args.telegram:
        # Oyna kerak emas: faqat bot ishlaydi, Ctrl+C bilan to'xtatiladi.
        if not telegram:
            print("Telegram ishga tushmadi: .env dagi TELEGRAM_BOT_TOKEN va TELEGRAM_OWNER_ID ni tekshiring, yoki bot boshqa oynada ishlayotgan bo'lishi mumkin.")
            storage.close()
            return 1
        print("Faqat Telegram rejimi. To'xtatish uchun Ctrl+C.")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            print("Xayr!")
        finally:
            storage.close()
        return 0

    # Port band bo'lsa, keyingi bo'sh portni olamiz (10 tagacha).
    server = None
    for port in range(args.port, args.port + 10):
        try:
            server = Server(app, port)
            break
        except OSError:
            continue
    if server is None:
        show_error(f"{args.port}–{args.port + 9} portlari band. Boshqa dasturlarni yoping yoki --port bilan boshqa raqam bering.")
        storage.close()
        return 1

    url = f"http://127.0.0.1:{server.server_port}"
    print(f"Zukkobek oynasi: {url}\nTo'xtatish uchun Ctrl+C ni bosing.")
    # Gemini ovozi bo'lsa, og'ir modellar faqat zaxira: xotirani band qilmaymiz.
    # O'rnatilgan dasturda 500 MB so'ramasdan yuklanmaydi: birinchi ovozda yuklanadi.
    if (not app.voice_key and not INSTALLED) or app.own_voice():
        threading.Thread(target=warm_up, args=(app.own_voice(),), daemon=True).start()
    if not args.no_browser:
        open_window(url)
    threading.Thread(target=lambda: (app.closed.wait(), server.shutdown()), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Xayr!")
    finally:
        server.server_close()
        storage.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
