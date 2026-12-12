"""Super Admin Portal. Every route requires an admin role plus the relevant permission."""
from __future__ import annotations

import json
import secrets
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, send_file,
                   url_for)

from ..db import get_db
from ..i18n import LANGS
from ..security import (ADMIN_PERMISSIONS, UploadError, create_otp, hash_password, has_perm, perm_required,
                        role_required, save_upload, upload_path)
from ..services import backup as backup_svc
from ..services.notify import email_configured, send_email, send_whatsapp, whatsapp_configured
from ..services.pdfs import id_card_pdf
from ..services.workflows import (WorkflowError, add_question, approve_certificate, approve_student, approve_teacher,
                                  issue_certificate, reject_user)
from ..util import (TIMEZONES, Page, get_setting, local_to_utc_iso, log_activity, notify_user, now_iso, parse_iso,
                    set_setting, utc_to_input, utc_to_local, utcnow)
from .common import export_response

bp = Blueprint("admin", __name__, url_prefix="/admin")
PLATFORMS = {"zoom": "Zoom", "google_meet": "Google Meet", "whatsapp": "WhatsApp", "imo": "IMO"}


@bp.before_request
@role_required("superadmin", "admin")
def _guard():
    pass


def _tz():
    return g.user["timezone"] or "Asia/Karachi"


def _back(default):
    ref = request.form.get("next") or request.referrer
    return redirect(ref if ref and "/admin" in ref else url_for(default))


def _like(v):
    return f"%{(v or '').strip().lower()}%"


def listing(title, base_sql, params, headers, row_fn, filters=(), export=None, new_url=None, intro=None, order="", per_page=25):
    """Generic searchable/filterable/paginated list with Excel & PDF export."""
    db = get_db()
    fmt = request.args.get("export")
    if fmt in ("xlsx", "pdf") and export:
        rows = db.all(base_sql + order, params)
        return export_response(fmt, title, export[0], [export[1](r) for r in rows])
    page = Page(db, base_sql + order, params, per_page=per_page)
    return render_template("admin/table.html", title=title, headers=headers, rows=[row_fn(r) for r in page.items],
                           page=page, filters=filters, can_export=bool(export), new_url=new_url, intro=intro)


def badge(s):
    return {"badge": s}


def link(text, url):
    return {"link": url, "text": text}


# ================================================================ dashboard
@bp.route("/")
def dashboard():
    db = get_db()
    n = lambda sql, p=(): db.scalar(sql, p) or 0  # noqa: E731
    stats = {
        "students": n("SELECT COUNT(*) AS n FROM users WHERE role = 'student' AND status = 'active'"),
        "teachers": n("SELECT COUNT(*) AS n FROM users WHERE role = 'teacher' AND status = 'active'"),
        "pending_students": n("SELECT COUNT(*) AS n FROM users WHERE role = 'student' AND status = 'pending'"),
        "pending_teachers": n("SELECT COUNT(*) AS n FROM users WHERE role = 'teacher' AND status = 'pending'"),
        "demos": n("SELECT COUNT(*) AS n FROM demo_bookings WHERE status = 'requested'"),
        "receipts": n("SELECT COUNT(*) AS n FROM fee_records WHERE status = 'submitted'"),
        "certs": n("SELECT COUNT(*) AS n FROM certificates WHERE status IN ('requested','approved')"),
        "exams": n("SELECT COUNT(*) AS n FROM exams WHERE status = 'submitted'"),
        "tickets": n("SELECT COUNT(*) AS n FROM tickets WHERE status IN ('open','in_progress')"),
        "courses": n("SELECT COUNT(*) AS n FROM courses WHERE is_published = 1"),
        "classes_today": n("SELECT COUNT(*) AS n FROM classes WHERE status = 'scheduled' AND (repeat_weekly = 1 OR "
                           "substr(starts_at, 1, 10) = ?)", (now_iso()[:10],)),
        "collected": n("SELECT SUM(amount) AS n FROM fee_records WHERE status = 'verified' AND substr(verified_at,1,7) = ?",
                       (now_iso()[:7],)),
    }
    recent = db.all("SELECT a.*, u.full_name FROM activity_log a LEFT JOIN users u ON u.id = a.user_id "
                    "ORDER BY a.id DESC LIMIT 12")
    integrations = {"email": email_configured(), "whatsapp": whatsapp_configured()}
    return render_template("admin/dashboard.html", stats=stats, recent=recent, integrations=integrations)


# ================================================================ admissions & students
@bp.route("/admissions")
@perm_required("admissions")
def admissions():
    db = get_db()
    tab = request.args.get("tab", "pending")
    status = {"pending": "pending", "unverified": "unverified", "rejected": "rejected"}.get(tab, "pending")
    rows = db.all("SELECT u.*, s.education, s.requested_course_id, s.guardian_name, s.date_of_birth, s.notes, "
                  "c.title_en AS course FROM users u JOIN students s ON s.user_id = u.id "
                  "LEFT JOIN courses c ON c.id = s.requested_course_id WHERE u.status = ? ORDER BY u.created_at", (status,))
    courses = db.all("SELECT id, title_en FROM courses ORDER BY sort_order")
    return render_template("admin/admissions.html", rows=rows, tab=tab, courses=courses)


@bp.route("/admissions/<int:uid>", methods=["POST"])
@perm_required("admissions")
def admission_action(uid):
    db = get_db()
    try:
        if request.form.get("action") == "approve":
            code = approve_student(db, uid, request.form.get("course_id", type=int))
            flash(f"Approved. Student ID {code}. Welcome email queued.", "success")
        else:
            reject_user(db, uid, request.form.get("reason", ""))
            flash("Application rejected and applicant notified.", "info")
    except WorkflowError as e:
        flash(str(e), "danger")
    return redirect(url_for(".admissions"))


@bp.route("/students")
@perm_required("students")
def students():
    db = get_db()
    q, status, course, country = (request.args.get(k, "") for k in ("q", "status", "course", "country"))
    sql = "SELECT u.*, s.student_code FROM users u JOIN students s ON s.user_id = u.id WHERE 1=1"
    params = []
    if q:
        sql += " AND (LOWER(u.full_name) LIKE ? OR LOWER(u.email) LIKE ? OR LOWER(s.student_code) LIKE ? OR u.whatsapp LIKE ?)"
        params += [_like(q)] * 4
    if status:
        sql += " AND u.status = ?"
        params.append(status)
    if course:
        sql += " AND u.id IN (SELECT student_id FROM enrollments WHERE course_id = ?)"
        params.append(int(course))
    if country:
        sql += " AND LOWER(u.country) LIKE ?"
        params.append(_like(country))
    courses = db.all("SELECT id, title_en FROM courses ORDER BY sort_order")
    filters = [{"name": "q", "label": "Search name, email, ID, phone", "type": "search"},
               {"name": "status", "label": "Status", "options": [("", "All statuses")] + [(s, s.title()) for s in
                                                                                         ("active", "pending", "unverified", "suspended", "rejected")]},
               {"name": "course", "label": "Course", "options": [("", "All courses")] + [(str(c["id"]), c["title_en"]) for c in courses]},
               {"name": "country", "label": "Country", "type": "text"}]
    return listing(
        "Students", sql, params, ["Student ID", "Name", "Email", "WhatsApp", "Country", "Status", "Joined"],
        lambda r: {"cells": [r["student_code"] or "—", link(r["full_name"], url_for(".student_detail", uid=r["id"])),
                             r["email"], r["whatsapp"], r["country"], badge(r["status"]), r["created_at"][:10]]},
        filters, export=(["Student ID", "Name", "Email", "WhatsApp", "Country", "City", "Status", "Language", "Joined"],
                         lambda r: [r["student_code"], r["full_name"], r["email"], r["whatsapp"], r["country"], r["city"],
                                    r["status"], r["language"], r["created_at"][:10]]),
        order=" ORDER BY u.created_at DESC")


