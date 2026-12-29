"""O'z ovozida gapirish testlari. Model soxta, internet kerak emas."""

import base64
import io
import wave

import numpy as np
import pytest

from voice import local as voice
from voice import my_voice
import web
from fake_llm import FakeLLM
from voice.my_voice import RATE, RecordingError, read_recording, resample

OLD = my_voice.Voice(np.ones((5, my_voice.FEATURES), "float32"), 120.0)


def recording(seconds, level=0.3, rate=16000, channels=1):
    time = np.arange(int(seconds * rate)) / rate
    samples = (np.sin(2 * np.pi * 220 * time) * level * 32767).astype("<i2")
    file = io.BytesIO()
    with wave.open(file, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(np.repeat(samples, channels).tobytes())
    return file.getvalue()


class FakeModel:
    """Birinchi model nutqni bo'laklarga ajratadi, ikkinchisi bo'laklardan nutq yasaydi."""

    def __init__(self):
        self.chosen = []

    def run(self, names, values):
        if "input_values" in values:
            count = values["input_values"].shape[1] // 320
            pieces = np.random.default_rng(count).normal(size=(count, my_voice.FEATURES))
            return [pieces[None].astype("float32")]
        self.chosen.append(values["features"])
        return [np.full((1, 1, values["features"].shape[2] * 320), 0.2, "float32")]


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(my_voice, "_model", lambda name: fake)
    return fake


@pytest.fixture
def app(storage, tmp_path):
    return web.App(FakeLLM([]), storage, tmp_path)


@pytest.mark.parametrize("channels", [1, 2])
def test_good_recording(channels):
    audio = read_recording(recording(20, channels=channels))
    assert len(audio) == pytest.approx(20 * RATE, rel=0.02)


def test_quiet_microphone_is_fine():
    quiet = read_recording(recording(20, level=0.01))
    normal = read_recording(recording(20, level=0.3))
    assert np.abs(quiet - normal).max() < 0.02  # balandligi tenglangan


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        (b"rasm", "o'qib bo'lmadi"),
        (recording(3), "Atigi 3 soniya"),
        (recording(20, level=0.001), "deyarli eshitilmadi"),
        (recording(100), "uzun"),
        (recording(0), "formati"),
    ],
)
def test_bad_recording(data, problem):
    with pytest.raises(RecordingError, match=problem):
        read_recording(data)


def test_resample_keeps_the_sound():
    time = np.arange(16000) / 16000
    result = resample(np.sin(2 * np.pi * 440 * time), 16000, 22050)
    expected = np.sin(2 * np.pi * 440 * np.arange(22050) / 22050)
    assert np.abs(result - expected).max() < 0.01


def test_voice_is_saved_used_and_deleted(app, model, monkeypatch, tmp_path):
    used = []

    def fake_speech(lang, text, own):
        used.append(own)
        return b"wav"

    monkeypatch.setattr(web, "make_speech", fake_speech)
    body = {"content": base64.b64encode(recording(20)).decode()}
    app.handle("/api/voice/save", body)
    assert app.state()["own_voice"] is True
    assert [p.name for p in tmp_path.iterdir()] == ["voice.npz"]
    saved = app.own_voice()
    assert saved.pieces.shape == (1000, my_voice.FEATURES)  # 20 soniya
    assert saved.pitch == pytest.approx(220, rel=0.03)

    app.handle("/api/speech", {"lang": "ko", "text": "안녕"})
    app.handle("/api/voice/delete", {})
    app.handle("/api/speech", {"lang": "ko", "text": "안녕"})
    assert used == [saved, None]
    assert app.state()["own_voice"] is False


def test_bad_recording_keeps_the_old_voice(app, model, tmp_path):
    my_voice.save(OLD, tmp_path / "voice.npz")
    with pytest.raises(RecordingError):
        body = {"content": base64.b64encode(recording(2)).decode()}
        app.handle("/api/voice/save", body)
    assert app.own_voice().pitch == 120


def test_model_problem_is_explained(app, monkeypatch):
    def broken(name):
        raise OSError("internet yo'q")

    monkeypatch.setattr(my_voice, "_model", broken)
    body = {"content": base64.b64encode(recording(20)).decode()}
    with pytest.raises(voice.VoiceError, match="450 MB"):
        app.handle("/api/voice/save", body)
    assert app.own_voice() is None


def test_broken_and_old_files_are_ignored(app, tmp_path):
    (tmp_path / "voice.bin").write_bytes(b"0" * 1024)  # eski versiya
    assert app.own_voice() is None
    (tmp_path / "voice.npz").write_bytes(b"buzilgan")
    assert app.own_voice() is None
    app.delete_voice()
    assert list(tmp_path.iterdir()) == []


def test_new_recording_replaces_the_old(app, tmp_path):
    my_voice.save(OLD, tmp_path / "voice.npz")
    assert app.own_voice().pitch == 120
    my_voice.save(my_voice.Voice(OLD.pieces, 200.0), tmp_path / "voice.npz")
    assert app.own_voice().pitch == 200


@pytest.mark.parametrize("pitch", [60.0, 120.0, 240.0, 0.0])
def test_speed_and_pieces_are_kept(model, pitch):
    own = my_voice.Voice(np.full((6, my_voice.FEATURES), 3.0, "float32"), pitch)
    result = my_voice.change_voice(np.full(RATE * 2, 0.1), RATE, OLD, own)
    assert len(result) == RATE * 2  # gapirish tezligi o'zgarmaydi
    assert (model.chosen[0] == 3).all()  # nutq faqat foydalanuvchi tovushlaridan


def test_original_recording_can_be_heard(app, model, tmp_path):
    with pytest.raises(web.AppError, match="Avval"):
        app.handle("/api/voice/original", {})
    pieces = np.full((900, my_voice.FEATURES), 3.0, "float32")
    my_voice.save(my_voice.Voice(pieces, 120.0), tmp_path / "voice.npz")
    data = base64.b64decode(app.handle("/api/voice/original", {}))
    with wave.open(io.BytesIO(data)) as sound:
        assert sound.getnframes() == 350 * 320  # faqat boshi
    assert (model.chosen[0] == 3).all()


def test_pitch():
    time = np.arange(RATE) / RATE
    assert my_voice.get_pitch(np.sin(2 * np.pi * 110 * time)) == pytest.approx(110, rel=0.02)
    assert my_voice.get_pitch(np.zeros(RATE)) == 0


def test_every_language_goes_through_the_same_voice(model, monkeypatch):
    voice.make_speech.cache_clear()
    voice.model_voice.cache_clear()
    spoken = []

    def speak(lang, text):
        spoken.append(text)
        return np.full(16000, 0.1), 16000

    monkeypatch.setattr(voice, "_speak", speak)
    own = my_voice.Voice(np.full((6, my_voice.FEATURES), 3.0, "float32"), 120.0)
    for lang in ("uz", "en", "ru", "ko"):
        with wave.open(io.BytesIO(voice.make_speech(lang, "x", own))) as sound:
            assert sound.getframerate() == RATE
    assert len(model.chosen) == 4
    assert all((chosen == 3).all() for chosen in model.chosen)
    # Modellarning o'z ovozi faqat bir martadan aniqlanadi.
    assert len(spoken) == 4 + 2
    voice.make_speech.cache_clear()
    voice.model_voice.cache_clear()
