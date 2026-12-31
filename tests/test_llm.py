"""llm.py testlari: haqiqiy kutubxonalar, lekin soxta mahalliy server bilan."""

import json

import anthropic
import pytest
from huggingface_hub import InferenceClient

import llm
from agent import Agent
from llm import ClaudeLLM, HuggingFaceLLM, LLMError, SharedLLM, Stop, UserMessage, create_llm

# ----- Ikki xizmatning javob ko'rinishi -----


def hf_llm(server):
    client = InferenceClient(base_url=server.url, api_key="test", timeout=5)
    return HuggingFaceLLM("test-model", client)


def hf_reply(text="", calls=(), finish=None):
    tool_calls = [
        {
            "id": id_,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }
        for id_, name, arguments in calls
    ]
    message = {"role": "assistant", "content": text, "tool_calls": tool_calls or None}
    reason = finish or ("tool_calls" if calls else "stop")
    return 200, {
        "id": "1",
        "created": 1,
        "model": "test-model",
        "system_fingerprint": "",
        "choices": [{"index": 0, "finish_reason": reason, "message": message}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def claude_llm(server):
    client = anthropic.Anthropic(
        base_url=server.url, api_key="test", max_retries=0, timeout=5
    )
    return ClaudeLLM("test-model", client)


THINKING = {"type": "thinking", "thinking": "", "signature": "imzo"}


def claude_reply(text="", calls=(), finish=None):
    content = [THINKING]
    if text:
        content.append({"type": "text", "text": text})
    for id_, name, arguments in calls:
        content.append({"type": "tool_use", "id": id_, "name": name, "input": arguments})
    return 200, {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "test-model",
        "content": content,
        "stop_reason": finish or ("tool_use" if calls else "end_turn"),
        "stop_sequence": None,
        "usage": {"input_tokens": 1, "output_tokens": 1},
    }


BOTH = pytest.mark.parametrize(
    ("make_llm", "reply"),
    [(hf_llm, hf_reply), (claude_llm, claude_reply)],
    ids=["huggingface", "claude"],
)
CALLS = [
    ("c1", "calculate", {"expression": "2 + 3"}),
    ("c2", "calculate", {"expression": "1 / 0"}),
]


# ----- Testlar -----


@BOTH
def test_same_agent_works_with_both(server, all_tools, make_llm, reply):
    server.replies = [reply(calls=CALLS), reply("Javob: 5")]

    answer = Agent(make_llm(server), all_tools, "Qoidalar").ask("Hisobla")

    assert answer == "Javob: 5"
    assert len(server.requests[0]["tools"]) == len(all_tools)


def test_huggingface_request_format(server, all_tools):
    server.replies = [hf_reply(calls=CALLS), hf_reply("Bo'ldi")]
    Agent(hf_llm(server), all_tools, "Qoidalar").ask("Hisobla")

    system, user, assistant, first, second = server.requests[1]["messages"]
    assert (system["role"], system["content"]) == ("system", "Qoidalar")
    assert user == {"role": "user", "content": "Hisobla"}
    assert [c["id"] for c in assistant["tool_calls"]] == ["c1", "c2"]
    assert (first["role"], first["tool_call_id"]) == ("tool", "c1")
    assert first["content"] == "2 + 3 = 5"
    assert second["tool_call_id"] == "c2"
    assert "Nolga" in second["content"]


def test_claude_request_format(server, all_tools):
    server.replies = [claude_reply(calls=CALLS), claude_reply("Bo'ldi")]
    Agent(claude_llm(server), all_tools, "Qoidalar").ask("Hisobla")

    request = server.requests[1]
    assert request["system"] == "Qoidalar"
    _, assistant, results = request["messages"]
    # Claude'ning "thinking" bloki o'zgarishsiz qaytadi.
    assert assistant["content"][0] == THINKING
    # Hamma natija bitta xabarda.
    first, second = results["content"]
    assert (first["tool_use_id"], first["is_error"]) == ("c1", False)
    assert (second["tool_use_id"], second["is_error"]) == ("c2", True)


@pytest.mark.parametrize(
    ("make_llm", "reply", "reason"),
    [
        (hf_llm, hf_reply, "length"),
        (hf_llm, hf_reply, "content_filter"),
        (claude_llm, claude_reply, "max_tokens"),
        (claude_llm, claude_reply, "refusal"),
        (claude_llm, claude_reply, "pause_turn"),
    ],
)
def test_unexpected_stop_reasons(server, make_llm, reply, reason):
    server.replies = [reply("Yarim", calls=CALLS, finish=reason)]
    result = make_llm(server).chat("", [UserMessage("Savol")], [])
    assert result.stop is Stop.OTHER
    assert reason in result.stop_detail


def test_huggingface_stop_with_tool_calls(server):
    """Ba'zi provayderlar tool chaqirganda ham "stop" yozadi."""
    server.replies = [hf_reply(calls=CALLS, finish="stop")]
    result = hf_llm(server).chat("", [UserMessage("Savol")], [])
    assert result.stop is Stop.TOOL_USE


def test_huggingface_broken_json_goes_back_to_llm(server, all_tools):
    status, body = hf_reply(calls=CALLS[:1])
    call = body["choices"][0]["message"]["tool_calls"][0]
    call["function"]["arguments"] = '{"expression": '
    server.replies = [(status, body), hf_reply("Tuzatdim")]

    assert Agent(hf_llm(server), all_tools).ask("Hisobla") == "Tuzatdim"
    assert "Noto'g'ri qiymat" in server.requests[1]["messages"][-1]["content"]


@BOTH
@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, "qabul qilmadi"),
        (401, "Kalit noto'g'ri"),
        (402, "kredit"),
        (403, "ruxsat"),
        (404, "LLM_MODEL"),
        (429, "limiti"),
        (500, "nosozlik"),
    ],
)
def test_http_errors_in_uzbek(server, make_llm, reply, status, expected):
    server.replies = [(status, {"error": {"type": "x", "message": "server matni"}})]
    with pytest.raises(LLMError, match=expected):
        make_llm(server).chat("", [UserMessage("Savol")], [])


