"""Javobni ovoz uchun bo'laklarga ajratadi: har bo'lakni o'z tilidagi ovoz o'qiydi.

    Bu "success" so'zi, ruscha "успех".
    -> ("uz", "Bu"), ("en", "success"), ("uz", "so'zi, ruscha"), ("ru", "успех")

O'zbekcha gap ichidagi yakka inglizcha so'zni (Python, GitHub) o'zbekcha ovozning o'zi
to'g'ri o'qiydi. Qo'shtirnoqdagi so'z va butun gap esa o'sha tilning ovoziga beriladi.
"""

import re
from functools import lru_cache
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "prompts"
MAX_TEXT = 1500  # juda uzun javobning faqat boshi o'qiladi
MAX_PIECE = 150  # o'zbekcha ovoz qisqa bo'laklarni yaxshi o'qiydi
MONTHS = {
    "uz": "yanvar fevral mart aprel may iyun iyul avgust sentabr oktabr noyabr dekabr".split(),
    "ru": "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(),
    "en": "January February March April May June July August September October November December".split(),
}
DATES = {"uz": "{y}-yil {d}-{m}", "ru": "{d} {m} {y} года", "en": "{m} {d}, {y}"}
OR = {"uz": "yoki", "ru": "или", "en": "or"}
MARKS = "'’ʻʼ‘"
WORD = re.compile(rf"[A-Za-z]+(?:[{MARKS}][A-Za-z]+)*")
CONTRACTIONS = {"s", "t", "re", "ll", "ve", "d", "m"}  # it's, don't, we're
QUOTED = re.compile(r"[\"“”„«]([^\"“”„«»]+)[\"”“»]")

# Matnda til nomi aytilsa ("fransuzcha", "nemis tilida"), qo'shtirnoq ichi o'sha tilda.
LANGUAGES = {
    "ingliz": "en", "nemis": "de", "fransuz": "fr", "ispan": "es", "italyan": "it",
    "portugal": "pt", "turk": "tr", "polyak": "pl", "golland": "nl", "shved": "sv",
    "chex": "cs", "indonez": "id", "vyetnam": "vi",
}  # fmt: skip
LANGUAGE_NAME = re.compile(rf"\b({'|'.join(LANGUAGES)})(?:cha|chada| til)", re.IGNORECASE)
# Boshqa yozuvdagi matnning tili harfidan bilinadi.
SCRIPTS = {
    "ru": r"[Ѐ-ӿ]",
    "ar": r"[\u0600-\u06ff]",
    "ko": r"[\uac00-\ud7af]",
    "ja": r"[\u3040-\u30ff\u4e00-\u9fff]",
    "hi": r"[\u0900-\u097f]",
    "el": r"[\u0370-\u03ff]",
}
SIGNS = {
    "uz": {"+": "qo'shuv", "-": "ayiruv", "*": "karra", "/": "bo'lingan", "=": "teng"},
    "ru": {"+": "плюс", "-": "минус", "*": "умножить на", "/": "разделить на", "=": "равно"},
    "en": {"+": "plus", "-": "minus", "*": "times", "/": "divided by", "=": "equals"},
}
SAME_SIGNS = {"−": "-", "×": "*", "÷": "/"}

# "O'qilishi: ay nou" ko'z uchun yozilgan, uni ovoz buzib o'qiydi. Sarlavha alohida
# qatorda bo'lsa, keyingi bo'sh qatorgacha tashlab ketiladi.
READING = re.compile(
    rf"^[ \t*•-]*(?:o[{MARKS}]?qilishi|произношение|pronunciation)[*\s]*:[ \t*]*(?:\S.*|\n(?:.*\S.*(?:\n|$))*)",
    re.IGNORECASE | re.MULTILINE,
)

Segment = tuple[str, str]  # (til, matn)


@lru_cache(maxsize=1)
def english_words() -> dict[str, bool]:
    """Inglizcha so'zlar. False: o'zbekchada ham bor so'z (men, non), faylda "?" bilan."""
    lines = (FOLDER / "inglizcha.txt").read_text(encoding="utf-8").splitlines()
    return {
        line.rstrip("?"): not line.endswith("?")
        for line in lines
        if line and not line.startswith("#")
    }


