"""YouTube tool'i testlari: internetga chiqmaydi, brauzer ochmaydi."""

import json

import httpx2
import pytest

import youtube
from tools import ToolError, run_tool


def page(*videos):
    items = [{"adRenderer": {"id": "reklama"}}]
    items += [{"videoRenderer": video} for video in videos]
    data = json.dumps({"contents": {"items": items}})
    return f"<script>var ytInitialData = {data};</script>"


def video(id_="abcdefghi_1", title="Salomlashish  darsi"):
    return {
        "videoId": id_,
        "title": {"runs": [{"text": title}]},
        "lengthText": {"simpleText": "2:34"},
    }


def use_page(monkeypatch, text):
    addresses = []

    def load(address):
        addresses.append(address)
        return text

    monkeypatch.setattr(youtube, "_load", load)
    return addresses


def test_first_video_is_opened(monkeypatch, all_tools, opened):
    loaded = use_page(monkeypatch, page(video(), video("bbbbbbbbbbb")))
    answer = run_tool(all_tools, "open_video", {"query": "koreys & ingliz"})
    assert answer == "Videoni brauzerda ochdim: Salomlashish darsi (2:34)"
    assert opened == ["https://www.youtube.com/watch?v=abcdefghi_1"]
    assert loaded == [
        "https://www.youtube.com/results?search_query=koreys+%26+ingliz"
    ]


@pytest.mark.parametrize(
    "text",
    [
        "<html></html>",
        "<script>var ytInitialData = {buzuq};</script>",
        page({"videoId": "abcdefghi_1"}),
        page(video("../../yomon")),
    ],
)
def test_search_page_is_opened_when_nothing_fits(monkeypatch, all_tools, opened, text):
    use_page(monkeypatch, text)
    assert "qidiruvini" in run_tool(all_tools, "open_video", {"query": "dars"})
    assert opened == ["https://www.youtube.com/results?search_query=dars"]


def test_no_internet(monkeypatch, all_tools, opened):
    def fail(*args, **options):
        raise httpx2.ConnectError("x")

    monkeypatch.setattr(httpx2, "stream", fail)
    with pytest.raises(ToolError, match="Internetni"):
        run_tool(all_tools, "open_video", {"query": "dars"})
    with pytest.raises(ToolError):
        run_tool(all_tools, "open_video", {"query": "  "})
    assert opened == []
