"""Teacher Portal. Teachers cannot create or change class schedules (Admin only)."""
from __future__ import annotations

import json

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..security import UploadError, role_required, save_upload
from ..services.notify import admin_alert
from ..services.workflows import WorkflowError, add_question, passing_final_attempt, request_certificate, review_attempt
from ..util import local_to_utc_iso, log_activity, notify_user, now_iso, utc_to_local
from .common import teacher_course_ids
from .student import ticket_view, tickets_view

bp = Blueprint("teacher", __name__, url_prefix="/teacher")


@bp.before_request
@role_required("teacher")
def _guard():
    g.teacher = get_db().one("SELECT * FROM teachers WHERE user_id = ?", (g.user["id"],))


def _my_students(db):
    return db.all("SELECT u.id, u.full_name, u.email, u.whatsapp, u.country, u.timezone, u.photo, s.student_code, "
                  "e.id AS enrollment_id, e.course_id, e.progress, e.status AS enr_status, c.title_en AS course "
                  "FROM enrollments e JOIN users u ON u.id = e.student_id JOIN students s ON s.user_id = u.id "
                  "JOIN courses c ON c.id = e.course_id WHERE e.teacher_id = ? ORDER BY u.full_name", (g.user["id"],))


def _my_classes(db):
    return db.all("SELECT cl.*, c.title_en AS course, (SELECT COUNT(*) FROM class_students cs WHERE cs.class_id = cl.id) AS n "
                  "FROM classes cl JOIN courses c ON c.id = cl.course_id WHERE cl.teacher_id = ? ORDER BY cl.starts_at",
                  (g.user["id"],))


def _course_ok(course_id):
    return course_id in teacher_course_ids(g.user["id"])


@bp.route("/")
def dashboard():
    db = get_db()
    classes = _my_classes(db)
    pending_reviews = db.scalar(
        "SELECT COUNT(*) AS n FROM attempts a JOIN exams e ON e.id = a.exam_id JOIN enrollments en ON en.student_id = a.student_id "
        "AND en.course_id = e.course_id WHERE a.status = 'awaiting_review' AND en.teacher_id = ?", (g.user["id"],))
    ungraded = db.scalar("SELECT COUNT(*) AS n FROM submissions s JOIN assignments a ON a.id = s.assignment_id "
                         "WHERE a.teacher_id = ? AND s.marks IS NULL", (g.user["id"],))
    notices = db.all("SELECT * FROM notices WHERE is_published = 1 AND audience IN ('public','teachers','all_users') "
                     "ORDER BY pinned DESC, created_at DESC LIMIT 5")
    return render_template("teacher/dashboard.html", classes=classes, students=_my_students(db),
                           pending_reviews=pending_reviews, ungraded=ungraded, notices=notices)


@bp.route("/classes")
def classes():
    return render_template("teacher/classes.html", classes=_my_classes(get_db()))


@bp.route("/classes/<int:cid>/attendance", methods=["GET", "POST"])
def attendance(cid):
    db = get_db()
    cl = db.one("SELECT cl.*, c.title_en AS course FROM classes cl JOIN courses c ON c.id = cl.course_id "
                "WHERE cl.id = ? AND cl.teacher_id = ?", (cid, g.user["id"]))
    if not cl:
        abort(404)
    students = db.all("SELECT u.id, u.full_name, s.student_code FROM class_students cs JOIN users u ON u.id = cs.student_id "
                      "JOIN students s ON s.user_id = u.id WHERE cs.class_id = ? ORDER BY u.full_name", (cid,))
    date = request.values.get("date") or now_iso()[:10]
    if request.method == "POST":
        for s in students:
            st = request.form.get(f"s_{s['id']}")
            if st not in ("present", "absent", "late", "excused"):
                continue
            existing = db.one("SELECT id FROM attendance WHERE class_id = ? AND student_id = ? AND session_date = ?",
                              (cid, s["id"], date))
            if existing:
                db.update("attendance", existing["id"], {"status": st, "marked_by": g.user["id"], "marked_at": now_iso()})
            else:
                db.insert("attendance", {"class_id": cid, "student_id": s["id"], "session_date": date, "status": st,
                                         "marked_by": g.user["id"], "marked_at": now_iso()})
        log_activity(db, "attendance.marked", "class", cid, date)
        flash("Attendance saved.", "success")
        return redirect(url_for(".attendance", cid=cid, date=date))
    marks = {r["student_id"]: r["status"] for r in db.all(
        "SELECT student_id, status FROM attendance WHERE class_id = ? AND session_date = ?", (cid, date))}
    history = db.all("SELECT session_date, SUM(CASE WHEN status IN ('present','late') THEN 1 ELSE 0 END) AS p, COUNT(*) AS n "
                     "FROM attendance WHERE class_id = ? GROUP BY session_date ORDER BY session_date DESC LIMIT 20", (cid,))
    return render_template("teacher/attendance.html", cl=cl, students=students, date=date, marks=marks, history=history)


