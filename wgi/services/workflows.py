"""Business workflows shared by the portals (admission, grading, certificates)."""
from __future__ import annotations

import json

from flask import current_app

from ..util import log_activity, next_sequential_code, notify_user, now_iso, random_code
from .notify import admin_alert, send_email, send_whatsapp


class WorkflowError(ValueError):
    pass


# ------------------------------------------------------------------ admissions
def approve_student(db, user_id: int, course_id: int | None = None) -> str:
    user = db.one("SELECT * FROM users WHERE id = ? AND role = 'student'", (user_id,))
    if not user or user["status"] != "pending":
        raise WorkflowError("Only pending, email-verified applications can be approved.")
    st = db.one("SELECT * FROM students WHERE user_id = ?", (user_id,))
    code = st["student_code"] or next_sequential_code(db, "students", "student_code", "WGI-S")
    db.execute("UPDATE students SET student_code = ?, admitted_at = ? WHERE user_id = ?", (code, now_iso(), user_id))
    db.update("users", user_id, {"status": "active"})
    cid = course_id or st["requested_course_id"]
    if cid and not db.scalar("SELECT 1 FROM enrollments WHERE student_id = ? AND course_id = ?", (user_id, cid)):
        db.insert("enrollments", {"student_id": user_id, "course_id": cid, "enrolled_at": now_iso()})
    course = db.one("SELECT title_en FROM courses WHERE id = ?", (cid,)) if cid else None
    log_activity(db, "admission.approved", "user", user_id, f"Student ID {code}")
    notify_user(db, user_id, "Welcome to the academy!", f"Your Student ID is {code}.", "/student")
    send_email(user["email"], "Welcome to World Global Institute & Quran Academy",
               f"Assalamu Alaikum {user['full_name']}, welcome!",
               ["Your admission has been approved and your Student Portal is now active.",
                f"Student ID: {code}", f"Course: {course['title_en'] if course else '—'}",
                "Your class schedule will appear in the portal once the academy assigns your teacher."],
               cta=("Log in to your portal", current_app.config["SITE_URL"] + "/login"))
    if user["whatsapp"]:
        send_whatsapp(user["whatsapp"], f"Your admission to WGI & Quran Academy is approved. Student ID: {code}")
    return code


def reject_user(db, user_id: int, reason: str) -> None:
    user = db.one("SELECT * FROM users WHERE id = ?", (user_id,))
    if not user or user["role"] not in ("student", "teacher") or user["status"] not in ("pending", "unverified"):
        raise WorkflowError("This application cannot be rejected in its current state.")
    db.update("users", user_id, {"status": "rejected", "rejection_reason": reason[:500]})
    log_activity(db, f"{user['role']}.rejected", "user", user_id, reason)
    send_email(user["email"], "Update on your application", f"Dear {user['full_name']},",
               ["Thank you for applying to World Global Institute & Quran Academy.",
                "We are unable to approve your application at this time.",
                *( [f"Reason: {reason}"] if reason else []),
                "You are welcome to contact us on WhatsApp 0334-0600315 for more information."])


def approve_teacher(db, user_id: int) -> str:
    user = db.one("SELECT * FROM users WHERE id = ? AND role = 'teacher'", (user_id,))
    if not user or user["status"] != "pending":
        raise WorkflowError("Only pending, email-verified teacher applications can be approved.")
    code = next_sequential_code(db, "teachers", "teacher_code", "WGI-T")
    db.execute("UPDATE teachers SET teacher_code = ?, approved_at = ? WHERE user_id = ?", (code, now_iso(), user_id))
    db.update("users", user_id, {"status": "active"})
    log_activity(db, "teacher.approved", "user", user_id, code)
    notify_user(db, user_id, "Your Teacher Portal is active", f"Teacher ID: {code}", "/teacher")
    send_email(user["email"], "Your teacher application is approved", f"Assalamu Alaikum {user['full_name']},",
               ["Your application has been approved and your Teacher Portal is now active.", f"Teacher ID: {code}",
                "The administration will assign your classes and students."],
               cta=("Log in", current_app.config["SITE_URL"] + "/login"))
    return code