def own_words() -> dict[str, str]:
    """O'zingiz yozadigan lug'at har safar o'qiladi: o'zgarish darrov ishlaydi."""
    lines = (FOLDER / "talaffuz.txt").read_text(encoding="utf-8").splitlines()
    pairs = (line.split("=", 1) for line in lines if "=" in line and line[0] != "#")
    return {written.strip(): spoken.strip() for written, spoken in pairs}


def split_languages(
    text: str, learned: dict[str, str] | None = None, lang: str = "uz"
) -> list[Segment]:
    """Javobni o'qiladigan bo'laklarga bo'ladi.

    learned: suhbatda foydalanuvchi tuzatgan talaffuzlar. lang: javobning asosiy tili.
    """
    text = _clean(text, lang)
    if lang != "uz":
        return _split_by_letters(_replace_words(text, learned or {}), lang)
    words = own_words() | (learned or {})
    segments: list[Segment] = []
    position = 0
    for start, end, lang in _foreign_parts(text):
        segments += _uzbek_pieces(text[position:start], words)
        segments.append((lang, text[start:end].strip()))
        position = end
    segments += _uzbek_pieces(text[position:], words)
    return segments


def _split_by_letters(text: str, base: str) -> list[Segment]:
    """Ruscha yoki inglizcha javob: boshqa yozuvdagi joylarni o'z tilining ovozi o'qiydi."""
    letters = {"en": "[A-Za-z]"} | SCRIPTS
    del letters[base]
    parts = sorted(
        (*match.span(), lang)
        for lang, letter in letters.items()
        for match in re.finditer(rf"{letter}+(?:[ ,.!?'’-]+{letter}+)*[.!?]?", text)
    )
    segments: list[Segment] = []
    position = 0
    for start, end, lang in parts:
        segments += _pieces(text[position:start], base)
        segments.append((lang, text[start:end].strip()))
        position = end
    return segments + _pieces(text[position:], base)


def speech_text(
    text: str, learned: dict[str, str] | None = None, lang: str = "uz"
) -> str:
    """Hamma tilni biladigan bitta ovoz uchun matn: bo'laklarga ajratilmaydi."""
    return _replace_words(_clean(text, lang), learned or {}).replace("<", " ").strip()


def _clean(text: str, lang: str = "uz") -> str:
    """O'qib bo'lmaydigan narsalarni olib tashlaydi: kod, havola, belgilar."""
    text = re.sub(r"```.*?(```|$)", " ", text, flags=re.DOTALL)
    text = READING.sub("", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)  # [matn](havola) -> matn
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"(?<=\d) ?([+\-−*×/÷=]) ?(?=\d)", lambda m: _sign(m, lang), _fix_dates(text, lang))
    text = re.sub(r"(?<=\w) / (?=\w)", f" {OR[lang]} ", text)  # olma / nok -> olma yoki nok
    text = re.sub(r"[*_`#|>]|[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", " ", text)
    text = re.sub(r"^\s*[-•] ", "", text, flags=re.MULTILINE)
    # Ro'yxatdagi har qator alohida gap bo'lib o'qiladi.
    text = re.sub(r"(?<=[^\s.!?:;,])[ \t]*\n+", ". ", text.strip())
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT].rsplit(" ", 1)[0]
    return text


def _sign(match: re.Match[str], lang: str) -> str:
    """7 * 8 = 56 -> 7 karra 8 teng 56. Lekin 3-5 kun va 1/2 o'zicha qoladi."""
    if match[0] in ("-", "/"):
        return match[0]
    return f" {SIGNS[lang][SAME_SIGNS.get(match[1], match[1])]} "


def _fix_dates(text: str, lang: str) -> str:
    """2027-02-02 -> 2027-yil 2-fevral"""

    def spoken(match: re.Match[str]) -> str:
        year, month, day = (int(part) for part in match.groups())
        if not 1 <= month <= 12:
            return match[0]
        return DATES[lang].format(y=year, d=day, m=MONTHS[lang][month - 1])

    return re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", spoken, text)


def _replace_words(text: str, words: dict[str, str]) -> str:
    """So'zlarni aytiladigan ko'rinishiga almashtiradi."""
    for written, spoken in words.items():
        pattern = rf"(?<!\w){re.escape(written)}(?!\w)"
        text = re.sub(pattern, lambda match: spoken, text, flags=re.IGNORECASE)
    return text


