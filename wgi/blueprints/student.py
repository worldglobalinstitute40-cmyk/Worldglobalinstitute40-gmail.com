"""Student Portal."""
from __future__ import annotations

import secrets
from pathlib import Path

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, url_for)

from ..db import get_db
from ..i18n import LANGS, t
from ..security import UploadError, role_required, save_upload, upload_path
from ..services.notify import admin_alert
from ..services.pdfs import certificate_pdf, id_card_pdf
from ..services.workflows import WorkflowError, exam_open_for, finalize_attempt
from ..util import (TIMEZONES, get_setting, iso_in, log_activity, now_iso, parse_iso, random_code, utc_to_local,
                    utcnow)
from .common import enrolled_course_ids

bp = Blueprint("student", __name__, url_prefix="/student")


@bp.before_request
@role_required("student")
def _guard():
    g.student = get_db().one("SELECT * FROM students WHERE user_id = ?", (g.user["id"],))


def _branding_path(key):
    f = get_setting(get_db(), key, "")
    return upload_path(f) if f else None


def my_classes(db, uid, upcoming_only=False):
    rows = db.all(
        "SELECT cl.*, c.title_en AS course_title, u.full_name AS teacher_name FROM classes cl "
        "JOIN class_students cs ON cs.class_id = cl.id JOIN courses c ON c.id = cl.course_id "
        "LEFT JOIN users u ON u.id = cl.teacher_id WHERE cs.student_id = ? ORDER BY cl.starts_at", (uid,))
    now = utcnow()
    from datetime import timedelta

    for r in rows:
        start = parse_iso(r["starts_at"])
        if r["repeat_weekly"] and r["status"] == "scheduled":
            while start + timedelta(minutes=r["duration_min"]) < now:
                start += timedelta(days=7)
            r["next_at"] = start.strftime("%Y-%m-%dT%H:%M:%S")
        else:
            r["next_at"] = r["starts_at"]
        end = parse_iso(r["next_at"]) + timedelta(minutes=r["duration_min"])
        r["is_live"] = r["status"] == "scheduled" and parse_iso(r["next_at"]) - timedelta(minutes=15) <= now <= end
        r["is_past"] = end < now
    if upcoming_only:
        rows = [r for r in rows if not r["is_past"] and r["status"] == "scheduled"]
    return sorted(rows, key=lambda r: r["next_at"])


@bp.route("/")
def dashboard():
    db = get_db()
    uid = g.user["id"]
    enrollments = db.all("SELECT e.*, c.title_en, c.title_ur, c.title_ps, c.title_ar, c.slug, u.full_name AS teacher_name "
                         "FROM enrollments e JOIN courses c ON c.id = e.course_id LEFT JOIN users u ON u.id = e.teacher_id "
                         "WHERE e.student_id = ?", (uid,))
    att = db.one("SELECT SUM(CASE WHEN status IN ('present','late') THEN 1 ELSE 0 END) AS p, COUNT(*) AS n "
                 "FROM attendance WHERE student_id = ?", (uid,))
    stats = {
        "attendance": round(100 * (att["p"] or 0) / att["n"]) if att["n"] else None,
        "pending_assignments": db.scalar(
            "SELECT COUNT(*) AS n FROM assignments a WHERE a.course_id IN (SELECT course_id FROM enrollments WHERE student_id = ?) "
            "AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.assignment_id = a.id AND s.student_id = ?)", (uid, uid)),
        "fees_due": db.scalar("SELECT COUNT(*) AS n FROM fee_records WHERE student_id = ? AND status IN ('due','rejected')", (uid,)),
        "certificates": db.scalar("SELECT COUNT(*) AS n FROM certificates WHERE student_id = ? AND status = 'issued'", (uid,)),
    }
    return render_template("student/dashboard.html", enrollments=enrollments, stats=stats,
                           classes=my_classes(db, uid, True)[:5], notices=_notices(db)[:4])


def _notices(db):
    return db.all("SELECT * FROM notices WHERE is_published = 1 AND audience IN ('public','students','all_users') "
                  "ORDER BY pinned DESC, created_at DESC")


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    db = get_db()
    if request.method == "POST":
        data = {"whatsapp": request.form.get("whatsapp", "").strip()[:40], "city": request.form.get("city", "").strip()[:80],
                "country": request.form.get("country", "").strip()[:80]}
        if request.form.get("language") in LANGS:
            data["language"] = request.form["language"]
        if request.form.get("timezone") in TIMEZONES:
            data["timezone"] = request.form["timezone"]
        try:
            photo = save_upload(request.files.get("photo"), "image", "photos", max_mb=5)
            if photo:
                data["photo"] = photo
        except UploadError as e:
            flash(str(e), "danger")
            return redirect(url_for(".profile"))
        db.update("users", g.user["id"], data)
        log_activity(db, "profile.updated", "user", g.user["id"])
        from flask import session

        if "language" in data:
            session["lang"] = data["language"]
        flash(t("msg.saved"), "success")
        return redirect(url_for(".profile"))
    return render_template("student/profile.html", timezones=TIMEZONES, st=g.student)


