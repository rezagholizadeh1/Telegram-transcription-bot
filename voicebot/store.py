"""SQLite storage for users, credits, subscriptions and usage events.

Design notes
* Every query is parameterised; the only dynamic SQL is a column name checked against a whitelist.
* Spending a free credit is a single atomic ``UPDATE ... WHERE free_credits > 0``, so two simultaneous
  requests cannot both spend the last credit.
* Schema changes are applied by inspecting the existing table, so the bot can be started on an
  empty database or on one created by an older version.
"""
from __future__ import annotations

import csv
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

SETTABLE_FIELDS = {"lang", "seen_intro", "free_credits", "is_premium", "pending_plan"}
_COLUMNS = {  # column -> definition used both for CREATE and for migrating older databases
    "username": "TEXT",
    "first_name": "TEXT",
    "lang": "TEXT DEFAULT 'en'",
    "seen_intro": "INTEGER DEFAULT 0",
    "free_credits": "INTEGER DEFAULT 5",
    "is_premium": "INTEGER DEFAULT 0",
    "pending_plan": "TEXT",
    "expire_date": "TEXT",
    "created_at": "TEXT",
}
DAYS_PER_MONTH = 30


class UserStore:
    def __init__(self, path: str = "bot_database.db", free_credits: int = 5, clock=datetime.now):
        self.path, self.free_credits, self._clock = path, free_credits, clock

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ---------------------------------------------------------------- setup
    def init(self) -> None:
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY)")
            have = {r["name"] for r in c.execute("PRAGMA table_info(users)")}
            for col, definition in _COLUMNS.items():
                if col not in have:
                    c.execute(f"ALTER TABLE users ADD COLUMN {col} {definition}")
            c.execute("""CREATE TABLE IF NOT EXISTS events (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, ts TEXT,
                            kind TEXT, detail TEXT)""")

    # ---------------------------------------------------------------- users
    def add_user_if_not_exists(self, user_id: int, username: str | None, first_name: str | None) -> bool:
        """Create the user with default credits. Returns True if a new row was created."""
        with self._conn() as c:
            cur = c.execute(
                """INSERT OR IGNORE INTO users
                   (user_id, username, first_name, lang, seen_intro, free_credits, is_premium, created_at)
                   VALUES (?, ?, ?, 'en', 0, ?, 0, ?)""",
                (user_id, username, first_name, self.free_credits, self._clock().isoformat(timespec="seconds")))
            return cur.rowcount == 1

    def get_user(self, user_id: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return dict(row) if row else None

    def set_field(self, user_id: int, field: str, value) -> None:
        if field not in SETTABLE_FIELDS:
            raise ValueError(f"Invalid field: {field}")
        with self._conn() as c:
            c.execute(f"UPDATE users SET {field} = ? WHERE user_id = ?", (value, user_id))

    # -------------------------------------------------------------- credits
    def consume_credit(self, user_id: int) -> bool:
        """Spend one free credit atomically. False if the user has none left."""
        with self._conn() as c:
            cur = c.execute("UPDATE users SET free_credits = free_credits - 1 "
                            "WHERE user_id = ? AND free_credits > 0", (user_id,))
            return cur.rowcount == 1

    def refund_credit(self, user_id: int) -> None:
        with self._conn() as c:
            c.execute("UPDATE users SET free_credits = free_credits + 1 WHERE user_id = ?", (user_id,))

    # -------------------------------------------------------------- premium
    def grant_premium(self, user_id: int, months: int) -> datetime:
        """Start or extend a subscription. Time is added to the current expiry if it is still in the
        future, otherwise to now, so paying early never wastes days. A month is 30 days."""
        user = self.get_user(user_id)
        if user is None:
            raise KeyError(f"Unknown user {user_id}")
        now = self._clock()
        base = now
        if user.get("expire_date"):
            try:
                base = max(now, datetime.fromisoformat(user["expire_date"]))
            except ValueError:
                pass
        new_expiry = base + timedelta(days=DAYS_PER_MONTH * months)
        with self._conn() as c:
            c.execute("UPDATE users SET is_premium = 1, expire_date = ?, pending_plan = NULL WHERE user_id = ?",
                      (new_expiry.isoformat(sep=" ", timespec="seconds"), user_id))
        self.log_event(user_id, "premium_granted", f"{months} month(s)")
        return new_expiry

    def is_premium_active(self, user_id: int) -> bool:
        """True while a subscription is current; expired users are downgraded on the spot."""
        user = self.get_user(user_id)
        if not user or not user["is_premium"]:
            return False
        try:
            active = bool(user["expire_date"]) and datetime.fromisoformat(user["expire_date"]) > self._clock()
        except ValueError:
            active = False
        if not active:
            self.set_field(user_id, "is_premium", 0)
        return active

    # --------------------------------------------------------------- events
    def log_event(self, user_id: int, kind: str, detail: str = "") -> None:
        with self._conn() as c:
            c.execute("INSERT INTO events (user_id, ts, kind, detail) VALUES (?, ?, ?, ?)",
                      (user_id, self._clock().isoformat(timespec="seconds"), kind, detail))

    def funnel_stats(self) -> dict:
        """Counts along the free-to-paid funnel, for the admin /stats command."""
        now = self._clock().isoformat(sep=" ", timespec="seconds")
        with self._conn() as c:
            q = lambda sql, *a: c.execute(sql, a).fetchone()[0]
            total = q("SELECT COUNT(*) FROM users")
            return {
                "users": total,
                "tried_once": q("SELECT COUNT(DISTINCT user_id) FROM events WHERE kind = 'transcription_ok'"),
                "used_all_free_credits": q("SELECT COUNT(*) FROM users WHERE free_credits <= 0"),
                "ever_premium": q("SELECT COUNT(DISTINCT user_id) FROM events WHERE kind = 'premium_granted'"),
                "premium_now": q("SELECT COUNT(*) FROM users WHERE is_premium = 1 AND expire_date > ?", now),
                "transcriptions": q("SELECT COUNT(*) FROM events WHERE kind = 'transcription_ok'"),
                "failures": q("SELECT COUNT(*) FROM events WHERE kind = 'transcription_failed'"),
            }

    def export_users_csv(self, path: str) -> int:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM users").fetchall()
            headers = rows[0].keys() if rows else [r["name"] for r in c.execute("PRAGMA table_info(users)")]
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(headers)
            w.writerows([tuple(r) for r in rows])
        return len(rows)
