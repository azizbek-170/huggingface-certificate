"""Kompyuterni cheklangan boshqarish.

Faqat ro'yxatdagi amallar bajariladi: ilova ochish, ruxsat berilgan saytni ochish,
ovozni o'zgartirish, ekran suratini olish. Ixtiyoriy buyruq (shell) yo'q.
Bu fayl tasdiq so'ramaydi: tasdiq tools.py da so'raladi. Faqat ovoz va pauza so'ramasdan ishlaydi.
"""

import ctypes
import os
import subprocess
import tempfile
import time
import webbrowser
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import Field

from desktop import NO_WINDOW

# Ruxsat berilgan ilovalar: foydalanuvchi nomi -> Windows Start menyusidagi ID.
# Bu ID'lar Get-StartApps bilan tekshirilgan. None bo'lsa, u papka (Hujjatlar) sifatida ochiladi.
APPS: dict[str, str | None] = {
    "chrome": "Chrome",
    "telegram": "Telegram.TelegramDesktop",
    "bloknot": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
    "hujjatlar": None,
}

# Ruxsat berilgan saytlar: shu domen yoki uning osti domenlari ochiladi.
SITES = ("youtube.com", "huggingface.co", "ilmix.uz")

VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_PLAY_PAUSE = 0xB3
MAX_VOLUME_STEPS = 10
LOOK_DELAY = 4  # soniya: ruxsatdan keyin kerakli oynaga o'tish uchun
SCREENSHOT_DIR = Path.home() / "Pictures" / "Zukkobek"


class ComputerError(Exception):
    """Amal bajarilmadi. Matni LLM'ga va foydalanuvchiga tushunarli bo'lishi kerak."""


def _press_key(code: int) -> None:
    """Klaviaturadagi tugmani bosadi (ovoz tugmalari uchun)."""
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(code, 0, 2, 0)


def _open_path(path: str) -> None:
    if not hasattr(os, "startfile"):
        raise OSError("bu amal faqat Windows'da ishlaydi")
    os.startfile(path)


def _screenshot_script(path: Path) -> str:
    """PowerShell skripti: asosiy ekran suratini PNG faylga saqlaydi."""
    return (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
        "$g=[System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
        f"$bmp.Save('{path}',[System.Drawing.Imaging.ImageFormat]::Png)"
    )