# ------------------------------------------------------------------ exams
def exam_open_for(db, exam, student_id: int) -> tuple[bool, str]:
    from ..util import parse_iso, utcnow

    if exam["status"] != "approved":
        return False, "This exam is not open."
    now = utcnow()
    if exam["opens_at"] and parse_iso(exam["opens_at"]) > now:
        return False, "This exam has not opened yet."
    if exam["closes_at"] and parse_iso(exam["closes_at"]) < now:
        return False, "This exam is closed."
    if not db.scalar("SELECT 1 FROM enrollments WHERE student_id = ? AND course_id = ? AND status != 'withdrawn'",
                     (student_id, exam["course_id"])):
        return False, "You are not enrolled in this course."
    used = db.scalar("SELECT COUNT(*) AS n FROM attempts WHERE exam_id = ? AND student_id = ? AND status != 'in_progress'",
                     (exam["id"], student_id)) or 0
    if used >= exam["max_attempts"]:
        return False, "You have used all attempts for this exam."
    return True, "ok"


def finalize_attempt(db, attempt_id: int, responses: dict) -> dict:
    """Save answers, auto-mark MCQs, and set status. responses: {question_id: value}."""
    att = db.one("SELECT * FROM attempts WHERE id = ?", (attempt_id,))
    if not att or att["status"] != "in_progress":
        raise WorkflowError("This attempt has already been submitted.")
    qs = db.all("SELECT * FROM questions WHERE exam_id = ? ORDER BY sort_order, id", (att["exam_id"],))
    auto, max_score, has_written = 0, 0, False
    for q in qs:
        max_score += q["marks"]
        val = responses.get(str(q["id"]))
        if q["qtype"] == "mcq":
            sel = int(val) if (val is not None and str(val).isdigit()) else None
            awarded = q["marks"] if sel is not None and sel == q["correct_index"] else 0
            auto += awarded
            db.insert("answers", {"attempt_id": attempt_id, "question_id": q["id"], "selected_index": sel,
                                  "marks_awarded": awarded})
        else:
            has_written = True
            db.insert("answers", {"attempt_id": attempt_id, "question_id": q["id"],
                                  "text_answer": (val or "")[:10000]})
    data = {"submitted_at": now_iso(), "auto_score": auto, "max_score": max_score}
    if has_written:
        data["status"] = "awaiting_review"
    else:
        exam = db.one("SELECT pass_percent FROM exams WHERE id = ?", (att["exam_id"],))
        pct = round(100 * auto / max_score) if max_score else 0
        data.update({"status": "graded", "percent": pct, "passed": 1 if pct >= exam["pass_percent"] else 0})
    db.update("attempts", attempt_id, data)
    return {**att, **data}


def review_attempt(db, attempt_id: int, marks: dict, comments: dict, reviewer_id: int) -> dict:
    att = db.one("SELECT * FROM attempts WHERE id = ?", (attempt_id,))
    if not att or att["status"] != "awaiting_review":
        raise WorkflowError("This attempt is not awaiting review.")
    manual = 0
    for a in db.all("SELECT a.*, q.marks AS qmarks FROM answers a JOIN questions q ON q.id = a.question_id "
                    "WHERE a.attempt_id = ? AND q.qtype = 'written'", (attempt_id,)):
        m = max(0, min(int(marks.get(str(a["question_id"]), 0) or 0), a["qmarks"]))
        manual += m
        db.update("answers", a["id"], {"marks_awarded": m, "reviewer_comment": (comments.get(str(a["question_id"])) or "")[:2000]})
    exam = db.one("SELECT * FROM exams WHERE id = ?", (att["exam_id"],))
    total = att["auto_score"] + manual
    pct = round(100 * total / att["max_score"]) if att["max_score"] else 0
    passed = 1 if pct >= exam["pass_percent"] else 0
    db.update("attempts", attempt_id, {"manual_score": manual, "percent": pct, "passed": passed,
                                       "status": "graded", "reviewed_by": reviewer_id})
    notify_user(db, att["student_id"], f"Result published: {exam['title']}", f"Score: {pct}%", "/student/results")
    return {"percent": pct, "passed": passed}


def passing_final_attempt(db, student_id: int, course_id: int):
    return db.one(
        "SELECT a.* FROM attempts a JOIN exams e ON e.id = a.exam_id WHERE a.student_id = ? AND e.course_id = ? "
        "AND e.kind = 'final' AND a.status = 'graded' AND a.passed = 1 ORDER BY a.percent DESC LIMIT 1",
        (student_id, course_id))


