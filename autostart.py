"""Kompyuter yonganda Zukkobekni ochish.

Windows: "Startup" papkasidagi yorliq. Mac: LaunchAgents papkasidagi plist fayl.
Linux: ~/.config/autostart papkasidagi .desktop fayl. O'chirilsa, fayl olib tashlanadi.
"""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

from desktop import NO_WINDOW
from paths import INSTALLED, ROOT, SYSTEM

# Yo'llar skript ichiga emas, muhit o'zgaruvchisiga beriladi: maxsus belgilar buzmaydi.
SCRIPT = (
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:ZB_LINK); "
    "$s.TargetPath=$env:ZB_PYTHON; $s.Arguments=$env:ZB_ARGS; "
    "$s.WorkingDirectory=$env:ZB_ROOT; "
    "$s.WindowStyle=7; "  # terminal oynasi pastda, yig'ilgan holda ochiladi
    "$s.Description='Zukkobek'; $s.Save()"
)


class AutostartError(Exception):
    """Yorliq qo'yilmadi. Matni foydalanuvchiga ko'rsatiladi."""


def link_path() -> Path:
    # Nomlar boshqa: o'rnatilgan dastur va loyihadagi nusxa bir-biriga xalal bermaydi.
    name = "ZukkobekApp" if INSTALLED else "Zukkobek"
    if SYSTEM == "windows":
        startup = r"Microsoft\Windows\Start Menu\Programs\Startup"
        return Path(os.environ.get("APPDATA", "")) / startup / f"{name}.lnk"
    if SYSTEM == "mac":
        return Path.home() / "Library" / "LaunchAgents" / f"uz.{name.lower()}.plist"
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config / "autostart" / f"{name.lower()}.desktop"


def is_on() -> bool:
    return link_path().exists()


def _command() -> list[str]:
    """Zukkobekni ochadigan buyruq. O'rnatilgan dasturda sys.executable uning o'zi."""
    return [sys.executable] if INSTALLED else [sys.executable, str(ROOT / "web.py")]


def _folder() -> Path:
    return Path(sys.executable).parent if INSTALLED else ROOT


def _windows_link(link: Path) -> None:
    paths = {
        "ZB_LINK": str(link),
        "ZB_PYTHON": sys.executable,
        "ZB_ARGS": "" if INSTALLED else "web.py",
        "ZB_ROOT": str(_folder()),
    }
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", SCRIPT],
        env=os.environ | paths,
        check=True,
        timeout=30,
        capture_output=True,
        creationflags=NO_WINDOW,
    )


def _quote(text: str) -> str:
    """.desktop faylidagi buyruq qismi: maxsus belgilar oddiy belgi bo'lib qoladi."""
    for char in ("\\", '"', "`", "$"):
        text = text.replace(char, "\\" + char)
    # Fayl formati teskari chiziqni yana bir marta o'qiydi, % esa maxsus belgi.
    return '"' + text.replace("\\", "\\\\").replace("%", "%%") + '"'


def _file_text() -> bytes:
    if SYSTEM == "mac":
        return plistlib.dumps(
            {
                "Label": link_path().stem,
                "ProgramArguments": _command(),
                "WorkingDirectory": str(_folder()),
                "RunAtLoad": True,
            }
        )
    command = " ".join(_quote(part) for part in _command())
    lines = ["[Desktop Entry]", "Type=Application", "Name=Zukkobek", f"Exec={command}"]
    return ("\n".join(lines) + "\n").encode("utf-8")


def switch(on: bool) -> None:
    link = link_path()
    try:
        if not on:
            link.unlink(missing_ok=True)
            return
        if SYSTEM == "windows":
            _windows_link(link)
        else:
            link.parent.mkdir(parents=True, exist_ok=True)
            link.write_bytes(_file_text())
    except (OSError, subprocess.SubprocessError) as error:
        raise AutostartError("Avtomatik ishga tushishni o'zgartirib bo'lmadi.") from error
    if not link.exists():
        raise AutostartError("Yorliq yaratilmadi.")