class ComputerTools:
    """Kompyuter amallari. Testda o'rniga boshqa funksiyalarni berish mumkin."""

    def __init__(
        self,
        open_path: Callable[[str], None] | None = None,
        open_url: Callable[[str], bool] | None = None,
        press: Callable[[int], None] | None = None,
        run: Callable[..., object] | None = None,
        shots_dir: Path = SCREENSHOT_DIR,
        see: Callable[[str, bytes], str] | None = None,
        wait: Callable[[float], None] = time.sleep,
    ):
        self.open_path = open_path or _open_path
        self.open_url = open_url or webbrowser.open
        self.press = press or _press_key
        self.run = run or partial(subprocess.run, creationflags=NO_WINDOW)
        self.shots_dir = shots_dir
        self.see = see  # (savol, rasm) -> javob; None bo'lsa, model rasmni ko'ra olmaydi
        self.wait = wait

    # ----- Savollar: har amal oldidan foydalanuvchiga beriladi -----

    def open_app_question(self, name: str) -> str:
        return f"Kompyuterda «{name}» ilovasini ochaymi?"

    def open_site_question(self, url: str) -> str:
        return f"Brauzerda {url} saytini ochaymi?"

    def change_volume_question(self, direction: str, steps: int = 2) -> str:
        return f"Ovoz {direction} ({steps} qadam) qilinsinmi?"

    def toggle_media_question(self) -> str:
        return "Hozir ijro etilayotgan video yoki musiqa to'xtatilsinmi yoki davom ettirilsinmi?"

    def take_screenshot_question(self) -> str:
        return "Ekran surati olinib, Rasmlar papkasiga saqlansinmi?"

    def look_at_screen_question(self, question: str) -> str:
        return (
            "Ekraningizga qaraymi? Surat AI xizmatiga yuboriladi, kompyuterda saqlanmaydi. "
            "Parol yoki shaxsiy yozishma ochiq bo'lsa, avval yoping. "
            f"Ruxsatdan keyin {LOOK_DELAY} soniya ichida kerakli oynaga o'ting."
        )

    # ----- Amallar -----

    def open_app(
        self,
        name: Annotated[
            Literal["chrome", "telegram", "bloknot", "hujjatlar"],
            Field(description="Ochiladigan ilova: chrome, telegram, bloknot yoki hujjatlar"),
        ],
    ) -> str:
        """Ruxsat berilgan ilovani ochadi.

        Foydalanuvchi "Chrome'ni och", "bloknotni och", "hujjatlarimni och" deganda ishlat.
        Ro'yxatda bo'lmagan dasturni ochishga urinma.
        """
        app_id = APPS.get(name)
        # Start menyusidagi ilovalar shell:AppsFolder orqali ochiladi.
        target = f"shell:AppsFolder\\{app_id}" if app_id else str(Path.home() / "Documents")
        try:
            self.open_path(target)
        except OSError as error:
            raise ComputerError(f"«{name}» ochilmadi: kompyuterda topilmadi ({error}).") from error
        return f"«{name}» ochildi."

    def open_site(
        self,
        url: Annotated[
            str,
            Field(description="Ochiladigan sayt manzili, https:// bilan, masalan https://www.youtube.com"),
        ],
    ) -> str:
        """Ruxsat berilgan saytni brauzerda ochadi.

        Foydalanuvchi sayt ochishni so'raganda ishlat. Faqat YouTube, Hugging Face
        va ilmix.uz kabi ro'yxatdagi saytlar ochiladi.
        """
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not any(host == s or host.endswith("." + s) for s in SITES):
            raise ComputerError(f"Bu sayt ruxsat ro'yxatida yo'q: {host or url}")
        self.open_url(url)
        return f"{host} brauzerda ochildi."

    def change_volume(
        self,
        direction: Annotated[
            Literal["oshir", "pasaytir", "ovozsiz"],
            Field(description="Ovoz nima bo'lsin: oshir, pasaytir yoki ovozsiz"),
        ],
        steps: Annotated[
            int,
            Field(ge=1, le=MAX_VOLUME_STEPS, description="Necha qadam, 1 dan 10 gacha, masalan 2"),
        ] = 2,
    ) -> str:
        """Kompyuter ovozini o'zgartiradi.

        Foydalanuvchi "ovozni oshir", "ovozni pasaytir", "ovozni o'chir" deganda ishlat.
        """
        if direction == "ovozsiz":
            self.press(VK_VOLUME_MUTE)
            return "Ovoz o'chirildi yoki qayta yoqildi."
        code = VK_VOLUME_UP if direction == "oshir" else VK_VOLUME_DOWN
        for _ in range(steps):
            self.press(code)
        return f"Ovoz {direction} ({steps} qadam)."

    def toggle_media(self) -> str:
        """Hozir ijro etilayotgan video yoki musiqani to'xtatadi, yoki davom ettiradi.

        Foydalanuvchi "to'xtat", "pauza", "davom ettir", "qo'shiqni o'chir" yoki
        "videoni to'xta" deganda ishlat. Bu brauzerdagi videoni yopmaydi.
        """
        self.press(VK_MEDIA_PLAY_PAUSE)
        return "Ijro to'xtatildi yoki davom ettirildi (media tugmasi bosildi)."

    def take_screenshot(self) -> str:
        """Hozirgi ekranning suratini olib, Rasmlar papkasiga saqlaydi.

        Foydalanuvchi "ekran suratini ol" yoki "ekranda nima borligini saqla" deganda ishlat.
        """
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        path = self.shots_dir / f"ekran-{datetime.now():%Y%m%d-%H%M%S}.png"
        self._capture(path)
        return f"Ekran surati saqlandi: {path}"

    def look_at_screen(
        self,
        question: Annotated[
            str,
            Field(
                min_length=1,
                max_length=500,
                description="Ekran haqidagi savol, masalan: Ekrandagi xato nimani anglatadi?",
            ),
        ],
    ) -> str:
        """Foydalanuvchining ekraniga bir marta qarab, savolga javob beradi.

        Foydalanuvchi "ekranimga qara", "ekranimda nima bor", "bu xatoni ko'r" deganda ishlat.
        Suratni faylga saqlash so'ralsa, buni emas, take_screenshot ni ishlat.
        """
        if self.see is None:
            raise ComputerError("Hozirgi AI modeli rasmni ko'ra olmaydi.")
        self.wait(LOOK_DELAY)
        # Vaqtinchalik papka ish tugagach surat bilan birga o'chadi.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ekran.png"
            self._capture(path)
            return self.see(question, path.read_bytes())

    def _capture(self, path: Path) -> None:
        try:
            self.run(
                ["powershell", "-NoProfile", "-Command", _screenshot_script(path)],
                check=True,
                timeout=30,
                capture_output=True,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise ComputerError(f"Ekran surati olinmadi: {error}") from error
