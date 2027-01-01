"""Ijtimoiy tarmoqlar: soxta server bilan. Internet va haqiqiy token kerak emas."""

import json

import httpx2
import pytest
from dotenv import dotenv_values

import web
from fake_llm import FakeLLM, say
from social import Social, SocialError
from tools import ToolError, build_tools, run_tool

TOKEN = "soxta-token-000000"


class Client:
    """Soxta internet: manzil oxiriga qarab javob beradi va so'rovlarni yozib boradi."""

    def __init__(self, replies=None, status=200):
        self.replies, self.status, self.sent = replies or {}, status, []

    def request(self, method, url, **kwargs):
        self.sent.append((method, url, kwargs))
        body = next((v for k, v in self.replies.items() if url.endswith(k)), {})
        return httpx2.Response(self.status, json=body)

    def posts(self):
        return [url for method, url, _ in self.sent if method == "POST"]


def social(env, replies=None, status=200):
    return Social(env, Client(replies, status))


def test_only_connected_services_get_tools(storage):
    plain = build_tools(storage)
    assert not {n for n in plain if n.split("_")[0] in ("facebook", "instagram", "linkedin", "youtube")}
    tools = build_tools(storage, social=social({"LINKEDIN_TOKEN": TOKEN}))
    assert set(tools) - set(plain) == {"linkedin_post"}
    everything = social({"INSTAGRAM_TOKEN": TOKEN, "FACEBOOK_TOKEN": TOKEN, "LINKEDIN_TOKEN": TOKEN,
                         "TELEGRAM_BOT_TOKEN": "1:soxta"})
    everything.set_youtube(TOKEN, 3600)
    for tool in build_tools(storage, social=everything).values():
        assert "ishlat" in tool.description, tool.name
        for name, field in tool.schema.get("properties", {}).items():
            assert field.get("description"), f"{tool.name}.{name}"


def test_posting_needs_permission(storage):
    net = social({"LINKEDIN_TOKEN": TOKEN}, {"userinfo": {"sub": "7", "name": "Ali"}})
    tools = build_tools(storage, social=net)
    with pytest.raises(ToolError, match="ruxsat bermadi"):
        run_tool(tools, "linkedin_post", {"text": "Salom"})
    assert net.client.sent == []
    asked = []
    result = run_tool(tools, "linkedin_post", {"text": "Salom"}, confirm=lambda q: asked.append(q) or True)
    assert result == "Post joylandi." and "Salom" in asked[0]
    assert net.client.posts() == ["https://api.linkedin.com/v2/ugcPosts"]


def test_token_goes_in_the_header_not_the_address(storage):
    net = social({"FACEBOOK_TOKEN": TOKEN}, {"me/accounts": {"data": [{"id": "1", "name": "S", "access_token": "p"}]}})
    net.facebook_post_question("x")
    method, url, kwargs = net.client.sent[0]
    assert TOKEN not in url + json.dumps(kwargs["params"]) and kwargs["headers"]["Authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize("bad", ["1/../me", "abc", "1?x=2", ""])
def test_only_number_ids(bad):
    net = social({"INSTAGRAM_TOKEN": TOKEN})
    with pytest.raises(SocialError, match="ID noto'g'ri"):
        net.instagram_reply(bad, "x")
    assert net.client.sent == []


def test_refusal_is_told_without_the_token():
    net = social({"LINKEDIN_TOKEN": TOKEN}, {"userinfo": {"message": "expired"}}, status=401)
    with pytest.raises(SocialError, match="LinkedIn rad etdi: expired") as error:
        net.linkedin_post("x")
    assert TOKEN not in str(error.value)


def test_youtube_permission_expires(monkeypatch):
    net = social({})
    net.set_youtube(TOKEN, 3600)
    assert net.connected("youtube")
    monkeypatch.setattr("social.time.time", lambda: 10**10)
    with pytest.raises(SocialError, match="ulanmagan"):
        net.youtube_playlists()


def test_bot_inbox_and_send_by_name():
    net = social({"TELEGRAM_BOT_TOKEN": "1:soxta"}, {
        "getChat": {"result": {"id": 5, "first_name": "Vali"}}, "sendMessage": {"result": {}},
    })
    assert net.telegram_messages() == "Yangi xabar yo'q."
    net.inbox.append((5, "Vali", "qalesan"))
    assert "chat 5 Vali: qalesan" in net.telegram_messages()
    assert "Vali" in net.telegram_question("vali", "yaxshi")
    assert net.telegram_bot_send("vali", "yaxshi") == "Yuborildi."
    with pytest.raises(SocialError):
        net.telegram_bot_send("Boshqa", "x")


def test_connect_saves_to_env_and_disconnect_clears(storage, tmp_path):
    env = tmp_path / ".env"
    net = social({}, {"userinfo": {"sub": "7", "name": "Ali"}})
    app = web.App(FakeLLM([say("Salom")]), storage, tmp_path, env_file=env, social=net)
    app.chat("salom")
    assert app.handle("/api/social/connect", {"service": "linkedin", "token": TOKEN}) == "Ali"
    assert dotenv_values(env)["LINKEDIN_TOKEN"] == TOKEN
    assert "linkedin_post" in app.agent.tools and app.agent.messages  # suhbat uzilmaydi
    state = app.state()
    assert state["social"]["linkedin"] and TOKEN not in json.dumps(state)
    app.handle("/api/social/disconnect", {"service": "linkedin"})
    assert not dotenv_values(env)["LINKEDIN_TOKEN"] and "linkedin_post" not in app.tools


@pytest.mark.parametrize("body", [
    {"service": "x", "token": TOKEN},
    {"service": "linkedin", "token": "bo'sh joy bor\nA=b"},
    {"service": "telegram", "token": "1:soxta", "owner": "ali"},
])  # fmt: skip
def test_bad_input_is_not_saved(storage, tmp_path, body):
    net = social({})
    app = web.App(FakeLLM([]), storage, tmp_path, env_file=tmp_path / ".env", social=net)
    with pytest.raises(web.AppError):
        app.handle("/api/social/connect", body)
    assert not (tmp_path / ".env").exists() and net.client.sent == []


def test_confirm_questions_are_translated():
    from i18n import translate

    for text in ("Post joylansinmi? LinkedIn\nSalom", "Javob yozilsinmi? @ali: zo'r\n→ rahmat",
                 "Pleylistga qo'shilsinmi? A → B", "LinkedIn rad etdi: expired"):
        assert translate(text, "en") != text, text


def test_bot_remembers_strangers_but_never_answers():
    from telegram_bot import TelegramBot

    seen = []
    bot = TelegramBot("1:x", 10, lambda text: pytest.fail("javob bermasligi kerak"), client=object(),
                      other=lambda *m: seen.append(m))
    bot.handle({"message": {"text": "salom", "chat": {"id": 5}, "from": {"id": 5, "first_name": "Vali"}}})
    assert seen == [(5, "Vali", "salom")]
