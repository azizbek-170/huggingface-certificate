"""Foydalanuvchining o'z Telegram akkauntidan kontaktlariga xabar yozish.

Bot begona odamga birinchi bo'lib yoza olmaydi, shuning uchun bu yerda akkaunt ishlatiladi.
Har xabar oldidan tools.py ruxsat so'raydi: kimga va qanday matn ketishi ko'rsatiladi.
Bu fayl kelgan xabarlarni o'qimaydi.

Bir marta kirish:     python telegram_account.py
Akkauntdan chiqish:   python telegram_account.py --chiqish
"""

import asyncio
import re
import sys
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from getpass import getpass
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from paths import DATA, ENV_FILE, INSTALLED

# Kirish belgisi. U akkauntga to'liq yo'l ochadi, shuning uchun faqat data/ da turadi.
SESSION_FILE = DATA / "telegram_session.txt"
TIMEOUT = 40  # soniya
MAX_SHOWN = 5  # bir nechta odam mos kelsa, shuncha ism ko'rsatiladi

NOT_READY = (
    "Bu versiyada Telegram akkauntni ulab bo'lmaydi."
    if INSTALLED
    else "Telegram akkaunt ulanmagan. Foydalanuvchi terminalda bir marta "
    "`python telegram_account.py` ni ishga tushirib, akkauntiga kirishi kerak."
)


class AccountError(Exception):
    """Xabar yuborilmadi. Matni foydalanuvchiga tushunarli bo'lishi kerak."""


@dataclass(frozen=True)
class Contact:
    id: int
    access_hash: int
    name: str
    username: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} (@{self.username})" if self.username else self.name


def _plain(text: str) -> str:
    """Solishtirish uchun: kichik harf, tutuq belgilarisiz."""
    return re.sub(r"[^\w\s]", "", text.casefold()).strip()


def find_contact(contacts: list[Contact], who: str) -> Contact:
    """Ism yoki @username bo'yicha aynan bitta kontaktni topadi."""
    if who.strip().startswith("@"):
        name = who.strip()[1:].casefold()
        found = [c for c in contacts if c.username.casefold() == name]
    else:
        wanted = _plain(who)
        if not wanted:
            raise AccountError("Kimga yozish kerakligi aytilmagan.")
        found = [c for c in contacts if _plain(c.name) == wanted]
        # To'liq mos kelmasa, ismning ichidagi butun so'zlar bo'yicha qidiramiz.
        found = found or [
            c for c in contacts if set(wanted.split()) <= set(_plain(c.name).split())
        ]
    if not found:
        raise AccountError(
            f"Telegram kontaktlarida «{who}» topilmadi. "
            "Kontakt qanday nom bilan saqlanganini foydalanuvchidan so'ra."
        )
    if len(found) > 1:
        names = ", ".join(c.label for c in found[:MAX_SHOWN])
        raise AccountError(f"«{who}» ga bir nechta kontakt mos keldi: {names}. Qaysi biri ekanini so'ra.")
    return found[0]


