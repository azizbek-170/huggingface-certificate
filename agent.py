"""Agent sikli: O'ylash -> Amal -> Natija.

Agent qaysi LLM ishlayotganini bilmaydi. U faqat llm.chat(...) ni chaqiradi
va LLMReply oladi.
"""

import re
import threading
from collections.abc import Callable
from typing import Any

from history import shorten
from llm import (
    LLM,
    LLMError,
    LLMReply,
    Message,
    Stop,
    ToolCall,
    ToolResult,
    ToolResults,
    UserMessage,
)
from tools import Tool, deny, run_tool

MAX_STEPS = 10

# Savolda bir nechta ish bo'lishi mumkinligini bildiradigan belgilar.
SEVERAL_THINGS = re.compile(
    r"\b(va|hamda|keyin|so'ng|yana|agar|nega|tushuntir\w*)\b|[,;\n]|[.?!]\s+\S",
    re.IGNORECASE,
)

# Ro'yxatning o'zi javob bo'lmaydigan savollar: sanash, tanlash, ha-yo'q yoki boshqa kun haqida.
NEEDS_THOUGHT = re.compile(
    r"\b(necht?a\w*|qancha\w*|qaysi\w*|eng|birinchi\w*|ertaga\w*|indin\w*|kecha\w*|hafta\w*|\w{2,}mi)\b",
    re.IGNORECASE,
)


def is_simple(text: str) -> bool:
    """Savol qisqa va bitta ish haqidami? Shubha bo'lsa, yo'q deydi."""
    return len(text) <= 120 and not SEVERAL_THINGS.search(re.sub("[‘’ʻʼ`]", "'", text))


# "Uyg'otaman", "eslatib qo'yaman", "eslatma qo'ydim" kabi va'dalar
PROMISE = re.compile(
    r"(uyg'ot|eslat)(ib (qo'y|tur))?a(man|miz)\b|eslatma\w* (qo'y|qo'sh|yoz|belgila|o'rnat)\w*di[mk]\b"
    r"|\b(разбужу|напомню)\b|напоминание (установлено|создано|добавлено)"
    r"|\bi(['’]ll| will| have|['’]ve) (wake you|remind you|set (a|an|your|the) (reminder|alarm))",
    re.IGNORECASE,
)
PROMISE_HINT = (
    "Diqqat: sen hozir eslatmani va'da qilding, lekin add_reminder ni chaqirmading, demak hech narsa "
    "yozilmadi. Kuni va soati ma'lum bo'lsa, hozir add_reminder ni chaqir. Ma'lum bo'lmasa, soatini so'ra."
)


def is_promise(text: str) -> bool:
    return bool(PROMISE.search(re.sub("[‘’ʻʼ`]", "'", text)))


class Stopped(Exception):
    """Foydalanuvchi "To'xtatish" tugmasini bosdi."""


