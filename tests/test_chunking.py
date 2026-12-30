"""Hujjatni bo'laklash testlari: qiymat o'z ustuni, davri va bo'limi bilan qolishi kerak."""

import io
import random
import zipfile

import pytest

from chunking import CHUNK_SIZE, Heading, Row, Text, make_chunks, split_text
from documents import MAX_FOUND, read_document, search_chunks

HTML = """<html><head><title>x</title><style>p{}</style></head><body><nav>Menyu</nav>
<h1>Tariflar</h1><p>Kirish so'zi.</p>
<h2>Qaytarish</h2><p>31-martgacha</p>
<table><tr><th rowspan=2>Savdo</th><th colspan=2>Narx</th></tr><tr><th>KGT</th><th>YGT</th></tr>
<tr><td>FBO</td><td>1 250</td><td>2 500</td></tr></table>
<p>1-apreldan</p>
<table><tr><th>Savdo</th><th>KGT</th></tr><tr><td rowspan="2">FBO</td><td>2 500</td></tr><tr><td>5 000</td></tr></table>
<script>yashirin()</script></body></html>"""


def texts(name, content):
    data = content if isinstance(content, bytes) else content.encode()
    return [text for _, text in read_document(name, data)]


def test_html_value_keeps_period_column_and_section():
    intro, tariffs = texts("a.html", HTML)

    assert intro == "Tariflar\nKirish so'zi."
    assert tariffs.splitlines() == [
        "Tariflar > Qaytarish",
        "31-martgacha",
        "Savdo = FBO | Narx, KGT = 1 250 | Narx, YGT = 2 500",
        "1-apreldan",
        "Savdo = FBO | KGT = 2 500",
        "Savdo = FBO | KGT = 5 000",
    ]


def test_long_table_repeats_heading_and_title():
    rows = "\n".join(f"| Tovar {n} | {n * 10} so'm |" for n in range(200))
    chunks = texts("a.md", f"# Narxlar\n\n2027-yil\n\n| Nomi | Narxi |\n|---|:-:|\n{rows}")

    assert len(chunks) > 5
    assert all(chunk.startswith("Narxlar\n2027-yil\nNomi = Tovar ") for chunk in chunks)
    assert "Nomi = Tovar 150 | Narxi = 1500 so'm" in "\n".join(chunks)


def test_long_row_repeats_first_column():
    text = "Kitob;Izoh;Betlar\nPython;" + "Yaxshi kitob. " * 150 + ";320\nJava;Qisqa;200"
    chunks = texts("a.csv", text)

    assert all(chunk.startswith("Kitob = Python | Izoh = Yaxshi") for chunk in chunks[:3])
    assert "Betlar = 320" in "".join(chunks) and "Kitob = Java" in chunks[-1]


def test_markdown_code_is_not_a_heading():
    chunks = texts("a.md", "# Dars\n\n```\n# izoh\nx = 1\n```\n\n## Bo'sh\n\n# Oxiri")
    assert chunks == ["Dars\n```\n# izoh\nx = 1\n```", "Dars > Bo'sh", "Oxiri"]


def test_docx_headings_and_tables():
    space = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

    def p(text, style=""):
        mark = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
        return f"<w:p>{mark}<w:r><w:t>{text}</w:t></w:r></w:p>"

    def row(*cells):
        return "<w:tr>" + "".join(f"<w:tc>{cell}</w:tc>" for cell in cells) + "</w:tr>"

    down = "<w:tcPr><w:vMerge/></w:tcPr>"
    start = '<w:tcPr><w:vMerge w:val="restart"/></w:tcPr>'
    table = row(p("Kun"), p("Dars")) + row(start + p("Dushanba"), p("Fizika")) + row(down + p(""), p("Kimyo"))
    # Uslub ID'si ruscha Word'dagidek "1", nomi esa "heading 1"
    styles = f'<w:styles {space}><w:style w:styleId="1"><w:name w:val="heading 1"/></w:style></w:styles>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/styles.xml", styles)
        archive.writestr(
            "word/document.xml",
            f"<w:document {space}><w:body>{p('Jadval', '1')}<w:tbl>{table}</w:tbl></w:body></w:document>",
        )
    assert texts("a.docx", buffer.getvalue()) == [
        "Jadval\nKun = Dushanba | Dars = Fizika\nKun = Dushanba | Dars = Kimyo"
    ]


def test_sentences_stay_whole():
    sentences = [f"Bu {n}-qoida haqidagi gap." for n in range(200)]
    parts = split_text(" ".join(sentences))
    assert all(part.endswith("gap.") for part in parts)
    assert " ".join(parts) == " ".join(sentences)


@pytest.mark.parametrize("seed", range(60))
def test_nothing_is_lost_or_too_long(seed):
    pick = random.Random(seed)
    count = 0

    def words(most):
        nonlocal count
        made = []
        for _ in range(pick.randint(1, most)):
            count += 1
            made.append(f"s{count}z" + "a" * pick.choice([0, 5, 9]) + pick.choice(["", ".", ",", "\n"]))
        return " ".join(made)

    units = []
    for _ in range(40):
        kind = pick.random()
        if kind < 0.3:
            units.append(Heading(pick.randint(1, 4), words(pick.choice([3, 30]))))
        elif kind < 0.6:
            units.append(Text(words(pick.choice([5, 400]))))
        else:
            cells = [(words(pick.choice([2, 20])), words(pick.choice([2, 300]))) for _ in range(3)]
            units.append(Row(cells, words(5) if pick.random() < 0.5 else ""))
    chunks = make_chunks(units)

    assert max(map(len, chunks)) <= CHUNK_SIZE
    kept = set("\n".join(chunks).split())
    values = []
    for unit in units:
        values += [value for _, value in unit.cells] if isinstance(unit, Row) else [unit.text]
    missing = [w for value in values for w in value.split() if w not in kept]
    assert missing == []
    assert make_chunks(units) == chunks


def test_search_result_size_is_limited():
    small = [{"name": "a", "text": f"python {n} " + "x" * 200} for n in range(50)]
    found = search_chunks(small, "python")
    assert 10 < len(found) and sum(len(c["text"]) for c in found) <= MAX_FOUND
