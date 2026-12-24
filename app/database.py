"""SQLite persistence layer for ZKPanel Admin."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Generator

from app.config import settings


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(settings.DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_cursor() -> Generator[sqlite3.Cursor, None, None]:
    conn = get_connection()
    try:
        cur = conn.cursor()
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db_cursor() as cur:
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS admin_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS doors (
                door_id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                sensor_type INTEGER DEFAULT 1,
                lock_drive_time INTEGER DEFAULT 5,
                door_alarm_timeout INTEGER DEFAULT 15,
                verify_type INTEGER DEFAULT 0,
                valid_tz INTEGER DEFAULT 1,
                keep_open_tz INTEGER DEFAULT 0,
                close_and_lock INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS users (
                pin TEXT PRIMARY KEY,
                uid INTEGER DEFAULT 0,
                name TEXT DEFAULT '',
                card_no INTEGER DEFAULT 0,
                password TEXT DEFAULT '',
                group_id INTEGER DEFAULT 0,
                start_time INTEGER DEFAULT 0,
                end_time INTEGER DEFAULT 0,
                super_authorize INTEGER DEFAULT 0,
                department TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                synced_at TEXT
            );

            CREATE TABLE IF NOT EXISTS fingerprints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pin TEXT NOT NULL,
                finger_id INTEGER NOT NULL,
                valid INTEGER DEFAULT 1,
                template_b64 TEXT NOT NULL,
                template_size INTEGER DEFAULT 0,
                updated_at TEXT NOT NULL,
                UNIQUE(pin, finger_id)
            );

            CREATE TABLE IF NOT EXISTS timezones (
                timezone_id INTEGER PRIMARY KEY,
                name TEXT DEFAULT '',
                schedule_json TEXT NOT NULL,
                synced_at TEXT
            );

            CREATE TABLE IF NOT EXISTS holidays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                holiday_date INTEGER UNIQUE NOT NULL,
                holiday_type INTEGER DEFAULT 1,
                loop_yearly INTEGER DEFAULT 1,
                name TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS authorizations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pin TEXT NOT NULL,
                timezone_id INTEGER NOT NULL,
                door_mask INTEGER NOT NULL DEFAULT 15,
                UNIQUE(pin, timezone_id)
            );

            CREATE TABLE IF NOT EXISTS access_levels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                timezone_id INTEGER NOT NULL DEFAULT 1,
                door_mask INTEGER NOT NULL DEFAULT 15,
                description TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS user_access_levels (
                pin TEXT NOT NULL,
                level_id INTEGER NOT NULL,
                PRIMARY KEY (pin, level_id),
                FOREIGN KEY (level_id) REFERENCES access_levels(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_time TEXT NOT NULL,
                pin TEXT DEFAULT '',
                user_name TEXT DEFAULT '',
                card_no TEXT DEFAULT '',
                door_id INTEGER DEFAULT 0,
                event_type INTEGER DEFAULT -1,
                event_label TEXT DEFAULT '',
                severity TEXT DEFAULT 'info',
                verify_mode INTEGER DEFAULT 0,
                verify_label TEXT DEFAULT '',
                direction INTEGER DEFAULT 0,
                direction_label TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_events_time ON events(event_time DESC);
            CREATE INDEX IF NOT EXISTS idx_events_pin ON events(pin);
            CREATE INDEX IF NOT EXISTS idx_events_door ON events(door_id);
            """
        )

        # Safe schema migrations for existing databases
        user_cols = {r["name"] for r in cur.execute("PRAGMA table_info(users)").fetchall()}
        if "is_active" not in user_cols:
            cur.execute("ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")

        # Seed default 4 doors for inBio460
        for i in range(1, 5):
            cur.execute(
                "INSERT OR IGNORE INTO doors (door_id, name) VALUES (?, ?)",
                (i, f"Puerta {i}"),
            )


def now_iso() -> str:
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def decode_tz_int(val: int) -> dict[str, str]:
    """Decode ZKTeco packed timezone integer into start/end HH:MM."""
    val = int(val or 0)
    if val <= 0:
        return {"start": "00:00", "end": "00:00", "enabled": False}
    start_raw = (val >> 16) & 0xFFFF
    end_raw = val & 0xFFFF
    sh, sm = divmod(start_raw, 100)
    eh, em = divmod(end_raw, 100)
    return {
        "start": f"{sh:02d}:{sm:02d}",
        "end": f"{eh:02d}:{em:02d}",
        "enabled": True,
    }


def encode_tz_int(start: str, end: str, enabled: bool = True) -> int:
    """Encode HH:MM start/end into ZKTeco packed integer."""
    if not enabled:
        return 0
    sh, sm = (int(x) for x in start.split(":"))
    eh, em = (int(x) for x in end.split(":"))
    start_val = sh * 100 + sm
    end_val = eh * 100 + em
    if start_val == 0 and end_val == 0:
        return 0
    return (start_val << 16) | end_val


def door_mask_to_list(mask: int) -> list[int]:
    return [d for d in range(1, 5) if mask & (1 << (d - 1))]


def door_list_to_mask(doors: list[int]) -> int:
    mask = 0
    for d in doors:
        if 1 <= int(d) <= 4:
            mask |= 1 << (int(d) - 1)
    return mask
