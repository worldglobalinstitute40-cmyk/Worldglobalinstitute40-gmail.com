"""WORLD GLOBAL INSTITUTE & QURAN ACADEMY — application factory."""
from __future__ import annotations

import logging
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, g, render_template, request, send_file, session

from . import db as dbmod
from .i18n import LANGS, ORDER, current_lang, localized, t
from .security import (check_csrf, csrf_token, has_perm, load_current_user, security_headers, upload_path,
                       login_required)
from .util import get_setting, utc_to_local, wa_link

BASE = Path(__file__).resolve().parent.parent


def create_app(test_config: dict | None = None) -> Flask:
    load_dotenv(BASE / ".env")
    app = Flask(__name__, instance_path=str(BASE / "instance"))
    secret = os.environ.get("SECRET_KEY")
    debug = os.environ.get("FLASK_DEBUG") == "1"
    app.config.update(
        SECRET_KEY=secret,
        DATABASE_URL=os.environ.get("DATABASE_URL", f"sqlite:///{BASE / 'instance' / 'wgi.sqlite3'}"),
        UPLOAD_DIR=os.environ.get("UPLOAD_DIR", str(BASE / "instance" / "uploads")),
        BACKUP_DIR=os.environ.get("BACKUP_DIR", str(BASE / "instance" / "backups")),
        MAX_UPLOAD_MB=int(os.environ.get("MAX_UPLOAD_MB", "10")),
        MAX_CONTENT_LENGTH=int(os.environ.get("MAX_UPLOAD_MB", "10")) * 1024 * 1024 + 512 * 1024,
        SITE_URL=os.environ.get("SITE_URL", "http://localhost:5000").rstrip("/"),
        SUPERADMIN_EMAIL=os.environ.get("SUPERADMIN_EMAIL", "Worldglobalinstitute40@gmail.com").lower(),
        ADMIN_WHATSAPP=os.environ.get("ADMIN_WHATSAPP", "0334-0600315"),
        SMTP_HOST=os.environ.get("SMTP_HOST"),
        SMTP_PORT=os.environ.get("SMTP_PORT", "587"),
        SMTP_USER=os.environ.get("SMTP_USER"),
        SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
        MAIL_FROM=os.environ.get("MAIL_FROM"),
        WHATSAPP_TOKEN=os.environ.get("WHATSAPP_TOKEN"),
        WHATSAPP_PHONE_NUMBER_ID=os.environ.get("WHATSAPP_PHONE_NUMBER_ID"),
        WHATSAPP_TEMPLATE=os.environ.get("WHATSAPP_TEMPLATE", "admin_alert"),
        WHATSAPP_TEMPLATE_LANG=os.environ.get("WHATSAPP_TEMPLATE_LANG", "en"),
        WHATSAPP_API_VERSION=os.environ.get("WHATSAPP_API_VERSION", "v21.0"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0" if debug else "1") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=int(os.environ.get("SESSION_HOURS", "8"))),
        DEBUG=debug,
        DEV_SHOW_OTP=debug and os.environ.get("DEV_SHOW_OTP") == "1",
    )
    if test_config:
        app.config.update(test_config)
    if not app.config["SECRET_KEY"]:
        raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and set a long random SECRET_KEY.")

    logging.basicConfig(level=logging.INFO)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    dbmod.init_app(app)

    if os.environ.get("BEHIND_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    from .blueprints import admin, auth, public, student, teacher

    app.register_blueprint(public.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(student.bp)
    app.register_blueprint(teacher.bp)
    app.register_blueprint(admin.bp)

    @app.before_request
    def _before():
        if request.endpoint == "static":
            return
        load_current_user()
        g.default_lang = get_setting(dbmod.get_db(), "default_language", "en")
        check_csrf()

    app.after_request(security_headers)

    @app.context_processor
    def _ctx():
        db = dbmod.get_db()
        lang = current_lang()
        enabled = (get_setting(db, "enabled_languages", "en,ur,ps,ar") or "en").split(",")
        unread = 0
        if g.get("user"):
            unread = db.scalar("SELECT COUNT(*) AS n FROM user_notifications WHERE user_id = ? AND read_at IS NULL",
                               (g.user["id"],)) or 0
        return {
            "t": t, "L": localized, "lang": lang, "dir": LANGS[lang]["dir"], "LANGS": LANGS,
            "LANG_ORDER": [c for c in ORDER if c in enabled], "csrf_token": csrf_token,
            "current_user": g.get("user"), "has_perm": lambda p: has_perm(g.get("user"), p),
            "setting": lambda k, d=None: get_setting(db, k, d), "wa_link": wa_link,
            "contact_whatsapp": get_setting(db, "contact_whatsapp", "0334-0600315"),
            "contact_email": get_setting(db, "contact_email", "Worldglobalinstitute40@gmail.com"),
            "unread_count": unread, "now_year": __import__("datetime").date.today().year, "user_tz": (g.user["timezone"] if g.get("user") else "Asia/Karachi"),
        }

    @app.template_filter("localtime")
    def _localtime(iso, fmt="%a %d %b %Y, %I:%M %p"):
        tz = g.user["timezone"] if g.get("user") else "Asia/Karachi"
        return utc_to_local(iso, tz, fmt)

    @app.template_filter("datefmt")
    def _datefmt(iso):
        return (iso or "")[:10]

    @app.route("/media/<path:stored>")
    @login_required
    def media(stored):
        """Serve uploads only to authorised users (owner, staff, or enrolled for library)."""
        from .blueprints.common import can_access_file

        if not can_access_file(stored):
            abort(403)
        return send_file(upload_path(stored))

    @app.route("/public-media/<path:stored>")
    def public_media(stored):
        """Branding assets (logo, CEO photo) and public library files."""
        from .blueprints.common import is_public_file

        if not is_public_file(stored):
            abort(404)
        return send_file(upload_path(stored), max_age=3600)

    for code in (400, 403, 404, 413, 429, 500):
        app.register_error_handler(code, lambda e, code=code: (render_template(
            "error.html", code=code, description=getattr(e, "description", "")), code))

    from . import cli

    cli.register(app)
    if os.environ.get("AUTO_SETUP") == "1":
        _auto_setup(app)
    return app


def _auto_setup(app):
    """One-click hosting: apply migrations, load base data and create the Super Admin
    from SUPERADMIN_INITIAL_PASSWORD (only if no Super Admin exists yet)."""
    import secrets as _s

    from .security import hash_password, password_ok
    from .seed import seed_base
    from .util import now_iso

    with app.app_context():
        db = dbmod.get_db()
        db.migrate()
        seed_base(db)
        pw = os.environ.get("SUPERADMIN_INITIAL_PASSWORD", "")
        if pw and password_ok(pw) and not db.scalar("SELECT 1 FROM users WHERE role = 'superadmin'"):
            db.insert("users", {"email": app.config["SUPERADMIN_EMAIL"], "password_hash": hash_password(pw),
                                "role": "superadmin", "status": "active", "full_name": "Hafeez Ullah",
                                "language": "ur", "timezone": "Asia/Karachi", "email_verified_at": now_iso(),
                                "session_nonce": _s.token_hex(8), "created_at": now_iso()})
        db.commit()
