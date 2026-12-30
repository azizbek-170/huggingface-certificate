"""Agent bilan terminalda suhbat.

Ishga tushirish:
    python main.py            oddiy rejim
    python main.py --debug    har qadamda Amal va Natija ko'rinadi

Brauzer oynasi uchun: python web.py
"""

import argparse
import sys
from collections.abc import Mapping
from datetime import date
from pathlib import Path

from dotenv import dotenv_values

from agent import Agent
from i18n import DEFAULT_LANG, language_rules
from llm import LLMError, create_llm
from paths import DATA, ENV_FILE, ROOT
from settings import load_settings, style_prompt
from storage import Storage
from telegram_account import TelegramAccount
from tools import build_tools, current_context, now

EXIT_WORDS = {"chiqish", "exit", "quit"}

ImportantDates = list[tuple[date, str]]


def parse_important_dates(text: str) -> ImportantDates:
    """.env dagi IMPORTANT_DATES: 2030-05-20 Birinchi voqea; 2030-06-15 Ikkinchi"""
    dates = []
    for item in text.split(";"):
        if not item.strip():
            continue
        day, _, name = item.strip().partition(" ")
        try:
            dates.append((date.fromisoformat(day), name.strip() or "nomsiz sana"))
        except ValueError:
            raise ValueError(
                f"IMPORTANT_DATES da xato: '{item.strip()}'. "
                "To'g'ri ko'rinishi: 2030-05-20 Voqea nomi"
            ) from None
    return sorted(dates)


def load_profile(folder: Path = DATA) -> str:
    """Foydalanuvchi o'zi haqida yozgan matn: maqsad, javob uslubi."""
    path = folder / "profile.md"
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def build_system_prompt(profile: str = "", name: str = "", lang: str = DEFAULT_LANG) -> str:
    """system.md ga foydalanuvchining ismi, profili va tilini qo'shadi."""
    prompt = (ROOT / "prompts" / "system.md").read_text(encoding="utf-8").strip()
    prompt = prompt.replace("{{ISM}}", name or "foydalanuvchi")
    if profile:
        prompt += f"\n\nFoydalanuvchi o'zi haqida yozgan:\n{profile}"
    return prompt + language_rules(lang)


def ask_permission(question: str) -> bool:
    """Xavfli amal oldidan foydalanuvchidan so'raydi. Faqat "ha" ruxsat beradi."""
    return input(f"{question} (ha/yo'q): ").strip().lower() == "ha"


def show_due_reminders(storage: Storage) -> None:
    """Vaqti kelgan eslatmalarni bir marta ko'rsatadi."""
    for reminder in storage.list_reminders(until=now()):
        print(f"\n[Eslatma, {reminder['at']}] {reminder['text']}")
        storage.close_reminder(reminder["id"])


def chat(agent: Agent, storage: Storage) -> None:
    """Foydalanuvchi chiqmaguncha savol-javob qiladi."""
    print("Salom! Men Zukkobekman. Chiqish uchun 'chiqish' deb yozing.")
    while True:
        show_due_reminders(storage)
        text = input("\nSiz: ").strip()
        if text.lower() in EXIT_WORDS:
            break
        if text:
            print(f"Zukkobek: {agent.ask(text)}")


def main(env: Mapping[str, str | None] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zukkobek: shaxsiy AI agent")
    parser.add_argument(
        "--debug", action="store_true", help="har qadamni ekranga chiqarish"
    )
    args = parser.parse_args()

    # Windows terminalida o'zbekcha harflar buzilmasligi uchun.
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8", errors="replace")

    if env is None:
        env = dotenv_values(ENV_FILE)
    try:
        llm = create_llm(env)
        dates = parse_important_dates(env.get("IMPORTANT_DATES") or "")
    except (LLMError, ValueError) as error:
        print(f"Sozlamada xato: {error}")
        return 1

    storage = Storage(DATA / "agent.db")
    storage.import_dates(dates)
    settings = load_settings(DATA)
    system = build_system_prompt(load_profile(), settings["name"]) + style_prompt(settings["style"])
    agent = Agent(
        llm,
        build_tools(storage, getattr(llm, "see", None), TelegramAccount.from_env(env)),
        system,
        ask_permission,
        args.debug,
        context=lambda: current_context(storage),
    )
    try:
        chat(agent, storage)
    except (KeyboardInterrupt, EOFError):
        print()  # Ctrl+C yoki Ctrl+Z ham oddiy chiqish
    finally:
        storage.close()
    print("Xayr!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
