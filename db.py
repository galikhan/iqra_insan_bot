import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

DEFAULT_NOTIFY_TIMES = "10:00,18:00"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,          -- telegram user id
    chat_id     INTEGER NOT NULL,
    username    TEXT,
    full_name   TEXT,
    created_at  TEXT NOT NULL,
    ext_member  TEXT                          -- member name in the external Нормативы app
);
CREATE TABLE IF NOT EXISTS codes (
    code        TEXT PRIMARY KEY,             -- lowercase letters
    description TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS todos (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    text        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    code        TEXT NOT NULL,
    value       INTEGER NOT NULL,
    created_at  TEXT NOT NULL                 -- local ISO datetime
);
CREATE INDEX IF NOT EXISTS idx_entries_user_time ON entries(user_id, created_at);
CREATE TABLE IF NOT EXISTS norm_map (
    ext_key     TEXT PRIMARY KEY,             -- normative key in the external app (quran, istighfar...)
    code        TEXT NOT NULL,                -- our code
    done_value  INTEGER                       -- value when done; NULL = the app's count (or 1 for checkboxes)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


class DB:
    def __init__(self, path: str):
        self.path = path
        with self.conn() as c:
            c.executescript(SCHEMA)
            cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
            if "ext_member" not in cols:  # migrate DBs created before the column existed
                c.execute("ALTER TABLE users ADD COLUMN ext_member TEXT")
            c.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES ('notify_times', ?)",
                (DEFAULT_NOTIFY_TIMES,),
            )

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path)
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # --- users ---
    def upsert_user(self, user_id: int, chat_id: int, username: Optional[str], full_name: str) -> bool:
        """Insert or update a user. Returns True if the user is new."""
        with self.conn() as c:
            is_new = c.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone() is None
            c.execute(
                """INSERT INTO users(id, chat_id, username, full_name, created_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET chat_id=excluded.chat_id,
                       username=excluded.username""",
                (user_id, chat_id, username, full_name, datetime.now().isoformat()),
            )
        return is_new

    def all_users(self) -> List[Tuple[int, int, str]]:
        with self.conn() as c:
            return c.execute("SELECT id, chat_id, full_name FROM users").fetchall()

    def user_created_at(self) -> List[Tuple[int, str]]:
        with self.conn() as c:
            return c.execute("SELECT id, created_at FROM users").fetchall()

    def list_users_full(self) -> List[dict]:
        with self.conn() as c:
            c.row_factory = sqlite3.Row
            rows = c.execute(
                "SELECT id, chat_id, username, full_name, created_at, ext_member "
                "FROM users ORDER BY full_name COLLATE NOCASE"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_user(self, user_id: int) -> Optional[dict]:
        with self.conn() as c:
            c.row_factory = sqlite3.Row
            row = c.execute(
                "SELECT id, chat_id, username, full_name, created_at, ext_member FROM users WHERE id=?",
                (user_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_user(self, user_id: int, full_name: str, ext_member: Optional[str]):
        with self.conn() as c:
            if ext_member:  # one bot user per external member
                c.execute("UPDATE users SET ext_member=NULL WHERE ext_member=? AND id<>?", (ext_member, user_id))
            c.execute(
                "UPDATE users SET full_name=?, ext_member=? WHERE id=?",
                (full_name, ext_member or None, user_id),
            )

    def delete_user(self, user_id: int):
        """Remove the user and all their entries."""
        with self.conn() as c:
            c.execute("DELETE FROM entries WHERE user_id=?", (user_id,))
            c.execute("DELETE FROM users WHERE id=?", (user_id,))

    def entry_count(self, user_id: int) -> int:
        with self.conn() as c:
            return c.execute("SELECT COUNT(*) FROM entries WHERE user_id=?", (user_id,)).fetchone()[0]

    # --- codes ---
    def list_codes(self) -> List[Tuple[str, str]]:
        with self.conn() as c:
            return c.execute("SELECT code, description FROM codes ORDER BY code").fetchall()

    def code_exists(self, code: str) -> bool:
        with self.conn() as c:
            return c.execute("SELECT 1 FROM codes WHERE code=?", (code,)).fetchone() is not None

    def add_code(self, code: str, description: str):
        with self.conn() as c:
            c.execute(
                "INSERT INTO codes(code, description) VALUES (?, ?) "
                "ON CONFLICT(code) DO UPDATE SET description=excluded.description",
                (code, description),
            )

    def delete_code(self, code: str) -> bool:
        with self.conn() as c:
            return c.execute("DELETE FROM codes WHERE code=?", (code,)).rowcount > 0

    # --- todos ---
    def list_todos(self) -> List[Tuple[int, str]]:
        with self.conn() as c:
            return c.execute("SELECT id, text FROM todos ORDER BY id").fetchall()

    def add_todo(self, text: str):
        with self.conn() as c:
            c.execute("INSERT INTO todos(text) VALUES (?)", (text,))

    def delete_todo_by_position(self, pos: int) -> Optional[str]:
        todos = self.list_todos()
        if pos < 1 or pos > len(todos):
            return None
        todo_id, text = todos[pos - 1]
        with self.conn() as c:
            c.execute("DELETE FROM todos WHERE id=?", (todo_id,))
        return text

    def clear_todos(self):
        with self.conn() as c:
            c.execute("DELETE FROM todos")

    # --- entries ---
    def set_daily_values(
        self, user_id: int, items: List[Tuple[str, int]], when: datetime
    ) -> List[Tuple[str, int, Optional[int]]]:
        """One value per (user, code, day): the new value replaces that day's previous one.
        Value 0 removes the day's entry. Returns (code, new_value, previous_value_or_None)."""
        day_start = when.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        latest = dict(items)  # same code twice in one message -> last one wins
        result = []
        with self.conn() as c:
            for code, value in latest.items():
                where = "user_id=? AND code=? AND created_at>=? AND created_at<?"
                args = (user_id, code, day_start.isoformat(), day_end.isoformat())
                prev = c.execute(f"SELECT SUM(value) FROM entries WHERE {where}", args).fetchone()[0]
                c.execute(f"DELETE FROM entries WHERE {where}", args)
                if value > 0:
                    c.execute(
                        "INSERT INTO entries(user_id, code, value, created_at) VALUES (?, ?, ?, ?)",
                        (user_id, code, value, when.isoformat()),
                    )
                result.append((code, value, prev))
        return result

    def daily_values(
        self, since: datetime, until: datetime, user_id: Optional[int] = None
    ) -> List[Tuple[int, str, str, int]]:
        """(user_id, code, 'YYYY-MM-DD', value) for entries in [since, until)."""
        sql = """SELECT user_id, code, substr(created_at, 1, 10) AS day, SUM(value) FROM entries
                 WHERE created_at>=? AND created_at<?"""
        args = [since.isoformat(), until.isoformat()]
        if user_id is not None:
            sql += " AND user_id=?"
            args.append(user_id)
        with self.conn() as c:
            return c.execute(sql + " GROUP BY user_id, code, day", args).fetchall()

    def ext_member_users(self) -> Dict[str, int]:
        """External member name -> our user id, for linked users."""
        with self.conn() as c:
            return dict(c.execute("SELECT ext_member, id FROM users WHERE ext_member IS NOT NULL").fetchall())

    # --- normative mapping ---
    def get_norm_map(self) -> Dict[str, Tuple[str, Optional[int]]]:
        with self.conn() as c:
            return {k: (code, v) for k, code, v in c.execute("SELECT ext_key, code, done_value FROM norm_map")}

    def set_norm_map(self, mapping: Dict[str, Tuple[str, Optional[int]]]):
        """Replace the whole mapping."""
        with self.conn() as c:
            c.execute("DELETE FROM norm_map")
            c.executemany(
                "INSERT INTO norm_map(ext_key, code, done_value) VALUES (?, ?, ?)",
                [(k, code, v) for k, (code, v) in mapping.items()],
            )

    # --- settings ---
    def get_notify_times(self) -> List[str]:
        with self.conn() as c:
            row = c.execute("SELECT value FROM settings WHERE key='notify_times'").fetchone()
        return [t for t in (row[0] if row else DEFAULT_NOTIFY_TIMES).split(",") if t]

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self.conn() as c:
            row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: Optional[str]):
        with self.conn() as c:
            if value is None:
                c.execute("DELETE FROM settings WHERE key=?", (key,))
            else:
                c.execute(
                    "INSERT INTO settings(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, value),
                )

    def set_notify_times(self, times: List[str]):
        with self.conn() as c:
            c.execute(
                "INSERT INTO settings(key, value) VALUES ('notify_times', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (",".join(times),),
            )
