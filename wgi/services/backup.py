"""Database backups: portable JSON dump of every table (works on SQLite and PostgreSQL),
plus a native SQLite file copy when running on SQLite. For PostgreSQL production
servers, also schedule `pg_dump` (see DEPLOYMENT.md)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from flask import current_app

from ..db import get_db
from ..util import utcnow

TABLES = [
    "settings", "users", "admin_permissions", "courses", "students", "teachers", "enrollments", "classes",
    "class_students", "attendance", "assignments", "submissions", "exams", "questions", "attempts", "answers",
    "library_items", "lessons", "certificates", "payment_methods", "fee_records", "demo_bookings", "notices",
    "tickets", "ticket_messages", "testimonials", "user_notifications", "notification_log", "activity_log",
]


def _dir() -> Path:
    d = Path(current_app.config["BACKUP_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    return d


def json_backup() -> Path:
    db = get_db()
    data = {t: db.all(f"SELECT * FROM {t}") for t in TABLES}
    path = _dir() / f"wgi-backup-{utcnow().strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps({"created_at": utcnow().isoformat(), "tables": data}, default=str), encoding="utf-8")
    return path


def sqlite_backup() -> Path | None:
    db = get_db()
    if db.pg:
        return None
    path = _dir() / f"wgi-backup-{utcnow().strftime('%Y%m%d-%H%M%S')}.sqlite3"
    dest = sqlite3.connect(path)
    db.conn.backup(dest)
    dest.close()
    return path


def list_backups() -> list[dict]:
    return [{"name": p.name, "size_kb": round(p.stat().st_size / 1024, 1)}
            for p in sorted(_dir().glob("wgi-backup-*"), reverse=True)]
