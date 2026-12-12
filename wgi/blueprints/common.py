"""Helpers shared by the portals: file access rules, exports, enrollment lookups."""
from __future__ import annotations

from flask import Response, g

from ..db import get_db
from ..security import has_perm
from ..services.pdfs import table_pdf, table_xlsx
from ..util import get_setting


def is_public_file(stored: str) -> bool:
    db = get_db()
    branding = {get_setting(db, k, "") for k in ("logo_file", "ceo_photo_file")} - {""}
    if stored in branding:
        return True
    return bool(db.scalar("SELECT 1 FROM library_items WHERE file = ? AND access = 'public' AND is_published = 1",
                          (stored,)))


def enrolled_course_ids(student_id: int) -> list[int]:
    return [r["course_id"] for r in get_db().all(
        "SELECT course_id FROM enrollments WHERE student_id = ? AND status != 'withdrawn'", (student_id,))]


def teacher_course_ids(teacher_id: int) -> list[int]:
    rows = get_db().all(
        "SELECT DISTINCT course_id FROM classes WHERE teacher_id = ? UNION "
        "SELECT DISTINCT course_id FROM enrollments WHERE teacher_id = ?", (teacher_id, teacher_id))
    return [r["course_id"] for r in rows]


def can_access_file(stored: str) -> bool:
    """Authorisation for /media/<file>: owner, staff with permission, or entitled learners."""
    u = g.user
    if not u:
        return False
    if u["role"] in ("superadmin", "admin"):
        return True
    if is_public_file(stored):
        return True
    db = get_db()
    uid = u["id"]
    if u["photo"] == stored:
        return True
    # own uploads
    owned = db.scalar(
        "SELECT 1 FROM fee_records WHERE receipt_file = ? AND student_id = ? UNION "
        "SELECT 1 FROM submissions WHERE attachment = ? AND student_id = ? UNION "
        "SELECT 1 FROM teachers WHERE certificates_file = ? AND user_id = ?",
        (stored, uid, stored, uid, stored, uid))
    if owned:
        return True
    if u["role"] == "student":
        cids = enrolled_course_ids(uid)
        lib = db.one("SELECT * FROM library_items WHERE file = ? AND is_published = 1", (stored,))
        if lib and (lib["access"] == "students" or lib["course_id"] in cids or
                    (lib["access"] == "enrolled" and lib["course_id"] is None and cids)):
            return True
        asg = db.one("SELECT course_id FROM assignments WHERE attachment = ?", (stored,))
        return bool(asg and asg["course_id"] in cids)
    if u["role"] == "teacher":
        cids = teacher_course_ids(uid)
        if db.scalar("SELECT 1 FROM library_items WHERE file = ? AND (uploaded_by = ? OR is_published = 1)",
                     (stored, uid)):
            return True
        if db.scalar("SELECT 1 FROM assignments WHERE attachment = ? AND teacher_id = ?", (stored, uid)):
            return True
        # submissions and photos of the teacher's own students
        sub = db.one("SELECT a.course_id FROM submissions s JOIN assignments a ON a.id = s.assignment_id "
                     "WHERE s.attachment = ?", (stored,))
        if sub and sub["course_id"] in cids:
            return True
        return bool(db.scalar(
            "SELECT 1 FROM users u JOIN enrollments e ON e.student_id = u.id WHERE u.photo = ? AND e.teacher_id = ?",
            (stored, uid)))
    return False


def export_response(fmt: str, title: str, headers: list[str], rows: list[list]):
    safe = "".join(c if c.isalnum() else "-" for c in title.lower()).strip("-")
    if fmt == "xlsx":
        return Response(table_xlsx(title, headers, rows),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={safe}.xlsx"})
    return Response(table_pdf(title, headers, rows), mimetype="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename={safe}.pdf"})


def staff_can(perm: str) -> bool:
    return has_perm(g.user, perm)