@bp.route("/id-card")
def id_card():
    return render_template("student/id_card.html", st=g.student, enrollments=_enr_titles(get_db()))


def _enr_titles(db):
    return db.all("SELECT c.title_en FROM enrollments e JOIN courses c ON c.id = e.course_id WHERE e.student_id = ?",
                  (g.user["id"],))


@bp.route("/id-card.pdf")
def id_card_pdf_view():
    db = get_db()
    st = g.student
    if not st or not st["student_code"]:
        abort(404)
    titles = [r["title_en"] for r in _enr_titles(db)]
    years = int(get_setting(db, "id_card_validity_years", "1"))
    admitted = parse_iso(st["admitted_at"]) or utcnow()
    valid = f"{admitted:%b %Y} – {admitted.replace(year=admitted.year + years):%b %Y}"
    pdf = id_card_pdf(full_name=g.user["full_name"], student_code=st["student_code"],
                      course=" / ".join(titles) or "—",
                      photo_path=upload_path(g.user["photo"]) if g.user["photo"] else None,
                      verify_url=f"{current_app.config['SITE_URL']}/verify-student/{st['student_code']}",
                      valid_text=valid, logo_path=_branding_path("logo_file"))
    log_activity(db, "idcard.downloaded", "user", g.user["id"])
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": f"inline; filename=ID-{st['student_code']}.pdf"})


@bp.route("/courses")
def courses():
    db = get_db()
    rows = db.all("SELECT e.*, c.*, e.id AS enrollment_id, e.status AS enr_status, u.full_name AS teacher_name "
                  "FROM enrollments e JOIN courses c ON c.id = e.course_id LEFT JOIN users u ON u.id = e.teacher_id "
                  "WHERE e.student_id = ?", (g.user["id"],))
    return render_template("student/courses.html", rows=rows)


@bp.route("/timetable")
def timetable():
    return render_template("student/timetable.html", classes=my_classes(get_db(), g.user["id"]))


@bp.route("/attendance")
def attendance():
    rows = get_db().all("SELECT a.*, cl.title, c.title_en AS course FROM attendance a JOIN classes cl ON cl.id = a.class_id "
                        "JOIN courses c ON c.id = cl.course_id WHERE a.student_id = ? ORDER BY a.session_date DESC",
                        (g.user["id"],))
    return render_template("student/attendance.html", rows=rows)


@bp.route("/assignments")
def assignments():
    db = get_db()
    cids = enrolled_course_ids(g.user["id"]) or [0]
    q = ",".join("?" * len(cids))
    rows = db.all(f"SELECT a.*, c.title_en AS course, s.submitted_at, s.marks, s.feedback FROM assignments a "
                  f"JOIN courses c ON c.id = a.course_id LEFT JOIN submissions s ON s.assignment_id = a.id AND s.student_id = ? "
                  f"WHERE a.course_id IN ({q}) ORDER BY a.due_at DESC", (g.user["id"], *cids))
    return render_template("student/assignments.html", rows=rows)


@bp.route("/assignments/<int:aid>", methods=["GET", "POST"])
def assignment(aid):
    db = get_db()
    a = db.one("SELECT a.*, c.title_en AS course FROM assignments a JOIN courses c ON c.id = a.course_id WHERE a.id = ?", (aid,))
    if not a or a["course_id"] not in enrolled_course_ids(g.user["id"]):
        abort(404)
    sub = db.one("SELECT * FROM submissions WHERE assignment_id = ? AND student_id = ?", (aid, g.user["id"]))
    if request.method == "POST":
        if sub and sub["marks"] is not None:
            flash("This assignment has already been graded.", "warning")
            return redirect(url_for(".assignment", aid=aid))
        body = request.form.get("body", "").strip()[:20000]
        try:
            f = save_upload(request.files.get("attachment"), "doc", "submissions")
        except UploadError as e:
            flash(str(e), "danger")
            return redirect(url_for(".assignment", aid=aid))
        if not body and not f:
            flash("Write an answer or attach a file.", "danger")
            return redirect(url_for(".assignment", aid=aid))
        if sub:
            db.update("submissions", sub["id"], {"body": body, "attachment": f or sub["attachment"], "submitted_at": now_iso()})
        else:
            db.insert("submissions", {"assignment_id": aid, "student_id": g.user["id"], "body": body, "attachment": f,
                                      "submitted_at": now_iso()})
        log_activity(db, "assignment.submitted", "assignment", aid)
        flash("Submitted.", "success")
        return redirect(url_for(".assignments"))
    return render_template("student/assignment.html", a=a, sub=sub)


