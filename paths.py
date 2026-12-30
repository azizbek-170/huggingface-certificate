"""Fayllar qayerda turadi.

Oddiy ishga tushirishda (python web.py) hammasi loyiha papkasida.
O'rnatilgan dasturda (Zukkobek.exe) shaxsiy ma'lumotlar dasturdan alohida,
%LOCALAPPDATA%\\Zukkobek papkasida turadi: dastur yangilansa ham o'chmaydi.
"""

import os
import sys
from pathlib import Path

INSTALLED = bool(getattr(sys, "frozen", False))  # Zukkobek.exe ichida True

# Dasturning o'z fayllari: web/ va prompts/
ROOT = Path(getattr(sys, "_MEIPASS", "") or Path(__file__).resolve().parent)

# Shaxsiy fayllar: .env va data/
HOME = Path(os.environ["LOCALAPPDATA"]) / "Zukkobek" if INSTALLED else ROOT
DATA = HOME / "data"  # GitHub'ga tushmaydi
ENV_FILE = HOME / ".env"
