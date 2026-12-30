"""Fayllar qayerda turadi.

Oddiy ishga tushirishda (python web.py) hammasi loyiha papkasida.
O'rnatilgan dasturda shaxsiy ma'lumotlar dasturdan alohida turadi, dastur yangilansa ham o'chmaydi:
  Windows: %LOCALAPPDATA%\\Zukkobek
  Mac:     ~/Library/Application Support/Zukkobek
  Linux:   ~/.local/share/zukkobek
"""

import os
import sys
from pathlib import Path

INSTALLED = bool(getattr(sys, "frozen", False))  # yig'ilgan dastur ichida True
SYSTEM = {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux")

# Dasturning o'z fayllari: web/ va prompts/
ROOT = Path(getattr(sys, "_MEIPASS", "") or Path(__file__).resolve().parent)


def user_folder() -> Path:
    if SYSTEM == "windows":
        return Path(os.environ["LOCALAPPDATA"]) / "Zukkobek"
    if SYSTEM == "mac":
        return Path.home() / "Library" / "Application Support" / "Zukkobek"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "zukkobek"


# Shaxsiy fayllar: .env va data/
HOME = user_folder() if INSTALLED else ROOT
DATA = HOME / "data"  # GitHub'ga tushmaydi
ENV_FILE = HOME / ".env"