@bp.route("/students/<int:uid>", methods=["GET", "POST"])
@perm_required("students")
def student_detail(uid):
    db = get_db()
    u = db.one("SELECT u.*, s.* FROM users u JOIN students s ON s.user_id = u.id WHERE u.id = ?", (uid,))
    if not u:
        abort(404)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "status" and request.form.get("status") in ("active", "suspended"):
            if request.form["status"] == "active" and not u["student_code"]:
                flash("Approve the admission first (Admissions page).", "warning")
            else:
                db.update("users", uid, {"status": request.form["status"], "session_nonce": secrets.token_hex(8)})
                log_activity(db, f"student.{request.form['status']}", "user", uid)
                flash("Status updated.", "success")
        elif action == "enroll":
            cid = request.form.get("course_id", type=int)
            if cid and not db.scalar("SELECT 1 FROM enrollments WHERE student_id = ? AND course_id = ?", (uid, cid)):
                db.insert("enrollments", {"student_id": uid, "course_id": cid,
                                          "teacher_id": request.form.get("teacher_id", type=int) or None,
                                          "enrolled_at": now_iso()})
                log_activity(db, "enrollment.created", "user", uid, str(cid))
                notify_user(db, uid, "You have been enrolled in a new course", "", "/student/courses")
                flash("Enrolled.", "success")
        elif action == "enrollment":
            eid = request.form.get("enrollment_id", type=int)
            enr = db.one("SELECT * FROM enrollments WHERE id = ? AND student_id = ?", (eid, uid))
            if enr:
                st = request.form.get("status")
                data = {"teacher_id": request.form.get("teacher_id", type=int) or None}
                if st in ("active", "withdrawn"):
                    data["status"] = st
                db.update("enrollments", eid, data)
                log_activity(db, "enrollment.updated", "enrollment", eid, json.dumps(data))
                flash("Enrollment updated.", "success")
        elif action == "reset_password":
            code = create_otp(uid, "reset_password", minutes=60)
            send_email(u["email"], "Password reset code", "Reset your password",
                       ["The academy has issued you a password reset code. Go to the login page, choose "
                        "'Forgot password?', enter your email and then this code. It is valid for 60 minutes."], code=code)
            log_activity(db, "password.reset_issued_by_admin", "user", uid)
            flash("Reset code emailed to the student.", "success")
        return redirect(url_for(".student_detail", uid=uid))
    enrollments = db.all("SELECT e.*, c.title_en, t.full_name AS teacher FROM enrollments e JOIN courses c ON c.id = e.course_id "
                         "LEFT JOIN users t ON t.id = e.teacher_id WHERE e.student_id = ?", (uid,))
    return render_template(
        "admin/student_detail.html", u=u, enrollments=enrollments,
        courses=db.all("SELECT id, title_en FROM courses ORDER BY sort_order"),
        teachers=db.all("SELECT id, full_name FROM users WHERE role = 'teacher' AND status = 'active' ORDER BY full_name"),
        fees=db.all("SELECT * FROM fee_records WHERE student_id = ? ORDER BY period DESC", (uid,)),
        attempts=db.all("SELECT a.*, e.title FROM attempts a JOIN exams e ON e.id = a.exam_id WHERE a.student_id = ? "
                        "ORDER BY a.id DESC", (uid,)),
        certs=db.all("SELECT * FROM certificates WHERE student_id = ?", (uid,)))


@bp.route("/students/<int:uid>/id-card.pdf")
@perm_required("students")
def student_id_card(uid):
    db = get_db()
    u = db.one("SELECT u.*, s.student_code, s.admitted_at FROM users u JOIN students s ON s.user_id = u.id WHERE u.id = ?", (uid,))
    if not u or not u["student_code"]:
        abort(404)
    titles = [r["title_en"] for r in db.all("SELECT c.title_en FROM enrollments e JOIN courses c ON c.id = e.course_id "
                                            "WHERE e.student_id = ?", (uid,))]
    years = int(get_setting(db, "id_card_validity_years", "1"))
    adm = parse_iso(u["admitted_at"]) or utcnow()
    logo = get_setting(db, "logo_file", "")
    pdf = id_card_pdf(full_name=u["full_name"], student_code=u["student_code"], course=" / ".join(titles) or "—",
                      photo_path=upload_path(u["photo"]) if u["photo"] else None,
                      verify_url=f"{current_app.config['SITE_URL']}/verify-student/{u['student_code']}",
                      valid_text=f"{adm:%b %Y} – {adm.replace(year=adm.year + years):%b %Y}",
                      logo_path=upload_path(logo) if logo else None)
    log_activity(db, "idcard.generated", "user", uid)
    return Response(pdf, mimetype="application/pdf", headers={"Content-Disposition": f"inline; filename=ID-{u['student_code']}.pdf"})


@bp.route("/id-cards")
@perm_required("students")
def id_cards():
    q = request.args.get("q", "")
    sql = ("SELECT u.id, u.full_name, u.photo, s.student_code, s.admitted_at FROM users u JOIN students s ON s.user_id = u.id "
           "WHERE s.student_code IS NOT NULL")
    params = []
    if q:
        sql += " AND (LOWER(u.full_name) LIKE ? OR LOWER(s.student_code) LIKE ?)"
        params = [_like(q)] * 2
    return listing("Student ID Cards", sql, params, ["Student ID", "Name", "Photo", "Admitted", "Card"],
                   lambda r: {"cells": [r["student_code"], r["full_name"], "Yes" if r["photo"] else "Missing",
                                        (r["admitted_at"] or "")[:10],
                                        link("Download PDF", url_for(".student_id_card", uid=r["id"]))]},
                   [{"name": "q", "label": "Search", "type": "search"}],
                   intro="ID cards are created automatically when an admission is approved. Download or print any card here.",
                   order=" ORDER BY s.student_code")


# ================================================================ teachers
@bp.route("/teachers")
@perm_required("teachers")
def teachers():
    q, status = request.args.get("q", ""), request.args.get("status", "")
    sql = ("SELECT u.*, t.teacher_code, t.courses_can_teach, t.teaching_languages FROM users u "
           "JOIN teachers t ON t.user_id = u.id WHERE 1=1")
    params = []
    if q:
        sql += " AND (LOWER(u.full_name) LIKE ? OR LOWER(u.email) LIKE ?)"
        params += [_like(q)] * 2
    if status:
        sql += " AND u.status = ?"
        params.append(status)
    return listing(
        "Teachers", sql, params, ["Teacher ID", "Name", "Gender", "Courses", "Languages", "Status"],
        lambda r: {"cells": [r["teacher_code"] or "—", link(r["full_name"], url_for(".teacher_detail", uid=r["id"])),
                             (r["gender"] or "").title(), r["courses_can_teach"], r["teaching_languages"], badge(r["status"])]},
        [{"name": "q", "label": "Search", "type": "search"},
         {"name": "status", "label": "Status", "options": [("", "All"), ("pending", "Pending approval"), ("active", "Active"),
                                                           ("unverified", "Email not verified"), ("suspended", "Suspended"),
                                                           ("rejected", "Rejected")]}],
        export=(["Teacher ID", "Name", "Email", "WhatsApp", "Gender", "Courses", "Languages", "Status"],
                lambda r: [r["teacher_code"], r["full_name"], r["email"], r["whatsapp"], r["gender"], r["courses_can_teach"],
                           r["teaching_languages"], r["status"]]),
        order=" ORDER BY CASE WHEN u.status = 'pending' THEN 0 ELSE 1 END, u.created_at DESC")


@bp.route("/teachers/<int:uid>", methods=["GET", "POST"])
@perm_required("teachers")
def teacher_detail(uid):
    db = get_db()
    u = db.one("SELECT u.*, t.* FROM users u JOIN teachers t ON t.user_id = u.id WHERE u.id = ?", (uid,))
    if not u:
        abort(404)
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "approve":
                flash(f"Approved. Teacher ID {approve_teacher(db, uid)}.", "success")
            elif action == "reject":
                reject_user(db, uid, request.form.get("reason", ""))
                flash("Rejected.", "info")
            elif action in ("suspend", "activate") and u["teacher_code"]:
                db.update("users", uid, {"status": "suspended" if action == "suspend" else "active",
                                         "session_nonce": secrets.token_hex(8)})
                log_activity(db, f"teacher.{action}", "user", uid)
                flash("Updated.", "success")
        except WorkflowError as e:
            flash(str(e), "danger")
        return redirect(url_for(".teacher_detail", uid=uid))
    classes = db.all("SELECT cl.*, c.title_en FROM classes cl JOIN courses c ON c.id = cl.course_id WHERE cl.teacher_id = ?", (uid,))
    students = db.all("SELECT u.full_name, c.title_en FROM enrollments e JOIN users u ON u.id = e.student_id "
                      "JOIN courses c ON c.id = e.course_id WHERE e.teacher_id = ?", (uid,))
    return render_template("admin/teacher_detail.html", u=u, classes=classes, students=students)


# ================================================================ courses
COURSE_FIELDS = ["slug", "category", "icon", "duration", "level", "fee_currency",
                 *[f"{f}_{l}" for f in ("title", "summary", "desc") for l in ("en", "ur", "ps", "ar")]]


@bp.route("/courses")
@perm_required("courses")
def courses():
    rows = get_db().all("SELECT c.*, (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = c.id) AS n FROM courses c "
                        "ORDER BY sort_order")
    return render_template("admin/courses.html", rows=rows)


