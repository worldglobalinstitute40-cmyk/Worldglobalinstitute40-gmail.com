"""Security: CSRF, rate limiting, authentication, RBAC, OTPs, uploads."""
from __future__ import annotations

import hashlib
import hmac
import io
import re
import secrets
from functools import wraps
from pathlib import Path

from flask import abort, current_app, flash, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from .db import get_db
from .util import iso_in, now_iso, parse_iso, utcnow, client_ip

# ---------------------------------------------------------------- permissions
ADMIN_PERMISSIONS = [
    "admissions", "students", "teachers", "courses", "classes", "demos", "fees",
    "library", "exams", "certificates", "notices", "support", "reports",
    "content", "notifications", "admins", "logs", "backup", "settings",
]


def has_perm(user, perm: str) -> bool:
    if not user:
        return False
    if user["role"] == "superadmin":
        return True
    if user["role"] != "admin":
        return False
    return perm in g.get("perms", set())


# ---------------------------------------------------------------- passwords
PASSWORD_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d).{8,128}$")


def password_ok(pw: str) -> bool:
    return bool(PASSWORD_RE.match(pw or ""))


def hash_password(pw: str) -> str:
    return generate_password_hash(pw, method="scrypt")


def verify_password(hash_: str, pw: str) -> bool:
    try:
        return check_password_hash(hash_, pw)
    except Exception:
        return False


# ---------------------------------------------------------------- CSRF
def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if current_app.config.get("CSRF_DISABLED"):
        return
    sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token", "")
    if not sent or not hmac.compare_digest(sent, session.get("_csrf", "")):
        abort(400, description="Security token missing or expired. Please reload the page and try again.")


# ---------------------------------------------------------------- rate limit
def rate_limited(bucket: str, limit: int, window_seconds: int) -> bool:
    """Record a hit and return True if the bucket is over its limit."""
    if current_app.config.get("RATE_LIMIT_DISABLED"):
        return False
    db = get_db()
    key = f"{bucket}:{client_ip()}"
    since = iso_in(seconds=-window_seconds)
    n = db.scalar("SELECT COUNT(*) AS n FROM rate_hits WHERE bucket = ? AND created_at > ?", (key, since))
    db.insert("rate_hits", {"bucket": key, "created_at": now_iso()})
    # opportunistic cleanup
    if secrets.randbelow(50) == 0:
        db.execute("DELETE FROM rate_hits WHERE created_at < ?", (iso_in(days=-1),))
    return n >= limit


def rate_limit(bucket: str, limit: int, window_seconds: int):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if request.method == "POST" and rate_limited(bucket, limit, window_seconds):
                abort(429)
            return fn(*a, **kw)

        return wrapper

    return deco


# ---------------------------------------------------------------- sessions
def login_user(user: dict):
    session.clear()
    session.permanent = True
    session["uid"] = user["id"]
    session["nonce"] = user["session_nonce"]
    session["lang"] = user["language"]
    csrf_token()


def logout_user():
    lang = session.get("lang")
    session.clear()
    if lang:
        session["lang"] = lang


def load_current_user():
    g.user = None
    g.perms = set()
    uid = session.get("uid")
    if not uid:
        return
    db = get_db()
    user = db.one("SELECT * FROM users WHERE id = ?", (uid,))
    if not user or user["session_nonce"] != session.get("nonce") or user["status"] != "active":
        session.pop("uid", None)
        return
    g.user = user
    if user["role"] == "admin":
        g.perms = {r["perm"] for r in db.all("SELECT perm FROM admin_permissions WHERE user_id = ?", (uid,))}


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not g.user:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("auth.login", next=request.full_path))
        return fn(*a, **kw)

    return wrapper


def role_required(*roles):
    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapper(*a, **kw):
            if g.user["role"] not in roles:
                abort(403)
            return fn(*a, **kw)

        return wrapper

    return deco


def perm_required(perm: str):
    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapper(*a, **kw):
            if not has_perm(g.user, perm):
                abort(403)
            return fn(*a, **kw)

        return wrapper

    return deco


