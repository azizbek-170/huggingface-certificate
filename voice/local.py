"""Matnni ovozga aylantiradi. Ikkala model ham shu kompyuterda ishlaydi, matn hech qayerga ketmaydi.

    "uz"         Gapiring v2 (islomov/gapi-uz-gapiring-v2): o'zbekcha, ichidagi inglizcha so'zlar bilan
    qolganlari   Supertonic 3 (Supertone/supertonic-3): inglizcha, ruscha, nemischa va boshqalar

Modellar birinchi ishlatilganda Hugging Face'dan bir marta yuklanadi (taxminan 120 va 400 MB).
Foydalanuvchi o'z ovozini yozgan bo'lsa, ikkalasining nutqi ham shu ovozga o'tkaziladi (my_voice.py).
"""

import io
import os
import wave
from functools import lru_cache
from threading import Lock
from typing import Any

# Kutubxonalar foydalanish haqida hisobot yubormasin.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

import numpy as np

from voice import my_voice

THREADS = 2
LOUDNESS = 0.09  # ikki modelning ovozi bir xil balandlikda chiqsin
# Modelning o'z ovozini aniqlash uchun namuna gaplar.
SAMPLES = {
    "uz": "Assalomu alaykum. Bugun darsni takrorlaymiz, keyin yangi vazifa qo'shamiz.",
    "en": "Hello. Today we will review the lesson, and then add a new task.",
}
EDGE = 0.12  # boshi va oxirida qoladigan jimlik, soniya

_lock = Lock()  # bir vaqtda bitta ovoz tayyorlanadi, protsessor band bo'lib qolmaydi


class VoiceError(Exception):
    """Ovoz tayyorlab bo'lmadi. Matni foydalanuvchi uchun."""


@lru_cache(maxsize=1)
def uzbek_model() -> Any:
    from gapiring import Gapiring

    return Gapiring("edge", threads=THREADS)


@lru_cache(maxsize=1)
def foreign_model() -> Any:
    from supertonic import TTS

    return TTS(intra_op_num_threads=THREADS)


@lru_cache(maxsize=64)  # takrorlangan bo'lak qayta tayyorlanmaydi
def make_speech(lang: str, text: str, own: my_voice.Voice | None = None) -> bytes:
    """Bitta bo'lakni o'qiydi va WAV audio qaytaradi. own: foydalanuvchining ovozi."""
    try:
        with _lock:
            audio, rate = _speak(lang, text)
            audio = _tidy(audio, rate)
            if own:
                old = model_voice("uz" if lang == "uz" else "en")
                audio = my_voice.change_voice(audio, rate, old, own)
                rate = my_voice.RATE
    except Exception as error:  # modellar turli xatolar beradi: internet, xotira, fayl
        raise VoiceError(
            "Ovoz modeli ishlamadi. Birinchi marta u internetdan yuklanadi: "
            "internetni va diskda 1 GB bo'sh joy borligini tekshiring."
        ) from error
    return _wav(_tidy(audio, rate), rate)


def original_speech(own: my_voice.Voice) -> bytes:
    """Foydalanuvchi yozuvining boshi: agent ovozi bilan solishtirish uchun."""
    try:
        with _lock:
            audio = my_voice.play_pieces(own.pieces[:350])  # 7 soniya
    except Exception as error:
        raise VoiceError("Ovoz modeli ishlamadi. Keraksiz dasturlarni yoping.") from error
    return _wav(_tidy(audio, my_voice.RATE), my_voice.RATE)


@lru_cache(maxsize=2)
def model_voice(lang: str) -> my_voice.Voice:
    """Modelning o'z ovozi. Ovozni almashtirish uchun eskisi ham kerak."""
    audio, rate = _speak(lang, SAMPLES[lang])
    return my_voice.get_voice(my_voice.resample(audio, rate, my_voice.RATE))


def warm_up(own: my_voice.Voice | None = None) -> None:
    """Dastur ochilganda modellarni tayyorlab qo'yadi, birinchi javob kutdirmasin."""
    try:
        for lang in ("uz", "en"):
            make_speech(lang, "OK", own)
    except Exception:
        pass  # sababi birinchi javobni o'qishda ko'rsatiladi


def _speak(lang: str, text: str) -> tuple[np.ndarray, int]:
    if lang == "uz":
        model = uzbek_model()
        return model.speak(text, voice="m1", role="assistant"), model.sample_rate
    model = foreign_model()
    style = model.get_voice_style("M1")
    audio, _ = model.synthesize(text, voice_style=style, lang=lang, total_steps=5)
    return audio.reshape(-1), model.sample_rate


def _tidy(audio: np.ndarray, rate: int) -> np.ndarray:
    """Chetidagi ortiqcha jimlikni kesadi va balandlikni tenglaydi."""
    loud = np.flatnonzero(np.abs(audio) > 0.01)
    if not loud.size:
        return audio
    margin = int(EDGE * rate)
    audio = audio[max(0, loud[0] - margin) : loud[-1] + margin]
    level = float(np.sqrt(np.mean(audio**2)))
    return audio * min(LOUDNESS / level, 0.95 / float(np.abs(audio).max()))


def _wav(audio: np.ndarray, rate: int) -> bytes:
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    return file.getvalue()
