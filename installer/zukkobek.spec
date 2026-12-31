# Dasturni yig'ish (Windows, Mac va Linux'da bir xil): python -m PyInstaller installer/zukkobek.spec --noconfirm
# Dasturga faqat kod, web/ va prompts/ kiradi. .env va data/ hech qachon qo'shilmaydi.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH).parent
ICON = "zukkobek.icns" if sys.platform == "darwin" else "zukkobek.ico"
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
    icon=str(ROOT / "installer" / ICON),
    console=False,
)
folder = COLLECT(exe, program.binaries, program.datas, name="Zukkobek")
if sys.platform == "darwin":
    BUNDLE(
        folder,
        name="Zukkobek.app",
        icon=str(ROOT / "installer" / ICON),
        bundle_identifier="uz.zukkobek.app",
        info_plist={
            "CFBundleShortVersionString": "1.3.0",
            "LSUIElement": True,  # Dock'da turmaydi: oynasi brauzerda ochiladi
            "NSAppleEventsUsageDescription": "Musiqani to'xtatish va davom ettirish uchun.",
        },
    )
