"""Ovoz testlari. Internet va modellar kerak emas: ular soxta."""

import base64
import io
import wave

import numpy as np
import pytest

from voice import local as voice
from voice import pronounce
import web
from fake_llm import FakeLLM
from voice.pronounce import split_languages


class FakeModel:
    """Ikkala model o'rniga: 1 soniya jimlik, 1 soniya ovoz, 1 soniya jimlik."""

    sample_rate = 1000

    def __init__(self):
        self.calls = []

    def _audio(self):
        return np.concatenate([np.zeros(1000), np.full(1000, 0.02), np.zeros(1000)])

    def speak(self, text, voice, role):
        self.calls.append(("uz", text, voice))
        return self._audio()

    def get_voice_style(self, name):
        return name

    def synthesize(self, text, voice_style, lang, total_steps):
        self.calls.append((lang, text, voice_style))
        return self._audio().reshape(1, -1), None


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(voice, "uzbek_model", lambda: fake)
    monkeypatch.setattr(voice, "foreign_model", lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def empty_cache():
    voice.make_speech.cache_clear()


# ----- Ovoz -----


def test_speech_goes_to_window(model, storage, tmp_path):
    app = web.App(FakeLLM([]), storage, tmp_path)
    parts = app.handle("/api/speech/parts", {"text": 'Bu "success" degani'})
    assert parts == [("uz", "Bu"), ("en", "success"), ("uz", "degani")]
    for lang, text in parts:
        data = base64.b64decode(app.handle("/api/speech", {"lang": lang, "text": text}))
        with wave.open(io.BytesIO(data)) as sound:
            assert sound.getframerate() == 1000
            # Ortiqcha jimlik kesilgan: 3 soniyadan 1,24 soniya qoladi.
            assert sound.getnframes() == pytest.approx(1240, abs=2)
            samples = np.frombuffer(sound.readframes(2000), "<i2") / 32767
        assert samples.max() > 0.08  # past ovoz balandlatilgan
    # Hammasi erkak ovozi
    assert [call[2] for call in model.calls] == ["m1", "M1", "m1"]


def test_silent_audio(model, monkeypatch):
    monkeypatch.setattr(model, "_audio", lambda: np.zeros(100))
    assert voice.make_speech("uz", "Salom").startswith(b"RIFF")


def test_model_problem_is_explained(monkeypatch):
    def broken():
        raise OSError("internet yo'q")

    monkeypatch.setattr(voice, "uzbek_model", broken)
    voice.warm_up()  # xato dastur ochilishiga xalaqit bermaydi
    with pytest.raises(voice.VoiceError, match="internetni"):
        voice.make_speech("uz", "Salom")


# ----- O'zbekcha ovoz -----


@pytest.mark.parametrize(
    ("written", "spoken"),
    [
        ("Python'da list bor", "Python'da list bor"),
        ("2027-02-02 kuni", "2027-yil 2-fevral kuni"),
        ("2027-13-02 kuni", "2027-13-02 kuni"),
        ("7 * 8 = 56", "7 karra 8 teng 56"),
        ("3-5 kun, 1/2 qism", "3-5 kun, 1/2 qism"),
        ("Tarjima: xayol / tush", "Tarjima: xayol yoki tush"),
        ("**Tayyor** ✅ [sayt](https://a.uz) https://b.uz", "Tayyor sayt"),
        ("- Olma\n- 2 ta non", "Olma. 2 ta non"),
        ("Men non oldim, son esa bor", "Men non oldim, son esa bor"),
        ("Bog' va tog', ya'ni ma'lum so'z", "Bog' va tog', ya'ni ma'lum so'z"),
        ("“Salom dunyo” deb yoz", "Salom dunyo” deb yoz"),
        ("ўқиш ва ғоя", "ўқиш ва ғоя"),
    ],
)
def test_uzbek_voice(written, spoken):
    assert split_languages(written) == [("uz", spoken)]


def test_sentences_are_separate():
    parts = split_languages("Salom! Bugun ish ko'p. Avval dars. Keyin " + "so'z " * 40)
    assert parts[0] == ("uz", "Salom!")
    assert parts[1] == ("uz", "Bugun ish ko'p. Avval dars.")
    assert len(parts) == 3


def test_only_code_is_silent():
    assert split_languages("```x = 1```") == []


# ----- Boshqa tillar -----


@pytest.mark.parametrize(
    ("text", "segments"),
    [
        ("“Success” so'zi", [("en", "Success"), ("uz", "so'zi")]),
        ("S-U-C-C-E-S-S", [("en", "S-U-C-C-E-S-S")]),
        (
            "Masalan: How are you, my friend? Bu salom.",
            [("uz", "Masalan:"), ("en", "How are you, my friend?"), ("uz", "Bu salom.")],
        ),
        ('"I don\'t know" degani', [("en", "I don't know"), ("uz", "degani")]),
        ('Fransuzcha "bonjour"', [("uz", "Fransuzcha"), ("fr", "bonjour")]),
        ('"Danke" nemis tilida rahmat', [("de", "Danke"), ("uz", "nemis tilida rahmat")]),
        (
            'inglizcha "book", ruscha "книга"',
            [("uz", "inglizcha"), ("en", "book"), ("uz", "ruscha"), ("ru", "книга")],
        ),
        ("안녕하세요 salom", [("ko", "안녕하세요"), ("uz", "salom")]),
    ],
)
def test_foreign_voice(text, segments):
    assert split_languages(text) == segments


# ----- Lug'atlar -----


def test_own_words(monkeypatch, tmp_path):
    (tmp_path / "talaffuz.txt").write_text("# izoh = yo'q\nCodify = Kodifay\n", "utf-8")
    monkeypatch.setattr(pronounce, "FOLDER", tmp_path)
    assert pronounce.own_words() == {"Codify": "Kodifay"}
    assert pronounce._uzbek_pieces("codify sayti", pronounce.own_words()) == [("uz", "Kodifay sayti")]


def test_long_text_is_cut():
    parts = split_languages("so'z " * 1000)
    assert sum(len(text) for _, text in parts) <= pronounce.MAX_TEXT


def test_learned_words_win_over_the_file(monkeypatch, tmp_path):
    (tmp_path / "talaffuz.txt").write_text("Codify = Eski\n", "utf-8")
    (tmp_path / "inglizcha.txt").write_text("", "utf-8")
    monkeypatch.setattr(pronounce, "FOLDER", tmp_path)
    parts = pronounce.split_languages("Codify'da dars bor.", {"Codify": r"Kodi\1fay"})
    assert parts == [("uz", r"Kodi\1fay'da dars bor.")]
