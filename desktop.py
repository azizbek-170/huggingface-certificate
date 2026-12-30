"""O'rnatilgan dasturning oynasi: Windows, Mac va Linux'da terminalsiz ishlash."""

import ctypes
import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

from paths import HOME, INSTALLED, SYSTEM

MUTEX = "ZukkobekApp"  # Windows o'rnatuvchisi ham dastur ochiqligini shu nom bilan biladi
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # qora oyna lip etib chiqmasin
ALREADY_EXISTS = 183
DETACHED = "ZUKKOBEK_DETACHED"

MAC_BROWSERS = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")
LINUX_BROWSERS = (
    "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
    "microsoft-edge", "brave-browser",
)  # fmt: skip

_lock = None  # dastur yopilguncha ushlab turiladi


def prepare() -> bool:
    """O'rnatilgan dastur boshlanishida bir marta chaqiriladi. False: bu jarayon tugashi kerak."""
    if SYSTEM == "linux":
        # Yig'ilgan dastur o'z kutubxonalari yo'lini qo'yadi. Brauzer va boshqa dasturlar
        # uni olsa, ochilmay qoladi, shuning uchun asl qiymatni qaytaramiz.
        original = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
        os.environ.pop("LD_LIBRARY_PATH", None)
        if original:
            os.environ["LD_LIBRARY_PATH"] = original
    if SYSTEM == "mac" and DETACHED not in os.environ:
        # Mac ochiq dasturni ikkinchi marta ishga tushirmaydi. Alohida jarayonga o'tsak,
        # ikonka yana bosilganda oyna qayta ochiladi.
        subprocess.Popen(
            [sys.executable, *sys.argv[1:]],
            env=os.environ | {DETACHED: "1"},
            start_new_session=True,
        )
        return False
    return True


def use_log_file() -> None:
    """Terminal yo'q, shuning uchun xabarlar zukkobek.log fayliga yoziladi."""
    HOME.mkdir(parents=True, exist_ok=True)
    if SYSTEM != "windows":
        HOME.chmod(0o700)  # kalit va vazifalarni kompyuterning boshqa foydalanuvchilari ko'rmasin
    log = open(HOME / "zukkobek.log", "w", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = sys.stderr = log


def is_first() -> bool:
    """Dastur ikki marta ochilmasin: ikkinchisi False oladi."""
    global _lock
    if SYSTEM == "windows":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.restype = ctypes.c_void_p
        _lock = kernel.CreateMutexW(None, False, MUTEX)
        return ctypes.get_last_error() != ALREADY_EXISTS

    import fcntl

    HOME.mkdir(parents=True, exist_ok=True)
    _lock = open(HOME / "zukkobek.lock", "w")
    try:
        fcntl.flock(_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _error_command(text: str) -> list[str]:
    """Xato oynasini chiqaradigan buyruq. Matn alohida argument: buyruqqa aylanib ketmaydi."""
    if SYSTEM == "mac":
        script = 'on run argv\ndisplay alert "Zukkobek" message (item 1 of argv)\nend run'
        return ["osascript", "-e", script, text]
    if shutil.which("zenity"):
        return ["zenity", "--error", "--no-markup", "--title=Zukkobek", f"--text={text}"]
    if shutil.which("kdialog"):
        return ["kdialog", "--title", "Zukkobek", "--error", text]
    return ["notify-send", "--", "Zukkobek", text]


def show_error(text: str) -> None:
    """Xatoni terminalga, o'rnatilgan dasturda esa alohida oynada ko'rsatadi."""
    print(text)
    if not INSTALLED:
        return
    if SYSTEM == "windows":
        ctypes.windll.user32.MessageBoxW(None, text, "Zukkobek", 0x10)
        return
    try:
        subprocess.run(_error_command(text), check=False)
    except OSError:
        pass  # oyna chiqaradigan dastur yo'q, xato log faylida qoladi


def _windows_browser() -> str:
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


def find_browser() -> str:
    """Alohida oyna ocha oladigan brauzer (Chrome, Edge). Topilmasa, bo'sh matn."""
    if SYSTEM == "windows":
        return _windows_browser()
    if SYSTEM == "mac":
        for name in MAC_BROWSERS:
            for folder in (Path("/Applications"), Path.home() / "Applications"):
                path = folder / f"{name}.app" / "Contents" / "MacOS" / name
                if path.is_file():
                    return str(path)
        return ""
    return next((path for name in LINUX_BROWSERS if (path := shutil.which(name))), "")


def open_window(url: str) -> None:
    """O'rnatilgan dasturda manzil qatorisiz alohida oyna, aks holda oddiy brauzer."""
    browser = find_browser() if INSTALLED else ""
    if browser:
        try:
            # Alohida sessiya: Zukkobek yopilsa ham brauzer yopilib ketmaydi.
            subprocess.Popen([browser, f"--app={url}"], start_new_session=SYSTEM != "windows")
            return
        except OSError:
            pass
    webbrowser.open(url)