@bp.route("/courses/new", methods=["GET", "POST"])
@bp.route("/courses/<int:cid>", methods=["GET", "POST"])
@perm_required("courses")
def course_edit(cid=None):
    db = get_db()
    c = db.one("SELECT * FROM courses WHERE id = ?", (cid,)) if cid else None
    if cid and not c:
        abort(404)
    if request.method == "POST":
        if request.form.get("action") == "delete" and c:
            if db.scalar("SELECT 1 FROM enrollments WHERE course_id = ?", (cid,)) or \
               db.scalar("SELECT 1 FROM classes WHERE course_id = ?", (cid,)):
                flash("This course has enrollments or classes; unpublish it instead of deleting.", "warning")
                return redirect(url_for(".course_edit", cid=cid))
            db.execute("DELETE FROM courses WHERE id = ?", (cid,))
            log_activity(db, "course.deleted", "course", cid, c["title_en"])
            flash("Course deleted.", "info")
            return redirect(url_for(".courses"))
        data = {k: (request.form.get(k) or "").strip() or None for k in COURSE_FIELDS}
        data["slug"] = "".join(ch if ch.isalnum() else "-" for ch in (data["slug"] or data["title_en"] or "").lower()).strip("-")
        data["fee_amount"] = request.form.get("fee_amount", type=int)
        data["fee_public"] = 1 if request.form.get("fee_public") else 0
        data["is_published"] = 1 if request.form.get("is_published") else 0
        data["sort_order"] = request.form.get("sort_order", type=int) or 0
        if not data["title_en"] or not data["slug"]:
            flash("English title is required.", "danger")
            return render_template("admin/course_edit.html", c={**(c or {}), **data})
        if db.scalar("SELECT 1 FROM courses WHERE slug = ? AND id != ?", (data["slug"], cid or 0)):
            flash("Another course already uses this URL slug.", "danger")
            return render_template("admin/course_edit.html", c={**(c or {}), **data})
        if c:
            db.update("courses", cid, data)
            log_activity(db, "course.updated", "course", cid)
        else:
            cid = db.insert("courses", {**data, "created_at": now_iso()})
            log_activity(db, "course.created", "course", cid)
        flash("Course saved.", "success")
        return redirect(url_for(".courses"))
    return render_template("admin/course_edit.html", c=c or {"is_published": 1, "fee_currency": "PKR", "category": "quran"})


# ================================================================ classes
@bp.route("/classes")
@perm_required("classes")
def classes():
    db = get_db()
    status, course, teacher = (request.args.get(k, "") for k in ("status", "course", "teacher"))
    sql = ("SELECT cl.*, c.title_en AS course, u.full_name AS teacher, (SELECT COUNT(*) FROM class_students cs "
           "WHERE cs.class_id = cl.id) AS n FROM classes cl JOIN courses c ON c.id = cl.course_id "
           "LEFT JOIN users u ON u.id = cl.teacher_id WHERE 1=1")
    params = []
    for col, val in (("cl.status", status), ("cl.course_id", course), ("cl.teacher_id", teacher)):
        if val:
            sql += f" AND {col} = ?"
            params.append(val)
    tz = _tz()
    return listing(
        "Class Schedules", sql, params, ["Class", "Course", "Teacher", "Starts (your time)", "Repeats", "Platform", "Students", "Status"],
        lambda r: {"cells": [link(r["title"], url_for(".class_edit", cid=r["id"])), r["course"], r["teacher"] or "Unassigned",
                             utc_to_local(r["starts_at"], tz), "Weekly" if r["repeat_weekly"] else "Once",
                             PLATFORMS[r["platform"]], r["n"], badge(r["status"])]},
        [{"name": "status", "label": "Status", "options": [("", "All"), ("scheduled", "Scheduled"), ("cancelled", "Cancelled"),
                                                           ("completed", "Completed")]},
         {"name": "course", "label": "Course", "options": [("", "All courses")] + [(str(c["id"]), c["title_en"]) for c in
                                                                                  db.all("SELECT id, title_en FROM courses ORDER BY sort_order")]},
         {"name": "teacher", "label": "Teacher", "options": [("", "All teachers")] + [(str(t["id"]), t["full_name"]) for t in
                                                                                     db.all("SELECT id, full_name FROM users WHERE role = 'teacher' AND status = 'active'")]}],
        export=(["Class", "Course", "Teacher", "Starts (UTC)", "Duration", "Repeats", "Platform", "Link", "Status"],
                lambda r: [r["title"], r["course"], r["teacher"], r["starts_at"], r["duration_min"],
                           "Weekly" if r["repeat_weekly"] else "Once", PLATFORMS[r["platform"]], r["meeting_link"], r["status"]]),
        new_url=url_for(".class_edit"), intro=f"Times shown in your time zone ({tz}). Students see them in their own time zone.",
        order=" ORDER BY cl.starts_at DESC")


@bp.route("/classes/new", methods=["GET", "POST"])
@bp.route("/classes/<int:cid>", methods=["GET", "POST"])
@perm_required("classes")
def class_edit(cid=None):
    db = get_db()
    cl = db.one("SELECT * FROM classes WHERE id = ?", (cid,)) if cid else None
    if cid and not cl:
        abort(404)
    tz = _tz()
    if request.method == "POST":
        f = request.form
        course_id = f.get("course_id", type=int)
        platform = f.get("platform")
        link_ = (f.get("meeting_link") or "").strip()[:500]
        errors = []
        if not db.scalar("SELECT 1 FROM courses WHERE id = ?", (course_id,)):
            errors.append("Choose a course.")
        if platform not in PLATFORMS:
            errors.append("Choose a platform.")
        if link_ and not (link_.startswith("https://") or platform in ("whatsapp", "imo")):
            errors.append("Meeting link must start with https://")
        try:
            starts = local_to_utc_iso(f.get("starts_at", ""), tz)
        except Exception:
            errors.append("Choose a start date and time.")
        if errors:
            for e in errors:
                flash(e, "danger")
            return redirect(request.url)
        data = {"course_id": course_id, "teacher_id": f.get("teacher_id", type=int) or None,
                "title": (f.get("title") or "").strip()[:200] or "Live class", "platform": platform, "meeting_link": link_,
                "starts_at": starts, "duration_min": max(5, min(300, f.get("duration_min", type=int) or 30)),
                "repeat_weekly": 1 if f.get("repeat_weekly") else 0,
                "status": f.get("status") if f.get("status") in ("scheduled", "cancelled", "completed") else "scheduled",
                "notes": (f.get("notes") or "")[:1000]}
        student_ids = [int(s) for s in f.getlist("students") if s.isdigit()]
        changed = None
        if cl:
            db.update("classes", cid, data)
            changed = "cancelled" if data["status"] == "cancelled" and cl["status"] != "cancelled" else "updated"
            log_activity(db, f"class.{changed}", "class", cid)
        else:
            cid = db.insert("classes", {**data, "created_by": g.user["id"], "created_at": now_iso()})
            changed = "scheduled"
            log_activity(db, "class.created", "class", cid)
        db.execute("DELETE FROM class_students WHERE class_id = ?", (cid,))
        for sid in student_ids:
            db.execute("INSERT INTO class_students (class_id, student_id) VALUES (?, ?)", (cid, sid))
            # keep enrollment's teacher in sync with the class assignment
            if data["teacher_id"]:
                db.execute("UPDATE enrollments SET teacher_id = ? WHERE student_id = ? AND course_id = ? AND teacher_id IS NULL",
                           (data["teacher_id"], sid, course_id))
        recipients = student_ids + ([data["teacher_id"]] if data["teacher_id"] else [])
        for uid in recipients:
            notify_user(db, uid, f"Class {changed}: {data['title']}", "", "/student/timetable")
        if f.get("email_participants"):
            for u in db.all(f"SELECT email, full_name, timezone FROM users WHERE id IN ({','.join('?' * len(recipients or [0]))})",
                            recipients or [0]):
                send_email(u["email"], f"Class {changed}: {data['title']}", f"Dear {u['full_name']},",
                           [f"Class: {data['title']}", f"Status: {data['status']}",
                            f"Time: {utc_to_local(data['starts_at'], u['timezone'])} ({u['timezone']})"
                            + (" — repeats weekly" if data["repeat_weekly"] else ""),
                            f"Platform: {PLATFORMS[platform]}", "The joining link is in your portal."])
        flash("Class saved.", "success")
        return redirect(url_for(".classes"))
    selected = {r["student_id"] for r in db.all("SELECT student_id FROM class_students WHERE class_id = ?", (cid,))} if cid else set()
    students = db.all(
        "SELECT u.id, u.full_name, u.timezone, s.student_code FROM users u JOIN students s ON s.user_id = u.id "
        "WHERE u.status = 'active' ORDER BY u.full_name")
    enrolled = {}
    for r in db.all("SELECT student_id, course_id FROM enrollments WHERE status = 'active'"):
        enrolled.setdefault(r["student_id"], []).append(r["course_id"])
    return render_template(
        "admin/class_edit.html", cl=cl, tz=tz, starts_local=utc_to_input(cl["starts_at"], tz) if cl else "",
        courses=db.all("SELECT id, title_en FROM courses ORDER BY sort_order"), platforms=PLATFORMS,
        teachers=db.all("SELECT id, full_name FROM users WHERE role = 'teacher' AND status = 'active' ORDER BY full_name"),
        students=students, selected=selected, enrolled=enrolled)


