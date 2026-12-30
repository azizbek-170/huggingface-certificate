"""Tanlangan tildagi yangiliklarni ochiq RSS lentalardan oladi."""

import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import httpx2

SOURCES = {
    "uz": {
        "Kun.uz": "https://kun.uz/news/rss",
        "Gazeta.uz": "https://www.gazeta.uz/oz/rss/",
        "Spot.uz": "https://www.spot.uz/oz/rss/",
    },
    "ru": {
        "Kun.uz": "https://kun.uz/ru/news/rss",
        "Gazeta.uz": "https://www.gazeta.uz/ru/rss/",
        "Spot.uz": "https://www.spot.uz/ru/rss/",
    },
    "en": {
        "Kun.uz": "https://kun.uz/en/news/rss",
        "Gazeta.uz": "https://www.gazeta.uz/en/rss/",
        "BBC World": "https://feeds.bbci.co.uk/news/world/rss.xml",
    },
}
# Saytga dasturimiz kimligini ochiq aytamiz.
HEADERS = {"User-Agent": "Yordamchi/1.0 (RSS reader)"}
MAX_SIZE = 3 * 1024 * 1024
CACHE_SECONDS = 600  # saytlarni bezovta qilmaslik uchun 10 daqiqa eslab turamiz
TIMEZONE = ZoneInfo("Asia/Tashkent")


@dataclass
class Article:
    title: str
    link: str
    source: str
    time: datetime


class NewsError(Exception):
    """Yangiliklarni olib bo'lmadi. Matni foydalanuvchi uchun."""


_cache: tuple[float, list[Article]] | None = None
_lang = "uz"


def use_language(lang: str) -> None:
    """Keyingi yangiliklar shu tildagi manbalardan olinadi."""
    global _lang, _cache
    if lang != _lang:
        _lang, _cache = lang, None


def get_articles() -> list[Article]:
    """Hamma manbadagi yangiliklar, eng yangisi birinchi."""
    global _cache
    if _cache and time.monotonic() - _cache[0] < CACHE_SECONDS:
        return _cache[1]
    with ThreadPoolExecutor() as pool:
        lists = list(pool.map(_load, SOURCES[_lang].items()))
    articles = [article for one in lists for article in one]
    if not articles:
        raise NewsError("Yangiliklar yuklanmadi. Internetni tekshiring.")
    articles.sort(key=lambda article: article.time, reverse=True)
    _cache = (time.monotonic(), articles)
    return articles


def _load(source: tuple[str, str]) -> list[Article]:
    """Bitta manba. U ishlamasa, qolganlari ko'rinaveradi."""
    name, url = source
    try:
        data = b""
        with httpx2.stream(
            "GET", url, headers=HEADERS, timeout=10, follow_redirects=True
        ) as response:
            response.raise_for_status()
            for piece in response.iter_bytes():
                data += piece
                if len(data) > MAX_SIZE:
                    return []
        return parse_feed(name, data)
    except (httpx2.HTTPError, ET.ParseError):
        return []


def parse_feed(source: str, data: bytes) -> list[Article]:
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        return []  # RSS'da bular kerak emas, xavfli XML bo'lishi mumkin
    articles = []
    for item in ET.fromstring(data).iter("item"):
        title = re.sub(r"\s+", " ", item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        try:
            moment = parsedate_to_datetime(item.findtext("pubDate") or "")
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=TIMEZONE)
        if title and link.startswith(("https://", "http://")):
            articles.append(Article(title, link, source, moment.astimezone(TIMEZONE)))
    return articles