# ---------------------------------------------------------------- OTPs
def _hash_code(code: str) -> str:
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, code.encode(), hashlib.sha256).hexdigest()


def create_otp(user_id: int, purpose: str, minutes: int = 10) -> str:
    db = get_db()
    db.execute("UPDATE otps SET used_at = ? WHERE user_id = ? AND purpose = ? AND used_at IS NULL",
               (now_iso(), user_id, purpose))
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.insert("otps", {
        "user_id": user_id, "purpose": purpose, "code_hash": _hash_code(code),
        "expires_at": iso_in(minutes=minutes), "created_at": now_iso(),
    })
    return code


def check_otp(user_id: int, purpose: str, code: str) -> tuple[bool, str]:
    db = get_db()
    otp = db.one(
        "SELECT * FROM otps WHERE user_id = ? AND purpose = ? AND used_at IS NULL ORDER BY id DESC LIMIT 1",
        (user_id, purpose),
    )
    if not otp:
        return False, "No active code. Please request a new one."
    if parse_iso(otp["expires_at"]) < utcnow():
        return False, "This code has expired. Please request a new one."
    if otp["attempts"] >= 5:
        return False, "Too many incorrect attempts. Please request a new code."
    code = (code or "").strip()
    if not hmac.compare_digest(_hash_code(code), otp["code_hash"]):
        db.execute("UPDATE otps SET attempts = attempts + 1 WHERE id = ?", (otp["id"],))
        return False, "Incorrect code."
    db.execute("UPDATE otps SET used_at = ? WHERE id = ?", (now_iso(), otp["id"]))
    return True, "ok"


# ---------------------------------------------------------------- uploads
IMAGE_EXT = {"jpg", "jpeg", "png", "webp"}
DOC_EXT = {"pdf", "jpg", "jpeg", "png", "webp", "doc", "docx", "txt"}
PDF_ONLY = {"pdf"}


class UploadError(ValueError):
    pass


def save_upload(file_storage, kind: str = "doc", subdir: str = "files", max_mb: int | None = None) -> str | None:
    """Validate and store an uploaded file under instance/uploads. Returns the stored relative name."""
    if not file_storage or not file_storage.filename:
        return None
    allowed = {"image": IMAGE_EXT, "doc": DOC_EXT, "pdf": PDF_ONLY}[kind]
    name = secure_filename(file_storage.filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in allowed:
        raise UploadError(f"File type .{ext or '?'} is not allowed. Allowed: {', '.join(sorted(allowed))}.")
    data = file_storage.read()
    limit = (max_mb or current_app.config["MAX_UPLOAD_MB"]) * 1024 * 1024
    if len(data) > limit:
        raise UploadError(f"File is larger than {limit // (1024 * 1024)} MB.")
    if ext in IMAGE_EXT:
        from PIL import Image

        try:
            img = Image.open(io.BytesIO(data))
            img.verify()
            img = Image.open(io.BytesIO(data))
            img = img.convert("RGB")
            # re-encode: strips metadata and any embedded payloads
            if kind == "image":
                img.thumbnail((1200, 1200))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=88)
            data, ext = out.getvalue(), "jpg"
        except Exception as e:  # noqa: BLE001
            raise UploadError("The image could not be read.") from e
    elif ext == "pdf" and not data.startswith(b"%PDF"):
        raise UploadError("The file is not a valid PDF.")
    stored = f"{subdir}/{secrets.token_hex(16)}.{ext}"
    path = Path(current_app.config["UPLOAD_DIR"]) / stored
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return stored


def upload_path(stored: str) -> Path:
    base = Path(current_app.config["UPLOAD_DIR"]).resolve()
    p = (base / stored).resolve()
    if base not in p.parents:
        abort(404)
    return p


def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; script-src 'self'; frame-src https://www.youtube.com "
        "https://www.youtube-nocookie.com https://player.vimeo.com; form-action 'self'; base-uri 'self'",
    )
    if current_app.config.get("SESSION_COOKIE_SECURE"):
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp
