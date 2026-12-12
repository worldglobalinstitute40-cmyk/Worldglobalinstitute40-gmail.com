"""Public website: homepage, courses, notices, demo booking, certificate verification."""
from __future__ import annotations

import re

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from ..db import get_db
from ..i18n import LANGS, t
from ..security import rate_limit
from ..services.notify import admin_alert, send_email
from ..util import TIMEZONES, local_to_utc_iso, log_activity, now_iso, utc_to_local

bp = Blueprint("public", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
PLATFORMS = {"zoom": "Zoom", "google_meet": "Google Meet", "whatsapp": "WhatsApp", "imo": "IMO"}


def published_courses():
    return get_db().all("SELECT * FROM courses WHERE is_published = 1 ORDER BY sort_order, id")


def public_notices(limit=None):
    sql = ("SELECT * FROM notices WHERE is_published = 1 AND audience = 'public' "
           "ORDER BY pinned DESC, created_at DESC")
    return get_db().all(sql + (f" LIMIT {int(limit)}" if limit else ""))


@bp.route("/")
def home():
    db = get_db()
    return render_template("public/home.html", courses=published_courses(), notices=public_notices(5),
                           testimonials=db.all("SELECT * FROM testimonials WHERE is_published = 1 "
                                               "AND consent_confirmed = 1 ORDER BY id DESC LIMIT 6"))


@bp.route("/lang/<code>")
def set_lang(code):
    if code in LANGS:
        session["lang"] = code
        if g.user:
            get_db().update("users", g.user["id"], {"language": code})
    nxt = request.args.get("next", "/")
    return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else "/")


@bp.route("/courses")
def courses():
    return render_template("public/courses.html", courses=published_courses())


@bp.route("/courses/<slug>")
def course_detail(slug):
    c = get_db().one("SELECT * FROM courses WHERE slug = ? AND is_published = 1", (slug,))
    if not c:
        abort(404)
    return render_template("public/course_detail.html", c=c)


@bp.route("/medical-billing")
def medical_billing():
    c = get_db().one("SELECT * FROM courses WHERE slug = 'us-medical-billing' AND is_published = 1")
    if not c:
        abort(404)
    return render_template("public/medical_billing.html", c=c)


@bp.route("/about")
def about():
    return render_template("public/about.html")


@bp.route("/contact")
def contact():
    return render_template("public/contact.html")


@bp.route("/notices")
def notices():
    return render_template("public/notices.html", notices=public_notices())


@bp.route("/library")
def library():
    items = get_db().all("SELECT * FROM library_items WHERE is_published = 1 AND access = 'public' ORDER BY created_at DESC")
    return render_template("public/library.html", items=items)


@bp.route("/demo", methods=["GET", "POST"])
@rate_limit("demo", 5, 3600)
def demo():
    db = get_db()
    errors, form = {}, request.form
    if request.method == "POST":
        name = form.get("name", "").strip()
        email = form.get("email", "").strip().lower()
        tz = form.get("timezone", "Asia/Karachi")
        platform = form.get("platform", "")
        when = form.get("preferred_at", "")
        if not name or len(name) > 120:
            errors["name"] = "Required"
        if not EMAIL_RE.match(email):
            errors["email"] = "Valid email required"
        if platform not in PLATFORMS:
            errors["platform"] = "Choose a platform"
        if tz not in TIMEZONES:
            errors["timezone"] = "Choose a time zone"
        try:
            when_utc = local_to_utc_iso(when, tz)
            if when_utc < now_iso():
                errors["preferred_at"] = "Choose a future time"
        except Exception:
            errors["preferred_at"] = "Choose a date and time"
        if form.get("website"):  # honeypot
            abort(400)
        if not errors:
            course_id = form.get("course_id", type=int)
            bid = db.insert("demo_bookings", {
                "name": name, "email": email, "whatsapp": form.get("whatsapp", "").strip()[:40],
                "country": form.get("country", "").strip()[:80], "timezone": tz,
                "course_id": course_id if course_id else None, "platform": platform, "preferred_at": when_utc,
                "message": form.get("message", "").strip()[:1000], "created_at": now_iso()})
            log_activity(db, "demo.requested", "demo_booking", bid, email)
            pk_time = utc_to_local(when_utc, "Asia/Karachi")
            admin_alert("New free demo class request",
                        [f"Name: {name}", f"Email: {email}", f"WhatsApp: {form.get('whatsapp', '')}",
                         f"Platform: {PLATFORMS[platform]}", f"Preferred: {pk_time} (Pakistan time)"],
                        current_app.config["SITE_URL"] + "/admin/demos")
            send_email(email, "We received your demo class request", f"Assalamu Alaikum {name},",
                       ["Thank you for requesting a free 15-minute demo class.",
                        f"Requested time: {utc_to_local(when_utc, tz)} ({tz})", f"Platform: {PLATFORMS[platform]}",
                        "This is a request, not a confirmation. We will confirm once a teacher is available."])
            flash(t("demo.thanks"), "success")
            return redirect(url_for("public.demo"))
        flash(t("msg.error"), "danger")
    return render_template("public/demo.html", courses=published_courses(), platforms=PLATFORMS,
                           timezones=TIMEZONES, errors=errors, form=form)


@bp.route("/verify", methods=["GET", "POST"])
@rate_limit("verify", 30, 600)
def verify():
    code = (request.values.get("code") or "").strip().upper()
    if code:
        return redirect(url_for("public.verify_code", code=code))
    return render_template("public/verify.html", cert=None, searched=False)


@bp.route("/verify/<code>")
def verify_code(code):
    code = code.strip().upper()[:40]
    cert = get_db().one("SELECT cert_code, status, student_name_snapshot, course_name_snapshot, issued_at "
                        "FROM certificates WHERE cert_code = ? AND status IN ('issued','revoked')", (code,))
    return render_template("public/verify.html", cert=cert, searched=True, code=code)


@bp.route("/verify-student/<student_code>")
def verify_student(student_code):
    """Target of the ID-card QR code: confirms the card is genuine without exposing private data."""
    row = get_db().one("SELECT s.student_code, u.full_name, u.status FROM students s JOIN users u ON u.id = s.user_id "
                       "WHERE s.student_code = ?", (student_code.upper()[:30],))
    return render_template("public/verify_student.html", row=row, code=student_code)
