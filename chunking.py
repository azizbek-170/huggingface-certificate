"""Chunking: hujjatni o'zicha tushunarli bo'laklarga ajratish.

Ish ikki bosqichda bo'ladi:
1. Parsing (documents.py) fayldan sarlavha, matn va jadval satrlarini ajratadi.
2. Chunking (shu fayl) ularni CHUNK_SIZE dan oshmaydigan bo'laklarga yig'adi.

Har bir bo'lak tepasida bo'lim sarlavhasi, jadval satrida esa jadval nomi va
ustun nomlari turadi. Shunda "2 500" degan son nimaga tegishli ekani bo'lakning
o'zidan bilinadi.
"""

import re
from dataclasses import dataclass, field
from itertools import zip_longest

CHUNK_SIZE = 900  # bitta bo'lak uzunligi, belgilarda
MAX_HEADER = 250  # sarlavha va jadval nomi bo'lakni to'ldirib qo'ymasin

# Matn shu tartibda kesiladi: xatboshi, gap, qator, so'z
CUTS = (r".+?(?:\n\s*\n|$)", r".+?(?:[^\d\s][.!?…]+\s+|$)", r".+?(?:\n|$)", r"\s*\S+\s*")


@dataclass
class Heading:
    level: int
    text: str


@dataclass
class Text:
    text: str


@dataclass
class Row:
    """Jadval satri: cells ichida (ustun nomi, qiymat) juftlari."""

    cells: list[tuple[str, str]]
    title: str = ""


Unit = Heading | Text | Row


@dataclass
class _Section:
    level: int
    text: str
    used: bool = field(default=False)


def table_units(rows: list[list[str]], title: str = "", merged: bool = False) -> list[Unit]:
    """Jadval satrlarini ustun nomlariga bog'laydi. Birinchi satr ustun nomlari deb olinadi.

    merged: kataklari birlashishi mumkin (Word, HTML). Unda "Narx" ostidagi "KGT"
    ustuni "Narx, KGT" deb nomlanadi.
    """
    rows = [row for row in ([clean(cell) for cell in row] for row in rows) if any(row)]
    units: list[Unit] = []
    # Butun kenglikka yoyilgan birinchi satr jadvalning nomi
    while len(rows) > 2 and len(rows[0]) > 1 and len(set(rows[0])) == 1:
        units.append(Text(title := rows.pop(0)[0]))
    if len(title) > MAX_HEADER:
        title = ""
    if len(rows) < 2 or max(map(len, rows)) < 2:
        return units + [Text(" | ".join(filter(None, row))) for row in rows]
    names, *body = rows
    while merged and len(body) > 1 and any(a and a == b for a, b in zip(names, names[1:])):
        names = [", ".join(dict.fromkeys(filter(None, pair))) for pair in zip_longest(names, body.pop(0), fillvalue="")]
    for row in body:
        labels = names + [""] * (len(row) - len(names))
        cells = [(label, value) for label, value in zip(labels, row) if value]
        units.append(Row(cells, title))
    return units


def clean(text: str) -> str:
    return " ".join(text.split())


def make_chunks(units: list[Unit]) -> list[str]:
    """Birliklarni tartibi bilan bo'laklarga yig'adi. Har bo'lim alohida bo'lak bo'ladi."""
    chunks: list[str] = []
    path: list[_Section] = []
    body: list[str] = []

    def shown() -> list[_Section]:
        """Bo'lak tepasiga sig'adigan sarlavhalar: eng yaqinlari qoladi."""
        first = 0
        while len(" > ".join(s.text for s in path[first:])) > MAX_HEADER:
            first += 1
        return path[first:]

    def header() -> str:
        return " > ".join(section.text for section in shown())

    def flush() -> None:
        if body:
            chunks.append("\n".join(filter(None, [header(), *body])))
            body.clear()
            for section in shown():
                section.used = True

    def room() -> int:
        """Sarlavhadan keyin bitta bo'lakda qoladigan joy."""
        return CHUNK_SIZE - len(header()) - 1

    def add(lines: list[str]) -> None:
        """Satrlarni birga qo'shadi, sig'masa, avval yangi bo'lak ochadi."""
        if body and len("\n".join([*body, *lines])) > room():
            flush()
        body.extend(lines)

    def close(level: int) -> None:
        """Tugagan bo'limlarni yopadi. Ichi bo'sh sarlavha ham yo'qolib ketmaydi."""
        flush()
        while path and path[-1].level >= level:
            if not path[-1].used:
                chunks.append(header())
                for section in shown():
                    section.used = True
            path.pop()

    for unit in units:
        if isinstance(unit, Heading) and len(unit.text) <= MAX_HEADER:
            close(unit.level)
            path.append(_Section(unit.level, unit.text))
        elif isinstance(unit, Row):
            title = unit.title
            for line in row_lines(unit, room() - len(title) - 1):
                # Jadval nomi har bo'lakda bir marta yoziladi
                fits = title in body and len("\n".join([*body, line])) <= room()
                if title and not fits:
                    if title in body:
                        flush()
                    add([title, line])
                else:
                    add([line])
        else:
            for part in split_text(unit.text, room()):
                add([part])
    close(0)
    return chunks


def row_lines(row: Row, room: int) -> list[str]:
    """Satrni "ustun = qiymat" ko'rinishida yozadi.

    Satr sig'masa, bo'linadi va har qismida birinchi ustun takrorlanadi:
    usiz qiymatlar qaysi satrga tegishli ekani bilinmaydi.
    """

    def show(label: str, value: str) -> str:
        return f"{label} = {value}" if label else value

    whole = " | ".join(show(*cell) for cell in row.cells)
    if len(whole) <= room:
        return [whole]

    first = show(*row.cells[0])
    key, rest = ([first], row.cells[1:]) if len(first) <= room // 3 else ([], row.cells)
    lines, current = [], list(key)
    for label, value in rest:
        label = label if len(label) <= room // 3 else label[: room // 3 - 1] + "…"
        # Bitta katakning o'zi uzun bo'lishi ham mumkin
        space = room - len(" | ".join([*key, show(label, "")])) - 6
        for part in split_text(value, space):
            piece = show(label, part)
            if len(current) > len(key) and len(" | ".join([*current, piece])) > room:
                lines.append(" | ".join(current))
                current = list(key)
            current.append(piece)
    return [*lines, " | ".join(current)]


def split_text(text: str, room: int = CHUNK_SIZE, cut: int = 0) -> list[str]:
    """Matnni room dan oshmaydigan qismlarga bo'ladi: iloji bo'lsa, gapni kesmaydi."""
    text = text.strip()
    if len(text) <= room:
        return [text] if text else []
    if cut == len(CUTS):  # bitta juda uzun so'z, masalan havola
        return [text[i : i + room] for i in range(0, len(text), room)]
    parts: list[str] = []
    current = ""
    for piece in re.findall(CUTS[cut], text, re.DOTALL):
        if len((current + piece).strip()) <= room:
            current += piece
            continue
        if current.strip():
            parts.append(current.strip())
        *full, current = split_text(piece, room, cut + 1) or [""]
        parts.extend(full)
        # Keyingi qism shu qoldiqqa ulanadi, orasidagi bo'sh joy tiklanadi
        current += piece[len(piece.rstrip()) :]
    if current.strip():
        parts.append(current.strip())
    return parts