def _uzbek_pieces(text: str, words: dict[str, str]) -> list[Segment]:
    """O'zbekcha matnni gaplar bo'yicha bo'ladi. Birinchi gap alohida: ovoz tez boshlanadi."""
    return _pieces(_replace_words(text, words), "uz")


def _pieces(text: str, lang: str) -> list[Segment]:
    text = text.lstrip(' "“”„«»,.:;?!)').rstrip(' "“”„«»,(')
    pieces: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+(?=\D)", text):
        if len(pieces) > 1 and len(pieces[-1]) + len(sentence) < MAX_PIECE:
            pieces[-1] += " " + sentence
        else:
            pieces.append(sentence)
    return [(lang, piece) for piece in pieces if re.search(r"\w", piece)]


# ---------- Boshqa tildagi joylar ----------


def _foreign_parts(text: str) -> list[tuple[int, int, str]]:
    """Boshqa tildagi joylar: (boshi, oxiri, til)."""
    parts = []
    # 1. Boshqa yozuv: ruscha, arabcha, koreyscha
    for lang, letter in SCRIPTS.items():
        for match in re.finditer(rf"{letter}+(?:[ ,.!?'’-]+{letter}+)*[.!?]?", text):
            # ў, қ, ғ, ҳ bo'lsa, bu o'zbekcha kirill, uni o'zbekcha ovoz o'qiydi.
            if not re.search("[ўқғҳЎҚҒҲ]", match[0]):
                parts.append((*match.span(), lang))
    # 2. Qo'shtirnoq ichi: "success", fransuzcha "bonjour"
    for match in QUOTED.finditer(text):
        lang = _named_language(text, match)
        if lang and lang != "en" and re.match(r"[^\W\d_]", match[1]):
            parts.append((*match.span(1), lang))
        elif _count_english(match[1]) >= 1:
            parts.append((*match.span(1), "en"))
    # 3. Harflab aytish: S-U-C-C-E-S-S yoki A, B, C
    letters = rf"(?<![\w{MARKS}])[A-Za-z](?:(?: ?[-–—,] ?| )[A-Za-z]){{2,}}(?![\w{MARKS}])"
    parts += [(*match.span(), "en") for match in re.finditer(letters, text)]
    # 4. Ketma-ket kamida uchta inglizcha so'z: gap yoki ibora
    for match in re.finditer(rf"{WORD.pattern}(?:,? {WORD.pattern}){{2,}}", text):
        parts += _english_runs(match)

    result: list[tuple[int, int, str]] = []
    for part in sorted(parts):  # ustma-ust tushganlarining birinchisi qoladi
        if not result or part[0] >= result[-1][1]:
            result.append(part)
    return result


def _named_language(text: str, match: re.Match[str]) -> str | None:
    """Qo'shtirnoqdan oldin yoki keyin aytilgan til nomi."""
    before = LANGUAGE_NAME.findall(text[max(0, match.start() - 40) : match.start()])
    after = LANGUAGE_NAME.findall(text[match.end() : match.end() + 25])
    names = before[-1:] or after[:1]
    return LANGUAGES[names[0].lower()] if names else None


def _english_runs(match: re.Match[str]) -> list[tuple[int, int, str]]:
    runs: list[list[re.Match[str]]] = [[]]
    for word in WORD.finditer(match.string, match.start(), match.end()):
        if _is_english(word[0]) is None:
            runs.append([])
        else:
            runs[-1].append(word)
    return [
        # Gap oxiridagi belgi ham kiradi, ohang to'g'ri chiqishi uchun.
        (
            run[0].start(),
            re.compile(r"[.?!]*").match(match.string, run[-1].end()).end(),
            "en",
        )
        for run in runs
        if len(run) >= 3 and sum(_is_english(w[0]) is True for w in run) >= 2
    ]


def _count_english(text: str) -> int:
    """Aniq inglizcha so'zlar soni. Bitta notanish so'z bo'lsa ham, 0."""
    kinds = [_is_english(word) for word in WORD.findall(text)]
    return 0 if None in kinds else kinds.count(True)


def _is_english(word: str) -> bool | None:
    """True: inglizcha. False: ikkala tilda ham bor (men). None: inglizcha emas."""
    first, *rest = re.split(f"[{MARKS}]", word.lower())
    if any(part not in CONTRACTIONS for part in rest):
        return None
    if first in ("a", "i"):
        return False
    return english_words().get(first)
