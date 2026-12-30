"""Windows, Mac va Linux farqlari. Haqiqiy buyruq bajarilmaydi, faqat qaysi buyruq tanlangani tekshiriladi."""

import plistlib
import re
from pathlib import Path

import pytest

import autostart
import desktop
import paths
import system


@pytest.fixture
def ran(monkeypatch):
    """Bajariladigan buyruqlarni yozib oladi."""
    commands = []
    for name in ("_run", "_start"):
        monkeypatch.setattr(system, name, commands.append)
    return commands


def on(monkeypatch, name, installed=()):
    monkeypatch.setattr(system, "SYSTEM", name)
    monkeypatch.setattr(system.shutil, "which", lambda app: f"/usr/bin/{app}" if app in installed else None)


def test_mac_commands(monkeypatch, ran, tmp_path):
    on(monkeypatch, "mac")
    system.open_app("bloknot")
    system.open_app("hujjatlar")
    system.press_key(system.VOLUME_UP)
    system.press_key(system.MEDIA_PLAY_PAUSE)
    assert ran[0] == ["open", "-a", "TextEdit"] and ran[1][0] == "open"
    assert "+ 6" in ran[2][-1] and "playpause" in ran[3][-1]


def test_linux_uses_the_first_installed_program(monkeypatch, ran):
    on(monkeypatch, "linux", {"chromium", "pactl", "playerctl", "xdg-open"})
    system.open_app("chrome")
    system.press_key(system.VOLUME_DOWN)
    system.press_key(system.MEDIA_PLAY_PAUSE)
    system.open_app("hujjatlar")
    assert ran[0] == ["chromium"]
    assert ran[1] == ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-2%"]
    assert ran[2] == ["playerctl", "play-pause"] and ran[3][0] == "xdg-open"


@pytest.mark.parametrize("name, tools", [("mac", ()), ("linux", ("scrot",)), ("windows", ())])
def test_screenshot_without_a_file_is_an_error(monkeypatch, ran, tmp_path, name, tools):
    on(monkeypatch, name, tools)
    with pytest.raises(OSError, match="yaratilmadi"):
        system.screenshot(tmp_path / "a.png")
    (tmp_path / "a.png").write_bytes(b"png")
    system.screenshot(tmp_path / "a.png")
    assert "a.png" in ran[-1][-1]


def test_every_system_knows_the_same_apps():
    assert set(system.WINDOWS_APPS) == set(system.MAC_APPS) == set(system.LINUX_APPS)


@pytest.mark.parametrize(
    "name, end", [("mac", "Application Support/Zukkobek"), ("linux", ".local/share/zukkobek")]
)
def test_personal_folder(monkeypatch, name, end):
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(paths, "SYSTEM", name)
    assert paths.user_folder().as_posix().endswith(end)


@pytest.mark.parametrize("name", ["mac", "linux"])
def test_autostart_file(monkeypatch, tmp_path, name):
    monkeypatch.setattr(autostart, "SYSTEM", name)
    monkeypatch.setattr(autostart, "INSTALLED", True)
    monkeypatch.setattr(autostart.sys, "executable", '/opt/mening "dasturim" $1/Zukkobek')
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    autostart.switch(True)
    link = autostart.link_path()
    assert autostart.is_on() and tmp_path in link.parents
    if name == "mac":
        data = plistlib.loads(link.read_bytes())
        assert data["ProgramArguments"] == [autostart.sys.executable] and data["RunAtLoad"] is True
    else:
        line = link.read_text("utf-8").split("Exec=")[1].splitlines()[0]
        # Tizim kabi o'qiymiz: avval fayl formati, keyin qo'shtirnoq ichidagi belgilar.
        command = line.replace("\\\\", "\\")[1:-1]
        assert re.sub(r"\\(.)", r"\1", command) == autostart.sys.executable
    autostart.switch(False)
    assert not autostart.is_on()


def test_linux_gives_other_programs_their_own_library_path(monkeypatch):
    monkeypatch.setattr(desktop, "SYSTEM", "linux")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/dastur")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/lib/asl")
    assert desktop.prepare() is True
    assert desktop.os.environ["LD_LIBRARY_PATH"] == "/usr/lib/asl"


def test_mac_moves_to_its_own_process_once(monkeypatch):
    started = []
    monkeypatch.setattr(desktop, "SYSTEM", "mac")
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda command, **options: started.append(options["env"]))
    monkeypatch.delenv(desktop.DETACHED, raising=False)
    assert desktop.prepare() is False and started[0][desktop.DETACHED] == "1"
    monkeypatch.setenv(desktop.DETACHED, "1")
    assert desktop.prepare() is True and len(started) == 1


def test_error_text_is_never_part_of_the_command(monkeypatch):
    text = '"; do shell script "yomon'
    monkeypatch.setattr(desktop, "SYSTEM", "mac")
    command = desktop._error_command(text)
    assert command[-1] == text and text not in command[2]
