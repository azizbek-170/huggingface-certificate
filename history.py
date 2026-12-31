"""Suhbat tarixi: saqlash, qayta ochish va LLM uchun qisqartirish.

Bitta "navbat" - foydalanuvchi savoli va unga javobgacha bo'lgan hamma xabar.
Suhbat faqat navbatlar chegarasidan kesiladi: tool chaqiruvi natijasiz qolmasligi kerak.
"""

import json
from dataclasses import asdict, replace

from llm import LLMReply, Message, Stop, ToolCall, ToolResult, ToolResults, UserMessage, plain_text
from storage import Storage

MAX_TURNS = 10  # LLM eski navbatlardan ko'pi bilan shuncha ko'radi
MAX_CHARS = 12_000  # va hammasi shuncha belgidan oshmaydi
MAX_PICTURE_TURNS = 2  # rasm shuncha oxirgi navbatda LLM'ga qayta ko'rsatiladi
MAX_RESULT = 800  # eski tool natijasidan shuncha belgi yetarli


def split_turns(messages: list[Message]) -> list[list[Message]]:
    turns: list[list[Message]] = []
    for message in messages:
        if isinstance(message, UserMessage) or not turns:
            turns.append([])
        turns[-1].append(message)
    return turns


def _light(turn: list[Message], keep_picture: bool) -> list[Message]:
    """Eski navbatning yengil nusxasi: uzun natijalar qisqaradi, eski rasm olib tashlanadi."""
    result: list[Message] = []
    for message in turn:
        if isinstance(message, ToolResults):
            message = ToolResults(
                [
                    replace(r, content=r.content[:MAX_RESULT] + " ... (qisqartirildi)")
                    if len(r.content) > MAX_RESULT
                    else r
                    for r in message.results
                ]
            )
        elif isinstance(message, LLMReply):
            # Asl javob faqat o'z navbatida kerak, keyin matn va chaqiruvlar yetadi.
            message = replace(message, raw=None)
        elif isinstance(message, UserMessage) and not keep_picture:
            message = UserMessage(plain_text(message.text))
        result.append(message)
    return result


def shorten(messages: list[Message]) -> list[Message]:
    """LLM ko'radigan suhbat: hozirgi navbat to'liq, eskilaridan faqat oxirgilari."""
    *old, current = split_turns(messages)
    kept: list[list[Message]] = []
    size = 0
    for age, turn in enumerate(reversed(old[-MAX_TURNS:])):
        light = _light(turn, keep_picture=age < MAX_PICTURE_TURNS)
        size += len(dump_turn(light))
        # Bitta oldingi navbat doim qoladi, aks holda "buni davom ettir" tushunarsiz bo'ladi.
        if kept and size > MAX_CHARS:
            break
        kept.insert(0, light)
    return [message for turn in (*kept, current) for message in turn]


def dump_turn(turn: list[Message]) -> str:
    """Navbatni bazaga yoziladigan JSON matnga aylantiradi."""
    items = []
    for message in turn:
        match message:
            case UserMessage():
                items.append({"user": plain_text(message.text)})  # rasmning o'zi saqlanmaydi
            case LLMReply():
                calls = [asdict(call) for call in message.tool_calls]
                items.append({"stop": message.stop.value, "text": message.text, "calls": calls})
            case ToolResults():
                items.append({"results": [asdict(r) for r in message.results]})
    return json.dumps(items, ensure_ascii=False)


def load_turn(text: str) -> list[Message]:
    turn: list[Message] = []
    for item in json.loads(text):
        if "user" in item:
            turn.append(UserMessage(item["user"]))
        elif "results" in item:
            turn.append(ToolResults([ToolResult(**r) for r in item["results"]]))
        else:
            calls = [ToolCall(**call) for call in item["calls"]]
            turn.append(LLMReply(Stop(item["stop"]), item["text"], calls))
    return turn


def load_chat(storage: Storage, chat: str) -> list[Message]:
    """Saqlangan suhbat. Buzilgan navbat bo'lsa, faqat o'sha tashlab ketiladi."""
    messages: list[Message] = []
    for text in storage.list_turns(chat):
        try:
            messages += load_turn(text)
        except (ValueError, KeyError, TypeError):
            continue
    return messages
