"""Faqat o'rnatilgan dastur (Zukkobek.exe) uchun: terminalsiz ishlash."""

import ctypes
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

from paths import HOME, INSTALLED

MUTEX = "ZukkobekApp"  # o'rnatuvchi ham dastur ochiqligini shu nom bilan biladi
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # qora oyna lip etib chiqmasin
ALREADY_EXISTS = 183

_mutex = None


def use_log_file() -> None:
    """Terminal yo'q, shuning uchun xabarlar zukkobek.log fayliga yoziladi."""
    HOME.mkdir(parents=True, exist_ok=True)
    log = open(HOME / "zukkobek.log", "w", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = sys.stderr = log


def is_first() -> bool:
    """Dastur ikki marta ochilmasin: ikkinchisi False oladi."""
    global _mutex
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    _mutex = kernel.CreateMutexW(None, False, MUTEX)
    return ctypes.get_last_error() != ALREADY_EXISTS


def show_error(text: str) -> None:
    """Xatoni terminalga, o'rnatilgan dasturda esa alohida oynada ko'rsatadi."""
    print(text)
    if INSTALLED:
        ctypes.windll.user32.MessageBoxW(None, text, "Zukkobek", 0x10)


def find_browser() -> str:
    """Chrome yoki Edge manzili. Topilmasa, bo'sh matn."""
    import winreg

    for name in ("chrome.exe", "msedge.exe"):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            key = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{name}"
            try:
                path = winreg.QueryValue(root, key).strip('"')
            except OSError:
                continue
            if Path(path).is_file():
                return path
    return ""


def open_window(url: str) -> None:
    """O'rnatilgan dasturda manzil qatorisiz alohida oyna, aks holda oddiy brauzer."""
    browser = find_browser() if INSTALLED and os.name == "nt" else ""
    if browser:
        try:
            subprocess.Popen([browser, f"--app={url}"])
            return
        except OSError:
            pass
    webbrowser.open(url)