@bp.route("/students")
def students():
    return render_template("teacher/students.html", students=_my_students(get_db()))


@bp.route("/students/<int:enr_id>/progress", methods=["POST"])
def set_progress(enr_id):
    db = get_db()
    enr = db.one("SELECT * FROM enrollments WHERE id = ? AND teacher_id = ?", (enr_id, g.user["id"]))
    if not enr:
        abort(404)
    p = max(0, min(100, request.form.get("progress", type=int) or 0))
    db.update("enrollments", enr_id, {"progress": p})
    flash("Progress updated.", "success")
    return redirect(url_for(".students"))


# ---------------------------------------------------------------- assignments
@bp.route("/assignments", methods=["GET", "POST"])
def assignments():
    db = get_db()
    courses = db.all(f"SELECT id, title_en FROM courses WHERE id IN ({','.join('?' * len(teacher_course_ids(g.user['id']) or [0]))})",
                     teacher_course_ids(g.user["id"]) or [0])
    if request.method == "POST":
        course_id = request.form.get("course_id", type=int)
        title = request.form.get("title", "").strip()[:200]
        if not _course_ok(course_id) or not title:
            flash("Choose one of your courses and enter a title.", "danger")
            return redirect(url_for(".assignments"))
        try:
            f = save_upload(request.files.get("attachment"), "doc", "assignments")
        except UploadError as e:
            flash(str(e), "danger")
            return redirect(url_for(".assignments"))
        tz = g.user["timezone"]
        due = request.form.get("due_at")
        aid = db.insert("assignments", {"course_id": course_id, "teacher_id": g.user["id"], "title": title,
                                        "instructions": request.form.get("instructions", "")[:10000], "attachment": f,
                                        "due_at": local_to_utc_iso(due, tz) if due else None,
                                        "max_marks": max(1, request.form.get("max_marks", type=int) or 10),
                                        "created_at": now_iso()})
        for s in db.all("SELECT student_id FROM enrollments WHERE course_id = ? AND teacher_id = ?", (course_id, g.user["id"])):
            notify_user(db, s["student_id"], f"New assignment: {title}", "", "/student/assignments")
        log_activity(db, "assignment.created", "assignment", aid)
        flash("Assignment created.", "success")
        return redirect(url_for(".assignments"))
    rows = db.all("SELECT a.*, c.title_en AS course, (SELECT COUNT(*) FROM submissions s WHERE s.assignment_id = a.id) AS subs, "
                  "(SELECT COUNT(*) FROM submissions s WHERE s.assignment_id = a.id AND s.marks IS NULL) AS ungraded "
                  "FROM assignments a JOIN courses c ON c.id = a.course_id WHERE a.teacher_id = ? ORDER BY a.id DESC",
                  (g.user["id"],))
    return render_template("teacher/assignments.html", rows=rows, courses=courses)