# ================================================================ demo bookings
@bp.route("/demos")
@perm_required("demos")
def demos():
    status = request.args.get("status", "")
    sql = "SELECT d.*, c.title_en AS course FROM demo_bookings d LEFT JOIN courses c ON c.id = d.course_id WHERE 1=1"
    params = []
    if status:
        sql += " AND d.status = ?"
        params.append(status)
    tz = _tz()
    return listing(
        "Free Demo Bookings", sql, params, ["Name", "Course", "Platform", "Requested (your time)", "Their time zone", "Status"],
        lambda r: {"cells": [link(r["name"], url_for(".demo_detail", did=r["id"])), r["course"] or "—", PLATFORMS.get(r["platform"]),
                             utc_to_local(r["preferred_at"], tz), r["timezone"], badge(r["status"])]},
        [{"name": "status", "label": "Status", "options": [("", "All"), ("requested", "Requested"), ("confirmed", "Confirmed"),
                                                           ("declined", "Declined"), ("completed", "Completed")]}],
        export=(["Name", "Email", "WhatsApp", "Country", "Course", "Platform", "Requested UTC", "Status"],
                lambda r: [r["name"], r["email"], r["whatsapp"], r["country"], r["course"], r["platform"], r["preferred_at"], r["status"]]),
        order=" ORDER BY CASE WHEN d.status = 'requested' THEN 0 ELSE 1 END, d.preferred_at")


@bp.route("/demos/<int:did>", methods=["GET", "POST"])
@perm_required("demos")
def demo_detail(did):
    db = get_db()
    d = db.one("SELECT d.*, c.title_en AS course FROM demo_bookings d LEFT JOIN courses c ON c.id = d.course_id WHERE d.id = ?", (did,))
    if not d:
        abort(404)
    tz = _tz()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "confirm":
            try:
                when = local_to_utc_iso(request.form.get("confirmed_at", ""), tz)
            except Exception:
                flash("Choose the confirmed time.", "danger")
                return redirect(request.url)
            teacher_id = request.form.get("teacher_id", type=int)
            if not teacher_id:
                flash("Assign an available teacher before confirming.", "danger")
                return redirect(request.url)
            link_ = (request.form.get("meeting_link") or "").strip()[:500]
            db.update("demo_bookings", did, {"status": "confirmed", "teacher_id": teacher_id, "confirmed_at": when,
                                             "meeting_link": link_, "admin_note": request.form.get("admin_note", "")[:1000]})
            local = utc_to_local(when, d["timezone"])
            send_email(d["email"], "Your free demo class is confirmed", f"Assalamu Alaikum {d['name']},",
                       ["Your free 15-minute demo class is confirmed.", f"Time: {local} ({d['timezone']})",
                        f"Platform: {PLATFORMS[d['platform']]}", *( [f"Link: {link_}"] if link_ else []),
                        "Please be ready a few minutes early."])
            if d["whatsapp"]:
                send_whatsapp(d["whatsapp"], f"Your free demo class is confirmed for {local} ({d['timezone']}) on "
                                             f"{PLATFORMS[d['platform']]}. {link_}")
            t = db.one("SELECT * FROM users WHERE id = ?", (teacher_id,))
            if t:
                notify_user(db, teacher_id, "Demo class assigned", f"{d['name']} — {utc_to_local(when, t['timezone'])}")
            log_activity(db, "demo.confirmed", "demo_booking", did)
            flash("Demo confirmed and requester notified.", "success")
        elif action in ("declined", "completed"):
            db.update("demo_bookings", did, {"status": action, "admin_note": request.form.get("admin_note", "")[:1000]})
            if action == "declined":
                send_email(d["email"], "About your demo class request", f"Dear {d['name']},",
                           ["Unfortunately we could not schedule a teacher at your requested time.",
                            "Please book another time or contact us on WhatsApp 0334-0600315."])
            log_activity(db, f"demo.{action}", "demo_booking", did)
            flash("Updated.", "success")
        return redirect(url_for(".demo_detail", did=did))
    return render_template("admin/demo_detail.html", d=d, tz=tz, platforms=PLATFORMS,
                           requested_local=utc_to_local(d["preferred_at"], tz),
                           requested_input=utc_to_input(d["confirmed_at"] or d["preferred_at"], tz),
                           teachers=db.all("SELECT id, full_name FROM users WHERE role = 'teacher' AND status = 'active'"))


# ================================================================ fees & payments
@bp.route("/fees", methods=["GET", "POST"])
@perm_required("fees")
def fees():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "create":
            period = request.form.get("period", "")[:7]
            amount = request.form.get("amount", type=int)
            currency = (request.form.get("currency") or "PKR")[:5]
            course_id = request.form.get("course_id", type=int)
            if not period or not amount or amount <= 0:
                flash("Enter a month and a positive amount.", "danger")
                return redirect(url_for(".fees"))
            if request.form.get("student_id"):
                targets = [request.form.get("student_id", type=int)]
            else:
                targets = [r["student_id"] for r in db.all("SELECT student_id FROM enrollments WHERE course_id = ? AND status = 'active'",
                                                           (course_id,))]
            made = 0
            for sid in targets:
                if db.scalar("SELECT 1 FROM fee_records WHERE student_id = ? AND period = ? AND COALESCE(course_id, 0) = ?",
                             (sid, period, course_id or 0)):
                    continue
                db.insert("fee_records", {"student_id": sid, "course_id": course_id, "period": period, "amount": amount,
                                          "currency": currency, "created_at": now_iso()})
                notify_user(db, sid, f"Fee due for {period}", f"{amount} {currency}", "/student/fees")
                if request.form.get("email_reminder"):
                    u = db.one("SELECT email, full_name FROM users WHERE id = ?", (sid,))
                    send_email(u["email"], f"Fee reminder — {period}", f"Dear {u['full_name']},",
                               [f"Your fee of {amount} {currency} for {period} is due.",
                                "Payment details and receipt upload are in your Student Portal (Fees & Payments)."])
                made += 1
            log_activity(db, "fees.created", "fee_record", None, f"{made} records for {period}")
            flash(f"{made} fee record(s) created.", "success")
        elif action in ("verify", "reject", "waive"):
            fid = request.form.get("fee_id", type=int)
            fee = db.one("SELECT * FROM fee_records WHERE id = ?", (fid,))
            if fee:
                status = {"verify": "verified", "reject": "rejected", "waive": "waived"}[action]
                db.update("fee_records", fid, {"status": status, "verified_by": g.user["id"], "verified_at": now_iso(),
                                               "note": request.form.get("note", "")[:500]})
                notify_user(db, fee["student_id"], f"Payment {status}: {fee['period']}", request.form.get("note", ""), "/student/fees")
                u = db.one("SELECT email, full_name FROM users WHERE id = ?", (fee["student_id"],))
                send_email(u["email"], f"Payment {status} — {fee['period']}", f"Dear {u['full_name']},",
                           [f"Your payment for {fee['period']} ({fee['amount']} {fee['currency']}) has been {status}.",
                            *( [f"Note: {request.form.get('note')}"] if request.form.get("note") else [])])
                log_activity(db, f"fee.{status}", "fee_record", fid)
                flash(f"Payment {status}.", "success")
        return _back(".fees")
    status, q = request.args.get("status", ""), request.args.get("q", "")
    sql = ("SELECT f.*, u.full_name, s.student_code, c.title_en AS course, p.label AS method FROM fee_records f "
           "JOIN users u ON u.id = f.student_id JOIN students s ON s.user_id = u.id LEFT JOIN courses c ON c.id = f.course_id "
           "LEFT JOIN payment_methods p ON p.id = f.payment_method_id WHERE 1=1")
    params = []
    if status:
        sql += " AND f.status = ?"
        params.append(status)
    if q:
        sql += " AND (LOWER(u.full_name) LIKE ? OR LOWER(s.student_code) LIKE ? OR f.period LIKE ?)"
        params += [_like(q)] * 3
    fmt = request.args.get("export")
    if fmt in ("xlsx", "pdf"):
        rows = db.all(sql + " ORDER BY f.period DESC", params)
        return export_response(fmt, "Fee Records", ["Student ID", "Name", "Course", "Period", "Amount", "Currency", "Status",
                                                    "Method", "Reference", "Submitted", "Verified"],
                               [[r["student_code"], r["full_name"], r["course"], r["period"], r["amount"], r["currency"],
                                 r["status"], r["method"], r["reference"], (r["submitted_at"] or "")[:10],
                                 (r["verified_at"] or "")[:10]] for r in rows])
    page = Page(db, sql + " ORDER BY CASE WHEN f.status = 'submitted' THEN 0 ELSE 1 END, f.period DESC", params)
    totals = {r["status"]: r["s"] for r in db.all("SELECT status, SUM(amount) AS s FROM fee_records GROUP BY status")}
    return render_template("admin/fees.html", page=page, totals=totals,
                           courses=db.all("SELECT id, title_en, fee_amount, fee_currency FROM courses ORDER BY sort_order"),
                           students=db.all("SELECT u.id, u.full_name, s.student_code FROM users u JOIN students s ON s.user_id = u.id "
                                           "WHERE u.status = 'active' ORDER BY u.full_name"))


