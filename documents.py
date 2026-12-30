"""Hujjatdan matn olish va undan qidirish (konspekt, kitob, qo'llanma, jadval).

Fayldan avval sarlavha, matn va jadval satrlari o'qiladi (parsing), keyin ular
kichik bo'laklarga yig'iladi (chunking.py). Savol kelganda LLM'ga butun hujjat emas,
faqat savolga eng mos bo'laklar beriladi. Bu usul RAG deb ataladi.
"""

import csv
import io
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator, Sequence
from html.parser import HTMLParser
from pathlib import PurePath
from typing import Any

from pypdf import PdfReader

from chunking import MAX_HEADER, Heading, Text, Unit, clean, make_chunks, table_units
from storage import normalize

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_TEXT = 2_000_000  # bitta hujjatdagi eng ko'p belgi
MAX_FOUND = 3600  # bitta qidiruvda LLM'ga beriladigan eng ko'p belgi
FORMATS = (".txt", ".md", ".pdf", ".docx", ".html", ".htm", ".csv")


class DocumentError(Exception):
    """Hujjatni o'qib bo'lmadi. Matni foydalanuvchi uchun."""


def read_document(name: str, data: bytes) -> list[tuple[str, str]]:
    """Fayldan (joyi, matni) bo'laklarini oladi. Joyi: "3-bet" yoki "2-qism"."""
    if len(data) > MAX_FILE_SIZE:
        raise DocumentError("Fayl juda katta. 10 MB dan kichik fayl tanlang.")
    kind = PurePath(name).suffix.lower()
    try:
        if kind == ".pdf":
            pages = [page.extract_text() for page in PdfReader(io.BytesIO(data)).pages]
            chunks = [
                (f"{number}-bet", part)
                for number, page in enumerate(pages, start=1)
                for part in make_chunks([Text(page)])
            ]
        elif kind in FORMATS:
            readers = {".txt": _read_txt, ".md": _read_md, ".docx": _read_docx, ".csv": _read_csv}
            units = readers.get(kind, _read_html)(data)
            chunks = [(f"{n}-qism", part) for n, part in enumerate(make_chunks(units), start=1)]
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


def _read_txt(data: bytes) -> list[Unit]:
    return [Text(part) for part in re.split(r"\n\s*\n", _decode(data))]


def _read_md(data: bytes) -> list[Unit]:
    """Markdown: # sarlavhalar va | jadvallar |. Kod bloki ichidagi # sarlavha emas."""
    units: list[Unit] = []
    lines: list[str] = []
    table: list[list[str]] = []
    in_code = False

    def flush() -> None:
        if table:
            units.extend(table_units(table, _title_before(units)))
            table.clear()
        if text := "\n".join(lines).strip():
            units.append(Text(text))
        lines.clear()

    for line in _decode(data).splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_code = not in_code
        heading = re.match(r" {0,3}(#{1,6})\s+(.+?)\s*#*$", line)
        if in_code or not (heading or line.lstrip().startswith("|") or not line.strip()):
            if table:
                flush()
            lines.append(line)
        elif line.lstrip().startswith("|"):
            if not table:
                flush()
            cells = re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))
            if not all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in cells):
                table.append([cell.replace("\\|", "|") for cell in cells])
        else:
            flush()
            if heading:
                units.append(Heading(len(heading[1]), clean(heading[2])))
    flush()
    return units


def _title_before(units: list[Unit]) -> str:
    """Jadvaldan oldingi qisqa izoh uning nomi bo'ladi: "2026-yil 1-apreldan tariflar"."""
    if units and isinstance(units[-1], Text) and len(units[-1].text) <= MAX_HEADER:
        return units[-1].text
    return ""


def _read_csv(data: bytes) -> list[Unit]:
    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:10_000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return table_units(list(csv.reader(io.StringIO(text), dialect)))


WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _read_docx(data: bytes) -> list[Unit]:
    """.docx aslida zip arxiv, matni word/document.xml ichida turadi."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.getinfo("word/document.xml").file_size > 50 * 1024 * 1024:
            raise DocumentError("Hujjatda matn juda ko'p. Uni bo'lib yuklang.")
        root = ET.fromstring(archive.read("word/document.xml"))
        levels = _heading_levels(archive)

    def words(node: ET.Element) -> str:
        return "".join(piece.text or "" for piece in node.iter(f"{WORD}t"))

    units: list[Unit] = []
    for node in _blocks(root):
        if node.tag == f"{WORD}tbl":
            units.extend(table_units(_docx_rows(node, words), _title_before(units), merged=True))
        elif text := words(node).strip():
            style = node.find(f"{WORD}pPr/{WORD}pStyle")
            level = levels.get(style.get(f"{WORD}val", "")) if style is not None else None
            units.append(Heading(level, clean(text)) if level else Text(text))
    return units


def _heading_levels(archive: zipfile.ZipFile) -> dict[str, int]:
    """Uslub ID'si har tilda boshqacha, lekin nomi doim "heading 1" ko'rinishida."""
    if "word/styles.xml" not in archive.namelist():
        return {}
    levels = {}
    for style in ET.fromstring(archive.read("word/styles.xml")).iter(f"{WORD}style"):
        name = style.find(f"{WORD}name")
        found = re.fullmatch(r"(?i)heading (\d)", name.get(f"{WORD}val", "")) if name is not None else None
        if found:
            levels[style.get(f"{WORD}styleId", "")] = int(found[1])
    return levels


def _blocks(node: ET.Element) -> Iterator[ET.Element]:
    """Xatboshi va jadvallarni hujjatdagi tartibi bilan beradi."""
    for child in node:
        if child.tag in (f"{WORD}p", f"{WORD}tbl"):
            yield child
        else:
            yield from _blocks(child)


def _docx_rows(table: ET.Element, words: Any) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in table.iter(f"{WORD}tr"):
        row: list[str] = []
        for cell in line.findall(f"{WORD}tc"):
            text = " ".join(words(paragraph) for paragraph in cell.iter(f"{WORD}p"))
            span = cell.find(f"{WORD}tcPr/{WORD}gridSpan")
            merge = cell.find(f"{WORD}tcPr/{WORD}vMerge")
            # Tepadagi katak bilan birlashgan: qiymati o'shaniki
            if merge is not None and merge.get(f"{WORD}val") != "restart" and rows:
                text = rows[-1][len(row)] if len(row) < len(rows[-1]) else text
            width = int(span.get(f"{WORD}val", "1")) if span is not None else 1
            row += [text] * min(width, 50)
        rows.append(row)
    return rows


class _PageReader(HTMLParser):
    """HTML sahifadan sarlavha, matn va jadvallarni ajratadi. Menyu va skriptlar tashlanadi."""

    SKIP = ("script", "style", "nav", "template", "svg", "noscript", "title")
    BREAKS = ("p", "div", "li", "ul", "ol", "section", "article", "blockquote", "pre", "dt", "dd", "main")

    def __init__(self) -> None:
        super().__init__()
        self.units: list[Unit] = []
        self.text: list[str] = []
        self.skipped: list[str] = []
        self.depth = 0  # jadval ichidagi jadval tashqi katakka qo'shiladi
        self.in_pre = False
        self.rows: list[list[str]] = []
        self.spans: dict[int, tuple[int, str]] = {}  # ustun: (yana necha satr, qiymat)
        self.cell: tuple[int, int] | None = None
        self.title = ""

    def take(self) -> str:
        text = "".join(self.text)
        self.text.clear()
        return text.strip("\n") if self.in_pre else clean(text)

    def flush(self) -> None:
        if not self.depth and (text := self.take()).strip():
            self.units.append(Text(text))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skipped or tag in self.SKIP:
            if tag in self.SKIP:
                self.skipped.append(tag)
            return
        if tag == "table":
            self.flush()
            self.depth += 1
            if self.depth == 1:
                self.rows, self.spans, self.title = [], {}, _title_before(self.units)
        elif self.depth == 1 and tag == "tr":
            self.end_cell()
            self.rows.append([])
        elif self.depth == 1 and tag in ("td", "th"):
            self.end_cell()
            if not self.rows:
                self.rows.append([])
            self.text.clear()
            self.cell = (_span(attrs, "colspan", 50), _span(attrs, "rowspan", 500))
        elif tag == "br":
            self.text.append("\n" if self.in_pre else " ")
        elif self.depth:
            self.text.append(" ")
        elif tag in self.BREAKS or re.fullmatch("h[1-6]", tag):
            self.flush()
            self.in_pre = tag == "pre"

    def handle_endtag(self, tag: str) -> None:
        if self.skipped:
            if tag == self.skipped[-1]:
                self.skipped.pop()
            return
        if tag == "table" and self.depth:
            if self.depth == 1:
                self.end_cell()
                self.units.extend(table_units(self.rows, self.title, merged=True))
                self.text.clear()
            self.depth -= 1
        elif self.depth == 1 and tag in ("td", "th", "tr"):
            self.end_cell()
        elif self.depth == 1 and tag == "caption":
            self.title = self.take()
            self.units.append(Text(self.title))
        elif self.depth:
            self.text.append(" ")
        elif re.fullmatch("h[1-6]", tag):
            if text := self.take():
                self.units.append(Heading(int(tag[1]), text))
        elif tag in self.BREAKS:
            self.flush()
            self.in_pre = False

    def handle_data(self, data: str) -> None:
        if not self.skipped:
            self.text.append(data)

    def end_cell(self) -> None:
        """Katakni satrga yozadi. Birlashgan katak qiymati hamma o'z joyida takrorlanadi."""
        if not self.cell:
            return
        width, height = self.cell
        self.cell = None
        row, text = self.rows[-1], self.take()
        self.fill_spans(row)
        for _ in range(width):
            if height > 1:
                self.spans[len(row)] = (height - 1, text)
            row.append(text)
        # Shu satrda oxirgi ustunlar tepadan davom etayotgan bo'lishi mumkin
        self.fill_spans(row)

    def fill_spans(self, row: list[str]) -> None:
        while len(row) in self.spans:
            left, text = self.spans.pop(len(row))
            if left > 1:
                self.spans[len(row)] = (left - 1, text)
            row.append(text)


def _span(attrs: list[tuple[str, str | None]], name: str, most: int) -> int:
    value = dict(attrs).get(name) or "1"
    return min(max(int(value), 1), most) if value.isdecimal() else 1


def _read_html(data: bytes) -> list[Unit]:
    reader = _PageReader()
    reader.feed(_decode(data))
    reader.close()
    reader.flush()
    return reader.units


def search_chunks(chunks: Sequence[Any], query: str) -> list[Any]:
    """Savoldagi so'zlar eng ko'p uchragan bo'laklar, jami MAX_FOUND belgigacha."""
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
    found, size = [], 0
    for _, _, chunk in scored:
        size += len(chunk["text"])
        if size > MAX_FOUND:
            break
        found.append(chunk)
    return found


def _stem(word: str) -> str:
    """Qo'shimchani taxminan kesadi: "ro'yxatlarni" -> "ro'yxatla"."""
    return word if len(word) <= 5 else word[: max(5, len(word) - 3)]