class Agent:
    def __init__(
        self,
        llm: LLM,
        tools: dict[str, Tool],
        system: str = "",
        confirm: Callable[[str], bool] = deny,
        debug: bool = False,
        context: Callable[[], str] = str,
        translate: Callable[[str], str] = str,
        ready_answers: bool = True,
        is_readable: Callable[[str], bool] = bool,
    ):
        self.llm = llm
        self.tools = tools
        self.system = system
        self.confirm = confirm  # xavfli amal oldidan foydalanuvchidan so'raydi
        self.debug = debug
        self.context = context  # hozirgi vaqt va vazifalar, har savolda yangilanadi
        self.translate = translate  # dastur xabarlarini foydalanuvchi tiliga o'giradi
        # Tool natijalari o'zbekcha: boshqa tilda ularni LLM o'girib aytadi.
        self.ready_answers = ready_answers
        self.is_readable = is_readable  # javob foydalanuvchi tilining yozuvidami
        self.stopping = threading.Event()  # "To'xtatish" bosildi
        self.messages: list[Message] = []  # butun suhbat shu yerda turadi

    def ask(self, text: str, picture: str = "") -> str:
        """Foydalanuvchi savolini oladi, yakuniy javobni qaytaradi. picture: data:image/... manzili."""
        self.stopping.clear()
        content: str | list[dict[str, Any]] = text
        if picture:
            content = [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": picture}},
            ]
        self.messages.append(UserMessage(content))
        start = len(self.messages)
        system = f"{self.system}\n\n{self.context()}".strip()

        asked_again = warned = False
        for step in range(1, MAX_STEPS + 1):
            # O'ylash: LLM suhbatni ko'rib, keyingi qadamni tanlaydi.
            try:
                reply = self._think(system)
            except Stopped:
                done = self._used_tools(start)
                return self._give_up(
                    "To'xtatildi. Bajarib bo'lingan amallar bekor qilinmadi." if done else "To'xtatildi."
                )
            except LLMError as error:
                return self._give_up(str(error))

            # Tool chaqirilmadi va matn bor: ish tugadi.
            if reply.stop is Stop.DONE and reply.text and not reply.tool_calls:
                # Begona yozuvdagi javob: bir marta qayta so'raymiz. Yana shunday bo'lsa, bu ataylab.
                if not asked_again and not self.is_readable(reply.text):
                    asked_again = True
                    self._log(f"[{step}-qadam] Javob boshqa yozuvda, qayta so'rayapman")
                    continue
                # Quruq va'da: "uyg'otaman" dedi, lekin eslatma yozmadi. Bir marta eslatamiz.
                if "add_reminder" in self.tools and is_promise(reply.text) and not self._used_tools(start):
                    if not warned:
                        warned = True
                        system = f"{system}\n\n{PROMISE_HINT}"
                        self._log(f"[{step}-qadam] Va'da berdi, lekin tool chaqirmadi, qayta so'rayapman")
                        continue
                    note = self.translate("(Hozir yangi eslatma yozilmadi. Kuni va soatini aniq ayting.)")
                    return self._give_up(f"{reply.text}\n\n{note}")
                self.messages.append(reply)
                return reply.text

            # Javob uzunlik chegarasida kesildi: tayyor qismini yo'qotmaymiz.
            if reply.cut and reply.text and not reply.tool_calls:
                note = self.translate(
                    "(Javob uzun bo'lgani uchun shu yerda kesildi. "
                    "Davomi kerak bo'lsa, \"davom et\" deb yozing.)"
                )
                return self._give_up(f"{reply.text}\n\n{note}")

            # "Tool kerak" degan aniq sababdan boshqasi kutilmagan holat.
            if reply.stop is not Stop.TOOL_USE or not reply.tool_calls:
                reason = reply.stop_detail or reply.stop.value
                return self._give_up(
                    f"LLM kutilmagan sabab bilan to'xtadi: {reason}. "
                    "Savolni qayta yozib ko'ring."
                )

            # Amal: tool'larni LLM emas, bizning kod navbat bilan bajaradi.
            self.messages.append(reply)
            results = [self._run_call(step, call) for call in reply.tool_calls]

            # Natija: javoblar suhbatga qo'shiladi, sikl boshidan boshlanadi.
            self.messages.append(ToolResults(results))

            # Natijaning o'zi tayyor javob bo'lsa, LLM'dan qayta so'ramaymiz: limit tejaladi.
            if self.ready_answers and is_simple(text) and self._is_ready(text, results):
                self._log(f"[{step}-qadam] Natija tayyor javob, LLM qayta chaqirilmadi")
                parts = [reply.text, *(result.content for result in results)]
                answer = "\n".join(part for part in parts if part)
                self.messages.append(LLMReply(Stop.DONE, text=answer))
                return answer

        return self._give_up(
            f"{MAX_STEPS} qadamda javob topa olmadim, shuning uchun to'xtadim. "
            "Savolni soddaroq qilib ko'ring."
        )

    def _used_tools(self, start: int) -> bool:
        """Shu savolda biror tool ishladimi?"""
        return any(isinstance(message, ToolResults) for message in self.messages[start:])

    def _think(self, system: str) -> LLMReply:
        """LLM javobini kutadi. Kutish paytida to'xtatish bosilsa, javobi tashlab yuboriladi."""
        box: list[Any] = []
        finished = threading.Event()
        messages, tools = shorten(self.messages), list(self.tools.values())

        def work() -> None:
            try:
                box.append(self.llm.chat(system, messages, tools))
            except BaseException as error:
                box.append(error)
            finished.set()

        if self.stopping.is_set():
            raise Stopped
        threading.Thread(target=work, daemon=True).start()
        while not finished.wait(0.1):
            if self.stopping.is_set():
                raise Stopped
        if isinstance(box[0], BaseException):
            raise box[0]
        return box[0]

    def _is_ready(self, text: str, results: list[ToolResult]) -> bool:
        """Hamma natija xatosizmi va foydalanuvchiga shundayligicha ko'rsatsa bo'ladimi?"""
        if any(r.is_error or not self.tools[r.name].ready for r in results):
            return False
        return not (NEEDS_THOUGHT.search(text) and any(self.tools[r.name].listing for r in results))

    def _run_call(self, step: int, call: ToolCall) -> ToolResult:
        """Bitta chaqiruvni bajaradi. Xato bo'lsa ham natija qaytaradi."""
        self._log(f"[{step}-qadam] Amal: {call.name}({call.arguments})")
        try:
            content = run_tool(self.tools, call.name, call.arguments, self.confirm)
            result = ToolResult(call.id, call.name, content)
        except Exception as error:
            # Dastur qulamaydi: xato matnini LLM o'qiydi va o'zini tuzatadi.
            message = f"Xato: {error or type(error).__name__}"
            result = ToolResult(call.id, call.name, message, is_error=True)
        self._log(f"[{step}-qadam] Natija: {result.content}")
        return result

    def _give_up(self, message: str) -> str:
        """Ishni to'xtatadi. Xabar suhbatga ham yoziladi, shunda savol javobsiz qolmaydi."""
        message = self.translate(message)
        self.messages.append(LLMReply(Stop.DONE, text=message))
        return message

    def _log(self, line: str) -> None:
        if self.debug:
            print(line)
