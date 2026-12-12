"""Registration (students & teachers), email verification, login with admin 2FA, password recovery."""
from __future__ import annotations

import re
import secrets

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from ..db import get_db
from ..i18n import LANGS, t
from ..security import (UploadError, check_otp, create_otp, hash_password, login_user, logout_user, password_ok,
                        rate_limit, rate_limited, save_upload, verify_password)
from ..services.notify import admin_alert, send_email
from ..util import TIMEZONES, get_setting, iso_in, log_activity, now_iso, parse_iso, utcnow

bp = Blueprint("auth", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
TEACH_LANGS = ["Urdu", "Pashto", "English", "Arabic"]


def _home_for(user) -> str:
    return {"student": "student.dashboard", "teacher": "teacher.dashboard"}.get(user["role"], "admin.dashboard")


def _send_verify_code(user):
    code = create_otp(user["id"], "verify_email")
    send_email(user["email"], "Your verification code", "Verify your email address",
               ["Use this code to verify your email for World Global Institute & Quran Academy.",
                "The code expires in 10 minutes. If you did not request this, ignore this email."], code=code)
    if current_app.config.get("DEBUG") and current_app.config.get("DEV_SHOW_OTP"):
        flash(f"[Development only] Code: {code}", "info")


def _common_user_fields(form, errors, role):
    email = form.get("email", "").strip().lower()
    data = {
        "email": email, "full_name": form.get("full_name", "").strip()[:120],
        "whatsapp": form.get("whatsapp", "").strip()[:40], "country": form.get("country", "").strip()[:80],
        "city": form.get("city", "").strip()[:80], "gender": form.get("gender") or None,
        "language": form.get("language") if form.get("language") in LANGS else "en",
        "timezone": form.get("timezone") if form.get("timezone") in TIMEZONES else "Asia/Karachi",
    }
    if not EMAIL_RE.match(email) or len(email) > 160:
        errors["email"] = "Enter a valid email address."
    elif get_db().scalar("SELECT 1 FROM users WHERE email = ?", (email,)):
        errors["email"] = t("msg.email_taken")
    if len(data["full_name"]) < 3:
        errors["full_name"] = "Enter your full name."
    if not re.match(r"^\+?[\d\s\-()]{7,20}$", data["whatsapp"]):
        errors["whatsapp"] = "Enter a valid WhatsApp number with country code."
    if not data["country"]:
        errors["country"] = "Required"
    if not data["city"]:
        errors["city"] = "Required"
    pw = form.get("password", "")
    if not password_ok(pw):
        errors["password"] = t("form.password_hint")
    elif pw != form.get("password2"):
        errors["password2"] = "Passwords do not match."
    if not form.get("consent"):
        errors["consent"] = "Required"
    data.update({"role": role, "status": "unverified", "password_hash": hash_password(pw) if not errors else "",
                 "session_nonce": secrets.token_hex(8), "created_at": now_iso()})
    return data


@bp.route("/admission", methods=["GET", "POST"])
@rate_limit("register", 8, 3600)
def register_student():
    db = get_db()
    courses = db.all("SELECT * FROM courses WHERE is_published = 1 ORDER BY sort_order")
    errors, form = {}, request.form
    if request.method == "POST":
        if form.get("website"):
            abort(400)
        data = _common_user_fields(form, errors, "student")
        course_id = form.get("course_id", type=int)
        if not course_id or not any(c["id"] == course_id for c in courses):
            errors["course_id"] = "Choose a course."
        if not form.get("education", "").strip():
            errors["education"] = "Required"
        photo = None
        if not errors:
            try:
                photo = save_upload(request.files.get("photo"), "image", "photos", max_mb=5)
            except UploadError as e:
                errors["photo"] = str(e)
        if not photo and "photo" not in errors:
            errors["photo"] = "A profile photo is required for your ID card."
        if not errors:
            uid = db.insert("users", {**data, "photo": photo})
            db.execute("INSERT INTO students (user_id, requested_course_id, education, date_of_birth, guardian_name, notes) "
                       "VALUES (?,?,?,?,?,?)", (uid, course_id, form.get("education", "").strip()[:500],
                                                form.get("date_of_birth") or None,
                                                form.get("guardian_name", "").strip()[:120] or None,
                                                form.get("notes", "").strip()[:1000]))
            log_activity(db, "student.registered", "user", uid, user_id=uid)
            user = db.one("SELECT * FROM users WHERE id = ?", (uid,))
            _send_verify_code(user)
            session["verify_uid"] = uid
            return redirect(url_for("auth.verify_email"))
        flash(t("msg.error"), "danger")
    return render_template("auth/register_student.html", courses=courses, errors=errors, form=form,
                           timezones=TIMEZONES, preselect=request.args.get("course", type=int))


@bp.route("/teach", methods=["GET", "POST"])
@rate_limit("register", 8, 3600)
def register_teacher():
    db = get_db()
    courses = db.all("SELECT * FROM courses WHERE is_published = 1 ORDER BY sort_order")
    errors, form = {}, request.form
    if request.method == "POST":
        if form.get("website"):
            abort(400)
        data = _common_user_fields(form, errors, "teacher")
        if data["gender"] not in ("male", "female"):
            errors["gender"] = "Required"
        can_teach = [c["title_en"] for c in courses if str(c["id"]) in form.getlist("courses")]
        langs = [lng for lng in TEACH_LANGS if lng in form.getlist("teaching_languages")]
        if not can_teach:
            errors["courses"] = "Select at least one course."
        if not langs:
            errors["teaching_languages"] = "Select at least one language."
        for f in ("qualifications", "experience"):
            if not form.get(f, "").strip():
                errors[f] = "Required"
        photo = cert = None
        if not errors:
            try:
                photo = save_upload(request.files.get("photo"), "image", "photos", max_mb=5)
                cert = save_upload(request.files.get("certificates"), "doc", "teacher-docs")
            except UploadError as e:
                errors["photo"] = str(e)
        if not photo and "photo" not in errors:
            errors["photo"] = "A profile photo is required."
        if not errors:
            uid = db.insert("users", {**data, "photo": photo})
            db.execute("INSERT INTO teachers (user_id, qualifications, islamic_qualifications, experience, "
                       "certificates_file, courses_can_teach, teaching_languages) VALUES (?,?,?,?,?,?,?)",
                       (uid, form["qualifications"].strip()[:1000], form.get("islamic_qualifications", "").strip()[:1000],
                        form["experience"].strip()[:1000], cert, ", ".join(can_teach), ", ".join(langs)))
            log_activity(db, "teacher.registered", "user", uid, user_id=uid)
            _send_verify_code(db.one("SELECT * FROM users WHERE id = ?", (uid,)))
            session["verify_uid"] = uid
            return redirect(url_for("auth.verify_email"))
        flash(t("msg.error"), "danger")
    return render_template("auth/register_teacher.html", courses=courses, errors=errors, form=form,
                           timezones=TIMEZONES, teach_langs=TEACH_LANGS)


@bp.route("/verify-email", methods=["GET", "POST"])
@rate_limit("otp", 20, 900)
def verify_email():
    db = get_db()
    uid = session.get("verify_uid")
    user = db.one("SELECT * FROM users WHERE id = ?", (uid,)) if uid else None
    if not user or user["status"] != "unverified":
        flash("Your verification session has ended. Log in to continue.", "info")
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        if request.form.get("action") == "resend":
            if rate_limited("otp-resend", 3, 900):
                abort(429)
            _send_verify_code(user)
            flash("A new code has been sent.", "info")
            return redirect(url_for("auth.verify_email"))
        ok, msg = check_otp(uid, "verify_email", request.form.get("code", ""))
        if ok:
            db.update("users", uid, {"status": "pending", "email_verified_at": now_iso()})
            log_activity(db, "email.verified", "user", uid, user_id=uid)
            role = "student admission" if user["role"] == "student" else "teacher registration"
            extra = []
            if user["role"] == "student":
                c = db.one("SELECT c.title_en FROM students s JOIN courses c ON c.id = s.requested_course_id "
                           "WHERE s.user_id = ?", (uid,))
                extra = [f"Course: {c['title_en'] if c else '—'}"]
            admin_alert(f"New {role} pending approval",
                        [f"Name: {user['full_name']}", f"Email: {user['email']}", f"WhatsApp: {user['whatsapp']}",
                         f"Country: {user['country']}", *extra],
                        current_app.config["SITE_URL"] + ("/admin/admissions" if user["role"] == "student" else "/admin/teachers?status=pending"))
            send_email(user["email"], "Application received", f"Dear {user['full_name']},",
                       ["Your email is verified and your application has been received.",
                        "The academy will review it and you will receive an email once it is approved."])
            session.pop("verify_uid", None)
            return render_template("auth/pending.html", user=user)
        flash(msg, "danger")
    return render_template("auth/verify_email.html", email=user["email"])


@bp.route("/login", methods=["GET", "POST"])
@rate_limit("login", 10, 900)
def login():
    if g.user:
        return redirect(url_for(_home_for(g.user)))
    db = get_db()
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = db.one("SELECT * FROM users WHERE email = ?", (email,))
        if user and user["locked_until"] and parse_iso(user["locked_until"]) > utcnow():
            flash("Too many failed attempts. Try again in 15 minutes or reset your password.", "danger")
            return render_template("auth/login.html", email=email)
        if not user or not verify_password(user["password_hash"], request.form.get("password", "")):
            if user:
                fails = user["failed_logins"] + 1
                db.update("users", user["id"], {"failed_logins": fails,
                                                "locked_until": iso_in(minutes=15) if fails >= 5 else None})
                log_activity(db, "login.failed", "user", user["id"], user_id=user["id"])
            db.commit()
            flash(t("auth.invalid"), "danger")
            return render_template("auth/login.html", email=email)
        db.update("users", user["id"], {"failed_logins": 0, "locked_until": None})
        if user["status"] == "unverified":
            session["verify_uid"] = user["id"]
            _send_verify_code(user)
            return redirect(url_for("auth.verify_email"))
        if user["status"] == "pending":
            flash(t("auth.pending"), "info")
            return render_template("auth/login.html", email=email)
        if user["status"] != "active":
            flash(t("auth.not_active"), "danger")
            return render_template("auth/login.html", email=email)
        if user["role"] in ("superadmin", "admin") and get_setting(db, "admin_2fa_required", "1") == "1":
            session.clear()
            session["2fa_uid"] = user["id"]
            session["2fa_next"] = request.args.get("next", "")
            code = create_otp(user["id"], "login_2fa", minutes=5)
            send_email(user["email"], "Your admin login code", "Admin login verification",
                       ["Enter this code to finish signing in to the admin portal. It expires in 5 minutes.",
                        "If this was not you, change your password immediately."], code=code)
            if current_app.config.get("DEBUG") and current_app.config.get("DEV_SHOW_OTP"):
                flash(f"[Development only] Code: {code}", "info")
            return redirect(url_for("auth.two_factor"))
        return _finish_login(user, request.args.get("next"))
    return render_template("auth/login.html", email="")


def _finish_login(user, nxt=None):
    db = get_db()
    login_user(user)
    db.update("users", user["id"], {"last_login_at": now_iso()})
    log_activity(db, "login.success", "user", user["id"], user_id=user["id"])
    flash(f"{t('auth.welcome')}, {user['full_name']}!", "success")
    if nxt and nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(url_for(_home_for(user)))


@bp.route("/login/verify", methods=["GET", "POST"])
@rate_limit("otp", 20, 900)
def two_factor():
    uid = session.get("2fa_uid")
    if not uid:
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        ok, msg = check_otp(uid, "login_2fa", request.form.get("code", ""))
        if ok:
            user = get_db().one("SELECT * FROM users WHERE id = ?", (uid,))
            nxt = session.get("2fa_next")
            return _finish_login(user, nxt)
        flash(msg, "danger")
    return render_template("auth/two_factor.html")


@bp.route("/logout", methods=["POST"])
def logout():
    if g.user:
        log_activity(get_db(), "logout", "user", g.user["id"])
    logout_user()
    return redirect(url_for("public.home"))


@bp.route("/forgot", methods=["GET", "POST"])
@rate_limit("forgot", 5, 3600)
def forgot():
    db = get_db()
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = db.one("SELECT * FROM users WHERE email = ? AND status IN ('active','pending')", (email,))
        if user:
            code = create_otp(user["id"], "reset_password", minutes=15)
            send_email(user["email"], "Password reset code", "Reset your password",
                       ["Use this code to reset your password. It expires in 15 minutes.",
                        "If you did not request a reset, you can ignore this email."], code=code)
            log_activity(db, "password.reset_requested", "user", user["id"], user_id=user["id"])
            if current_app.config.get("DEBUG") and current_app.config.get("DEV_SHOW_OTP"):
                flash(f"[Development only] Code: {code}", "info")
        session["reset_email"] = email
        flash(t("auth.reset_sent"), "info")
        return redirect(url_for("auth.reset"))
    return render_template("auth/forgot.html")


@bp.route("/reset", methods=["GET", "POST"])
@rate_limit("otp", 20, 900)
def reset():
    db = get_db()
    email = session.get("reset_email")
    if not email:
        return redirect(url_for("auth.forgot"))
    if request.method == "POST":
        pw = request.form.get("password", "")
        if not password_ok(pw) or pw != request.form.get("password2"):
            flash(t("form.password_hint"), "danger")
            return render_template("auth/reset.html", email=email)
        user = db.one("SELECT * FROM users WHERE email = ?", (email,))
        ok, msg = check_otp(user["id"], "reset_password", request.form.get("code", "")) if user else (False, "Incorrect code.")
        if ok:
            db.update("users", user["id"], {"password_hash": hash_password(pw), "session_nonce": secrets.token_hex(8),
                                            "failed_logins": 0, "locked_until": None})
            log_activity(db, "password.reset", "user", user["id"], user_id=user["id"])
            send_email(user["email"], "Your password was changed", "Password changed",
                       ["Your password was just changed. If this was not you, contact the academy immediately."])
            session.pop("reset_email", None)
            flash("Password updated. Please log in.", "success")
            return redirect(url_for("auth.login"))
        flash(msg, "danger")
    return render_template("auth/reset.html", email=email)


@bp.route("/account/password", methods=["POST"])
def change_password():
    if not g.user:
        abort(403)
    db = get_db()
    if not verify_password(g.user["password_hash"], request.form.get("current", "")):
        flash("Current password is incorrect.", "danger")
    elif not password_ok(request.form.get("password", "")) or request.form["password"] != request.form.get("password2"):
        flash(t("form.password_hint"), "danger")
    else:
        nonce = secrets.token_hex(8)
        db.update("users", g.user["id"], {"password_hash": hash_password(request.form["password"]), "session_nonce": nonce})
        session["nonce"] = nonce
        log_activity(db, "password.changed", "user", g.user["id"])
        flash("Password changed. Other devices have been signed out.", "success")
    return redirect(request.referrer or "/")
