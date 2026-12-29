"""Zaxira nusxa: vazifa, eslatma, sana va hujjatlar har kuni nusxalanadi.

Nusxalar data/zaxira/ da turadi, oxirgi 7 tasi saqlanadi. Suhbat nusxaga kirmaydi:
"Yangi suhbat" bosilganda u haqiqatan o'chishi kerak.

Nusxalar ro'yxati:   python backup.py
Nusxani tiklash:     python backup.py 2030-01-31   (avval Zukkobekni yoping)
"""

import re
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from storage import Storage

DATA = Path(__file__).parent / "data"
KEEP = 7
NAME = re.compile(r"agent-(\d{4}-\d{2}-\d{2})\.db")


def list_backups(folder: Path) -> list[str]:
    """Nusxalarning sanalari, eskisidan yangisiga."""
    found = (NAME.fullmatch(path.name) for path in (folder / "zaxira").glob("*.db"))
    return sorted(match[1] for match in found if match)


def backup_path(folder: Path, day: str) -> Path:
    return folder / "zaxira" / f"agent-{day}.db"


def _is_healthy(db: sqlite3.Connection) -> bool:
    return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"


def make_backup(storage: Storage, folder: Path, day: date) -> bool:
    """Bugungi nusxa hali bo'lmasa, yaratadi. Yangi nusxa buzuq bo'lsa, eskilariga tegmaydi."""
    path = backup_path(folder, day.isoformat())
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.unlink(missing_ok=True)
    with closing(sqlite3.connect(draft)) as copy:
        with storage.lock:
            storage.db.backup(copy)
        copy.execute("DELETE FROM chat_turns")
        copy.commit()
        copy.execute("VACUUM")  # o'chirilgan suhbat matni faylda ham qolmaydi
        if not _is_healthy(copy):
            raise sqlite3.DatabaseError("baza buzilgan, nusxa olinmadi")
    draft.replace(path)
    for old in list_backups(folder)[:-KEEP]:
        backup_path(folder, old).unlink()
    return True


def restore(folder: Path, day: str) -> Path | None:
    """Nusxani asosiy baza o'rniga qo'yadi. Hozirgi baza o'chmaydi, nomi o'zgaradi."""
    source = backup_path(folder, day)
    if day not in list_backups(folder):
        raise FileNotFoundError(f"{day} sanali nusxa yo'q")
    current, draft = folder / "agent.db", folder / "agent.db.tmp"
    draft.unlink(missing_ok=True)
    with closing(sqlite3.connect(source)) as db, closing(sqlite3.connect(draft)) as copy:
        if not _is_healthy(db):
            raise sqlite3.DatabaseError("bu nusxa buzilgan, boshqasini tanlang")
        db.backup(copy)
    kept = None
    if current.exists():
        kept = folder / f"agent-tiklashdan-oldin-{datetime.now():%Y%m%d-%H%M%S}.db"
        current.replace(kept)  # Zukkobek ochiq bo'lsa, Windows shu yerda rad etadi
        journal = folder / "agent.db-journal"
        if journal.exists():
            journal.replace(folder / f"{kept.name}-journal")
    draft.replace(current)
    return kept


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) < 2:
        days = list_backups(DATA)
        print("Nusxalar:\n" + "\n".join(days) if days else "Hali nusxa yo'q.")
        return 0
    try:
        kept = restore(DATA, sys.argv[1])
    except PermissionError:
        print("Avval Zukkobekni yoping, keyin qayta urinib ko'ring.")
        return 1
    except (OSError, sqlite3.Error) as error:
        print(f"Tiklanmadi: {error}")
        return 1
    print(f"Tiklandi: {sys.argv[1]}." + (f" Avvalgi baza: {kept.name}" if kept else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