@bp.route("/assignments/<int:aid>", methods=["GET", "POST"])
def assignment(aid):
    db = get_db()
    a = db.one("SELECT * FROM assignments WHERE id = ? AND teacher_id = ?", (aid, g.user["id"]))
    if not a:
        abort(404)
    if request.method == "POST":
        sid = request.form.get("submission_id", type=int)
        sub = db.one("SELECT * FROM submissions WHERE id = ? AND assignment_id = ?", (sid, aid))
        if sub:
            marks = max(0, min(a["max_marks"], request.form.get("marks", type=int) or 0))
            db.update("submissions", sid, {"marks": marks, "feedback": request.form.get("feedback", "")[:3000],
                                           "graded_by": g.user["id"], "graded_at": now_iso()})
            notify_user(db, sub["student_id"], f"Assignment graded: {a['title']}", f"{marks}/{a['max_marks']}",
                        "/student/assignments")
            flash("Graded.", "success")
        return redirect(url_for(".assignment", aid=aid))
    subs = db.all("SELECT s.*, u.full_name FROM submissions s JOIN users u ON u.id = s.student_id "
                  "WHERE s.assignment_id = ? ORDER BY s.submitted_at", (aid,))
    return render_template("teacher/assignment.html", a=a, subs=subs)


# ---------------------------------------------------------------- quizzes / exams
@bp.route("/exams", methods=["GET", "POST"])
def exams():
    db = get_db()
    cids = teacher_course_ids(g.user["id"])
    courses = db.all(f"SELECT id, title_en FROM courses WHERE id IN ({','.join('?' * len(cids or [0]))})", cids or [0])
    if request.method == "POST":
        course_id = request.form.get("course_id", type=int)
        kind = request.form.get("kind")
        title = request.form.get("title", "").strip()[:200]
        if not _course_ok(course_id) or kind not in ("quiz", "mcq", "written", "final") or not title:
            flash("Fill in all required fields.", "danger")
            return redirect(url_for(".exams"))
        eid = db.insert("exams", {"course_id": course_id, "title": title, "kind": kind,
                                  "instructions": request.form.get("instructions", "")[:3000],
                                  "duration_min": max(1, min(300, request.form.get("duration_min", type=int) or 20)),
                                  "pass_percent": max(1, min(100, request.form.get("pass_percent", type=int) or 50)),
                                  "created_by": g.user["id"], "created_at": now_iso()})
        log_activity(db, "exam.created", "exam", eid)
        return redirect(url_for(".exam_edit", eid=eid))
    rows = db.all("SELECT e.*, c.title_en AS course, (SELECT COUNT(*) FROM questions q WHERE q.exam_id = e.id) AS nq "
                  "FROM exams e JOIN courses c ON c.id = e.course_id WHERE e.created_by = ? ORDER BY e.id DESC", (g.user["id"],))
    return render_template("teacher/exams.html", rows=rows, courses=courses)


@bp.route("/exams/<int:eid>", methods=["GET", "POST"])
def exam_edit(eid):
    db = get_db()
    exam = db.one("SELECT e.*, c.title_en AS course FROM exams e JOIN courses c ON c.id = e.course_id "
                  "WHERE e.id = ? AND e.created_by = ?", (eid, g.user["id"]))
    if not exam:
        abort(404)
    editable = exam["status"] == "draft"
    if request.method == "POST":
        action = request.form.get("action")
        if not editable:
            flash("This exam is locked after submission to Admin.", "warning")
        elif action == "add_question":
            err = add_question(db, eid, request.form)
            flash(err or "Question added.", "danger" if err else "success")
        elif action == "delete_question":
            db.execute("DELETE FROM questions WHERE id = ? AND exam_id = ?", (request.form.get("qid", type=int), eid))
        elif action == "submit":
            if not db.scalar("SELECT COUNT(*) AS n FROM questions WHERE exam_id = ?", (eid,)):
                flash("Add at least one question first.", "danger")
            else:
                db.update("exams", eid, {"status": "submitted"})
                log_activity(db, "exam.submitted_for_approval", "exam", eid)
                admin_alert("Exam submitted for approval", [exam["title"], f"Course: {exam['course']}",
                                                            f"Teacher: {g.user['full_name']}"],
                            current_app.config["SITE_URL"] + "/admin/exams")
                flash("Submitted to Admin for scheduling and approval.", "success")
        return redirect(url_for(".exam_edit", eid=eid))
    qs = db.all("SELECT * FROM questions WHERE exam_id = ? ORDER BY sort_order, id", (eid,))
    for q in qs:
        q["options"] = json.loads(q["options_json"] or "[]")
    return render_template("teacher/exam_edit.html", exam=exam, qs=qs, editable=editable)