# ------------------------------------------------------------------ certificates
def request_certificate(db, enrollment_id: int, teacher_id: int, note: str = "") -> int:
    """Teacher confirms course completion -> certificate permission request to Admin."""
    enr = db.one("SELECT * FROM enrollments WHERE id = ?", (enrollment_id,))
    if not enr:
        raise WorkflowError("Enrollment not found.")
    if enr["teacher_id"] != teacher_id:
        raise WorkflowError("You can only confirm completion for your own students.")
    final = passing_final_attempt(db, enr["student_id"], enr["course_id"])
    if not final:
        raise WorkflowError("The student has not yet passed the final examination for this course.")
    if db.scalar("SELECT 1 FROM certificates WHERE enrollment_id = ? AND status != 'rejected'", (enrollment_id,)):
        raise WorkflowError("A certificate request already exists for this enrollment.")
    db.execute("DELETE FROM certificates WHERE enrollment_id = ? AND status = 'rejected'", (enrollment_id,))
    db.update("enrollments", enrollment_id, {"teacher_confirmed_at": now_iso(), "status": "completed",
                                             "completed_at": now_iso(), "progress": 100})
    cid = db.insert("certificates", {"student_id": enr["student_id"], "course_id": enr["course_id"],
                                     "enrollment_id": enrollment_id, "final_attempt_id": final["id"],
                                     "status": "requested", "requested_by": teacher_id, "requested_at": now_iso(),
                                     "note": note[:500]})
    log_activity(db, "certificate.requested", "certificate", cid)
    st = db.one("SELECT full_name FROM users WHERE id = ?", (enr["student_id"],))
    admin_alert("Certificate permission requested", [f"Student: {st['full_name']}", f"Final exam: {final['percent']}%"],
                current_app.config["SITE_URL"] + "/admin/certificates")
    return cid


def approve_certificate(db, cert_id: int, admin_id: int) -> None:
    c = db.one("SELECT * FROM certificates WHERE id = ?", (cert_id,))
    if not c or c["status"] != "requested":
        raise WorkflowError("Only requested certificates can be approved.")
    db.update("certificates", cert_id, {"status": "approved", "approved_by": admin_id, "approved_at": now_iso()})
    log_activity(db, "certificate.approved", "certificate", cert_id)


def issue_certificate(db, cert_id: int, issuer_id: int) -> str:
    c = db.one("SELECT * FROM certificates WHERE id = ?", (cert_id,))
    if not c or c["status"] != "approved":
        raise WorkflowError("A certificate can only be issued after Admin approval.")
    if not passing_final_attempt(db, c["student_id"], c["course_id"]):
        raise WorkflowError("Passing final examination result not found.")
    code = None
    while not code or db.scalar("SELECT 1 FROM certificates WHERE cert_code = ?", (code,)):
        code = f"WGIC-{now_iso()[:4]}-{random_code(8)}"
    st = db.one("SELECT * FROM users WHERE id = ?", (c["student_id"],))
    course = db.one("SELECT title_en FROM courses WHERE id = ?", (c["course_id"],))
    db.update("certificates", cert_id, {"status": "issued", "cert_code": code, "issued_by": issuer_id,
                                        "issued_at": now_iso(), "student_name_snapshot": st["full_name"],
                                        "course_name_snapshot": course["title_en"]})
    log_activity(db, "certificate.issued", "certificate", cert_id, code)
    notify_user(db, st["id"], "Your certificate has been issued", f"Certificate ID: {code}", "/student/certificates")
    send_email(st["email"], "Your certificate is ready", f"Congratulations {st['full_name']}!",
               [f"Your certificate for {course['title_en']} has been issued.", f"Certificate ID: {code}",
                "Download it from your Student Portal. Anyone can verify it on our website."],
               cta=("Verify certificate", current_app.config["SITE_URL"] + f"/verify/{code}"))
    return code


def add_question(db, eid: int, form) -> str | None:
    """Add a question to an exam from form data. Returns an error message or None."""
    qtype = form.get("qtype")
    body = (form.get("body") or "").strip()[:3000]
    try:
        marks = max(1, min(100, int(form.get("marks") or 1)))
    except ValueError:
        marks = 1
    order = (db.scalar("SELECT COUNT(*) AS n FROM questions WHERE exam_id = ?", (eid,)) or 0) + 1
    if not body:
        return "Enter the question text."
    if qtype == "mcq":
        opts = [o.strip()[:300] for o in form.getlist("options") if o.strip()]
        ci = form.get("correct_index")
        ci = int(ci) if ci not in (None, "") and str(ci).isdigit() else None
        if len(opts) < 2 or ci is None or ci >= len(opts):
            return "An MCQ needs at least 2 options and the correct answer."
        db.insert("questions", {"exam_id": eid, "qtype": "mcq", "body": body, "options_json": json.dumps(opts),
                                "correct_index": ci, "marks": marks, "sort_order": order})
    elif qtype == "written":
        db.insert("questions", {"exam_id": eid, "qtype": "written", "body": body, "marks": marks, "sort_order": order})
    else:
        return "Choose a question type."
    return None