@bp.route("/exams")
def exams():
    db = get_db()
    cids = enrolled_course_ids(g.user["id"]) or [0]
    q = ",".join("?" * len(cids))
    rows = db.all(f"SELECT e.*, c.title_en AS course FROM exams e JOIN courses c ON c.id = e.course_id "
                  f"WHERE e.course_id IN ({q}) AND e.status = 'approved' ORDER BY e.opens_at", cids)
    for r in rows:
        r["open"], r["why"] = exam_open_for(db, r, g.user["id"])
        r["attempts"] = db.all("SELECT * FROM attempts WHERE exam_id = ? AND student_id = ? ORDER BY id DESC",
                               (r["id"], g.user["id"]))
    return render_template("student/exams.html", rows=rows)


@bp.route("/exams/<int:eid>/start", methods=["POST"])
def exam_start(eid):
    db = get_db()
    exam = db.one("SELECT * FROM exams WHERE id = ?", (eid,))
    if not exam:
        abort(404)
    existing = db.one("SELECT * FROM attempts WHERE exam_id = ? AND student_id = ? AND status = 'in_progress'",
                      (eid, g.user["id"]))
    if existing:
        return redirect(url_for(".exam_take", att_id=existing["id"]))
    ok, why = exam_open_for(db, exam, g.user["id"])
    if not ok:
        flash(why, "warning")
        return redirect(url_for(".exams"))
    att_id = db.insert("attempts", {"exam_id": eid, "student_id": g.user["id"], "started_at": now_iso(),
                                    "deadline_at": iso_in(minutes=exam["duration_min"])})
    log_activity(db, "exam.started", "exam", eid)
    return redirect(url_for(".exam_take", att_id=att_id))


@bp.route("/attempts/<int:att_id>", methods=["GET", "POST"])
def exam_take(att_id):
    db = get_db()
    att = db.one("SELECT * FROM attempts WHERE id = ? AND student_id = ?", (att_id, g.user["id"]))
    if not att:
        abort(404)
    if att["status"] != "in_progress":
        return redirect(url_for(".results"))
    exam = db.one("SELECT * FROM exams WHERE id = ?", (att["exam_id"],))
    qs = db.all("SELECT id, qtype, body, options_json, marks FROM questions WHERE exam_id = ? ORDER BY sort_order, id",
                (exam["id"],))
    expired = parse_iso(att["deadline_at"]) + __import__("datetime").timedelta(seconds=30) < utcnow()
    if request.method == "POST" or expired:
        responses = {k[2:]: v for k, v in request.form.items() if k.startswith("q_")} if request.method == "POST" else {}
        try:
            res = finalize_attempt(db, att_id, responses)
        except WorkflowError as e:
            flash(str(e), "warning")
            return redirect(url_for(".results"))
        log_activity(db, "exam.submitted", "attempt", att_id)
        if expired and request.method == "GET":
            flash("Time is up. Your attempt was submitted automatically.", "warning")
        elif res["status"] == "graded":
            flash(f"Submitted. Score: {res['percent']}%.", "success")
        else:
            flash("Submitted. Written answers will be reviewed by your teacher.", "success")
        return redirect(url_for(".results"))
    import json

    for q in qs:
        q["options"] = json.loads(q["options_json"] or "[]")
    secs_left = max(0, int((parse_iso(att["deadline_at"]) - utcnow()).total_seconds()))
    return render_template("student/exam_take.html", exam=exam, att=att, qs=qs, secs_left=secs_left)


@bp.route("/results")
def results():
    rows = get_db().all("SELECT a.*, e.title, e.kind, e.pass_percent, c.title_en AS course FROM attempts a "
                        "JOIN exams e ON e.id = a.exam_id JOIN courses c ON c.id = e.course_id "
                        "WHERE a.student_id = ? AND a.status != 'in_progress' ORDER BY a.submitted_at DESC", (g.user["id"],))
    return render_template("student/results.html", rows=rows)


