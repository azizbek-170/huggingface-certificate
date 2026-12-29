"""Telegram akkauntdan xabar yozish va ekranga qarash testlari. Internet kerak emas."""

from pathlib import Path

import pytest

import computer
from telegram_account import AccountError, Contact, TelegramAccount, find_contact
from tools import ToolError, build_tools, run_tool

PEOPLE = [
    Contact(1, 11, "Dadam", "dada_1"),
    Contact(2, 22, "Ali Valiyev"),
    Contact(3, 33, "Ali Karimov", "alik"),
]


class FakeAccount(TelegramAccount):
    def __init__(self):
        super().__init__("1", "x", Path("yo'q"))
        self.people = list(PEOPLE)
        self.sent = []

    def contacts(self):
        return self.people

    def _send(self, contact, text):
        self.sent.append((contact.id, text))


def send(storage, account, confirm, to="Dadam", text="Salom"):
    tools = build_tools(storage, account=account)
    return run_tool(tools, "send_telegram", {"to": to, "text": text}, confirm)


def test_message_is_sent_only_after_seeing_person_and_text(storage):
    account, asked = FakeAccount(), []
    answer = send(storage, account, lambda q: asked.append(q) or True)
    assert "Dadam (@dada_1)" in asked[0] and "«Salom»" in asked[0]
    assert account.sent == [(1, "Salom")]
    assert "yuborildi" in answer


def test_refused_message_is_not_sent(storage):
    account = FakeAccount()
    with pytest.raises(ToolError):
        send(storage, account, lambda q: False)
    assert account.sent == []


def test_message_never_shown_to_user_is_not_sent():
    account = FakeAccount()
    with pytest.raises(AccountError):
        account.send_telegram("Dadam", "Salom")
    account.send_question("Dadam", "Salom")
    with pytest.raises(AccountError):
        account.send_telegram("Dadam", "Boshqa matn")
    assert account.sent == []


def test_message_goes_to_the_approved_person(storage):
    """Tasdiq paytida kontaktlar o'zgarsa ham, ko'rsatilgan odamga ketadi."""
    account = FakeAccount()

    def confirm(question):
        account.people = [Contact(9, 99, "Dadam")]
        return True

    send(storage, account, confirm)
    assert account.sent == [(1, "Salom")]


@pytest.mark.parametrize("who", ["Ali", "Notanish", "@yoq", "!!"])
def test_unclear_person_is_never_guessed(storage, who):
    account = FakeAccount()
    with pytest.raises(AccountError):
        send(storage, account, lambda q: pytest.fail("so'ralmasligi kerak"), to=who)
    assert account.sent == []


def test_contact_is_found_by_name_or_username():
    assert find_contact(PEOPLE, "dadam").id == 1
    assert find_contact(PEOPLE, "Valiyev").id == 2
    assert find_contact(PEOPLE, "@ALIK").id == 3


def test_not_connected_account_says_what_to_do(tmp_path):
    account = TelegramAccount("1", "x", tmp_path / "yoq.txt")
    assert not account.ready
    with pytest.raises(AccountError, match="telegram_account.py"):
        account.contacts()


# ----- Ekranga qarash -----


def test_screen_picture_is_sent_once_and_removed():
    seen, paths, waits = [], [], []

    def fake_run(command, **options):
        path = Path(command[-1].split("$bmp.Save('")[1].split("'")[0])
        path.write_bytes(b"png")
        paths.append(path)

    pc = computer.ComputerTools(
        run=fake_run, see=lambda q, png: seen.append((q, png)) or "Brauzer", wait=waits.append
    )
    assert pc.look_at_screen("Nima bor?") == "Brauzer"
    assert seen == [("Nima bor?", b"png")] and waits == [computer.LOOK_DELAY]
    assert not paths[0].exists()


def test_model_without_eyes_says_so():
    with pytest.raises(computer.ComputerError):
        computer.ComputerTools(see=None).look_at_screen("Nima bor?")


def test_screen_needs_permission(storage):
    tools = build_tools(storage, see=lambda q, png: pytest.fail("ruxsatsiz qaradi"))
    with pytest.raises(ToolError):
        run_tool(tools, "look_at_screen", {"question": "Nima bor?"})