@bp.route("/payment-methods", methods=["GET", "POST"])
@perm_required("fees")
def payment_methods():
    db = get_db()
    if request.method == "POST":
        pid = request.form.get("id", type=int)
        data = {k: (request.form.get(k) or "").strip()[:200] or None for k in
                ("kind", "label", "account_title", "account_number", "iban", "instructions")}
        data["enabled"] = 1 if request.form.get("enabled") else 0
        data["sort_order"] = request.form.get("sort_order", type=int) or 0
        if not data["label"]:
            flash("Label is required.", "danger")
        elif pid:
            db.update("payment_methods", pid, data)
            log_activity(db, "payment_method.updated", "payment_method", pid)
            flash("Payment method saved.", "success")
        else:
            pid = db.insert("payment_methods", data)
            log_activity(db, "payment_method.created", "payment_method", pid)
            flash("Payment method added.", "success")
        return redirect(url_for(".payment_methods"))
    return render_template("admin/payment_methods.html", rows=db.all("SELECT * FROM payment_methods ORDER BY sort_order"))


# ================================================================ library & lessons & assignments
@bp.route("/library", methods=["GET", "POST"])
@perm_required("library")
def library():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        lid = request.form.get("id", type=int)
        if action == "upload":
            title = (request.form.get("title") or "").strip()[:200]
            try:
                f = save_upload(request.files.get("file"), "doc", "library", max_mb=current_app.config["MAX_UPLOAD_MB"])
            except UploadError as e:
                flash(str(e), "danger")
                return redirect(url_for(".library"))
            url = (request.form.get("external_url") or "").strip()[:500]
            access = request.form.get("access") if request.form.get("access") in ("public", "students", "enrolled") else "enrolled"
            if not title or (not f and not url.startswith("https://")):
                flash("Enter a title and attach a file or https link.", "danger")
                return redirect(url_for(".library"))
            lid = db.insert("library_items", {"title": title, "category": request.form.get("category", "Islamic books")[:60],
                                              "description": request.form.get("description", "")[:2000], "file": f,
                                              "external_url": url or None,
                                              "course_id": request.form.get("course_id", type=int) or None, "access": access,
                                              "is_published": 1 if request.form.get("is_published") else 0,
                                              "uploaded_by": g.user["id"], "created_at": now_iso()})
            log_activity(db, "library.uploaded", "library_item", lid)
            flash("Uploaded.", "success")
        elif action in ("publish", "unpublish"):
            db.update("library_items", lid, {"is_published": 1 if action == "publish" else 0})
            log_activity(db, f"library.{action}", "library_item", lid)
        elif action == "delete":
            item = db.one("SELECT * FROM library_items WHERE id = ?", (lid,))
            if item:
                db.execute("DELETE FROM library_items WHERE id = ?", (lid,))
                if item["file"]:
                    try:
                        upload_path(item["file"]).unlink(missing_ok=True)
                    except Exception:
                        pass
                log_activity(db, "library.deleted", "library_item", lid, item["title"])
                flash("Removed.", "info")
        return _back(".library")
    q, cat = request.args.get("q", ""), request.args.get("category", "")
    sql = ("SELECT l.*, c.title_en AS course, u.full_name AS uploader FROM library_items l LEFT JOIN courses c ON c.id = l.course_id "
           "LEFT JOIN users u ON u.id = l.uploaded_by WHERE 1=1")
    params = []
    if q:
        sql += " AND LOWER(l.title) LIKE ?"
        params.append(_like(q))
    if cat:
        sql += " AND l.category = ?"
        params.append(cat)
    page = Page(db, sql + " ORDER BY l.is_published, l.id DESC", params)
    return render_template("admin/library.html", page=page, courses=db.all("SELECT id, title_en FROM courses ORDER BY sort_order"),
                           categories=LIB_CATEGORIES)


LIB_CATEGORIES = ["Quran books", "Islamic books", "Hadith materials", "Arabic learning", "Medical Billing", "Notes",
                  "Assignments", "Other"]


@bp.route("/lessons", methods=["GET", "POST"])
@perm_required("library")
def lessons():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            url = (request.form.get("video_url") or "").strip()[:500]
            if not url.startswith("https://") or not request.form.get("title"):
                flash("Title and an https video link are required.", "danger")
            else:
                db.insert("lessons", {"course_id": request.form.get("course_id", type=int), "title": request.form["title"][:200],
                                      "video_url": url, "description": request.form.get("description", "")[:2000],
                                      "sort_order": request.form.get("sort_order", type=int) or 0, "created_at": now_iso()})
                flash("Lesson added.", "success")
        elif action == "toggle":
            lid = request.form.get("id", type=int)
            db.execute("UPDATE lessons SET is_published = 1 - is_published WHERE id = ?", (lid,))
        elif action == "delete":
            db.execute("DELETE FROM lessons WHERE id = ?", (request.form.get("id", type=int),))
        log_activity(db, f"lesson.{action}", "lesson", request.form.get("id"))
        return redirect(url_for(".lessons"))
    return render_template("admin/lessons.html",
                           rows=db.all("SELECT l.*, c.title_en AS course FROM lessons l JOIN courses c ON c.id = l.course_id "
                                       "ORDER BY c.sort_order, l.sort_order"),
                           courses=db.all("SELECT id, title_en FROM courses ORDER BY sort_order"))


@bp.route("/assignments", methods=["GET", "POST"])
@perm_required("exams")
def assignments():
    db = get_db()
    if request.method == "POST" and request.form.get("action") == "delete":
        aid = request.form.get("id", type=int)
        db.execute("DELETE FROM assignments WHERE id = ?", (aid,))
        log_activity(db, "assignment.deleted", "assignment", aid)
        flash("Assignment deleted.", "info")
        return redirect(url_for(".assignments"))
    return listing(
        "Assignments", "SELECT a.*, c.title_en AS course, u.full_name AS teacher, (SELECT COUNT(*) FROM submissions s "
        "WHERE s.assignment_id = a.id) AS subs FROM assignments a JOIN courses c ON c.id = a.course_id "
        "LEFT JOIN users u ON u.id = a.teacher_id", [],
        ["Title", "Course", "Teacher", "Due", "Submissions", ""],
        lambda r: {"cells": [r["title"], r["course"], r["teacher"], utc_to_local(r["due_at"], _tz()) or "—", r["subs"],
                             {"form": url_for(".assignments"), "id": r["id"], "buttons": [("delete", "Delete", "danger")]}]},
        export=(["Title", "Course", "Teacher", "Due (UTC)", "Submissions"],
                lambda r: [r["title"], r["course"], r["teacher"], r["due_at"], r["subs"]]),
        order=" ORDER BY a.id DESC")


# ================================================================ exams & results
@bp.route("/exams", methods=["GET", "POST"])
@perm_required("exams")
def exams():
    db = get_db()
    if request.method == "POST":
        course_id = request.form.get("course_id", type=int)
        kind = request.form.get("kind")
        title = (request.form.get("title") or "").strip()[:200]
        if not course_id or kind not in ("quiz", "mcq", "written", "final") or not title:
            flash("Fill in all fields.", "danger")
            return redirect(url_for(".exams"))
        eid = db.insert("exams", {"course_id": course_id, "title": title, "kind": kind,
                                  "duration_min": request.form.get("duration_min", type=int) or 30,
                                  "pass_percent": request.form.get("pass_percent", type=int) or 50,
                                  "created_by": g.user["id"], "created_at": now_iso()})
        log_activity(db, "exam.created", "exam", eid)
        return redirect(url_for(".exam_detail", eid=eid))
    status = request.args.get("status", "")
    rows = db.all("SELECT e.*, c.title_en AS course, u.full_name AS author, (SELECT COUNT(*) FROM questions q WHERE q.exam_id = e.id) AS nq, "
                  "(SELECT COUNT(*) FROM attempts a WHERE a.exam_id = e.id) AS na FROM exams e JOIN courses c ON c.id = e.course_id "
                  "LEFT JOIN users u ON u.id = e.created_by " + ("WHERE e.status = ? " if status else "") +
                  "ORDER BY CASE WHEN e.status = 'submitted' THEN 0 ELSE 1 END, e.id DESC", (status,) if status else ())
    return render_template("admin/exams.html", rows=rows, status=status, tz=_tz(),
                           courses=db.all("SELECT id, title_en FROM courses ORDER BY sort_order"))


