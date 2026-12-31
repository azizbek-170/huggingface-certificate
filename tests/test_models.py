"""Model tanlash, o'ylash darajasi, zaxira model va foydalanishni sanash."""

import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from dotenv import dotenv_values

import llm
import web
from fake_llm import FakeLLM, say
from history import dump_turn
from llm import MODELS, HuggingFaceLLM, LLMBusy, LLMError, SharedLLM, UserMessage, create_llm

KEY = "AIza-soxta-kalit"
FAST, SMART = "gemini-3.5-flash-lite", "gemini-helium"
DAY_OVER = (
    "* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
    "limit: {}, model: gemini-helium, description: Generate content requests per day limit exceeded. "
    '"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"'
)


class Client:
    """Soxta xizmat: band modellarga so'rov ketsa, xato beradi."""

    def __init__(self, busy=None):
        self.busy, self.seen = busy or {}, []

    def chat_completion(self, model, extra_body=None, **_):
        self.seen.append((model, extra_body))
        if error := self.busy.get(model):
            raise error
        message = SimpleNamespace(content="ha", tool_calls=None)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")],
            usage=SimpleNamespace(total_tokens=50),
        )


def http_error(status, details):
    error = llm.HfHubHTTPError("x", response=SimpleNamespace(status_code=status, headers={}, request=None))
    error.server_message = details
    return error


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: None)


def brain(client, **more):
    return HuggingFaceLLM(SMART, client, "GEMINI_API_KEY", effort="high", backup=FAST, **more)


def ask(model):
    return model.chat("qoida", [UserMessage("salom")], [])


def test_effort_goes_only_to_the_chosen_model():
    client = Client()
    ask(brain(client))
    assert client.seen == [(SMART, {"reasoning_effort": "high"})]


def test_busy_model_is_replaced_and_rests():
    client = Client({SMART: http_error(503, "band")})
    model = brain(client)
    assert ask(model).text == "ha" and model.answered_by == FAST
    assert client.seen[-1] == (FAST, None)
    count = len(client.seen)
    ask(model)  # keyingi qadam band modelni qayta kutmaydi
    assert client.seen[count:] == [(FAST, None)]


def test_wrong_key_is_not_hidden_by_the_backup():
    client = Client({SMART: http_error(401, "x")})
    with pytest.raises(LLMError, match="Kalit noto'g'ri"):
        ask(brain(client))
    assert len(client.seen) == 1


def test_both_models_busy_is_told():
    busy = http_error(503, "band")
    with pytest.raises(LLMBusy, match="nosozlik"):
        ask(brain(Client({SMART: busy, FAST: busy})))


def test_daily_limit_is_learned_from_the_error():
    learned = []
    model = brain(Client({SMART: http_error(429, DAY_OVER.format(250))}))
    model.on_limit = lambda name, daily: learned.append((name, daily))
    ask(model)
    assert learned == [(SMART, 250)]


@pytest.mark.parametrize(
    ("details", "daily"),
    [(DAY_OVER.format(20), 20), ("GenerateRequestsPerDayPerProject", 0), ("requests per minute, limit: 15", None)],
)
def test_daily_limit(details, daily):
    assert llm.daily_limit(details) == daily


def test_paid_model_is_explained():
    assert "bepul kalitda ishlamaydi" in llm.explain_status(429, "K", DAY_OVER.format(0))
    assert "boshqa modelni" in llm.explain_status(429, "K", DAY_OVER.format(20))


def test_wrong_effort_is_refused():
    env = {"LLM_PROVIDER": "gemini", "LLM_MODEL": FAST, "GEMINI_API_KEY": KEY}
    assert create_llm({**env, "LLM_EFFORT": "low"}).effort == "low"
    with pytest.raises(LLMError, match="LLM_EFFORT"):
        create_llm({**env, "LLM_EFFORT": "juda"})


# ----- Oyna -----


@pytest.fixture
def app(storage, tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"LLM_PROVIDER=gemini\nLLM_MODEL={FAST}\nGEMINI_API_KEY={KEY}\nTELEGRAM_OWNER_ID=5\n", encoding="utf-8")
    return web.App(create_llm(dotenv_values(env)), storage, tmp_path, env_file=env)


def test_choosing_a_model_keeps_the_chat_and_the_key(app):
    app.storage.add_turn("oyna", dump_turn([UserMessage("salom"), say("Salom!")]))
    app.choose_model(SMART, "high")
    saved = dotenv_values(app.env_file)
    assert (saved["LLM_MODEL"], saved["LLM_EFFORT"]) == (SMART, "high")
    assert saved["GEMINI_API_KEY"] == KEY and saved["TELEGRAM_OWNER_ID"] == "5"
    assert app.llm.model == SMART and app.agent.llm is app.llm and app.agent.messages
    menu = app.state()["models"]
    assert menu["current"] == SMART and [m["name"] for m in menu["choices"]] == ["Tez", "Aqlli", "Kuchli"]
    assert KEY not in json.dumps(app.state())


@pytest.mark.parametrize(("model", "effort"), [("gemini-4-neon", ""), (SMART, "juda"), ("x\nA=b", ""), ("", "")])
def test_only_listed_models(app, model, effort):
    before = app.env_file.read_text(encoding="utf-8")
    with pytest.raises(web.AppError):
        app.choose_model(model, effort)
    assert app.env_file.read_text(encoding="utf-8") == before and app.llm.model == FAST


def test_requests_are_counted_and_limit_is_shown(app):
    app.llm.client = Client()
    assert app.chat("salom")["backup"] == ""
    app.chat("yana")
    first = app.state()["models"]["choices"][0]
    assert (first["requests"], first["tokens"], first["daily"], first["finished"]) == (2, 100, 0, False)

    app.choose_model(SMART, "")
    app.llm.client = Client({SMART: http_error(429, DAY_OVER.format(20))})
    assert app.chat("qiyin savol")["backup"] == FAST
    fast, _, smart = app.state()["models"]["choices"]
    assert fast["requests"] == 3 and smart["finished"] and smart["daily"] == 20


def test_counter_restarts_when_google_resets(app, monkeypatch):
    zone = ZoneInfo("Asia/Tashkent")
    clock = lambda *when: monkeypatch.setattr(web, "now", lambda: datetime(*when, tzinfo=zone))  # noqa: E731
    clock(2026, 12, 31, 12, 59)
    assert web.quota_reset() == "13:00"
    app.llm.on_limit(FAST, 500)
    assert app.state()["models"]["choices"][0]["finished"]
    clock(2026, 12, 31, 13, 0)
    fast = app.state()["models"]["choices"][0]
    assert not fast["finished"] and fast["daily"] == 500  # limit soni esda qoladi
    clock(2027, 7, 1, 10, 0)
    assert web.quota_reset() == "12:00"


def test_shared_and_unlisted_models(storage, tmp_path):
    assert web.App(SharedLLM(), storage, tmp_path).state()["models"]["choices"] == []
    other = FakeLLM([say("ha")])
    assert web.App(other, storage, tmp_path).state()["models"]["choices"] == []
    other.model = "a/b:free"
    assert [m["id"] for m in web.App(other, storage, tmp_path).state()["models"]["choices"]] == ["a/b:free"]


def test_model_menu_is_translated():
    table = json.loads((web.WEB / "tarjima.json").read_text(encoding="utf-8"))
    words = {word for group in MODELS.values() for _, name, about in group for word in (name, about)}
    assert not {word for word in words if len(table.get(word, [])) != 2}