def test_daily_free_limit(server):
    message = "Rate limit exceeded: free-models-per-day. Add 10 credits"
    server.replies = [(429, {"error": {"message": message, "code": 429}})]
    with pytest.raises(LLMError, match="05:00"):
        hf_llm(server).chat("", [UserMessage("Savol")], [])


@BOTH
def test_no_connection(server, make_llm, reply):
    llm = make_llm(server)
    server.shutdown()
    server.server_close()
    with pytest.raises(LLMError, match="ulanib|uzoq"):
        llm.chat("", [UserMessage("Savol")], [])


# ----- Sozlama -----


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"LLM_PROVIDER": "boshqa"}, "LLM_PROVIDER"),
        ({"HF_TOKEN": "x"}, "LLM_MODEL"),
        ({"LLM_MODEL": "m"}, "HF_TOKEN"),
        ({"LLM_MODEL": "m", "HF_TOKEN": "(kalitingiz)"}, "hf_ bilan"),
        ({"LLM_MODEL": "m", "LLM_PROVIDER": "claude"}, "ANTHROPIC_API_KEY"),
    ],
)
def test_bad_settings(env, expected):
    with pytest.raises(LLMError, match=expected):
        create_llm(env)


def test_provider_choice():
    env = {"LLM_MODEL": "m", "HF_TOKEN": "hf_x", "ANTHROPIC_API_KEY": "sk-ant-y"}
    assert isinstance(create_llm(env), HuggingFaceLLM)  # standart
    assert isinstance(create_llm(env | {"LLM_PROVIDER": "claude"}), ClaudeLLM)


def test_openrouter(server, all_tools, monkeypatch):
    monkeypatch.setattr(llm, "OPENROUTER_URL", f"{server.url}/api/v1")
    env = {"LLM_PROVIDER": "openrouter", "LLM_MODEL": "a/b:free"}
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY"):
        create_llm(env)

    server.replies = [
        hf_reply(calls=CALLS),
        hf_reply("Javob: 5"),
        (401, {"error": {"message": "x", "code": 401}}),
        (200, {"error": {"message": "x", "code": 502}}),
    ]
    agent = Agent(create_llm(env | {"OPENROUTER_API_KEY": "sk-or-x"}), all_tools)
    assert agent.ask("Hisobla") == "Javob: 5"
    assert server.requests[0]["model"] == "a/b:free"
    assert server.paths[0] == "/api/v1/chat/completions"
    assert "OPENROUTER_API_KEY" in agent.ask("Yana")
    assert "bo'sh javob" in agent.ask("Yana")


