"""Agent siklining testlari."""

from datetime import date

import pytest

import tools
from agent import MAX_STEPS, Agent, is_simple
from fake_llm import FakeLLM, call, say
from llm import LLMError, LLMReply, Stop, ToolCall, ToolResults
from tools import make_tool, run_tool

TOOLS = {"days_until": make_tool(tools.days_until)}


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    """Testlarda "bugun" doim 2030-01-01."""
    monkeypatch.setattr(tools, "today", lambda: date(2030, 1, 1))


def test_tool_call_then_final_answer():
    llm = FakeLLM(
        [call(("a1", "days_until", {"target_date": "2030-01-11"})), say("10 kun qoldi.")]
    )
    agent = Agent(llm, TOOLS)

    assert agent.ask("Necha kun qoldi?") == "10 kun qoldi."

    # Ikkinchi chaqiruvda LLM tool natijasini ko'rgan bo'lishi kerak.
    [result] = llm.seen[1][-1].results
    assert result.call_id == "a1"
    assert not result.is_error
    assert "10 kun qoldi" in result.content


def test_two_tools_one_fails():
    llm = FakeLLM(
        [
            call(
                ("bad", "days_until", {"target_date": "ertaga"}),
                ("good", "days_until", {"target_date": "2030-01-03"}),
            ),
            say("Tayyor."),
        ]
    )

    assert Agent(llm, TOOLS).ask("Savol") == "Tayyor."

    # Ikkala chaqiruvga ham, o'z tartibida va o'z ID'si bilan javob bor.
    bad, good = llm.seen[1][-1].results
    assert (bad.call_id, bad.is_error) == ("bad", True)
    assert "YYYY-MM-DD" in bad.content
    assert (good.call_id, good.is_error) == ("good", False)
    assert "2 kun qoldi" in good.content


def test_crashing_tool_does_not_crash_agent():
    def broken() -> str:
        """Doim xato beradi."""
        raise RuntimeError("ichki nosozlik")

    llm = FakeLLM([call(("x", "broken", {})), say("Uzr, bo'lmadi.")])

    assert Agent(llm, {"broken": make_tool(broken)}).ask("Savol") == "Uzr, bo'lmadi."
    [result] = llm.seen[1][-1].results
    assert result.is_error
    assert "ichki nosozlik" in result.content


def test_unknown_tool_is_reported_to_llm():
    llm = FakeLLM([call(("x", "yoq_tool", {})), say("Tushundim.")])

    assert Agent(llm, TOOLS).ask("Savol") == "Tushundim."
    [result] = llm.seen[1][-1].results
    assert result.is_error
    assert "yoq_tool" in result.content


def test_stops_after_max_steps():
    # LLM to'xtamasdan tool chaqiraveradi.
    replies = [
        call((str(i), "days_until", {"target_date": "2030-01-02"}))
        for i in range(MAX_STEPS + 5)
    ]
    llm = FakeLLM(replies)

    answer = Agent(llm, TOOLS).ask("Savol")

    assert MAX_STEPS == 10
    assert len(llm.seen) == 10
    assert "10 qadamda" in answer


@pytest.mark.parametrize(
    "reply",
    [
        LLMReply(Stop.OTHER, text="Yarim jav", stop_detail="max_tokens"),
        LLMReply(
            Stop.OTHER,
            tool_calls=[ToolCall("x", "spy", {})],
            stop_detail="max_tokens",
        ),
        LLMReply(Stop.TOOL_USE, stop_detail="max_tokens"),  # tool so'raldi, lekin yo'q
        LLMReply(Stop.DONE, stop_detail="max_tokens"),  # bo'sh javob
    ],
)
def test_unexpected_stop(reply):
    ran = []

    def spy() -> str:
        """Bajarilganini yozib qo'yadi."""
        ran.append(True)
        return "ok"

    llm = FakeLLM([reply])
    answer = Agent(llm, {"spy": make_tool(spy)}).ask("Savol")

    assert "kutilmagan sabab" in answer
    assert "max_tokens" in answer
    assert ran == []  # tool bajarilmagan
    assert len(llm.seen) == 1  # sikl darhol to'xtagan


def test_conversation_continues_after_failure():
    llm = FakeLLM([LLMReply(Stop.OTHER, stop_detail="refusal"), say("Salom!")])
    agent = Agent(llm, TOOLS)

    agent.ask("Birinchi savol")
    assert agent.ask("Ikkinchi savol") == "Salom!"

    # Savol va javoblar almashib keladi: savol, xabar, savol.
    kinds = [type(message).__name__ for message in llm.seen[1]]
    assert kinds == ["UserMessage", "LLMReply", "UserMessage"]


def test_debug_prints_action_and_observation(capsys):
    replies = [call(("a", "days_until", {"target_date": "2030-01-02"})), say("Javob")]

    Agent(FakeLLM(replies), TOOLS, debug=True).ask("Savol")
    output = capsys.readouterr().out
    assert "Amal: days_until" in output
    assert "Natija: Bugun 2030-01-01" in output

    Agent(FakeLLM(replies), TOOLS).ask("Savol")
    assert capsys.readouterr().out == ""


def test_llm_error_is_shown_to_user():
    class DeadLLM:
        def chat(self, system, messages, tools):
            raise LLMError("Hisobingizda kredit tugagan.")

    assert Agent(DeadLLM(), TOOLS).ask("Savol") == "Hisobingizda kredit tugagan."


