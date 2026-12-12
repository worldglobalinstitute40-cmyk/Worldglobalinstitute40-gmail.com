"""Shared helpers: time, codes, settings, activity log, pagination."""
from __future__ import annotations

import math
import secrets
import string
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, available_timezones

from flask import g, request

ISO = "%Y-%m-%dT%H:%M:%S"


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def now_iso() -> str:
    return utcnow().strftime(ISO)


def iso_in(**delta) -> str:
    return (utcnow() + timedelta(**delta)).strftime(ISO)


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.strptime(s[:19], ISO).replace(tzinfo=timezone.utc)


def local_to_utc_iso(local_value: str, tz_name: str) -> str:
    """Convert an HTML datetime-local value in tz_name to a UTC ISO string."""
    tz = ZoneInfo(tz_name if tz_name in TIMEZONES else "UTC")
    dt = datetime.strptime(local_value[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
    return dt.astimezone(timezone.utc).strftime(ISO)


def utc_to_local(iso: str | None, tz_name: str | None, fmt: str = "%a %d %b %Y, %I:%M %p") -> str:
    dt = parse_iso(iso)
    if not dt:
        return ""
    tz = ZoneInfo(tz_name if tz_name in TIMEZONES else "UTC")
    return dt.astimezone(tz).strftime(fmt)


def utc_to_input(iso: str | None, tz_name: str) -> str:
    return utc_to_local(iso, tz_name, "%Y-%m-%dT%H:%M") if iso else ""


TIMEZONES = sorted(available_timezones())


def random_code(n: int = 6, alphabet: str = string.ascii_uppercase + string.digits) -> str:
    alphabet = alphabet.replace("O", "").replace("0", "").replace("I", "").replace("1", "")
    return "".join(secrets.choice(alphabet) for _ in range(n))


def next_sequential_code(db, table: str, column: str, prefix: str) -> str:
    year = utcnow().year
    like = f"{prefix}-{year}-%"
    last = db.scalar(f"SELECT {column} FROM {table} WHERE {column} LIKE ? ORDER BY {column} DESC LIMIT 1", (like,))
    n = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}-{year}-{n:05d}"


# -- settings ---------------------------------------------------------------
def get_setting(db, key: str, default: str | None = None) -> str | None:
    cache = g.setdefault("_settings", {})
    if key not in cache:
        cache[key] = db.scalar("SELECT value FROM settings WHERE key = ?", (key,))
    v = cache[key]
    return default if v is None else v


def set_setting(db, key: str, value: str | None) -> None:
    if db.scalar("SELECT 1 FROM settings WHERE key = ?", (key,)):
        db.execute("UPDATE settings SET value = ? WHERE key = ?", (value, key))
    else:
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (key, value))
    g.setdefault("_settings", {})[key] = value


# -- audit ------------------------------------------------------------------
def client_ip() -> str:
    return (request.headers.get("X-Forwarded-For", request.remote_addr or "") or "").split(",")[0].strip()[:64]


def log_activity(db, action: str, entity: str | None = None, entity_id=None, details: str | None = None, user_id=None):
    uid = user_id if user_id is not None else (g.user["id"] if getattr(g, "user", None) else None)
    db.insert(
        "activity_log",
        {
            "user_id": uid,
            "action": action,
            "entity": entity,
            "entity_id": str(entity_id) if entity_id is not None else None,
            "details": (details or "")[:1000],
            "ip": client_ip() if request else None,
            "created_at": now_iso(),
        },
    )


def notify_user(db, user_id: int, title: str, body: str = "", link: str | None = None):
    db.insert(
        "user_notifications",
        {"user_id": user_id, "title": title, "body": body, "link": link, "created_at": now_iso()},
    )


# -- pagination -------------------------------------------------------------
class Page:
    def __init__(self, db, sql: str, params=(), per_page: int = 20, count_sql: str | None = None):
        self.page = max(1, request.args.get("page", 1, type=int))
        self.per_page = per_page
        csql = count_sql or f"SELECT COUNT(*) AS n FROM ({sql}) AS sub"
        self.total = db.scalar(csql, params) or 0
        self.pages = max(1, math.ceil(self.total / per_page))
        self.items = db.all(f"{sql} LIMIT {per_page} OFFSET {(self.page - 1) * per_page}", params)

    def url(self, page: int) -> str:
        args = request.args.to_dict()
        args["page"] = page
        from urllib.parse import urlencode

        return f"{request.path}?{urlencode(args)}"


def wa_link(number: str) -> str:
    digits = "".join(c for c in number if c.isdigit())
    if digits.startswith("0"):
        digits = "92" + digits[1:]
    return f"https://wa.me/{digits}"


def to_e164_pk(number: str) -> str:
    digits = "".join(c for c in (number or "") if c.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0"):
        digits = "92" + digits[1:]
    return digits
