"""Eslatma signali. Uni brauzer emas, dasturning o'zi chaladi.

Brauzer sahifaga bosilmaguncha ovoz chiqarmaydi, ertalab esa hech kim bosmagan bo'ladi.
"""

import math
import shutil
import subprocess
import sys
import threading
import time
import wave
from array import array
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from storage import TIME_FORMAT, Storage

RATE = 22050
RING_SECONDS = 120  # "Ko'rdim" bosilmasa, shuncha vaqtdan keyin o'zi to'xtaydi
FRESH = timedelta(minutes=10)  # kompyuter kech yoqilsa, eski eslatma signalsiz ko'rinadi


def make_sound(path: Path) -> None:
    """Uchta ko'tariluvchi ohang va qisqa jimlik: jami 1,5 soniya."""
    samples = array("h", [0]) * int(RATE * 1.5)
    for number, pitch in enumerate((660, 880, 1100)):
        start, length = int(RATE * 0.25 * number), int(RATE * 0.24)
        for i in range(length):
            loud = math.sin(math.pi * i / length)
            samples[start + i] = int(18000 * loud * math.sin(2 * math.pi * pitch * i / RATE))
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, RATE, 0, "NONE", ""))
        file.writeframes(samples.tobytes())


def ring(path: Path) -> None:
    """Signalni bir marta chaladi va tugashini kutadi."""
    if sys.platform == "win32":
        import winsound

        winsound.PlaySound(str(path), winsound.SND_FILENAME)
        return
    player = next((p for name in ("afplay", "paplay", "aplay") if (p := shutil.which(name))), None)
    if player:
        subprocess.run([player, str(path)], check=False, capture_output=True, timeout=10)


class Alarm:
    def __init__(self, storage: Storage, now: Callable[[], datetime]) -> None:
        self.storage, self.now = storage, now
        self.started: dict[int, float] = {}

    def is_ringing(self) -> bool:
        """Yangi kelgan va hali "Ko'rdim" bosilmagan eslatma bormi?"""
        self.storage.roll_reminders(self.now())
        oldest = (self.now() - FRESH).strftime(TIME_FORMAT)
        due = [r["id"] for r in self.storage.list_reminders(until=self.now()) if r["at"] >= oldest]
        return any(time.monotonic() - self.started.setdefault(i, time.monotonic()) < RING_SECONDS for i in due)


def watch(alarm: Alarm, folder: Path) -> None:
    sound = folder / "signal.wav"
    pause = threading.Event()
    while True:
        try:
            if alarm.is_ringing():
                if not sound.exists():
                    make_sound(sound)
                ring(sound)
        except Exception as error:  # ovoz chiqmasa ham, eslatmaning o'zi ekranda qoladi
            print(f"Signal chalinmadi: {type(error).__name__}")
            pause.wait(30)
        pause.wait(1)