@bp.route("/progress")
def progress():
    db = get_db()
    uid = g.user["id"]
    rows = db.all("SELECT e.*, c.title_en FROM enrollments e JOIN courses c ON c.id = e.course_id WHERE e.student_id = ?", (uid,))
    for r in rows:
        r["avg_score"] = db.scalar("SELECT AVG(a.percent) AS v FROM attempts a JOIN exams x ON x.id = a.exam_id "
                                   "WHERE a.student_id = ? AND x.course_id = ? AND a.status = 'graded'", (uid, r["course_id"]))
        r["assign_done"] = db.scalar("SELECT COUNT(*) AS n FROM submissions s JOIN assignments a ON a.id = s.assignment_id "
                                     "WHERE s.student_id = ? AND a.course_id = ?", (uid, r["course_id"]))
        r["assign_total"] = db.scalar("SELECT COUNT(*) AS n FROM assignments WHERE course_id = ?", (r["course_id"],))
    return render_template("student/progress.html", rows=rows)


@bp.route("/library")
def library():
    db = get_db()
    cids = enrolled_course_ids(g.user["id"]) or [0]
    q = ",".join("?" * len(cids))
    items = db.all(f"SELECT l.*, c.title_en AS course FROM library_items l LEFT JOIN courses c ON c.id = l.course_id "
                   f"WHERE l.is_published = 1 AND (l.access IN ('public','students') OR l.course_id IN ({q}) "
                   f"OR (l.access = 'enrolled' AND l.course_id IS NULL)) ORDER BY l.category, l.title", cids)
    return render_template("student/library.html", items=items)


@bp.route("/lessons")
def lessons():
    db = get_db()
    cids = enrolled_course_ids(g.user["id"]) or [0]
    q = ",".join("?" * len(cids))
    rows = db.all(f"SELECT l.*, c.title_en AS course FROM lessons l JOIN courses c ON c.id = l.course_id "
                  f"WHERE l.is_published = 1 AND l.course_id IN ({q}) ORDER BY c.sort_order, l.sort_order", cids)
    for r in rows:
        r["embed"] = _embed(r["video_url"])
    return render_template("student/lessons.html", rows=rows)


def _embed(url: str) -> str | None:
    import re

    m = re.search(r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/embed/)([\w-]{6,})", url or "")
    if m:
        return f"https://www.youtube-nocookie.com/embed/{m.group(1)}"
    m = re.search(r"vimeo\.com/(\d+)", url or "")
    return f"https://player.vimeo.com/video/{m.group(1)}" if m else None


@bp.route("/fees", methods=["GET", "POST"])
def fees():
    db = get_db()
    if request.method == "POST":
        fid = request.form.get("fee_id", type=int)
        fee = db.one("SELECT * FROM fee_records WHERE id = ? AND student_id = ?", (fid, g.user["id"]))
        method = db.one("SELECT * FROM payment_methods WHERE id = ? AND enabled = 1", (request.form.get("method_id", type=int),))
        if not fee or fee["status"] not in ("due", "rejected") or not method:
            flash("Choose a due fee and an available payment method.", "danger")
            return redirect(url_for(".fees"))
        try:
            receipt = save_upload(request.files.get("receipt"), "doc", "receipts")
        except UploadError as e:
            flash(str(e), "danger")
            return redirect(url_for(".fees"))
        if not receipt:
            flash("Please attach the receipt or screenshot.", "danger")
            return redirect(url_for(".fees"))
        db.update("fee_records", fid, {"status": "submitted", "payment_method_id": method["id"], "receipt_file": receipt,
                                       "reference": request.form.get("reference", "").strip()[:80],
                                       "submitted_at": now_iso()})
        log_activity(db, "fee.receipt_submitted", "fee_record", fid)
        admin_alert("Payment receipt submitted", [f"Student: {g.user['full_name']} ({g.student['student_code']})",
                                                  f"Period: {fee['period']}", f"Amount: {fee['amount']} {fee['currency']}",
                                                  f"Method: {method['label']}"],
                    current_app.config["SITE_URL"] + "/admin/fees?status=submitted")
        flash("Receipt submitted. The academy will verify it manually.", "success")
        return redirect(url_for(".fees"))
    rows = db.all("SELECT f.*, c.title_en AS course, p.label AS method FROM fee_records f LEFT JOIN courses c ON c.id = f.course_id "
                  "LEFT JOIN payment_methods p ON p.id = f.payment_method_id WHERE f.student_id = ? ORDER BY f.period DESC",
                  (g.user["id"],))
    methods = db.all("SELECT * FROM payment_methods WHERE enabled = 1 ORDER BY sort_order")
    return render_template("student/fees.html", rows=rows, methods=methods)


