"""YouTube'dan video topadi va brauzerda ochadi. Boshqa saytga yoki faylga tegmaydi."""

import json
import re
import webbrowser
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx2

SITE = "https://www.youtube.com"
HEADERS = {"User-Agent": "Yordamchi/1.0", "Accept-Language": "uz,en"}
MAX_SIZE = 6 * 1024 * 1024
# Qidiruv natijalari sahifa ichida shu nom bilan yozilgan bo'ladi.
RESULTS = re.compile(r"var ytInitialData = (\{.*?\});</script>", re.DOTALL)
VIDEO_ID = re.compile(r"[\w-]{11}", re.ASCII)


@dataclass
class Video:
    id: str
    title: str
    length: str  # masalan 2:34


class YouTubeError(Exception):
    """Video ochilmadi. Matni foydalanuvchi uchun."""


def open_video(query: str) -> Video | None:
    """Eng mos videoni ochadi. Topolmasa, qidiruv sahifasini ochadi va None qaytaradi."""
    address = f"{SITE}/results?{urlencode({'search_query': query})}"
    video = next(find_videos(_load(address)), None)
    if video:
        address = f"{SITE}/watch?{urlencode({'v': video.id})}"
    if not webbrowser.open(address):
        raise YouTubeError("Brauzerni ochib bo'lmadi.")
    return video


def _load(address: str) -> str:
    try:
        data = b""
        with httpx2.stream("GET", address, headers=HEADERS, timeout=15) as response:
            response.raise_for_status()
            for piece in response.iter_bytes():
                data += piece
                if len(data) > MAX_SIZE:
                    break
        return data.decode("utf-8", errors="replace")
    except httpx2.HTTPError as error:
        raise YouTubeError("YouTube ochilmadi. Internetni tekshiring.") from error


def find_videos(page: str) -> Iterator[Video]:
    """Sahifadagi videolar, YouTube qo'ygan tartibda. Reklama va kanallar kirmaydi."""
    match = RESULTS.search(page)
    try:
        results = json.loads(match[1]) if match else {}
    except json.JSONDecodeError:
        return
    for item in _find(results, "videoRenderer"):
        try:
            title = "".join(run["text"] for run in item["title"]["runs"])
            length = item.get("lengthText", {}).get("simpleText", "")
            if VIDEO_ID.fullmatch(item["videoId"]):
                yield Video(item["videoId"], " ".join(title.split()), length)
        except (KeyError, TypeError, AttributeError):
            continue


def _find(value: Any, name: str) -> Iterator[Any]:
    """Ichma-ich ma'lumotdan shu nomli hamma bo'laklarni topadi."""
    if isinstance(value, dict):
        for key, inner in value.items():
            if key == name:
                yield inner
            else:
                yield from _find(inner, name)
    elif isinstance(value, list):
        for inner in value:
            yield from _find(inner, name)