@bp.route("/exams/<int:eid>", methods=["GET", "POST"])
@perm_required("exams")
def exam_detail(eid):
    db = get_db()
    exam = db.one("SELECT e.*, c.title_en AS course FROM exams e JOIN courses c ON c.id = e.course_id WHERE e.id = ?", (eid,))
    if not exam:
        abort(404)
    tz = _tz()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "approve":
            try:
                opens = local_to_utc_iso(request.form["opens_at"], tz) if request.form.get("opens_at") else now_iso()
                closes = local_to_utc_iso(request.form["closes_at"], tz) if request.form.get("closes_at") else None
            except Exception:
                flash("Invalid schedule dates.", "danger")
                return redirect(request.url)
            if not db.scalar("SELECT COUNT(*) AS n FROM questions WHERE exam_id = ?", (eid,)):
                flash("An exam needs at least one question.", "danger")
                return redirect(request.url)
            db.update("exams", eid, {"status": "approved", "opens_at": opens, "closes_at": closes, "approved_by": g.user["id"],
                                     "max_attempts": max(1, request.form.get("max_attempts", type=int) or 1),
                                     "duration_min": max(1, request.form.get("duration_min", type=int) or exam["duration_min"]),
                                     "pass_percent": max(1, min(100, request.form.get("pass_percent", type=int) or exam["pass_percent"]))})
            for s in db.all("SELECT student_id FROM enrollments WHERE course_id = ? AND status = 'active'", (exam["course_id"],)):
                notify_user(db, s["student_id"], f"Exam scheduled: {exam['title']}", utc_to_local(opens, "UTC") + " UTC",
                            "/student/exams")
                if request.form.get("email_students"):
                    u = db.one("SELECT email, full_name, timezone FROM users WHERE id = ?", (s["student_id"],))
                    send_email(u["email"], f"Exam announcement: {exam['title']}", f"Dear {u['full_name']},",
                               [f"Course: {exam['course']}", f"Opens: {utc_to_local(opens, u['timezone'])}",
                                *( [f"Closes: {utc_to_local(closes, u['timezone'])}"] if closes else []),
                                f"Duration: {exam['duration_min']} minutes", "Take it from your Student Portal."])
            log_activity(db, "exam.approved", "exam", eid)
            flash("Exam approved and scheduled.", "success")
        elif action in ("return", "close"):
            db.update("exams", eid, {"status": "draft" if action == "return" else "closed"})
            log_activity(db, f"exam.{action}", "exam", eid)
            flash("Updated.", "success")
        elif action == "add_question" and exam["status"] in ("draft", "submitted"):
            err = add_question(db, eid, request.form)
            flash(err or "Question added.", "danger" if err else "success")
        elif action == "delete_question" and exam["status"] in ("draft", "submitted"):
            db.execute("DELETE FROM questions WHERE id = ? AND exam_id = ?", (request.form.get("qid", type=int), eid))
        return redirect(url_for(".exam_detail", eid=eid))
    qs = db.all("SELECT * FROM questions WHERE exam_id = ? ORDER BY sort_order, id", (eid,))
    for q in qs:
        q["options"] = json.loads(q["options_json"] or "[]")
    return render_template("admin/exam_detail.html", exam=exam, qs=qs, tz=tz,
                           opens=utc_to_input(exam["opens_at"], tz), closes=utc_to_input(exam["closes_at"], tz))


@bp.route("/results")
@perm_required("exams")
def results():
    db = get_db()
    course, status = request.args.get("course", ""), request.args.get("status", "")
    sql = ("SELECT a.*, e.title, e.kind, c.title_en AS course, u.full_name, s.student_code FROM attempts a "
           "JOIN exams e ON e.id = a.exam_id JOIN courses c ON c.id = e.course_id JOIN users u ON u.id = a.student_id "
           "JOIN students s ON s.user_id = u.id WHERE a.status != 'in_progress'")
    params = []
    if course:
        sql += " AND e.course_id = ?"
        params.append(int(course))
    if status:
        sql += " AND a.status = ?"
        params.append(status)
    return listing(
        "Examination Results", sql, params, ["Student", "Exam", "Type", "Course", "Score", "Result", "Status", "Submitted"],
        lambda r: {"cells": [f"{r['full_name']} ({r['student_code']})", r["title"], r["kind"].title(), r["course"],
                             f"{r['percent']}%" if r["percent"] is not None else "—",
                             badge("passed" if r["passed"] else "failed") if r["passed"] is not None else "—",
                             badge(r["status"]), (r["submitted_at"] or "")[:16].replace("T", " ")]},
        [{"name": "course", "label": "Course", "options": [("", "All courses")] + [(str(c["id"]), c["title_en"]) for c in
                                                                                  db.all("SELECT id, title_en FROM courses ORDER BY sort_order")]},
         {"name": "status", "label": "Status", "options": [("", "All"), ("graded", "Graded"), ("awaiting_review", "Awaiting review")]}],
        export=(["Student ID", "Name", "Exam", "Type", "Course", "Auto", "Manual", "Max", "Percent", "Passed", "Submitted"],
                lambda r: [r["student_code"], r["full_name"], r["title"], r["kind"], r["course"], r["auto_score"],
                           r["manual_score"], r["max_score"], r["percent"], "Yes" if r["passed"] else "No", r["submitted_at"]]),
        order=" ORDER BY a.submitted_at DESC")


# ================================================================ certificates
@bp.route("/certificates", methods=["GET", "POST"])
@perm_required("certificates")
def certificates():
    db = get_db()
    if request.method == "POST":
        cid = request.form.get("id", type=int)
        action = request.form.get("action")
        try:
            if action == "approve":
                approve_certificate(db, cid, g.user["id"])
                flash("Permission granted. The certificate can now be issued.", "success")
            elif action == "issue":
                flash(f"Certificate issued: {issue_certificate(db, cid, g.user['id'])}", "success")
            elif action == "reject":
                db.execute("UPDATE certificates SET status = 'rejected', note = ? WHERE id = ? AND status IN ('requested','approved')",
                           (request.form.get("note", "")[:500], cid))
                log_activity(db, "certificate.rejected", "certificate", cid)
                flash("Request rejected.", "info")
            elif action == "revoke":
                db.execute("UPDATE certificates SET status = 'revoked', note = ? WHERE id = ? AND status = 'issued'",
                           (request.form.get("note", "")[:500], cid))
                log_activity(db, "certificate.revoked", "certificate", cid)
                flash("Certificate revoked. Verification will now show it as revoked.", "warning")
        except WorkflowError as e:
            flash(str(e), "danger")
        return _back(".certificates")
    status = request.args.get("status", "")
    rows = db.all("SELECT ce.*, u.full_name, c.title_en AS course, t.full_name AS teacher, a.percent FROM certificates ce "
                  "JOIN users u ON u.id = ce.student_id JOIN courses c ON c.id = ce.course_id LEFT JOIN users t ON t.id = ce.requested_by "
                  "LEFT JOIN attempts a ON a.id = ce.final_attempt_id " + ("WHERE ce.status = ? " if status else "") +
                  "ORDER BY ce.id DESC", (status,) if status else ())
    return render_template("admin/certificates.html", rows=rows, status=status)


@bp.route("/certificates/<int:cid>.pdf")
@perm_required("certificates")
def certificate_pdf_view(cid):
    from .student import render_certificate

    c = get_db().one("SELECT * FROM certificates WHERE id = ? AND status IN ('issued','revoked')", (cid,))
    if not c:
        abort(404)
    return Response(render_certificate(c), mimetype="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={c['cert_code']}.pdf"})


# ================================================================ notices, tickets, testimonials
@bp.route("/notices", methods=["GET", "POST"])
@perm_required("notices")
def notices():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        nid = request.form.get("id", type=int)
        if action == "save":
            data = {"title": (request.form.get("title") or "").strip()[:200], "body": (request.form.get("body") or "").strip()[:5000],
                    "category": request.form.get("category", "update")[:30],
                    "audience": request.form.get("audience") if request.form.get("audience") in
                    ("public", "students", "teachers", "all_users") else "public",
                    "pinned": 1 if request.form.get("pinned") else 0, "is_published": 1 if request.form.get("is_published") else 0}
            if not data["title"] or not data["body"]:
                flash("Title and text are required.", "danger")
            elif nid:
                db.update("notices", nid, data)
                flash("Notice updated.", "success")
            else:
                nid = db.insert("notices", {**data, "created_by": g.user["id"], "created_at": now_iso()})
                flash("Notice published." if data["is_published"] else "Notice saved as draft.", "success")
            log_activity(db, "notice.saved", "notice", nid)
        elif action == "delete":
            db.execute("DELETE FROM notices WHERE id = ?", (nid,))
            log_activity(db, "notice.deleted", "notice", nid)
            flash("Notice deleted.", "info")
        return redirect(url_for(".notices"))
    edit = db.one("SELECT * FROM notices WHERE id = ?", (request.args.get("edit", type=int),)) if request.args.get("edit") else None
    return render_template("admin/notices.html", rows=db.all("SELECT * FROM notices ORDER BY pinned DESC, id DESC"), edit=edit)


