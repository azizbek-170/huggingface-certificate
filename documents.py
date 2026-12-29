"""Hujjatdan matn olish va undan qidirish (konspekt, kitob, qo'llanma).

Hujjat kichik bo'laklarga bo'linadi. Savol kelganda LLM'ga butun hujjat emas,
faqat savolga eng mos bo'laklar beriladi. Bu usul RAG deb ataladi.
"""

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Sequence
from pathlib import PurePath
from typing import Any

from pypdf import PdfReader

from storage import normalize

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_TEXT = 2_000_000  # bitta hujjatdagi eng ko'p belgi
CHUNK_SIZE = 900  # bitta bo'lak uzunligi, belgilarda
FORMATS = (".txt", ".md", ".pdf", ".docx")


class DocumentError(Exception):
    """Hujjatni o'qib bo'lmadi. Matni foydalanuvchi uchun."""


def read_document(name: str, data: bytes) -> list[tuple[str, str]]:
    """Fayldan (joyi, matni) bo'laklarini oladi. Joyi: "3-bet" yoki "2-qism"."""
    if len(data) > MAX_FILE_SIZE:
        raise DocumentError("Fayl juda katta. 10 MB dan kichik fayl tanlang.")
    kind = PurePath(name).suffix.lower()
    try:
        if kind in (".txt", ".md"):
            chunks = _by_part(_decode(data))
        elif kind == ".docx":
            chunks = _by_part(_read_docx(data))
        elif kind == ".pdf":
            pages = [page.extract_text() for page in PdfReader(io.BytesIO(data)).pages]
            chunks = [
                (f"{number}-bet", part)
                for number, page in enumerate(pages, start=1)
                for part in split_text(page)
            ]
        else:
            raise DocumentError(f"Bu tur ochilmaydi. Mumkin: {', '.join(FORMATS)}")
    except DocumentError:
        raise
    except Exception as error:  # buzuq fayl har xil xato berishi mumkin
        raise DocumentError("Fayl buzuq yoki parol bilan himoyalangan.") from error

    if not chunks:
        raise DocumentError(
            "Faylda matn topilmadi. Skaner qilingan rasm bo'lishi mumkin."
        )
    if sum(len(text) for _, text in chunks) > MAX_TEXT:
        raise DocumentError("Hujjatda matn juda ko'p. Uni bo'lib yuklang.")
    return chunks


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DocumentError("Matn kodirovkasi noma'lum. Faylni UTF-8 da saqlang.")


def _read_docx(data: bytes) -> str:
    """.docx aslida zip arxiv, matni word/document.xml ichida turadi."""
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.getinfo("word/document.xml").file_size > 50 * 1024 * 1024:
            raise DocumentError("Hujjatda matn juda ko'p. Uni bo'lib yuklang.")
        root = ET.fromstring(archive.read("word/document.xml"))
    return "\n".join(
        "".join(piece.text or "" for piece in paragraph.iter(f"{word}t"))
        for paragraph in root.iter(f"{word}p")
    )


def _by_part(text: str) -> list[tuple[str, str]]:
    return [(f"{n}-qism", part) for n, part in enumerate(split_text(text), start=1)]


def split_text(text: str) -> list[str]:
    """Matnni CHUNK_SIZE dan oshmaydigan bo'laklarga bo'ladi, so'zni kesmaydi."""
    parts: list[str] = []
    current = ""
    for word in re.findall(r"\S+\s*", text):
        if current and len(current) + len(word) > CHUNK_SIZE:
            parts.append(current.strip())
            current = ""
        current += word
    if current.strip():
        parts.append(current.strip())
    return parts


def search_chunks(chunks: Sequence[Any], query: str, limit: int = 4) -> list[Any]:
    """Savoldagi so'zlar eng ko'p uchragan bo'laklar."""
    stems = {_stem(word) for word in re.findall(r"[\w']+", normalize(query))}
    stems = {stem for stem in stems if len(stem) > 2}
    scored = []
    for chunk in chunks:
        text = normalize(f"{chunk['name']} {chunk['text']}")
        counts = [text.count(stem) for stem in stems]
        found = sum(count > 0 for count in counts)
        if found:
            scored.append((found, sum(counts), chunk))
    scored.sort(key=lambda item: item[:2], reverse=True)
    return [chunk for _, _, chunk in scored[:limit]]


def _stem(word: str) -> str:
    """Qo'shimchani taxminan kesadi: "ro'yxatlarni" -> "ro'yxatla"."""
    return word if len(word) <= 5 else word[: max(5, len(word) - 3)]
