"""Tayyor nutqni foydalanuvchining o'z ovoziga o'tkazadi (kNN-VC usuli, MIT litsenziyasi).

1. Birinchi model (WavLM) nutqni 0,02 soniyalik bo'laklarga ajratib, har birini
   1024 ta son bilan ifodalaydi.
2. Tayyor nutqning har bir bo'lagiga foydalanuvchi yozuvidan eng o'xshash bo'laklar topiladi.
3. Ikkinchi model (HiFi-GAN) topilgan bo'laklardan yangi nutq yasaydi.

Shuning uchun nutq foydalanuvchining o'z tovushlaridan tuziladi va til ahamiyatsiz.
Bo'laklar data/ papkasida turadi va hech qayerga yuborilmaydi. Ulardan ovozni tiklasa
bo'ladi, shuning uchun faylni hech kimga bermang. Faqat o'z ovozingizni yozing.
"""

import io
import wave
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

RATE = 16000  # model shu chastotada ishlaydi
FEATURES = 1024
CHUNK = 10 * RATE  # uzun yozuv shuncha bo'lib o'qiladi, xotira tejaladi
NEAREST = 4  # nechta eng o'xshash bo'lakning o'rtachasi olinadi
MIN_SPEECH = 15  # kamida shuncha soniya gapirilgan bo'lsin
MAX_LENGTH = 90
QUIET = 0.002  # eng baland joyi ham shundan past bo'lsa, mikrofon ishlamayapti
REPO = "OpenVoiceOS-Model-Exports/knn-vc"
REVISION = "8a57475cf4cf6ef9322fab6efc6954daf3d6d9e7"  # aynan sinalgan nusxa


class RecordingError(Exception):
    """Yozuv yaroqsiz. Matni foydalanuvchi uchun."""


@dataclass(frozen=True, eq=False)
class Voice:
    """Bitta odamning ovozi."""

    pieces: np.ndarray  # nutq bo'laklari, har biri FEATURES ta son
    pitch: float  # ovoz balandligi, gers (0: aniqlanmadi)


@lru_cache(maxsize=2)
def _model(name: str) -> Any:
    import onnxruntime
    from huggingface_hub import hf_hub_download

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = 2
    options.enable_cpu_mem_arena = False  # ishlatilgan xotira darrov bo'shatilsin
    path = hf_hub_download(REPO, name, revision=REVISION)
    return onnxruntime.InferenceSession(
        path, options, providers=["CPUExecutionProvider"]
    )


