"""Tillar: o'zbekcha, ruscha, inglizcha.

Dastur matnlari kodda o'zbekcha yoziladi, tarjimasi web/tarjima.json da:
    "o'zbekcha matn": ["ruscha", "inglizcha"]
O'zgaradigan joylar {0}, {1} ko'rinishida. Tarjimasi yo'q matn o'zbekcha qoladi.
"""

import json
import re
from functools import lru_cache

from paths import ROOT

LANGS = ("uz", "ru", "en")
DEFAULT_LANG = "uz"

# Tool qaytaradigan vazifa: ID 3: matn (muddat: ...) [muhim] (har kuni) (bajarilgan)
TASK = re.compile(
    r"(ID \d+: .*?)(?: \(muddat: ([\d-]+)\))?( \[muhim\])?"
    r"( \(har kuni\)| \(har hafta\))?( \(bajarilgan\))?",
    re.DOTALL,
)


@lru_cache(maxsize=None)
def words(lang: str) -> dict[str, str]:
    """Tanlangan tilning lug'ati. O'zbekcha uchun bo'sh."""
    if lang not in LANGS[1:]:
        return {}
    data = json.loads((ROOT / "web" / "tarjima.json").read_text(encoding="utf-8"))
    return {text: both[LANGS.index(lang) - 1] for text, both in data.items()}


@lru_cache(maxsize=None)
def _patterns(lang: str) -> list[tuple[re.Pattern[str], str]]:
    """{0} li matnlar uchun andozalar. Uzuni birinchi: u aniqroq."""
    result = []
    for text in sorted((w for w in words(lang) if "{0}" in w), key=len, reverse=True):
        pattern = re.sub(r"\\\{\d\\\}", "(.*?)", re.escape(text))
        result.append((re.compile(pattern, re.DOTALL), words(lang)[text]))
    return result


def translate(text: str, lang: str) -> str:
    """Dastur xabarini tarjima qiladi. Ichidagi foydalanuvchi matniga tegmaydi."""
    known = words(lang)
    if not known or text in known:
        return known.get(text, text)
    if match := TASK.fullmatch(text):
        body, due, *tags = match.groups()
        parts = [body, known["(muddat: {0})"].replace("{0}", due) if due else ""]
        parts += [known[tag.strip()] for tag in tags if tag]
        return " ".join(part for part in parts if part)
    for pattern, translated in _patterns(lang):
        if match := pattern.fullmatch(text):
            inner = [_inner(value, lang) for value in match.groups()]
            return re.sub(r"\{(\d)\}", lambda m: inner[int(m[1])], translated)
    return text


def _inner(value: str, lang: str) -> str:
    """Xabar ichidagi xabar: vazifa yoki to'xtash sababi. Boshqasi o'zicha qoladi."""
    is_message = TASK.fullmatch(value) or value.endswith(")") or value == "sabab ko'rsatilmagan"
    return translate(value, lang) if is_message else value


def has_right_letters(text: str, lang: str) -> bool:
    """Javobda tanlangan til yozuvi bormi? Model ba'zan adashib arabcha yoki ibroniycha yozadi."""
    letters = {"uz": "[A-Za-zА-яЎўҚқҒғҲҳЁё]", "ru": "[А-яЁё]", "en": "[A-Za-z]"}[lang]
    has_words = any(char.isalpha() for char in text)
    return not has_words or re.search(letters, text) is not None


def language_rules(lang: str) -> str:
    """System prompt oxiriga: qaysi tilda javob berish."""
    if lang not in LANGS[1:]:
        return (
            "\n\nJAVOB TILI: foydalanuvchi o'zbek tilini tanlagan. Lotin yozuvidagi o'zbek tilida "
            "javob ber, oldingi suhbat boshqa tilda bo'lsa ham. Boshqa tilda faqat foydalanuvchi "
            "aniq so'rasa yoki o'sha tilni o'rgatayotganda yoz."
        )
    name, letters, title = {
        "ru": ("rus", "rus harflarida", "Произношение:"),
        "en": ("ingliz", "oddiy ingliz harflarida", "Pronunciation:"),
    }[lang]
    return (
        f"\n\nJAVOB TILI: foydalanuvchi {name} tilini tanlagan. Bu yuqoridagi hamma til "
        f"qoidasidan ustun. Har javobni {name} tilida yoz, o'zbekcha so'z aralashtirma, "
        "oldingi suhbat o'zbekcha bo'lsa ham. Boshqa tilda faqat foydalanuvchi aniq "
        "so'rasa yoki o'sha tilni o'rgatayotganda yoz.\n"
        "- Tool natijalari, vaqt va ro'yxatlar o'zbekcha keladi: mazmunini "
        f"{name} tiliga o'girib ayt. Oyna tugmalarining nomini ham {name} tilida ayt.\n"
        "- Vazifa va eslatma matnini foydalanuvchi aytgan tilda saqla, tarjima qilma.\n"
        f'- So\'z talaffuzini {letters}, "{title}" deb ko\'rsat.'
    )