@bp.route("/reviews")
def reviews():
    rows = get_db().all(
        "SELECT a.*, e.title, u.full_name FROM attempts a JOIN exams e ON e.id = a.exam_id JOIN users u ON u.id = a.student_id "
        "JOIN enrollments en ON en.student_id = a.student_id AND en.course_id = e.course_id "
        "WHERE a.status = 'awaiting_review' AND en.teacher_id = ? ORDER BY a.submitted_at", (g.user["id"],))
    return render_template("teacher/reviews.html", rows=rows)


@bp.route("/reviews/<int:att_id>", methods=["GET", "POST"])
def review(att_id):
    db = get_db()
    att = db.one("SELECT a.*, e.title, e.pass_percent, u.full_name FROM attempts a JOIN exams e ON e.id = a.exam_id "
                 "JOIN users u ON u.id = a.student_id JOIN enrollments en ON en.student_id = a.student_id "
                 "AND en.course_id = e.course_id WHERE a.id = ? AND en.teacher_id = ?", (att_id, g.user["id"]))
    if not att:
        abort(404)
    if request.method == "POST":
        marks = {k[2:]: v for k, v in request.form.items() if k.startswith("m_")}
        comments = {k[2:]: v for k, v in request.form.items() if k.startswith("c_")}
        try:
            res = review_attempt(db, att_id, marks, comments, g.user["id"])
            log_activity(db, "exam.reviewed", "attempt", att_id, f"{res['percent']}%")
            flash(f"Result saved: {res['percent']}% ({'Passed' if res['passed'] else 'Not passed'}).", "success")
        except WorkflowError as e:
            flash(str(e), "danger")
        return redirect(url_for(".reviews"))
    answers = db.all("SELECT an.*, q.body, q.qtype, q.marks, q.options_json, q.correct_index FROM answers an "
                     "JOIN questions q ON q.id = an.question_id WHERE an.attempt_id = ? ORDER BY q.sort_order, q.id", (att_id,))
    for a in answers:
        a["options"] = json.loads(a["options_json"] or "[]")
    return render_template("teacher/review.html", att=att, answers=answers)


@bp.route("/performance")
def performance():
    db = get_db()
    rows = _my_students(db)
    for r in rows:
        r["avg"] = db.scalar("SELECT AVG(a.percent) AS v FROM attempts a JOIN exams e ON e.id = a.exam_id "
                             "WHERE a.student_id = ? AND e.course_id = ? AND a.status = 'graded'", (r["id"], r["course_id"]))
        att = db.one("SELECT SUM(CASE WHEN status IN ('present','late') THEN 1 ELSE 0 END) AS p, COUNT(*) AS n "
                     "FROM attendance WHERE student_id = ?", (r["id"],))
        r["attendance"] = round(100 * (att["p"] or 0) / att["n"]) if att["n"] else None
        r["assign"] = db.scalar("SELECT AVG(100.0 * s.marks / a.max_marks) AS v FROM submissions s JOIN assignments a "
                                "ON a.id = s.assignment_id WHERE s.student_id = ? AND a.course_id = ? AND s.marks IS NOT NULL",
                                (r["id"], r["course_id"]))
    return render_template("teacher/performance.html", rows=rows)


