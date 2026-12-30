"""Telefon versiyasi (docs/app) testlari. Mantig'i Node.js da, yozuvlari shu yerda tekshiriladi."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
APP = ROOT / "docs" / "app"


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js o'rnatilmagan")
def test_phone_agent():
    result = subprocess.run(
        ["node", "--test", "tests/phone.test.mjs"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stdout


def test_every_text_has_three_languages():
    lines = re.findall(r"^  (\w+): (\[.*\]),$", (APP / "words.js").read_text("utf-8"), re.M)
    words = {name: json.loads(texts) for name, texts in lines}
    assert all(len(texts) == 3 and all(texts) for texts in words.values())

    page = (APP / "index.html").read_text("utf-8")
    code = (APP / "app.js").read_text("utf-8")
    used = set(re.findall(r'data-(?:t|hint)="(\w+)"', page)) | set(re.findall(r'\bt\("(\w+)"', code))
    codes = set(re.findall(r'AgentError\("(\w+)"', (APP / "core.js").read_text("utf-8")))
    shown_as_other = {"reason", "request", "empty"}
    assert used | {f"error_{code}" for code in codes - shown_as_other} <= set(words)


def test_offline_copy_has_every_file():
    listed = set(re.findall(r'"([\w.-]+\.\w+)"', (APP / "sw.js").read_text("utf-8")))
    assert {file.name for file in APP.iterdir()} - {"sw.js"} == listed