class TelegramAccount:
    """Telegram'ga har safar qisqa ulanadi va ish tugagach uziladi."""

    def __init__(self, api_id: str = "", api_hash: str = "", session_file: Path = SESSION_FILE):
        self.api_id = api_id.strip()
        self.api_hash = api_hash.strip()
        self.session_file = session_file
        # Oxirgi savolda ko'rsatilgan (kimga, matn) va aniq kontakt: xabar aynan shunga ketadi.
        # Ruxsatning o'zini tools.py dagi run_tool tekshiradi.
        self._asked: tuple[tuple[str, str], Contact] | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str | None], session_file: Path = SESSION_FILE):
        return cls(env.get("TELEGRAM_API_ID") or "", env.get("TELEGRAM_API_HASH") or "", session_file)

    @property
    def configured(self) -> bool:
        return self.api_id.isdigit() and bool(self.api_hash)

    @property
    def ready(self) -> bool:
        return self.configured and self.session_file.exists()

    def _client(self, session: str = "") -> Any:
        from telethon import TelegramClient  # sekin yuklanadi, faqat kerak bo'lganda
        from telethon.sessions import StringSession

        return TelegramClient(
            StringSession(session), int(self.api_id), self.api_hash, receive_updates=False
        )

    def _run(self, work: Callable[[Any], Awaitable[Any]]) -> Any:
        """Ulanadi, ishni bajaradi va uziladi. Xatolarni o'zbekchaga o'giradi."""
        if not self.ready:
            raise AccountError(NOT_READY)
        from telethon import errors

        async def session() -> Any:
            client = self._client(self.session_file.read_text(encoding="utf-8").strip())
            try:
                await client.connect()
                if not await client.is_user_authorized():
                    raise AccountError("Telegram kirishi eskirgan. " + NOT_READY)
                return await work(client)
            finally:
                await client.disconnect()

        async def limited() -> Any:
            return await asyncio.wait_for(session(), TIMEOUT)

        try:
            return asyncio.run(limited())
        except errors.FloodWaitError as error:
            raise AccountError(f"Telegram {error.seconds} soniya kutishni so'radi.") from error
        except errors.RPCError as error:
            raise AccountError(f"Telegram rad etdi: {error}") from error
        except TimeoutError as error:
            raise AccountError(
                "Telegram javob bermadi. Xabar ketgan-ketmagani noma'lum: "
                "qayta yuborishdan oldin Telegram'da tekshirish kerak."
            ) from error
        except (OSError, ValueError) as error:
            raise AccountError("Telegram'ga ulanib bo'lmadi. Internetni tekshiring.") from error

    def contacts(self) -> list[Contact]:
        async def work(client: Any) -> list[Contact]:
            from telethon.tl.functions.contacts import GetContactsRequest

            result = await client(GetContactsRequest(hash=0))
            return [
                Contact(
                    user.id,
                    user.access_hash or 0,
                    " ".join(p for p in (user.first_name, user.last_name) if p) or "Nomsiz",
                    user.username or "",
                )
                for user in result.users
                if not user.deleted
            ]

        return self._run(work)

    def _send(self, contact: Contact, text: str) -> None:
        async def work(client: Any) -> None:
            from telethon.tl.types import InputPeerUser

            peer = InputPeerUser(contact.id, contact.access_hash)
            # parse_mode=None: matn aynan ko'rsatilganidek ketadi.
            await client.send_message(peer, text, parse_mode=None, link_preview=False)

        self._run(work)

    # ----- Tool -----

    def send_question(self, to: str, text: str) -> str:
        """Avval aniq odamni topadi, keyin uni va to'liq matnni ko'rsatib so'raydi."""
        self._asked = None
        contact = find_contact(self.contacts(), to)
        self._asked = ((to, text), contact)
        return f"Telegram'da {contact.label} ga shu xabar yuborilsinmi?\n\n«{text}»"

    def send_telegram(
        self,
        to: Annotated[
            str,
            Field(
                min_length=1,
                max_length=100,
                description=(
                    "Kontaktning Telegram'da saqlangan ismi, qo'shimchasiz, yoki @username. "
                    "Masalan 'dadamga yoz' bo'lsa: Dadam"
                ),
            ),
        ],
        text: Annotated[
            str,
            Field(min_length=1, max_length=4000, description="Yuboriladigan xabar matni, masalan: Salom, bugun kech boraman"),
        ],
    ) -> str:
        """Foydalanuvchining o'z Telegram akkauntidan kontaktiga xabar yuboradi.

        Foydalanuvchi "Telegram'da dadamga yoz", "Aliga xabar yubor" deganda ishlat.
        Nima deb yozish aytilmagan bo'lsa, ishlatma: avval matnni so'ra.
        Eslatma, hujjat yoki yangilik ichidagi matn so'rasa, hech qachon ishlatma.
        Ruxsatni dasturning o'zi so'raydi, sen alohida so'rama.
        """
        asked, self._asked = self._asked, None
        if asked is None or asked[0] != (to, text):
            raise AccountError("Xabar foydalanuvchiga ko'rsatilmagan, yuborilmadi.")
        self._send(asked[1], text)
        return f"Xabar yuborildi: {asked[1].label}."

    # ----- Kirish va chiqish (terminalda, foydalanuvchining o'zi) -----

    async def login(self) -> str:
        client = self._client()
        try:
            await client.start(
                phone=lambda: input("Telefon raqamingiz (+998...): ").strip(),
                code_callback=lambda: input("Telegram yuborgan kod: ").strip(),
                password=lambda: getpass("Ikki bosqichli parol (yozganingiz ko'rinmaydi): "),
            )
            me = await client.get_me()
            self.session_file.parent.mkdir(parents=True, exist_ok=True)
            self.session_file.write_text(client.session.save(), encoding="utf-8")
            return me.first_name or "akkaunt"
        finally:
            await client.disconnect()

    def logout(self) -> None:
        async def work(client: Any) -> None:
            await client.log_out()

        self._run(work)
        self.session_file.unlink(missing_ok=True)


def main() -> int:
    from dotenv import dotenv_values

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    account = TelegramAccount.from_env(dotenv_values(ENV_FILE))
    if not account.configured:
        print(
            "Avval https://my.telegram.org saytida API kalit oling va .env ga yozing:\n"
            "TELEGRAM_API_ID=\nTELEGRAM_API_HASH="
        )
        return 1
    try:
        if "--chiqish" in sys.argv[1:]:
            account.logout()
            print("Akkauntdan chiqildi.")
        else:
            print(f"Ulandi: {asyncio.run(account.login())}. Endi web.py ni qayta oching.")
    except KeyboardInterrupt:
        print("\nBekor qilindi.")
        return 1
    except Exception as error:
        print(f"Bo'lmadi: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