def read_recording(data: bytes) -> np.ndarray:
    """WAV yozuvni o'qiydi va undan ovoz olsa bo'lishini tekshiradi."""
    try:
        with wave.open(io.BytesIO(data)) as file:
            if file.getsampwidth() != 2 or file.getnframes() == 0:
                raise RecordingError("Yozuv formati noto'g'ri. Qayta yozib ko'ring.")
            if file.getnframes() > MAX_LENGTH * file.getframerate():
                raise RecordingError("Yozuv juda uzun. Bir daqiqadan oshirmang.")
            samples = np.frombuffer(file.readframes(file.getnframes()), "<i2")
            audio = samples.reshape(-1, file.getnchannels()).mean(axis=1) / 32768
            audio = resample(audio, file.getframerate(), RATE)
    except (wave.Error, EOFError, ValueError, ZeroDivisionError) as error:
        raise RecordingError("Yozuvni o'qib bo'lmadi. Qayta yozib ko'ring.") from error

    # Ovoz bor bo'laklar: har biri 0,05 soniya.
    size = RATE // 20
    pieces = audio[: len(audio) // size * size].reshape(-1, size)
    levels = np.sqrt((pieces**2).mean(axis=1))
    top = float(np.percentile(levels, 95)) if len(levels) else 0.0
    if top < QUIET:
        raise RecordingError(
            "Ovozingiz deyarli eshitilmadi. Kompyuterda to'g'ri mikrofon tanlanganini "
            "va u o'chirilmaganini tekshiring."
        )
    # Chegara yozuvning o'ziga qarab olinadi: past mikrofon ham bo'laveradi.
    speech = pieces[levels > top * 0.1].reshape(-1)
    seconds = len(speech) / RATE
    if seconds < MIN_SPEECH:
        raise RecordingError(
            f"Atigi {seconds:.0f} soniya ovoz eshitildi, kamida {MIN_SPEECH} soniya "
            "kerak. Matnni oxirigacha o'qing."
        )
    speech = speech * (0.09 / float(np.sqrt((speech**2).mean())))
    return np.clip(speech, -1, 1).astype("float32")


def get_voice(audio: np.ndarray) -> Voice:
    """Nutqdan (RATE chastotasida) shu odamning ovozini oladi."""
    parts = [audio[i : i + CHUNK] for i in range(0, len(audio), CHUNK)]
    pieces = np.concatenate([_features(p) for p in parts if len(p) >= RATE // 2])
    return Voice(pieces, get_pitch(audio))


def change_voice(audio: np.ndarray, rate: int, old: Voice, new: Voice) -> np.ndarray:
    """Nutqni old ovozidan new ovoziga o'tkazadi. Natija RATE chastotasida."""
    audio = resample(audio, rate, RATE)
    count = max(1, len(audio) // 320)  # natijada nechta bo'lak bo'lishi kerak
    if old.pitch and new.pitch:
        # Ovozni pastlatish yoki ko'tarish uchun yozuv cho'ziladi yoki qisqartiriladi.
        ratio = min(1.5, max(0.67, old.pitch / new.pitch))
        audio = resample(audio, RATE, round(RATE * ratio))
    pieces = _features(audio)
    # Gapirish tezligi avvalgidek qolsin.
    places = np.linspace(0, len(pieces) - 1, count)
    low = places.astype(int)
    high = np.minimum(low + 1, len(pieces) - 1)
    part = (places - low)[:, None]
    pieces = pieces[low] * (1 - part) + pieces[high] * part

    # Har ovozning o'rtachasi ayiriladi: kim gapirgani emas, qaysi tovushligi solishtiriladi.
    old_mean, new_mean = old.pieces.mean(axis=0), new.pieces.mean(axis=0)
    likeness = _unit(pieces - old_mean) @ _unit(new.pieces - new_mean).T
    nearest = min(NEAREST, len(new.pieces))
    best = np.argpartition(-likeness, nearest - 1, axis=1)[:, :nearest]
    chosen = new.pieces[best].mean(axis=1).astype("float32")
    return play_pieces(chosen)


def play_pieces(pieces: np.ndarray) -> np.ndarray:
    """Bo'laklardan nutq yasaydi."""
    model = _model("hifigan_knnvc.onnx")
    return model.run(None, {"features": pieces.T[None]})[0].reshape(-1)


def save(voice: Voice, path: Path) -> None:
    with open(path, "wb") as file:
        np.savez(file, pieces=voice.pieces.astype("float16"), pitch=voice.pitch)


@lru_cache(maxsize=1)
def _load(path: Path, changed: int) -> Voice | None:
    try:
        with np.load(path, allow_pickle=False) as data:
            pieces, pitch = data["pieces"].astype("float32"), float(data["pitch"])
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        return None
    if pieces.ndim != 2 or pieces.shape[1] != FEATURES or not len(pieces):
        return None
    return Voice(pieces, pitch)


def load(path: Path) -> Voice | None:
    """Saqlangan ovoz. Yozilmagan yoki fayl buzilgan bo'lsa, None."""
    try:
        return _load(path, path.stat().st_mtime_ns)
    except FileNotFoundError:
        return None


def _features(audio: np.ndarray) -> np.ndarray:
    audio = np.pad(audio, (0, max(0, RATE // 2 - len(audio)))).astype("float32")
    model = _model("wavlm_layer6.onnx")
    return model.run(None, {"input_values": audio[None]})[0][0]


def _unit(values: np.ndarray) -> np.ndarray:
    return values / (np.linalg.norm(values, axis=1, keepdims=True) + 1e-8)


def get_pitch(audio: np.ndarray) -> float:
    """O'rtacha ovoz balandligi, gers. Tovush o'zini qancha vaqtda takrorlashidan topiladi."""
    size, found = 1024, []
    for start in range(0, len(audio) - size + 1, size // 2):
        piece = audio[start : start + size]
        if np.sqrt((piece**2).mean()) < 0.02:
            continue  # jimlik
        power = np.abs(np.fft.rfft(piece - piece.mean(), 2 * size)) ** 2
        repeat = np.fft.irfft(power)
        shortest, longest = RATE // 400, RATE // 60  # odam ovozi: 60-400 gers
        step = shortest + int(np.argmax(repeat[shortest:longest]))
        if repeat[step] > 0.45 * repeat[0]:
            found.append(RATE / step)
    return float(np.median(found)) if found else 0.0


def resample(audio: np.ndarray, rate: int, new_rate: int) -> np.ndarray:
    """Chastotani o'zgartiradi (Furye usuli)."""
    size = round(len(audio) * new_rate / rate)
    old = np.fft.rfft(audio)
    new = np.zeros(size // 2 + 1, complex)
    common = min(len(old), len(new))
    new[:common] = old[:common]
    return (np.fft.irfft(new, size) * size / len(audio)).astype("float32")
