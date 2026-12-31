"""Hamma shaxsiy ma'lumotni SQLite bazada saqlaydi.

SQL so'rovlarida qiymatlar doim "?" orqali beriladi. Shunda foydalanuvchi
matni hech qachon SQL buyrug'iga aylanib qolmaydi.
"""

import os
import re
import sqlite3
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due  TEXT,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS notes (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    text    TEXT NOT NULL,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    at   TEXT NOT NULL,
    seen INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS documents (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    name  TEXT NOT NULL,
    added TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    place       TEXT NOT NULL,
    text        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS important_dates (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS corrections (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    kind  TEXT NOT NULL,
    wrong TEXT NOT NULL,
    "right" TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_turns (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    chat     TEXT NOT NULL,
    messages TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    day      TEXT NOT NULL,
    model    TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    tokens   INTEGER NOT NULL DEFAULT 0,
    finished INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, model)
);
CREATE TABLE IF NOT EXISTS model_limits (
    model TEXT PRIMARY KEY,
    daily INTEGER NOT NULL
);
"""
MAX_SAVED_TURNS = 100  # har suhbatda shuncha oxirgi savol-javob saqlanadi
TIME_FORMAT = "%Y-%m-%d %H:%M"


class Storage:
    def __init__(self, path: Path | str):
        if path != ":memory:":  # ":memory:" - testlar uchun vaqtinchalik baza
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # Brauzer oynasi bir nechta oqimda ishlaydi, qulf ularni navbatga qo'yadi.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.RLock()
        self.db.row_factory = sqlite3.Row  # ustunlarni nomi bilan olish uchun
        self.db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Eski bazaga yangi ustunlarni qo'shadi. Eski ma'lumot o'chmaydi."""
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(tasks)")}
        if "takror" not in columns:
            self.db.execute("ALTER TABLE tasks ADD COLUMN takror TEXT")
        if "muhim" not in columns:
            self.db.execute("ALTER TABLE tasks ADD COLUMN muhim INTEGER NOT NULL DEFAULT 0")
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(reminders)")}
        if "yuborildi" not in columns:  # Telegram'ga ketganmi. "seen" esa oynada ko'rilganini bildiradi
            self.db.execute("ALTER TABLE reminders ADD COLUMN yuborildi INTEGER NOT NULL DEFAULT 0")
        if "takror" not in columns:  # kunlik, ish_kunlari yoki haftalik
            self.db.execute("ALTER TABLE reminders ADD COLUMN takror TEXT")
        self.db.commit()

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _read(self, sql: str, values: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, values).fetchall()

    def _write(self, sql: str, values: tuple = ()) -> int:
        """O'zgarishni saqlaydi va yangi qator ID'sini qaytaradi."""
        with self.lock, self.db:
            return self.db.execute(sql, values).lastrowid or 0

    # ----- Suhbat -----

    def add_turn(self, chat: str, messages: str) -> None:
        self._write("INSERT INTO chat_turns (chat, messages) VALUES (?, ?)", (chat, messages))
        self._write(
            "DELETE FROM chat_turns WHERE chat = ? AND id NOT IN "
            "(SELECT id FROM chat_turns WHERE chat = ? ORDER BY id DESC LIMIT ?)",
            (chat, chat, MAX_SAVED_TURNS),
        )

    def list_turns(self, chat: str) -> list[str]:
        rows = self._read("SELECT messages FROM chat_turns WHERE chat = ? ORDER BY id", (chat,))
        return [row["messages"] for row in rows]

    def clear_turns(self, chat: str) -> None:
        self._write("DELETE FROM chat_turns WHERE chat = ?", (chat,))

    def delete_turn_before_last(self, chat: str) -> None:
        """Qayta so'ralgan savolning eski javobini o'chiradi."""
        self._write(
            "DELETE FROM chat_turns WHERE id = "
            "(SELECT id FROM chat_turns WHERE chat = ? ORDER BY id DESC LIMIT 1 OFFSET 1)",
            (chat,),
        )

    def rename_chat(self, old: str, new: str) -> None:
        self._write("UPDATE chat_turns SET chat = ? WHERE chat = ?", (new, old))

    def list_chats(self, start: str) -> list[sqlite3.Row]:
        """Nomi start bilan boshlanadigan suhbatlar va birinchi savoli, yangilari birinchi."""
        return self._read(
            "SELECT chat, messages, MIN(id) FROM chat_turns WHERE substr(chat, 1, ?) = ? "
            "GROUP BY chat ORDER BY chat DESC",
            (len(start), start),
        )

    # ----- AI limiti -----

    def add_usage(self, day: str, model: str, tokens: int) -> None:
        self._write(
            "INSERT INTO usage (day, model, requests, tokens) VALUES (?, ?, 1, ?) "
            "ON CONFLICT (day, model) DO UPDATE SET requests = requests + 1, tokens = tokens + excluded.tokens",
            (day, model, tokens),
        )

    def finish_limit(self, day: str, model: str, daily: int) -> None:
        """Xizmat "kunlik limit tugadi" dedi. Limit sonini ham aytgan bo'lsa, eslab qolamiz."""
        self._write(
            "INSERT INTO usage (day, model, finished) VALUES (?, ?, 1) "
            "ON CONFLICT (day, model) DO UPDATE SET finished = 1",
            (day, model),
        )
        if daily:
            self._write("INSERT OR REPLACE INTO model_limits (model, daily) VALUES (?, ?)", (model, daily))

    def get_usage(self, day: str, model: str) -> dict[str, int]:
        used = self._read("SELECT * FROM usage WHERE day = ? AND model = ?", (day, model))
        limit = self._read("SELECT daily FROM model_limits WHERE model = ?", (model,))
        return {
            "requests": used[0]["requests"] if used else 0,
            "tokens": used[0]["tokens"] if used else 0,
            "finished": bool(used and used[0]["finished"]),
            "daily": limit[0]["daily"] if limit else 0,
        }

    # ----- Vazifalar -----

    def add_task(
        self, text: str, due: date | None, repeat: str | None = None, important: bool = False
    ) -> int:
        return self._write(
            "INSERT INTO tasks (text, due, takror, muhim) VALUES (?, ?, ?, ?)",
            (text, due.isoformat() if due else None, repeat, int(important)),
        )

    def move_task(self, task_id: int, due: date) -> None:
        """Takrorlanuvchi vazifaning keyingi muddati."""
        self._write("UPDATE tasks SET due = ? WHERE id = ?", (due.isoformat(), task_id))

    def get_task(self, task_id: int) -> sqlite3.Row | None:
        rows = self._read("SELECT * FROM tasks WHERE id = ?", (task_id,))
        return rows[0] if rows else None

    def list_tasks(self, done: bool | None = None) -> list[sqlite3.Row]:
        """done=None bo'lsa, hamma vazifalar. Muddati yaqinlari birinchi."""
        order = "ORDER BY due IS NULL, due, id"
        if done is None:
            return self._read(f"SELECT * FROM tasks {order}")
        return self._read(f"SELECT * FROM tasks WHERE done = ? {order}", (int(done),))

    def complete_task(self, task_id: int) -> None:
        self._write("UPDATE tasks SET done = 1 WHERE id = ?", (task_id,))

    def delete_task(self, task_id: int) -> None:
        self._write("DELETE FROM tasks WHERE id = ?", (task_id,))

    def update_task(self, task_id: int, text: str, due: date | None) -> None:
        self._write(
            "UPDATE tasks SET text = ?, due = ? WHERE id = ?",
            (text, due.isoformat() if due else None, task_id),
        )

    # ----- Eslatmalar -----

    def save_note(self, text: str, created: date) -> int:
        return self._write(
            "INSERT INTO notes (text, created) VALUES (?, ?)",
            (text, created.isoformat()),
        )

    def delete_note(self, note_id: int) -> None:
        self._write("DELETE FROM notes WHERE id = ?", (note_id,))

    def search_notes(self, query: str) -> list[sqlite3.Row]:
        """So'rovdagi hamma so'zlar qatnashgan eslatmalar, yangilari birinchi.

        So'z shakllari ham mos keladi: "kitobxonlar" so'rovi "kitob" eslatmasini topadi.
        """
        words = WORD.findall(normalize(query))
        rows = self._read("SELECT * FROM notes ORDER BY id DESC")
        return [
            r for r in rows
            if all(any(same_word(w, t) for t in WORD.findall(normalize(r["text"]))) for w in words)
        ]

    # ----- Muhim sanalar -----

    def add_date(self, day: date, name: str) -> int:
        return self._write(
            "INSERT INTO important_dates (date, name) VALUES (?, ?)",
            (day.isoformat(), name),
        )

    def list_dates(self) -> list[sqlite3.Row]:
        return self._read("SELECT * FROM important_dates ORDER BY date, id")

    def delete_date(self, date_id: int) -> None:
        self._write("DELETE FROM important_dates WHERE id = ?", (date_id,))

    def import_dates(self, dates: list[tuple[date, str]]) -> None:
        """.env dagi sanalarni bazaga faqat bir marta ko'chiradi.

        Aks holda Sozlamalarda o'chirilgan sana har safar qaytib kelardi.
        """
        with self.lock, self.db:
            if dates and self.db.execute("PRAGMA user_version").fetchone()[0] == 0:
                for day, name in dates:
                    self.db.execute(
                        "INSERT INTO important_dates (date, name) VALUES (?, ?)",
                        (day.isoformat(), name),
                    )
                self.db.execute("PRAGMA user_version = 1")

    # ----- Agentning tuzatilgan xatolari -----

    def save_correction(self, kind: str, wrong: str, right: str) -> None:
        """Shu xato avval ham tuzatilgan bo'lsa, eskisining o'rniga yozadi."""
        with self.lock, self.db:
            for row in self.list_corrections(kind):
                if normalize(row["wrong"]) == normalize(wrong):
                    self.db.execute("DELETE FROM corrections WHERE id = ?", (row["id"],))
            self.db.execute(
                'INSERT INTO corrections (kind, wrong, "right") VALUES (?, ?, ?)',
                (kind, wrong, right),
            )

    def list_corrections(self, kind: str | None = None) -> list[sqlite3.Row]:
        """Yangilari birinchi. kind berilmasa, hammasi."""
        rows = self._read("SELECT * FROM corrections ORDER BY id DESC")
        return [r for r in rows if kind in (None, r["kind"])]

    def delete_correction(self, correction_id: int) -> None:
        self._write("DELETE FROM corrections WHERE id = ?", (correction_id,))

    # ----- Vaqtli eslatmalar -----

    def add_reminder(self, text: str, at: datetime, repeat: str | None = None) -> int:
        return self._write(
            "INSERT INTO reminders (text, at, takror) VALUES (?, ?, ?)",
            (text, at.strftime(TIME_FORMAT), repeat),
        )

    def roll_reminders(self, now: datetime) -> None:
        """Vaqti kelgan takroriy eslatmaning keyingisini yozadi, o'zi esa oddiy eslatma bo'lib qoladi."""
        moment = now.strftime(TIME_FORMAT)
        with self.lock, self.db:
            rows = self.db.execute(
                "SELECT * FROM reminders WHERE takror IS NOT NULL AND seen = 0 AND at <= ?", (moment,)
            ).fetchall()
            for row in rows:
                following = next_time(row["at"], row["takror"], moment)
                # Kechagisi ko'rilmay qolgan bo'lsa, ekranda to'planib qolmasin.
                self.db.execute(
                    "UPDATE reminders SET seen = 1 WHERE text = ? AND takror IS NULL AND at < ?",
                    (row["text"], row["at"]),
                )
                self.db.execute(
                    "INSERT INTO reminders (text, at, takror) VALUES (?, ?, ?)",
                    (row["text"], following, row["takror"]),
                )
                self.db.execute("UPDATE reminders SET takror = NULL WHERE id = ?", (row["id"],))

    def list_reminders(self, until: datetime | None = None) -> list[sqlite3.Row]:
        """Hali ko'rilmaganlar. until berilsa, faqat vaqti kelganlari."""
        sql = "SELECT * FROM reminders WHERE seen = 0"
        if until is None:
            return self._read(f"{sql} ORDER BY at, id")
        return self._read(
            f"{sql} AND at <= ? ORDER BY at, id", (until.strftime(TIME_FORMAT),)
        )

    def close_reminder(self, reminder_id: int) -> None:
        self._write("UPDATE reminders SET seen = 1 WHERE id = ?", (reminder_id,))

    def mark_sent(self, reminder_id: int) -> None:
        """Telegram'ga yuborildi. Oynada "Ko'rdim" bosilguncha ko'rinib turadi."""
        self._write("UPDATE reminders SET yuborildi = 1 WHERE id = ?", (reminder_id,))

    # ----- Hujjatlar -----

    def add_document(
        self, name: str, added: date, chunks: list[tuple[str, str]]
    ) -> int:
        """Hujjatni bo'laklari bilan saqlaydi: hammasi yoki hech biri."""
        with self.lock, self.db:
            document_id = self.db.execute(
                "INSERT INTO documents (name, added) VALUES (?, ?)",
                (name, added.isoformat()),
            ).lastrowid
            self.db.executemany(
                "INSERT INTO chunks (document_id, place, text) VALUES (?, ?, ?)",
                [(document_id, place, text) for place, text in chunks],
            )
        return document_id or 0

    def list_documents(self) -> list[sqlite3.Row]:
        return self._read("SELECT * FROM documents ORDER BY id DESC")

    def list_chunks(self) -> list[sqlite3.Row]:
        return self._read(
            "SELECT documents.name, chunks.place, chunks.text FROM chunks "
            "JOIN documents ON documents.id = chunks.document_id ORDER BY chunks.id"
        )

    def delete_document(self, document_id: int) -> None:
        with self.lock, self.db:
            self.db.execute("DELETE FROM chunks WHERE document_id = ?", (document_id,))
            self.db.execute("DELETE FROM documents WHERE id = ?", (document_id,))


def next_time(at: str, repeat: str, now: str) -> str:
    """Takroriy eslatmaning hozirdan keyingi vaqti."""
    moment = datetime.strptime(at, TIME_FORMAT)
    while True:
        moment += timedelta(days=7 if repeat == "haftalik" else 1)
        if repeat == "ish_kunlari" and moment.weekday() >= 5:
            continue
        if (text := moment.strftime(TIME_FORMAT)) > now:
            return text


WORD = re.compile(r"[\w']+")


# So'z oxiridagi qo'shimchalar. Umumiy boshi kesilgani uchun yarmi qolganlari ham bor (m, ng, n, k).
SUFFIX = re.compile(
    r"(lar|ning|niki|ni|ga|ka|qa|dagi|dan|da|gi|gan|si|imiz|ingiz|miz|ngiz|im|ing|ng|i|m|n|k|"
    r"dim|ding|dik|di|man|san|siz|cha|chi|lik|li)+"
)


def same_word(query: str, word: str) -> bool:
    """Ikki so'z bir xil o'zakdan bo'lsa, ya'ni boshi bir xil va farqi qo'shimcha bo'lsa."""
    if query == word:
        return True
    common = len(os.path.commonprefix([query, word]))
    if common < 4 or common < min(len(query), len(word)) - 2:
        return False
    short, long = sorted((query[common:], word[common:]), key=len)
    if not short:  # biri ikkinchisining boshi: kitob - kitobxonlar
        return True
    if short in ("k", "q") and long.startswith("g"):  # qishloq - qishlog'i
        return True
    # Ikkalasi ham qo'shimcha bo'lsin: kitobda - kitobga. "maktab" va "maktub" esa boshqa so'zlar.
    return bool(SUFFIX.fullmatch(short) and SUFFIX.fullmatch(long))


def normalize(text: str) -> str:
    """Katta-kichik harf va o' belgisining turli yozilishi farq qilmasin."""
    for mark in "ʻʼ‘’`":
        text = text.replace(mark, "'")
    return text.casefold()