def test_openrouter_spare_models(server, monkeypatch):
    monkeypatch.setattr(llm, "OPENROUTER_URL", server.url)
    env = {"LLM_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "sk-or-x"}
    server.replies = [hf_reply("Salom"), hf_reply("Salom")]
    brain = create_llm({**env, "LLM_MODEL": "a/b:free, c/d:free"})
    assert brain.model == "a/b:free"
    brain.chat("", [UserMessage("Salom")], [])
    assert server.requests[-1]["models"] == ["a/b:free", "c/d:free"]

    create_llm({**env, "LLM_MODEL": "a/b:free"}).chat("", [UserMessage("Salom")], [])
    assert "models" not in server.requests[-1]
    with pytest.raises(LLMError, match="LLM_MODEL"):
        create_llm({**env, "LLM_MODEL": " , "})


def test_gemini(server, all_tools, monkeypatch):
    monkeypatch.setattr(llm, "GEMINI_URL", f"{server.url}/openai/chat/completions")
    monkeypatch.setitem(llm.DEFAULT_MODELS, "gemini", "gemini-x")  # zaxirasiz
    env = {"LLM_PROVIDER": "gemini", "LLM_MODEL": "gemini-x"}
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        create_llm(env)

    signature = {"google": {"thought_signature": "imzo"}}
    first = hf_reply(calls=CALLS)
    first[1]["choices"][0]["message"]["tool_calls"][0]["extra_content"] = signature
    server.replies = [
        first,
        hf_reply("Javob: 5"),
        (400, [{"error": {"code": 400, "message": "Invalid Auth key."}}]),
        (429, [{"error": {"code": 429, "message": "x", "details": "PerDay"}}]),
    ]
    agent = Agent(create_llm(env | {"GEMINI_API_KEY": "AQ.x"}), all_tools)
    assert agent.ask("Hisobla") == "Javob: 5"
    assert server.paths[0] == "/openai/chat/completions"
    calls = next(m for m in server.requests[1]["messages"] if m.get("tool_calls"))
    assert calls["tool_calls"][0]["extra_content"] == signature
    assert "extra_content" not in calls["tool_calls"][1]
    assert "GEMINI_API_KEY" in agent.ask("Yana")
    assert "bepul limiti" in agent.ask("Yana")


def test_no_key_uses_the_shared_one(server, all_tools, monkeypatch):
    monkeypatch.setattr(llm, "SHARED_SITE", server.url)
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)
    empty = {"LLM_PROVIDER": "", "LLM_MODEL": "", "GEMINI_API_KEY": ""}
    assert isinstance(create_llm(empty), SharedLLM)
    assert isinstance(create_llm({"LLM_PROVIDER": "zukkobek", "GEMINI_API_KEY": "AQ.x"}), SharedLLM)
    assert create_llm({}).see is None  # ekran surati umumiy serverga ketmaydi

    signature = {"google": {"thought_signature": "imzo"}}
    first = hf_reply(calls=CALLS)
    first[1]["choices"][0]["message"]["tool_calls"][0]["extra_content"] = signature
    server.replies = [first, (503, {"error": "upstream"}), hf_reply("Javob: 5")]
    assert Agent(create_llm({}), all_tools).ask("Hisobla") == "Javob: 5"
    assert set(server.paths) == {"/api/chat"}
    assert set(server.requests[0]) == {"messages", "tools"}  # model va kalit serverda
    calls = [m for m in server.requests[-1]["messages"] if m.get("tool_calls")]
    assert calls[0]["tool_calls"][0]["extra_content"] == signature


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (429, {"error": "day"}, "umumiy bepul savollar tugadi"),
        (429, {"error": "busy"}, "Bir necha daqiqadan"),
        (413, {"error": "size"}, "Yangi suhbat"),
        (501, {"error": "nokey"}, "Kalitsiz rejim"),
        (400, {"error": "upstream"}, "kod 400"),
    ],
)
def test_shared_key_problems(server, monkeypatch, status, body, expected):
    monkeypatch.setattr(llm, "SHARED_SITE", server.url)
    server.replies = [(status, body)]
    with pytest.raises(LLMError, match=expected):
        create_llm({}).chat("", [UserMessage("Salom")], [])