@bp.route("/tickets")
@perm_required("support")
def tickets():
    status, q = request.args.get("status", ""), request.args.get("q", "")
    sql = "SELECT t.*, u.full_name, u.role FROM tickets t JOIN users u ON u.id = t.user_id WHERE 1=1"
    params = []
    if status:
        sql += " AND t.status = ?"
        params.append(status)
    if q:
        sql += " AND (LOWER(t.ticket_code) LIKE ? OR LOWER(t.subject) LIKE ? OR LOWER(u.full_name) LIKE ?)"
        params += [_like(q)] * 3
    return listing(
        "Support & Complaints", sql, params, ["Ticket", "Subject", "From", "Category", "Status", "Updated"],
        lambda r: {"cells": [link(r["ticket_code"], url_for(".ticket_detail", tid=r["id"])), r["subject"],
                             f"{r['full_name']} ({r['role']})", r["category"], badge(r["status"]), r["updated_at"][:16].replace("T", " ")]},
        [{"name": "q", "label": "Search", "type": "search"},
         {"name": "status", "label": "Status", "options": [("", "All"), ("open", "Open"), ("in_progress", "In progress"),
                                                           ("resolved", "Resolved"), ("closed", "Closed")]}],
        export=(["Ticket", "Subject", "From", "Category", "Status", "Created", "Updated"],
                lambda r: [r["ticket_code"], r["subject"], r["full_name"], r["category"], r["status"], r["created_at"], r["updated_at"]]),
        order=" ORDER BY CASE WHEN t.status IN ('open','in_progress') THEN 0 ELSE 1 END, t.updated_at DESC")


@bp.route("/tickets/<int:tid>", methods=["GET", "POST"])
@perm_required("support")
def ticket_detail(tid):
    db = get_db()
    tk = db.one("SELECT t.*, u.full_name, u.email, u.role FROM tickets t JOIN users u ON u.id = t.user_id WHERE t.id = ?", (tid,))
    if not tk:
        abort(404)
    if request.method == "POST":
        body = (request.form.get("body") or "").strip()[:5000]
        status = request.form.get("status") if request.form.get("status") in ("open", "in_progress", "resolved", "closed") else tk["status"]
        if body:
            db.insert("ticket_messages", {"ticket_id": tid, "user_id": g.user["id"], "body": body, "created_at": now_iso()})
            send_email(tk["email"], f"Reply to your ticket {tk['ticket_code']}", f"Ticket {tk['ticket_code']}: {tk['subject']}",
                       [body, f"Status: {status.replace('_', ' ')}", "You can reply from your portal."])
            portal = "student" if tk["role"] == "student" else "teacher"
            notify_user(db, tk["user_id"], f"New reply on {tk['ticket_code']}", "", f"/{portal}/support/{tid}")
        db.update("tickets", tid, {"status": status, "updated_at": now_iso()})
        log_activity(db, "ticket.replied" if body else "ticket.status", "ticket", tid, status)
        flash("Saved.", "success")
        return redirect(url_for(".ticket_detail", tid=tid))
    msgs = db.all("SELECT m.*, u.full_name, u.role FROM ticket_messages m JOIN users u ON u.id = m.user_id WHERE m.ticket_id = ? "
                  "ORDER BY m.id", (tid,))
    return render_template("admin/ticket.html", tk=tk, msgs=msgs)


@bp.route("/testimonials", methods=["GET", "POST"])
@perm_required("content")
def testimonials():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            if not request.form.get("consent_confirmed"):
                flash("Only add real testimonials with the student's permission (tick the consent box).", "danger")
            elif request.form.get("name") and request.form.get("body"):
                db.insert("testimonials", {"name": request.form["name"][:100], "country": request.form.get("country", "")[:80],
                                           "course": request.form.get("course", "")[:100], "body": request.form["body"][:1500],
                                           "consent_confirmed": 1, "is_published": 1 if request.form.get("is_published") else 0,
                                           "created_at": now_iso()})
                flash("Testimonial added.", "success")
        elif action == "toggle":
            db.execute("UPDATE testimonials SET is_published = 1 - is_published WHERE id = ?", (request.form.get("id", type=int),))
        elif action == "delete":
            db.execute("DELETE FROM testimonials WHERE id = ?", (request.form.get("id", type=int),))
        log_activity(db, f"testimonial.{action}", "testimonial", request.form.get("id"))
        return redirect(url_for(".testimonials"))
    return render_template("admin/testimonials.html", rows=db.all("SELECT * FROM testimonials ORDER BY id DESC"))


# ================================================================ reports
@bp.route("/reports")
@perm_required("reports")
def reports():
    db = get_db()
    by_course = db.all("SELECT c.title_en AS course, COUNT(e.id) AS enrolled, "
                       "SUM(CASE WHEN e.status = 'completed' THEN 1 ELSE 0 END) AS completed FROM courses c "
                       "LEFT JOIN enrollments e ON e.course_id = c.id GROUP BY c.id, c.title_en, c.sort_order ORDER BY c.sort_order")
    by_country = db.all("SELECT COALESCE(country, '—') AS country, COUNT(*) AS n FROM users WHERE role = 'student' "
                        "AND status = 'active' GROUP BY country ORDER BY n DESC LIMIT 15")
    fees_by_month = db.all("SELECT period, currency, SUM(CASE WHEN status = 'verified' THEN amount ELSE 0 END) AS collected, "
                           "SUM(CASE WHEN status IN ('due','submitted','rejected') THEN amount ELSE 0 END) AS outstanding "
                           "FROM fee_records GROUP BY period, currency ORDER BY period DESC LIMIT 12")
    attendance = db.one("SELECT SUM(CASE WHEN status IN ('present','late') THEN 1 ELSE 0 END) AS p, COUNT(*) AS n FROM attendance")
    exams = db.one("SELECT COUNT(*) AS n, AVG(percent) AS avg, SUM(passed) AS passed FROM attempts WHERE status = 'graded'")
    demos = db.all("SELECT status, COUNT(*) AS n FROM demo_bookings GROUP BY status")
    report = request.args.get("export")
    if report in ("xlsx", "pdf"):
        kind = request.args.get("kind", "courses")
        if kind == "fees":
            return export_response(report, "Fees by Month", ["Period", "Currency", "Collected", "Outstanding"],
                                   [[r["period"], r["currency"], r["collected"], r["outstanding"]] for r in fees_by_month])
        if kind == "countries":
            return export_response(report, "Students by Country", ["Country", "Students"], [[r["country"], r["n"]] for r in by_country])
        return export_response(report, "Enrollment by Course", ["Course", "Enrolled", "Completed"],
                               [[r["course"], r["enrolled"], r["completed"]] for r in by_course])
    return render_template("admin/reports.html", by_course=by_course, by_country=by_country, fees_by_month=fees_by_month,
                           attendance=attendance, exams=exams, demos=demos)


# ================================================================ website content, languages, notifications
@bp.route("/content", methods=["GET", "POST"])
@perm_required("content")
def content():
    db = get_db()
    keys = ["ceo_name", "ceo_title", "ceo_bio", "ceo_mission", "signatory_name", "contact_whatsapp", "contact_email",
            "hero_title_override", "hero_sub_override"]
    if request.method == "POST":
        for k in keys:
            set_setting(db, k, (request.form.get(k) or "").strip()[:3000])
        for key in ("logo_file", "ceo_photo_file", "signature_file"):
            try:
                f = save_upload(request.files.get(key), "image", "branding", max_mb=5)
            except UploadError as e:
                flash(f"{key}: {e}", "danger")
                continue
            if f:
                set_setting(db, key, f)
            if request.form.get(f"remove_{key}"):
                set_setting(db, key, "")
        log_activity(db, "content.updated", "settings")
        flash("Website content saved.", "success")
        return redirect(url_for(".content"))
    return render_template("admin/content.html", keys=keys)


@bp.route("/languages", methods=["GET", "POST"])
@perm_required("settings")
def languages():
    db = get_db()
    if request.method == "POST":
        enabled = [c for c in request.form.getlist("enabled") if c in LANGS] or ["en"]
        default = request.form.get("default") if request.form.get("default") in enabled else enabled[0]
        set_setting(db, "enabled_languages", ",".join(enabled))
        set_setting(db, "default_language", default)
        log_activity(db, "languages.updated", "settings", None, ",".join(enabled))
        flash("Language settings saved.", "success")
        return redirect(url_for(".languages"))
    from ..i18n import T

    coverage = {code: sum(1 for v in T.values() if v[i]) for i, code in enumerate(["en", "ur", "ps", "ar"])}
    return render_template("admin/languages.html", coverage=coverage, total=len(T))


