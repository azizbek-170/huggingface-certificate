# Zukkobek.exe ni yig'ish: python -m PyInstaller installer/zukkobek.spec --noconfirm
# Dasturga faqat kod, web/ va prompts/ kiradi. .env va data/ hech qachon qo'shilmaydi.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "web"), "web"), (str(ROOT / "prompts"), "prompts")]
binaries, hiddenimports = [], []
for package in ("gapiring", "supertonic"):
    found = collect_all(package)
    datas += found[0]
    binaries += found[1]
    hiddenimports += found[2]
datas += collect_data_files("tzdata")

program = Analysis(
    [str(ROOT / "web.py")],
    pathex=[str(ROOT)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["pytest", "tkinter", "PyInstaller"],
)
exe = EXE(
    PYZ(program.pure),
    program.scripts,
    exclude_binaries=True,
    name="Zukkobek",
    icon=str(ROOT / "installer" / "zukkobek.ico"),
    console=False,
)
COLLECT(exe, program.binaries, program.datas, name="Zukkobek")
