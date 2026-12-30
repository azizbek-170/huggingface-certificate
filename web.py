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
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from dotenv import dotenv_values, set_key

import autostart
import backup
import news
from agent import Agent
from history import dump_turn, load_chat, split_turns
from i18n import has_right_letters, translate, words
from documents import MAX_FILE_SIZE, DocumentError, read_document
from settings import VOICES, SettingsError, load_settings, save_settings, style_prompt
from desktop import is_first, open_window, prepare, show_error, use_log_file
from llm import (
    DEFAULT_MODELS,
    KEYS,
    LLM,
    LLMError,
    LLMReply,
    Message,
    ToolResults,
    UserMessage,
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
from telegram_bot import TelegramBot, send_due_reminders
from voice import my_voice
from voice.gemini import GeminiVoiceError, read_aloud
from voice.local import VoiceError, make_speech, original_speech, warm_up
from voice.pronounce import speech_text, split_languages

WEB = ROOT / "web"
PORT = 8040 if INSTALLED else 8020  # ikkalasi birga ochilsa ham aralashmaydi
TELEGRAM_RETRY = 30  # soniya: internet bo'lmasa, shuncha kutib qayta uriniladi
TELEGRAM_LOCK_PORT = 47291  # faqat bitta jarayon Telegram botini ushlab turadi
MAX_BODY = MAX_FILE_SIZE * 4 // 3 + 10_000  # base64 faylni uchdan birga kattalashtiradi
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


class App:
    """Oynaning hamma amallari. HTTP haqida hech narsa bilmaydi."""

    def __init__(
        self,
        llm: LLM,
        storage: Storage,
        folder: Path,
        account: TelegramAccount | None = None,
        env_file: Path | None = None,
    ):
        self.llm = llm
        self.storage = storage
        self.folder = folder  # profile.md turadigan papka
        self.env_file = env_file or folder / ".env"  # oynada kiritilgan kalit shu yerga yoziladi
        self.closed = threading.Event()  # "Zukkobekni yopish" bosildi
        self.voice_key = ""  # GEMINI_API_KEY bo'lsa, javoblarni Gemini ovozi o'qiydi
        self.telegram_on = False  # start_telegram ishga tushirganda True bo'ladi
        self.bot_name = ""  # masalan @mening_botim
        self.account = account or TelegramAccount()
        self.tools = build_tools(storage, getattr(llm, "see", None), self.account)
        self.busy = threading.Lock()  # bir vaqtda bitta savol
        self.question: dict[str, str] | None = None  # kutilayotgan ruxsat savoli
        self.answered = threading.Event()
        self.allowed = False
        self.new_chat()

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
        self.agent.messages = load_chat(self.storage, "oyna")  # saqlangan suhbat davom etadi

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

    def chat(self, text: str) -> dict[str, Any]:
        if not text.strip():
            raise AppError("Savolni yozing.")
        if not self.busy.acquire(blocking=False):
            raise AppError("Avvalgi savolga javob tayyorlanmoqda. Biroz kuting.")
        start = len(self.agent.messages)
        try:
            answer = self.agent.ask(text.strip())
            turn = self.agent.messages[start:]
            self.storage.add_turn("oyna", dump_turn(turn))
            return {"answer": answer, "steps": self._steps(turn)}
        except Exception:
            del self.agent.messages[start:]  # javobsiz savol keyingi suhbatni buzmasin
            raise
        finally:
            self.busy.release()

    def history(self) -> list[dict[str, Any]]:
        """Saqlangan suhbat, oyna ochilganda ko'rsatish uchun."""
        return [
            {"question": turn[0].text, "answer": turn[-1].text, "steps": self._steps(turn)}
            for turn in split_turns(load_chat(self.storage, "oyna"))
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
            self.storage.clear_turns("oyna")
            self.new_chat()
        finally:
            self.busy.release()

    # ----- Ma'lumotlar -----

    def state(self) -> dict[str, Any]:
        """Oynada ko'rinadigan hamma narsa."""
        return {
            "today": today().isoformat(),
            "llm_problem": getattr(self.llm, "problem", ""),
            "model": getattr(self.llm, "model", ""),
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
        if provider not in KEYS:
            raise AppError("AI xizmatini ro'yxatdan tanlang.")
        key = key.strip()
        if not re.fullmatch(r"[A-Za-z0-9._-]{20,300}", key) or not key.startswith(KEYS[provider][1]):
            raise AppError("Bu kalitga o'xshamaydi. Uni to'liq, bo'sh joysiz nusxalang.")
        if not self.busy.acquire(blocking=False):
            raise AppError("Avval javob tugashini kuting.")
        try:
            new = {
                "LLM_PROVIDER": provider,
                "LLM_MODEL": DEFAULT_MODELS[provider],
                KEYS[provider][0]: key,
            }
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
            self.llm = llm
            self.tools = build_tools(self.storage, getattr(llm, "see", None), self.account)
            self.new_chat()
        except (LLMError, SettingsError) as error:
            raise AppError(str(error)) from error
        finally:
            self.busy.release()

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
                return self.chat(str(body["text"]))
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
            "default-src 'self'; media-src blob:; frame-ancestors 'none'; "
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
            reply = agent.ask(text.strip())
            app.storage.add_turn("telegram", dump_turn(agent.messages[start:]))
            return reply

    def reset() -> None:
        with lock:
            app.storage.clear_turns("telegram")
            agent.messages = []

    bot = TelegramBot(token, int(owner), answer, reset=reset, translate=app.translate)

    def remind() -> None:
        while True:
            try:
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
        while connect() is None:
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
        app = App(llm, storage, DATA, TelegramAccount.from_env(env), ENV_FILE)
        app.voice_key = (env.get("GEMINI_API_KEY") or "").strip()
        telegram = start_telegram(env, app)
    except OSError:
        show_error("Telegram yoki ma'lumotlar bilan xato bo'ldi.")
        storage.close()
        return 1

    threading.Thread(target=keep_backups, args=(storage, DATA), daemon=True).start()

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
