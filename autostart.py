"""Kompyuter yonganda Zukkobekni ochish.

Windows'ning "Startup" papkasiga yorliq qo'yiladi. O'chirilsa, yorliq olib tashlanadi.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent

# Yo'llar skript ichiga emas, muhit o'zgaruvchisiga beriladi: maxsus belgilar buzmaydi.
SCRIPT = (
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:ZB_LINK); "
    "$s.TargetPath=$env:ZB_PYTHON; $s.Arguments='web.py'; "
    "$s.WorkingDirectory=$env:ZB_ROOT; "
    "$s.WindowStyle=7; "  # terminal oynasi pastda, yig'ilgan holda ochiladi
    "$s.Description='Zukkobek'; $s.Save()"
)


class AutostartError(Exception):
    """Yorliq qo'yilmadi. Matni foydalanuvchiga ko'rsatiladi."""


def link_path() -> Path:
    startup = r"Microsoft\Windows\Start Menu\Programs\Startup"
    return Path(os.environ.get("APPDATA", "")) / startup / "Zukkobek.lnk"


def is_on() -> bool:
    return link_path().exists()


def switch(on: bool) -> None:
    link = link_path()
    try:
        if not on:
            link.unlink(missing_ok=True)
            return
        paths = {"ZB_LINK": str(link), "ZB_PYTHON": sys.executable, "ZB_ROOT": str(ROOT)}
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", SCRIPT],
            env=os.environ | paths,
            check=True,
            timeout=30,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise AutostartError("Avtomatik ishga tushishni o'zgartirib bo'lmadi.") from error
    if not link.exists():
        raise AutostartError("Yorliq yaratilmadi.")