@bp.route("/notifications", methods=["GET", "POST"])
@perm_required("notifications")
def notifications():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        if action == "settings":
            for k in ("email_enabled", "whatsapp_enabled"):
                set_setting(db, k, "1" if request.form.get(k) else "0")
            for k in ("admin_notify_email", "admin_notify_whatsapp"):
                set_setting(db, k, (request.form.get(k) or "").strip()[:160])
            flash("Notification settings saved.", "success")
        elif action == "test_email":
            st = send_email(request.form.get("to") or g.user["email"], "Test email from WGI portal", "Test email",
                            ["If you received this, email notifications are working."])
            flash(f"Test email result: {st}", "success" if st == "sent" else "warning")
        elif action == "test_whatsapp":
            st = send_whatsapp(request.form.get("to") or get_setting(db, "admin_notify_whatsapp", ""), "Test message from WGI portal")
            flash(f"Test WhatsApp result: {st}", "success" if st == "sent" else "warning")
        log_activity(db, f"notifications.{action}", "settings")
        return redirect(url_for(".notifications"))
    channel, status = request.args.get("channel", ""), request.args.get("status", "")
    sql, params = "SELECT * FROM notification_log WHERE 1=1", []
    if channel:
        sql += " AND channel = ?"
        params.append(channel)
    if status:
        sql += " AND status = ?"
        params.append(status)
    page = Page(db, sql + " ORDER BY id DESC", params, per_page=30)
    return render_template("admin/notifications.html", page=page, email_ok=email_configured(), wa_ok=whatsapp_configured())


# ================================================================ admin users & permissions
@bp.route("/admins", methods=["GET", "POST"])
@perm_required("admins")
def admins():
    db = get_db()
    if request.method == "POST":
        action = request.form.get("action")
        uid = request.form.get("id", type=int)
        target = db.one("SELECT * FROM users WHERE id = ?", (uid,)) if uid else None
        if target and target["role"] == "superadmin":
            flash("The Super Admin account cannot be modified here.", "danger")
            return redirect(url_for(".admins"))
        if action == "create":
            email = (request.form.get("email") or "").strip().lower()
            name = (request.form.get("full_name") or "").strip()[:120]
            if not email or "@" not in email or not name:
                flash("Name and a valid email are required.", "danger")
            elif db.scalar("SELECT 1 FROM users WHERE email = ?", (email,)):
                flash("A user with this email already exists.", "danger")
            else:
                uid = db.insert("users", {"email": email, "full_name": name, "role": "admin", "status": "active",
                                          "password_hash": hash_password(secrets.token_urlsafe(24)), "language": "en",
                                          "timezone": "Asia/Karachi", "session_nonce": secrets.token_hex(8),
                                          "email_verified_at": None, "created_at": now_iso()})
                for p in request.form.getlist("perms"):
                    if p in ADMIN_PERMISSIONS and p != "admins" or (p == "admins" and g.user["role"] == "superadmin"):
                        db.execute("INSERT INTO admin_permissions (user_id, perm) VALUES (?, ?)", (uid, p))
                code = create_otp(uid, "reset_password", minutes=60 * 24)
                send_email(email, "You have been added as an academy administrator", f"Dear {name},",
                           ["An administrator account has been created for you.",
                            "To set your password: open the login page, choose 'Forgot password?', enter your email and "
                            "use this code (valid for 24 hours)."], code=code,
                           cta=("Set your password", current_app.config["SITE_URL"] + "/forgot"))
                log_activity(db, "admin.created", "user", uid, email)
                flash("Admin created. A password setup code was emailed.", "success")
        elif action == "perms" and target and target["role"] == "admin":
            db.execute("DELETE FROM admin_permissions WHERE user_id = ?", (uid,))
            for p in request.form.getlist("perms"):
                if p in ADMIN_PERMISSIONS and (p != "admins" or g.user["role"] == "superadmin"):
                    db.execute("INSERT INTO admin_permissions (user_id, perm) VALUES (?, ?)", (uid, p))
            log_activity(db, "admin.permissions", "user", uid, ",".join(request.form.getlist("perms")))
            flash("Permissions updated.", "success")
        elif action in ("suspend", "activate") and target and target["role"] == "admin":
            db.update("users", uid, {"status": "suspended" if action == "suspend" else "active",
                                     "session_nonce": secrets.token_hex(8)})
            log_activity(db, f"admin.{action}", "user", uid)
            flash("Updated.", "success")
        return redirect(url_for(".admins"))
    rows = db.all("SELECT * FROM users WHERE role IN ('superadmin','admin') ORDER BY role DESC, full_name")
    perms = {}
    for r in db.all("SELECT * FROM admin_permissions"):
        perms.setdefault(r["user_id"], set()).add(r["perm"])
    return render_template("admin/admins.html", rows=rows, perms=perms, all_perms=ADMIN_PERMISSIONS)


@bp.route("/logs")
@perm_required("logs")
def logs():
    q, action = request.args.get("q", ""), request.args.get("action", "")
    sql = "SELECT a.*, u.full_name, u.email FROM activity_log a LEFT JOIN users u ON u.id = a.user_id WHERE 1=1"
    params = []
    if q:
        sql += " AND (LOWER(u.full_name) LIKE ? OR LOWER(u.email) LIKE ? OR LOWER(a.details) LIKE ?)"
        params += [_like(q)] * 3
    if action:
        sql += " AND a.action LIKE ?"
        params.append(f"{action}%")
    return listing(
        "Activity Log & Audit History", sql, params, ["Time (UTC)", "User", "Action", "Entity", "Details", "IP"],
        lambda r: {"cells": [r["created_at"].replace("T", " "), r["full_name"] or "System", r["action"],
                             f"{r['entity'] or ''} {r['entity_id'] or ''}", r["details"], r["ip"]]},
        [{"name": "q", "label": "Search user or details", "type": "search"},
         {"name": "action", "label": "Action", "options": [("", "All actions")] + [(a, a.title()) for a in
                                                                                  ("login", "admission", "student", "teacher", "class", "fee",
                                                                                   "exam", "certificate", "content", "admin", "backup")]}],
        export=(["Time (UTC)", "User", "Email", "Action", "Entity", "Entity ID", "Details", "IP"],
                lambda r: [r["created_at"], r["full_name"], r["email"], r["action"], r["entity"], r["entity_id"], r["details"], r["ip"]]),
        order=" ORDER BY a.id DESC", per_page=40)


@bp.route("/backup", methods=["GET", "POST"])
@perm_required("backup")
def backup():
    db = get_db()
    if request.method == "POST":
        p = backup_svc.json_backup()
        s = backup_svc.sqlite_backup()
        log_activity(db, "backup.created", "backup", None, p.name)
        flash(f"Backup created: {p.name}" + (f" and {s.name}" if s else ""), "success")
        return redirect(url_for(".backup"))
    return render_template("admin/backup.html", backups=backup_svc.list_backups(), is_pg=db.pg)


@bp.route("/backup/<name>")
@perm_required("backup")
def backup_download(name):
    if not name.startswith("wgi-backup-") or "/" in name or ".." in name:
        abort(404)
    path = Path(current_app.config["BACKUP_DIR"]) / name
    if not path.exists():
        abort(404)
    log_activity(get_db(), "backup.downloaded", "backup", None, name)
    return send_file(path, as_attachment=True)


@bp.route("/settings", methods=["GET", "POST"])
@perm_required("settings")
def settings():
    db = get_db()
    if request.method == "POST":
        if g.user["role"] == "superadmin":
            set_setting(db, "admin_2fa_required", "1" if request.form.get("admin_2fa_required") else "0")
        set_setting(db, "id_card_validity_years", str(max(1, min(10, request.form.get("id_card_validity_years", type=int) or 1))))
        log_activity(db, "settings.updated", "settings")
        flash("Settings saved.", "success")
        return redirect(url_for(".settings"))
    return render_template("admin/settings.html", cfg=current_app.config, email_ok=email_configured(), wa_ok=whatsapp_configured())


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    db = get_db()
    if request.method == "POST":
        data = {"full_name": (request.form.get("full_name") or g.user["full_name"]).strip()[:120]}
        if request.form.get("timezone") in TIMEZONES:
            data["timezone"] = request.form["timezone"]
        if request.form.get("language") in LANGS:
            data["language"] = request.form["language"]
        db.update("users", g.user["id"], data)
        flash("Saved.", "success")
        return redirect(url_for(".profile"))
    return render_template("admin/profile.html", timezones=TIMEZONES)