@bp.route("/certificates")
def certificates():
    rows = get_db().all("SELECT ce.*, c.title_en AS course FROM certificates ce JOIN courses c ON c.id = ce.course_id "
                        "WHERE ce.student_id = ? ORDER BY ce.id DESC", (g.user["id"],))
    return render_template("student/certificates.html", rows=rows)


@bp.route("/certificates/<code>.pdf")
def certificate_download(code):
    db = get_db()
    c = db.one("SELECT * FROM certificates WHERE cert_code = ? AND student_id = ? AND status = 'issued'", (code, g.user["id"]))
    if not c:
        abort(404)
    return Response(render_certificate(c), mimetype="application/pdf",
                    headers={"Content-Disposition": f"inline; filename={code}.pdf"})


def render_certificate(c) -> bytes:
    db = get_db()
    return certificate_pdf(student_name=c["student_name_snapshot"], course_name=c["course_name_snapshot"],
                           cert_code=c["cert_code"], issue_date=parse_iso(c["issued_at"]).strftime("%d %B %Y"),
                           verify_url=f"{current_app.config['SITE_URL']}/verify/{c['cert_code']}",
                           signatory=get_setting(db, "signatory_name", "Hafeez Ullah, CEO & Founder"),
                           logo_path=_branding_path("logo_file"), signature_path=_branding_path("signature_file"))


@bp.route("/announcements")
def announcements():
    return render_template("student/announcements.html", notices=_notices(get_db()))


@bp.route("/notifications", methods=["GET", "POST"])
def notifications():
    db = get_db()
    rows = db.all("SELECT * FROM user_notifications WHERE user_id = ? ORDER BY id DESC LIMIT 100", (g.user["id"],))
    db.execute("UPDATE user_notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (now_iso(), g.user["id"]))
    return render_template("partials/notifications_page.html", rows=rows, portal="student")


# ---------------------------------------------------------------- support tickets (shared with teachers)
def tickets_view(portal: str):
    db = get_db()
    if request.method == "POST":
        subject = request.form.get("subject", "").strip()[:150]
        body = request.form.get("body", "").strip()[:5000]
        if not subject or not body:
            flash("Subject and message are required.", "danger")
        else:
            code = f"TKT-{random_code(7)}"
            tid = db.insert("tickets", {"ticket_code": code, "user_id": g.user["id"], "subject": subject,
                                        "category": request.form.get("category", "general")[:30], "created_at": now_iso(),
                                        "updated_at": now_iso()})
            db.insert("ticket_messages", {"ticket_id": tid, "user_id": g.user["id"], "body": body, "created_at": now_iso()})
            log_activity(db, "ticket.created", "ticket", tid, code)
            admin_alert("New support ticket", [code, f"From: {g.user['full_name']}", f"Subject: {subject}"],
                        current_app.config["SITE_URL"] + f"/admin/tickets/{tid}")
            from ..services.notify import send_email

            send_email(g.user["email"], f"Ticket {code} received", "We received your request",
                       [f"Ticket number: {code}", f"Subject: {subject}", "We will reply in your portal and by email."])
            flash(f"Ticket {code} created.", "success")
            return redirect(url_for(f"{portal}.ticket", tid=tid))
    rows = db.all("SELECT * FROM tickets WHERE user_id = ? ORDER BY updated_at DESC", (g.user["id"],))
    return render_template("partials/tickets.html", rows=rows, portal=portal)


def ticket_view(portal: str, tid: int):
    db = get_db()
    tk = db.one("SELECT * FROM tickets WHERE id = ? AND user_id = ?", (tid, g.user["id"]))
    if not tk:
        abort(404)
    if request.method == "POST":
        body = request.form.get("body", "").strip()[:5000]
        if body and tk["status"] != "closed":
            db.insert("ticket_messages", {"ticket_id": tid, "user_id": g.user["id"], "body": body, "created_at": now_iso()})
            db.update("tickets", tid, {"updated_at": now_iso(), "status": "open"})
            flash("Reply added.", "success")
        return redirect(url_for(f"{portal}.ticket", tid=tid))
    msgs = db.all("SELECT m.*, u.full_name, u.role FROM ticket_messages m JOIN users u ON u.id = m.user_id "
                  "WHERE m.ticket_id = ? ORDER BY m.id", (tid,))
    return render_template("partials/ticket.html", tk=tk, msgs=msgs, portal=portal)


@bp.route("/support", methods=["GET", "POST"])
def support():
    return tickets_view("student")


@bp.route("/support/<int:tid>", methods=["GET", "POST"])
def ticket(tid):
    return ticket_view("student", tid)
