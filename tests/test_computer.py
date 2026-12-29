"""Kompyuter amallari testlari. Haqiqiy ilova ochilmaydi, ekran olinmaydi."""


import pytest

import computer
from computer import ComputerError, ComputerTools
from tools import run_tool


class Recorder:
    """Chaqiruvlarni yozib boradi, o'rniga ishlatiladi."""

    def __init__(self):
        self.paths, self.urls, self.keys, self.commands = [], [], [], []

    def open_path(self, target):
        self.paths.append(target)

    def open_url(self, url):
        self.urls.append(url)
        return True

    def press(self, code):
        self.keys.append(code)

    def run(self, args, **kwargs):
        self.commands.append(args)


@pytest.fixture
def rec(tmp_path):
    recorder = Recorder()
    recorder.tools = ComputerTools(
        open_path=recorder.open_path,
        open_url=recorder.open_url,
        press=recorder.press,
        run=recorder.run,
        shots_dir=tmp_path,
    )
    return recorder


def test_allowed_app_opens_from_start_menu(rec):
    assert "ochildi" in rec.tools.open_app("telegram")
    assert rec.paths == ["shell:AppsFolder\\Telegram.TelegramDesktop"]


def test_documents_folder_opens_as_folder(rec):
    rec.tools.open_app("hujjatlar")
    assert rec.paths[-1].endswith("Documents")


def test_unknown_app_is_refused_by_schema(all_tools):
    # Ro'yxatda yo'q nom Pydantic tomonidan rad etiladi
    with pytest.raises(Exception):
        run_tool(all_tools, "open_app", {"name": "cmd"})


def test_allowed_site_opens(rec):
    rec.tools.open_site("https://www.youtube.com/results?search_query=python")
    assert rec.urls == ["https://www.youtube.com/results?search_query=python"]


@pytest.mark.parametrize(
    "url",
    [
        "http://www.youtube.com",  # https emas
        "https://evil.example.com",  # ro'yxatda yo'q
        "https://youtube.com.evil.com",  # domen aldamasi
        "file:///C:/Windows/system.ini",
    ],
)
def test_other_sites_are_refused(rec, url):
    with pytest.raises(ComputerError):
        rec.tools.open_site(url)
    assert rec.urls == []


def test_volume_presses_the_right_key(rec):
    rec.tools.change_volume("oshir", 3)
    assert rec.keys == [computer.VK_VOLUME_UP] * 3
    rec.tools.change_volume("pasaytir", 1)
    assert rec.keys[-1] == computer.VK_VOLUME_DOWN


def test_volume_steps_are_limited(all_tools):
    with pytest.raises(Exception):
        run_tool(all_tools, "change_volume", {"direction": "oshir", "steps": 50})


def test_screenshot_saves_a_png_path(rec, tmp_path):
    answer = rec.tools.take_screenshot()
    assert str(tmp_path) in answer and answer.endswith(".png")
    script = rec.commands[0][-1]
    assert "CopyFromScreen" in script and ".png" in script


def test_screenshot_failure_is_a_clear_error(tmp_path):
    def broken(*args, **kwargs):
        raise OSError("PowerShell yo'q")

    tools = ComputerTools(run=broken, shots_dir=tmp_path)
    with pytest.raises(ComputerError, match="Ekran surati olinmadi"):
        tools.take_screenshot()


def test_media_toggle_sends_play_pause(rec):
    rec.tools.toggle_media()
    assert rec.keys == [computer.VK_MEDIA_PLAY_PAUSE]


def test_volume_and_media_run_without_asking(all_tools):
    # Ovoz va pauza qaytariladi va xavfsiz, shuning uchun so'ralmaydi.
    assert all_tools["change_volume"].question is None
    assert all_tools["toggle_media"].question is None


def test_every_computer_action_asks_first(all_tools):
    for name in ("open_app", "open_site", "take_screenshot"):
        assert all_tools[name].question is not None, name


def test_telegram_cannot_run_computer_actions(all_tools):
    from telegram_bot import TelegramBot  # noqa: F401  (import tekshiruvi)
    from tools import deny

    assert deny("Ekranni suratga olaymi?") is False


def test_prompt_lists_real_limits():
    import main

    prompt = main.build_system_prompt()
    assert "SMS va email yubora olmaysan" in prompt
    assert "Ro'yxatda yo'q amalni qila olaman deb va'da berma" in prompt