@pytest.mark.parametrize("allowed", [False, True])
def test_delete_task_needs_permission(storage, all_tools, allowed):
    task_id = storage.add_task("Kitob o'qish", None)
    questions = []

    def confirm(question):
        questions.append(question)
        return allowed

    llm = FakeLLM([call(("d", "delete_task", {"task_id": task_id})), say("Bo'ldi.")])
    agent = Agent(llm, all_tools, confirm=confirm)
    agent.ask("O'chir")

    [result] = next(m for m in agent.messages if isinstance(m, ToolResults)).results
    assert len(questions) == 1
    assert "Kitob o'qish" in questions[0]  # nima o'chishi ko'rinadi
    assert result.is_error is not allowed
    assert (storage.get_task(task_id) is None) is allowed


def test_delete_task_is_denied_by_default(storage, all_tools):
    task_id = storage.add_task("Kitob o'qish", None)
    llm = FakeLLM([call(("d", "delete_task", {"task_id": task_id})), say("Bo'lmadi.")])

    Agent(llm, all_tools).ask("O'chir")

    assert storage.get_task(task_id) is not None


# ----- Limitni tejash -----

READY = {"days_until": make_tool(tools.days_until, ready=True)}
DAYS = ("a", "days_until", {"target_date": "2030-01-11"})


def test_ready_result_needs_one_request():
    llm = FakeLLM([call(DAYS), say("Arzimaydi!")])
    agent = Agent(llm, READY)

    assert "10 kun qoldi" in agent.ask("Necha kun qoldi?")
    assert len(llm.seen) == 1

    # Suhbat buzilmaydi: natijadan keyin javob, undan keyin yangi savol turadi.
    assert agent.ask("Rahmat") == "Arzimaydi!"
    kinds = [type(message).__name__ for message in llm.seen[1]]
    assert kinds == ["UserMessage", "LLMReply", "ToolResults", "LLMReply", "UserMessage"]


@pytest.mark.parametrize(
    ("question", "bad_date"),
    [("Necha kun qoldi va tuple nima?", False), ("Necha kun qoldi?", True)],
)
def test_llm_is_asked_again_when_needed(question, bad_date):
    """Bir nechta ish so'ralsa yoki tool xato bersa, sikl odatdagidek davom etadi."""
    first = ("a", "days_until", {"target_date": "ertaga"}) if bad_date else DAYS
    llm = FakeLLM([call(first), say("To'liq javob")])
    assert Agent(llm, READY).ask(question) == "To'liq javob"
    assert len(llm.seen) == 2


def test_unready_tool_keeps_the_loop_going():
    llm = FakeLLM([call(DAYS, ("b", "calculate", {"expression": "2+2"})), say("Javob")])
    both = READY | {"calculate": make_tool(tools.calculate)}
    assert Agent(llm, both).ask("Hisobla") == "Javob"


@pytest.mark.parametrize(
    ("text", "simple"),
    [
        ("Imtihongacha necha kun qoldi?", True),
        ("Ertaga soat 9:00 da darsga chiqishni eslat", True),
        ("Vazifa qo'sh: non, sut", False),
        ("Vazifalarimni ko'rsat. Keyin birini o'chir", False),
        ("Kitobni belgila so‘ng ro'yxatni ber", False),
        ("a" * 200, False),
    ],
)
def test_is_simple(text, simple):
    assert is_simple(text) is simple


def test_llm_sees_fresh_time_and_tasks(storage, all_tools):
    seen = []

    class Watcher:
        def chat(self, system, messages, tools):
            seen.append(system)
            return say("Xo'p")

    agent = Agent(
        Watcher(), all_tools, "Qoidalar", context=lambda: tools.current_context(storage)
    )
    agent.ask("Salom")
    storage.add_task("Kitob o'qish", None)
    agent.ask("Salom")

    assert seen[0].startswith("Qoidalar") and "Hozirgi vaqt" in seen[0]
    assert "Kitob" not in seen[0]
    assert "ID 1: Kitob o'qish" in seen[1]


def test_agent_remembers_its_corrected_mistake(storage, all_tools):
    fix = {"wrong": "yordamchisiman", "right": "yordamchingizman"}
    llm = FakeLLM([call(("c", "learn_correction", fix))])
    agent = Agent(llm, all_tools, context=lambda: tools.current_context(storage))

    answer = agent.ask("noto'g'ri gapirding yordamchingizman bo'ladi")

    assert "yordamchingizman" in answer
    assert len(llm.seen) == 1  # limit tejaladi
    # Yangi suhbatda ham, dastur qayta ochilganda ham LLM buni ko'radi.
    assert '"yordamchisiman" emas, "yordamchingizman"' in tools.current_context(storage)


def test_new_correction_replaces_the_old_one(storage):
    storage.save_correction("gap", "Kitobni", "birinchi")
    storage.save_correction("gap", "kitobni", "ikkinchi")
    storage.save_correction("talaffuz", "kitobni", "uchinchi")
    [gap] = storage.list_corrections("gap")
    assert gap["right"] == "ikkinchi"
    assert "uchinchi" not in tools.current_context(storage)  # faqat ovozga tegishli
    storage.delete_correction(gap["id"])
    assert "ikkinchi" not in tools.current_context(storage)


def test_rule_is_remembered_and_listed(storage, all_tools):
    rule = "eslatma yozmadingiz demasdan avval search_notes ni chaqir"
    answer = run_tool(all_tools, "learn_correction", {"wrong": "yozmagansiz", "right": rule, "kind": "qoida"}, lambda question: True)
    assert "qoidani eslab qoldim" in answer
    context = tools.current_context(storage)
    assert f"- {rule}" in context
    assert "Foydalanuvchining qoidalari" in context
    assert "takrorlama" not in context  # so'z tuzatishlari bo'lmagani uchun
    [item] = storage.list_corrections("qoida")
    storage.delete_correction(item["id"])
    assert "qoidalari" not in tools.current_context(storage)