@bp.route("/materials", methods=["GET", "POST"])
def materials():
    db = get_db()
    cids = teacher_course_ids(g.user["id"])
    courses = db.all(f"SELECT id, title_en FROM courses WHERE id IN ({','.join('?' * len(cids or [0]))})", cids or [0])
    if request.method == "POST":
        course_id = request.form.get("course_id", type=int)
        title = request.form.get("title", "").strip()[:200]
        if not _course_ok(course_id) or not title:
            flash("Choose a course and title.", "danger")
            return redirect(url_for(".materials"))
        try:
            f = save_upload(request.files.get("file"), "doc", "library")
        except UploadError as e:
            flash(str(e), "danger")
            return redirect(url_for(".materials"))
        url = request.form.get("external_url", "").strip()[:500]
        if not f and not url.startswith("https://"):
            flash("Attach a file or provide an https link.", "danger")
            return redirect(url_for(".materials"))
        lid = db.insert("library_items", {"title": title, "category": request.form.get("category", "Notes")[:60],
                                          "description": request.form.get("description", "")[:2000], "file": f,
                                          "external_url": url or None, "course_id": course_id, "access": "enrolled",
                                          "is_published": 0, "uploaded_by": g.user["id"], "created_at": now_iso()})
        log_activity(db, "material.uploaded", "library_item", lid)
        flash("Uploaded. It will be visible to students after Admin publishes it.", "success")
        return redirect(url_for(".materials"))
    rows = db.all("SELECT l.*, c.title_en AS course FROM library_items l LEFT JOIN courses c ON c.id = l.course_id "
                  "WHERE l.uploaded_by = ? OR (l.is_published = 1 AND (l.course_id IS NULL OR l.course_id IN "
                  f"({','.join('?' * len(cids or [0]))}))) ORDER BY l.id DESC", (g.user["id"], *(cids or [0])))
    return render_template("teacher/materials.html", rows=rows, courses=courses)


@bp.route("/completions", methods=["GET", "POST"])
def completions():
    db = get_db()
    if request.method == "POST":
        try:
            request_certificate(db, request.form.get("enrollment_id", type=int), g.user["id"],
                                request.form.get("note", ""))
            flash("Completion confirmed. Certificate permission request sent to Admin.", "success")
        except WorkflowError as e:
            flash(str(e), "danger")
        return redirect(url_for(".completions"))
    rows = _my_students(db)
    for r in rows:
        r["final"] = passing_final_attempt(db, r["id"], r["course_id"])
        r["cert"] = db.one("SELECT status, cert_code FROM certificates WHERE enrollment_id = ? ORDER BY id DESC LIMIT 1",
                           (r["enrollment_id"],))
    return render_template("teacher/completions.html", rows=rows)


@bp.route("/announcements")
def announcements():
    notices = get_db().all("SELECT * FROM notices WHERE is_published = 1 AND audience IN ('public','teachers','all_users') "
                           "ORDER BY pinned DESC, created_at DESC")
    return render_template("teacher/announcements.html", notices=notices)


@bp.route("/notifications")
def notifications():
    db = get_db()
    rows = db.all("SELECT * FROM user_notifications WHERE user_id = ? ORDER BY id DESC LIMIT 100", (g.user["id"],))
    db.execute("UPDATE user_notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (now_iso(), g.user["id"]))
    return render_template("partials/notifications_page.html", rows=rows, portal="teacher")


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    from ..i18n import LANGS
    from ..util import TIMEZONES

    db = get_db()
    if request.method == "POST":
        data = {"whatsapp": request.form.get("whatsapp", "").strip()[:40]}
        if request.form.get("language") in LANGS:
            data["language"] = request.form["language"]
        if request.form.get("timezone") in TIMEZONES:
            data["timezone"] = request.form["timezone"]
        db.update("users", g.user["id"], data)
        from flask import session

        session["lang"] = data.get("language", session.get("lang"))
        flash("Saved.", "success")
        return redirect(url_for(".profile"))
    return render_template("teacher/profile.html", timezones=TIMEZONES, tc=g.teacher)


@bp.route("/support", methods=["GET", "POST"])
def support():
    return tickets_view("teacher")


@bp.route("/support/<int:tid>", methods=["GET", "POST"])
def ticket(tid):
    return ticket_view("teacher", tid)
