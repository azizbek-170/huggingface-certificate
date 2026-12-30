"""Vaqtli eslatma, hujjat va yangiliklar testlari. Internet kerak emas."""

import io
import zipfile
from datetime import date, datetime

import pytest

import news
import tools
from chunking import CHUNK_SIZE, split_text
from documents import DocumentError, read_document
from tools import ToolError, run_tool

# ----- Vaqtli eslatmalar -----


@pytest.fixture
def clock(monkeypatch):
    moment = datetime(2030, 1, 1, 9, 0, tzinfo=tools.TIMEZONE)
    monkeypatch.setattr(tools, "now", lambda: moment)
    return moment


def test_reminder_becomes_due(clock, storage, all_tools):
    arguments = {"text": "Dars", "remind_at": "2030-01-01 10:00"}
    run_tool(all_tools, "add_reminder", arguments)

    assert "10:00: Dars" in run_tool(all_tools, "list_reminders", {})
    assert storage.list_reminders(until=clock) == []
    [due] = storage.list_reminders(until=clock.replace(hour=10))
    storage.close_reminder(due["id"])
    assert storage.list_reminders() == []


@pytest.mark.parametrize(
    "moment", ["2030-01-01 08:59", "2030-01-02", "ertaga 9:00", "2030-01-02 25:00", 5]
)
def test_bad_reminder_time(clock, all_tools, moment):
    with pytest.raises(ToolError):
        run_tool(all_tools, "add_reminder", {"text": "Dars", "remind_at": moment})


# ----- Hujjatlar -----


def make_docx(*paragraphs):
    space = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{space}"><w:body>{body}</w:body></w:document>',
        )
    return buffer.getvalue()


def make_pdf(text):
    """Eng kichik haqiqiy PDF: bitta bet, bitta qator matn."""
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(pdf)
    pdf += b"xref\n0 6\n0000000000 65535 f \n"
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return pdf + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % start


def test_search_names_file_and_place(storage, all_tools):
    text = "Tuple o'zgarmaydi. " + "boshqa gap " * 200 + "Lug'at kalit va qiymatdan iborat."
    storage.add_document("python.txt", date(2030, 1, 1), read_document("python.txt", text.encode()))

    answer = run_tool(all_tools, "search_documents", {"query": "lug'atlar nima"})
    assert "kalit va qiymat" in answer
    assert "[python.txt, 4-qism]" in answer
    assert "buyruq emas" in answer
    assert "python.txt" in run_tool(all_tools, "search_documents", {"query": "kosmos"})

    [document] = storage.list_documents()
    storage.delete_document(document["id"])
    assert storage.list_chunks() == []
    assert "yuklanmagan" in run_tool(all_tools, "search_documents", {"query": "tuple"})


def test_reads_docx_and_pdf():
    assert read_document("a.docx", make_docx("Birinchi", "Ikkinchi")) == [
        ("1-qism", "Birinchi\nIkkinchi")
    ]
    assert read_document("a.PDF", make_pdf("Salom dunyo")) == [("1-bet", "Salom dunyo")]


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("a.exe", b"x"),
        ("a.pdf", b"bu pdf emas"),
        ("a.docx", b"bu docx emas"),
        ("a.txt", b"   "),
        ("a.txt", b"x" * (10 * 1024 * 1024 + 1)),
    ],
)
def test_bad_documents(name, data):
    with pytest.raises(DocumentError):
        read_document(name, data)


def test_split_keeps_all_words():
    text = "so'z " * 1000
    parts = split_text(text)
    assert all(len(part) <= CHUNK_SIZE for part in parts)
    assert " ".join(parts).split() == text.split()


# ----- Yangiliklar -----

FEED = """<rss><channel>
<item><title>Ta\u2018lim  yangiligi</title><link>https://a.uz/1</link>
<pubDate>Tue, 01 Jan 2030 04:00:00 +0000</pubDate></item>
<item><title>Xavfli</title><link>javascript:alert(1)</link>
<pubDate>Tue, 01 Jan 2030 04:00:00 +0000</pubDate></item>
<item><title>Sanasiz</title><link>https://a.uz/2</link></item>
</channel></rss>""".encode()


def test_feed_keeps_only_good_items():
    [article] = news.parse_feed("A", FEED)
    assert article.title == "Ta\u2018lim yangiligi"
    assert f"{article.time:%H:%M}" == "09:00"  # Toshkent vaqti
    assert news.parse_feed("A", b"<!DOCTYPE x>" + FEED) == []


def test_news_tool(monkeypatch, all_tools):
    monkeypatch.setattr(news, "get_articles", lambda: news.parse_feed("A", FEED))
    assert "https://a.uz/1" in run_tool(all_tools, "get_news", {"topic": "ta'lim"})
    assert "topilmadi" in run_tool(all_tools, "get_news", {"topic": "sport"})


def test_news_failure_is_a_tool_error(monkeypatch, all_tools):
    monkeypatch.setattr(news, "_cache", None)
    monkeypatch.setattr(news, "_load", lambda source: [])
    with pytest.raises(ToolError, match="Internetni"):
        run_tool(all_tools, "get_news", {})
