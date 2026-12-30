"""Uch tizimning farqi shu yerda: ilova ochish, ovoz tugmalari va ekran surati.

computer.py qaysi tizimda ishlayotganini bilmaydi, faqat shu yerdagi uchta funksiyani chaqiradi.
Buyruqlar ro'yxat ko'rinishida beriladi, shell ishlatilmaydi. Muammo bo'lsa, OSError chiqadi.
"""

import ctypes
import os
import shutil
import subprocess
from pathlib import Path

from desktop import NO_WINDOW
from paths import SYSTEM

VOLUME_MUTE = 0xAD  # raqamlar Windows klaviaturasidagi tugma kodlari
VOLUME_DOWN = 0xAE
VOLUME_UP = 0xAF
MEDIA_PLAY_PAUSE = 0xB3

# Ruxsat berilgan ilovalar. Windows: Start menyusidagi ID, Get-StartApps bilan tekshirilgan.
WINDOWS_APPS = {
    "chrome": "Chrome",
    "telegram": "Telegram.TelegramDesktop",
    "bloknot": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
}
MAC_APPS = {"chrome": "Google Chrome", "telegram": "Telegram", "bloknot": "TextEdit"}
LINUX_APPS = {  # birinchi topilgani ochiladi
    "chrome": ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"),
    "telegram": ("telegram-desktop", "Telegram", "telegram"),
    "bloknot": ("gnome-text-editor", "gedit", "kate", "mousepad", "xed"),
}

MAC_VOLUME = "set volume output volume ((output volume of (get volume settings)) {})"
MAC_MUTE = "set volume output muted (not (output muted of (get volume settings)))"
# Mac'da umumiy pauza tugmasini bosib bo'lmaydi, shuning uchun ochiq pleyerga aytiladi.
MAC_PLAY_PAUSE = """
if application "Spotify" is running then
  tell application "Spotify" to playpause
else if application "Music" is running then
  tell application "Music" to playpause
else
  error "Spotify yoki Music ochiq emas"
end if
"""

# Linux: birinchi topilgan dastur ishlatiladi.
LINUX_KEYS = {
    VOLUME_UP: (
        ("wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "2%+"),
        ("pactl", "set-sink-volume", "@DEFAULT_SINK@", "+2%"),
    ),
    VOLUME_DOWN: (
        ("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "2%-"),
        ("pactl", "set-sink-volume", "@DEFAULT_SINK@", "-2%"),
    ),
    VOLUME_MUTE: (
        ("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"),
        ("pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"),
    ),
    MEDIA_PLAY_PAUSE: (("playerctl", "play-pause"),),
}
LINUX_SHOTS = (
    ("gnome-screenshot", "-f"),
    ("spectacle", "-b", "-n", "-f", "-o"),
    ("grim",),
    ("scrot",),
)


def _run(command: list[str]) -> None:
    """Buyruqni bajaradi. Xato bo'lsa, sababi bilan OSError."""
    try:
        subprocess.run(command, check=True, timeout=30, capture_output=True, creationflags=NO_WINDOW)
    except subprocess.CalledProcessError as error:
        reason = (error.stderr or b"").decode("utf-8", "replace").strip()[-200:]
        raise OSError(reason or f"{command[0]} xato berdi") from error
    except subprocess.TimeoutExpired as error:
        raise OSError(f"{command[0]} javob bermadi") from error


def _first_installed(commands: tuple[tuple[str, ...], ...]) -> list[str]:
    for command in commands:
        if shutil.which(command[0]):
            return list(command)
    names = " yoki ".join(command[0] for command in commands)
    raise OSError(f"buning uchun {names} dasturini o'rnatish kerak")


def _start(command: list[str]) -> None:
    """Dasturni ochadi va tugashini kutmaydi."""
    subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True
    )


def open_app(name: str) -> None:
    """Ruxsat berilgan ilovani yoki "hujjatlar" papkasini ochadi."""
    documents = str(Path.home() / "Documents")
    if SYSTEM == "windows":
        # Start menyusidagi ilovalar shell:AppsFolder orqali ochiladi.
        app = WINDOWS_APPS.get(name)
        os.startfile(f"shell:AppsFolder\\{app}" if app else documents)
    elif SYSTEM == "mac":
        _run(["open", "-a", MAC_APPS[name]] if name in MAC_APPS else ["open", documents])
    elif name in LINUX_APPS:
        _start(_first_installed(tuple((app,) for app in LINUX_APPS[name])))
    else:
        _start([*_first_installed((("xdg-open",),)), documents])


def press_key(code: int) -> None:
    """Ovoz yoki pauza tugmasini bosadi."""
    if SYSTEM == "windows":
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)
    elif SYSTEM == "mac":
        script = {
            VOLUME_UP: MAC_VOLUME.format("+ 6"),  # Mac'da ham bir bosish 1/16 qism
            VOLUME_DOWN: MAC_VOLUME.format("- 6"),
            VOLUME_MUTE: MAC_MUTE,
            MEDIA_PLAY_PAUSE: MAC_PLAY_PAUSE,
        }[code]
        _run(["osascript", "-e", script])
    else:
        _run(_first_installed(LINUX_KEYS[code]))


def _windows_shot(path: Path) -> list[str]:
    """PowerShell skripti: asosiy ekran suratini PNG faylga saqlaydi."""
    name = str(path).replace("'", "''")  # papka nomida ' bo'lsa ham skript buzilmaydi
    script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
        "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height; "
        "$g=[System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size); "
        f"$bmp.Save('{name}',[System.Drawing.Imaging.ImageFormat]::Png)"
    )
    return ["powershell", "-NoProfile", "-Command", script]


def screenshot(path: Path) -> None:
    """Ekran suratini PNG faylga saqlaydi."""
    if SYSTEM == "windows":
        _run(_windows_shot(path))
    elif SYSTEM == "mac":
        _run(["screencapture", "-x", str(path)])
    else:
        _run([*_first_installed(LINUX_SHOTS), str(path)])
    if not path.is_file():
        raise OSError("surat fayli yaratilmadi")
