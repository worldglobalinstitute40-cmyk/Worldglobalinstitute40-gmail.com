"""Command-line tools: flask --app wsgi <command>."""
from __future__ import annotations

import getpass
import os
import secrets

import click

from .db import get_db
from .seed import seed_base, seed_demo
from .security import hash_password, password_ok
from .util import now_iso


def register(app):
    @app.cli.command("init-db")
    def init_db():
        """Apply migrations and load base data (courses, payment methods, settings)."""
        db = get_db()
        applied = db.migrate()
        seed_base(db)
        click.echo(f"Migrations applied: {applied or 'none (up to date)'}. Base data loaded.")

    @app.cli.command("create-superadmin")
    @click.option("--email", default=None, help="Defaults to SUPERADMIN_EMAIL")
    def create_superadmin(email):
        """Create or reset the Super Admin account. Password is prompted, never stored in code."""
        db = get_db()
        email = (email or app.config["SUPERADMIN_EMAIL"]).lower()
        pw = os.environ.get("SUPERADMIN_INITIAL_PASSWORD") or getpass.getpass("New Super Admin password: ")
        if not password_ok(pw):
            raise click.ClickException("Password must be 8+ characters with at least one letter and one number.")
        existing = db.one("SELECT * FROM users WHERE email = ?", (email,))
        if existing:
            db.update("users", existing["id"], {"password_hash": hash_password(pw), "role": "superadmin",
                                                "status": "active", "session_nonce": secrets.token_hex(8),
                                                "failed_logins": 0, "locked_until": None})
            click.echo(f"Super Admin {email} updated.")
        else:
            db.insert("users", {"email": email, "password_hash": hash_password(pw), "role": "superadmin",
                                "status": "active", "full_name": "Super Admin", "language": "en",
                                "timezone": "Asia/Karachi", "email_verified_at": now_iso(),
                                "session_nonce": secrets.token_hex(8), "created_at": now_iso()})
            click.echo(f"Super Admin {email} created.")
        db.commit()

    @app.cli.command("seed-demo")
    def seed_demo_cmd():
        """Create clearly-labelled sample accounts for local testing (do not run in production)."""
        info = seed_demo(get_db())
        click.echo("Demo accounts (sample data):")
        click.echo(f"  Teacher: {info['teacher']}")
        click.echo(f"  Student: {info['student']}")
        click.echo(f"  Password for both: {info['password']}")

    @app.cli.command("backup")
    def backup_cmd():
        """Write a JSON backup of every table to BACKUP_DIR."""
        from .services.backup import json_backup

        path = json_backup()
        click.echo(f"Backup written to {path}")
