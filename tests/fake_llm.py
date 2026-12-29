"""Soxta LLM: oldindan yozilgan javoblarni navbat bilan qaytaradi.

Internet ham, kalit ham kerak emas.
"""

from llm import LLMReply, Stop, ToolCall


class FakeLLM:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []  # har chaqiruvda LLM ko'rgan suhbatning nusxasi

    def chat(self, system, messages, tools):
        self.seen.append(list(messages))
        return self.replies.pop(0)


def say(text):
    """Yakuniy javob."""
    return LLMReply(Stop.DONE, text=text)


def call(*calls):
    """Tool chaqiruvi. Har biri: (id, tool nomi, qiymatlar)."""
    return LLMReply(Stop.TOOL_USE, tool_calls=[ToolCall(*c) for c in calls])
