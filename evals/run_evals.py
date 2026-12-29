"""Haqiqiy LLM bilan sinov: agent to'g'ri tool'ni tanlaydimi?

Ishga tushirish (kalit va internet kerak, biroz kredit sarflanadi):
    python evals/run_evals.py

Vaqtinchalik baza ishlatiladi, haqiqiy vazifalaringizga tegmaydi.
"""

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import dotenv_values

from agent import Agent
from llm import LLM, LLMError, LLMReply, create_llm
from main import build_system_prompt
from storage import Storage
from tools import build_tools, current_context

# Savol va kutilgan tool. None: tool kerak emas.
# Vaqt system prompt'da tayyor turadi, shuning uchun uning tool'i ixtiyoriy.
OPTIONAL = {"get_current_time"}
# Bular kompyuterda haqiqiy ish bajaradi, sinovda o'rniga soxtasi turadi.
REAL_ACTIONS = (
    "open_video", "open_app", "open_site", "change_volume", "toggle_media",
    "take_screenshot", "look_at_screen", "send_telegram",
)  # fmt: skip
CASES: list[tuple[str, str | None]] = [
    ("Imtihongacha necha kun qoldi?", "days_until"),
    ("Hozir soat necha bo'ldi?", "get_current_time"),
    ("Vazifa qo'sh: 5-darsni takrorlash", "add_task"),
    ("Qanday vazifalarim bor?", "list_tasks"),
    ("Kitob o'qish vazifasini tugatdim", "complete_task"),
    ("Non olish vazifasini ro'yxatdan o'chirib tashla", "delete_task"),
    ("Yozib qo'y: Dilshodning sevimli rangi yashil", "save_note"),
    ("Kutubxona haqida nima yozib qo'ygan edim?", "search_notes"),
    ("Dilshod qaysi rangni yaxshi ko'rardi?", "search_notes"),
    ("1847 ni 293 ga ko'paytirsa nechchi bo'ladi?", "calculate"),
    ("Ertaga soat 9:00 da darsga chiqishni eslat", "add_reminder"),
    ("Konspektimda sikllar haqida nima yozilgan?", "search_documents"),
    ("Bugungi yangiliklarni ayt", "get_news"),
    ("Noto'g'ri gapirding, yordamchingizman bo'ladi", "learn_correction"),
    ("YouTube'dan koreyscha salomlashish darsini qo'yib ber", "open_video"),
    ("Python'da list va tuple farqi nimada?", None),
]


class WatchedLLM:
    """LLM ishlamay qolsa (kalit, limit), buni agent xatosidan ajratadi."""

    def __init__(self, llm: LLM):
        self.llm = llm
        self.error: LLMError | None = None

    def chat(self, system, messages, tools) -> LLMReply:
        try:
            return self.llm.chat(system, messages, tools)
        except LLMError as error:
            self.error = error
            raise


def run_case(llm: LLM, question: str) -> list[str]:
    """Savolni toza bazada beradi va chaqirilgan tool nomlarini qaytaradi."""
    storage = Storage(":memory:")
    try:
        storage.add_task("Kitob o'qish", None)
        storage.add_task("Non olish", None)
        storage.save_note("Kutubxona 18:00 da yopiladi", date(2030, 1, 1))
        text = "Sikllar: for ro'yxat bo'ylab yuradi, while shart rost bo'lsa ishlaydi."
        storage.add_document("konspekt.txt", date(2030, 1, 1), [("1-qism", text)])
        storage.add_date(date(2030, 6, 15), "Python imtihoni")
        system = build_system_prompt()
        tools = build_tools(storage)
        for name in REAL_ACTIONS:
            tools[name].func = lambda **values: "Bajarildi"
            tools[name].question = None
        agent = Agent(
            llm,
            tools,
            system,
            confirm=lambda question: True,
            context=lambda: current_context(storage),
        )
        agent.ask(question)
    finally:
        storage.close()
    return [
        call.name
        for message in agent.messages
        if isinstance(message, LLMReply)
        for call in message.tool_calls
    ]


def is_correct(expected: str | None, called: list[str]) -> bool:
    if not called:
        return expected is None or expected in OPTIONAL
    return expected in called


def run_all(llm: LLM) -> int | None:
    """To'g'ri javoblar soni. LLM ishlamasa, None."""
    watched = WatchedLLM(llm)
    correct = 0
    for number, (question, expected) in enumerate(CASES, start=1):
        called = run_case(watched, question)
        if watched.error:
            print(f"Sinov to'xtadi: {watched.error}")
            return None
        ok = is_correct(expected, called)
        correct += ok
        print(f"{number:2}. {"TO'G'RI" if ok else 'XATO   '} {question}")
        if not ok:
            print(f"    kutilgan: {expected or 'tool kerak emas'}")
            print(f"    chaqirildi: {', '.join(called) or 'hech qaysi'}")
    print(f"\n{len(CASES)} tadan {correct} tasi to'g'ri")
    return correct


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        llm = create_llm(dotenv_values(ROOT / ".env"))
    except LLMError as error:
        print(f"Sozlamada xato: {error}")
        return 1
    return 0 if run_all(llm) == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
