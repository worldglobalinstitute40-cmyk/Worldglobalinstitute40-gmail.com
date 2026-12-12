"""Thin database layer that works with SQLite (development/testing) and
PostgreSQL (production).

Queries are written with ``?`` placeholders; they are translated to ``%s``
for PostgreSQL. Rows are returned as dicts.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from flask import current_app, g

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def _is_pg(url: str) -> bool:
    return url.startswith("postgres://") or url.startswith("postgresql://")


class DB:
    def __init__(self, url: str):
        self.url = url
        self.pg = _is_pg(url)
        if self.pg:
            import psycopg  # type: ignore  # installed in production only
            from psycopg.rows import dict_row  # type: ignore

            self.conn = psycopg.connect(url, row_factory=dict_row)
        else:
            path = url.replace("sqlite:///", "", 1)
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(path, timeout=15)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.execute("PRAGMA journal_mode = WAL")

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.pg else sql

    def execute(self, sql: str, params=()):
        cur = self.conn.cursor()
        cur.execute(self._sql(sql), tuple(params))
        return cur

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self.execute(sql, params).fetchall()]

    def one(self, sql: str, params=()) -> dict | None:
        row = self.execute(sql, params).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params=()):
        row = self.execute(sql, params).fetchone()
        if row is None:
            return None
        return list(dict(row).values())[0]

    def insert(self, table: str, data: dict) -> int:
        cols = ", ".join(data.keys())
        qs = ", ".join("?" for _ in data)
        cur = self.execute(f"INSERT INTO {table} ({cols}) VALUES ({qs}) RETURNING id", list(data.values()))
        row = cur.fetchone()
        return dict(row)["id"]

    def update(self, table: str, row_id, data: dict, key: str = "id") -> None:
        sets = ", ".join(f"{k} = ?" for k in data)
        self.execute(f"UPDATE {table} SET {sets} WHERE {key} = ?", [*data.values(), row_id])

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()

    # -- migrations ---------------------------------------------------------
    def migrate(self) -> list[str]:
        self.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        done = {r["name"] for r in self.all("SELECT name FROM schema_migrations")}
        applied = []
        pk = "SERIAL PRIMARY KEY" if self.pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
        for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if f.name in done:
                continue
            sql = f.read_text(encoding="utf-8").replace("{PK}", pk)
            # strip comments, split statements
            lines = [ln for ln in sql.splitlines() if not ln.strip().startswith("--")]
            for stmt in "\n".join(lines).split(";"):
                if stmt.strip():
                    self.execute(stmt)
            from .util import now_iso

            self.execute("INSERT INTO schema_migrations (name, applied_at) VALUES (?, ?)", (f.name, now_iso()))
            applied.append(f.name)
        self.commit()
        return applied


def get_db() -> DB:
    if "db" not in g:
        g.db = DB(current_app.config["DATABASE_URL"])
    return g.db


def close_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        if exc is None:
            try:
                db.commit()
            except Exception:  # pragma: no cover
                db.rollback()
        else:
            db.rollback()
        db.close()


def init_app(app):
    app.teardown_appcontext(close_db)
