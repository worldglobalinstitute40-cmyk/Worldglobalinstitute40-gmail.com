"""End-to-end tests of the main workflows, roles and security controls."""
from __future__ import annotations

import io
import re

import pytest
from PIL import Image

from wgi import create_app
from wgi.db import get_db
from wgi.seed import seed_base
from wgi.security import hash_password
from wgi.util import iso_in, now_iso

ADMIN_EMAIL = "worldglobalinstitute40@gmail.com"
ADMIN_PW = "Sup3rSecret!"


def png_bytes(color=(6, 78, 59)):
    buf = io.BytesIO()
    Image.new("RGB", (120, 150), color).save(buf, "PNG")
    buf.seek(0)
    return buf


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        "TESTING": True, "SECRET_KEY": "test-secret", "DATABASE_URL": f"sqlite:///{tmp_path / 'test.db'}",
        "UPLOAD_DIR": str(tmp_path / "uploads"), "BACKUP_DIR": str(tmp_path / "backups"),
        "CSRF_DISABLED": True, "RATE_LIMIT_DISABLED": True, "SESSION_COOKIE_SECURE": False,
        "SITE_URL": "https://academy.test",
    })
    with app.app_context():
        db = get_db()
        db.migrate()
        seed_base(db)
        import secrets as s

        db.insert("users", {"email": ADMIN_EMAIL, "password_hash": hash_password(ADMIN_PW), "role": "superadmin",
                            "status": "active", "full_name": "Super Admin", "language": "en", "timezone": "Asia/Karachi",
                            "session_nonce": s.token_hex(8), "created_at": now_iso(), "email_verified_at": now_iso()})
        db.commit()
    return app


def outbox(app):
    return app.extensions.setdefault("outbox", [])


def last_code(app, to):
    for m in reversed(outbox(app)):
        if m["to"].lower() == to.lower() and m["code"]:
            return m["code"]
    raise AssertionError(f"no code sent to {to}")


def login(client, app, email, pw, admin=False):
    r = client.post("/login", data={"email": email, "password": pw})
    if admin:
        assert r.status_code == 302 and "/login/verify" in r.location
        r = client.post("/login/verify", data={"code": last_code(app, email)})
    assert r.status_code == 302, r.data[:500]
    return r


def register_student(client, app, email="amina@example.org", course_slug="tajweed-ul-quran"):
    with app.app_context():
        cid = get_db().scalar("SELECT id FROM courses WHERE slug = ?", (course_slug,))
    r = client.post("/admission", data={
        "full_name": "Amina Khan", "email": email, "whatsapp": "+44 7700 900123", "country": "United Kingdom",
        "city": "Birmingham", "language": "ur", "timezone": "Europe/London", "course_id": cid,
        "education": "Grade 9", "password": "Passw0rd!", "password2": "Passw0rd!", "consent": "1",
        "photo": (png_bytes(), "me.png")}, content_type="multipart/form-data")
    assert r.status_code == 302 and r.location.endswith("/verify-email"), r.data[:800]
    r = client.post("/verify-email", data={"code": last_code(app, email)})
    assert r.status_code == 200 and b"pending" in r.data.lower()
    with app.app_context():
        return get_db().one("SELECT * FROM users WHERE email = ?", (email,)), cid


def register_teacher(client, app, email="ustadh@example.org"):
    with app.app_context():
        cid = get_db().scalar("SELECT id FROM courses WHERE slug = 'tajweed-ul-quran'")
    r = client.post("/teach", data={
        "full_name": "Qari Bilal", "email": email, "whatsapp": "+92 300 1234567", "country": "Pakistan", "city": "Peshawar",
        "gender": "male", "language": "ps", "timezone": "Asia/Karachi", "qualifications": "MA Islamiyat",
        "islamic_qualifications": "Hafiz, Qari", "experience": "8 years", "courses": [str(cid)],
        "teaching_languages": ["Urdu", "Pashto"], "password": "Teach3rPass", "password2": "Teach3rPass", "consent": "1",
        "photo": (png_bytes((200, 160, 40)), "t.png")}, content_type="multipart/form-data")
    assert r.status_code == 302, r.data[:800]
    client.post("/verify-email", data={"code": last_code(app, email)})
    with app.app_context():
        return get_db().one("SELECT * FROM users WHERE email = ?", (email,))


# ----------------------------------------------------------------------------- public
def test_public_pages_all_languages(app):
    c = app.test_client()
    for lang in ("en", "ur", "ps", "ar"):
        c.get(f"/lang/{lang}")
        for path in ("/", "/courses", "/courses/noorani-qaida", "/medical-billing", "/about", "/contact", "/notices",
                     "/library", "/demo", "/verify", "/admission", "/teach", "/login", "/forgot"):
            r = c.get(path)
            assert r.status_code == 200, (lang, path)
        html = c.get("/").data.decode()
        assert f'lang="{lang}"' in html
        assert ('dir="rtl"' in html) == (lang in ("ur", "ps", "ar"))


def test_homepage_content_rules(app):
    html = app.test_client().get("/").data.decode()
    assert "Hafeez Ullah" in html and "The Medical Billing Key" in html
    assert "0334-0600315" in html and "Worldglobalinstitute40@gmail.com" in html
    # sensitive payment details and fees must not be on the homepage
    assert "PK50ALFH5843005002716039" not in html and "Bin Ghazi" not in html
    assert "testimonials will appear" in html.lower()  # no invented testimonials


def test_fee_hidden_by_default(app):
    with app.app_context():
        db = get_db()
        db.execute("UPDATE courses SET fee_amount = 5000 WHERE slug = 'noorani-qaida'")
        db.commit()
    html = app.test_client().get("/courses/noorani-qaida").data.decode()
    assert "5,000" not in html


# ----------------------------------------------------------------------------- full academic lifecycle
def test_full_lifecycle(app):
    sc, tc, ac = app.test_client(), app.test_client(), app.test_client()

    student, course_id = register_student(sc, app)
    assert student["status"] == "pending" and student["email_verified_at"]
    with app.app_context():
        log = get_db().all("SELECT * FROM notification_log")
    assert any(l["channel"] == "email" and l["recipient"].lower() == ADMIN_EMAIL for l in log)
    assert any(l["channel"] == "whatsapp" and l["recipient"] == "923340600315" and l["status"] == "not_configured" for l in log)
    assert all("Code: 1" not in (l["body"] or "") for l in log)  # OTPs never stored in the log

    r = sc.post("/login", data={"email": "amina@example.org", "password": "Passw0rd!"})
    assert b"pending" in r.data.lower()  # cannot log in before approval

    teacher = register_teacher(tc, app)
    assert teacher["status"] == "pending"

    login(ac, app, ADMIN_EMAIL, ADMIN_PW, admin=True)
    assert ac.get("/admin/").status_code == 200
    assert b"Amina Khan" in ac.get("/admin/admissions").data
    ac.post(f"/admin/admissions/{student['id']}", data={"action": "approve", "course_id": course_id})
    ac.post(f"/admin/teachers/{teacher['id']}", data={"action": "approve"})
    with app.app_context():
        db = get_db()
        code = db.scalar("SELECT student_code FROM students WHERE user_id = ?", (student["id"],))
        assert re.match(r"WGI-S-\d{4}-00001", code)
        assert db.scalar("SELECT status FROM users WHERE id = ?", (teacher["id"],)) == "active"
    assert any("Welcome" in m["subject"] for m in outbox(app))

    login(sc, app, "amina@example.org", "Passw0rd!")
    login(tc, app, "ustadh@example.org", "Teach3rPass")
    assert sc.get("/student/").status_code == 200
    assert tc.get("/teacher/").status_code == 200

    # admin schedules a weekly class (teacher cannot)
    assert tc.post("/admin/classes/new", data={}).status_code == 403
    r = ac.post("/admin/classes/new", data={
        "title": "Tajweed Group A", "course_id": course_id, "teacher_id": teacher["id"], "platform": "zoom",
        "meeting_link": "https://zoom.us/j/123", "starts_at": "2030-01-06T18:00", "duration_min": 30,
        "repeat_weekly": "1", "status": "scheduled", "students": [str(student["id"])], "email_participants": "1"})
    assert r.status_code == 302
    tt = sc.get("/student/timetable").data.decode()
    assert "Tajweed Group A" in tt and 'data-utc="2030-01-06T13:00:00"' in tt  # 18:00 PKT == 13:00 UTC
    assert b"Tajweed Group A" in tc.get("/teacher/classes").data
    with app.app_context():
        cls_id = get_db().scalar("SELECT id FROM classes")
    tc.post(f"/teacher/classes/{cls_id}/attendance", data={"date": "2030-01-06", f"s_{student['id']}": "present"})
    assert b"present" in sc.get("/student/attendance").data

    # assignment
    tc.post("/teacher/assignments", data={"course_id": course_id, "title": "Makharij worksheet", "max_marks": 10})
    with app.app_context():
        aid = get_db().scalar("SELECT id FROM assignments")
    sc.post(f"/student/assignments/{aid}", data={"body": "My answers"})
    with app.app_context():
        sid = get_db().scalar("SELECT id FROM submissions")
    tc.post(f"/teacher/assignments/{aid}", data={"submission_id": sid, "marks": 9, "feedback": "Excellent"})
    assert b"9 / 10" in sc.get("/student/assignments").data

    # final exam: teacher creates -> admin approves -> student takes -> teacher reviews
    tc.post("/teacher/exams", data={"course_id": course_id, "kind": "final", "title": "Tajweed Final",
                                    "duration_min": 30, "pass_percent": 60})
    with app.app_context():
        eid = get_db().scalar("SELECT id FROM exams")
    tc.post(f"/teacher/exams/{eid}", data={"action": "add_question", "qtype": "mcq", "body": "How many makharij?",
                                            "options": ["5", "17", "29"], "correct_index": "1", "marks": "2"})
    tc.post(f"/teacher/exams/{eid}", data={"action": "add_question", "qtype": "written", "body": "Explain ikhfa.",
                                            "marks": "3"})
    # student cannot start a draft exam
    sc.post(f"/student/exams/{eid}/start")
    with app.app_context():
        assert get_db().scalar("SELECT COUNT(*) AS n FROM attempts") == 0
    tc.post(f"/teacher/exams/{eid}", data={"action": "submit"})
    ac.post(f"/admin/exams/{eid}", data={"action": "approve", "opens_at": "", "closes_at": "", "max_attempts": 1,
                                         "duration_min": 30, "pass_percent": 60})
    r = sc.post(f"/student/exams/{eid}/start")
    att_path = r.location
    with app.app_context():
        db = get_db()
        qs = db.all("SELECT id, qtype FROM questions WHERE exam_id = ? ORDER BY id", (eid,))
        att_id = db.scalar("SELECT id FROM attempts")
    take = sc.get(att_path).data.decode()
    assert "How many makharij?" in take and "correct_index" not in take
    sc.post(att_path, data={f"q_{qs[0]['id']}": "1", f"q_{qs[1]['id']}": "Hiding the noon sound..."})
    with app.app_context():
        att = get_db().one("SELECT * FROM attempts WHERE id = ?", (att_id,))
    assert att["status"] == "awaiting_review" and att["auto_score"] == 2
    # cannot request certificate before passing
    r = tc.post("/teacher/completions", data={"enrollment_id": 1}, follow_redirects=True)
    assert b"not yet passed" in r.data
    tc.post(f"/teacher/reviews/{att_id}", data={f"m_{qs[1]['id']}": "3", f"c_{qs[1]['id']}": "Good"})
    with app.app_context():
        att = get_db().one("SELECT * FROM attempts WHERE id = ?", (att_id,))
        enr_id = get_db().scalar("SELECT id FROM enrollments WHERE student_id = ?", (student["id"],))
    assert att["status"] == "graded" and att["percent"] == 100 and att["passed"] == 1

    # certificate workflow
    tc.post("/teacher/completions", data={"enrollment_id": enr_id})
    with app.app_context():
        cert = get_db().one("SELECT * FROM certificates")
    assert cert["status"] == "requested" and cert["cert_code"] is None
    ac.post("/admin/certificates", data={"id": cert["id"], "action": "issue"})  # not allowed before approval
    with app.app_context():
        assert get_db().scalar("SELECT status FROM certificates") == "requested"
    ac.post("/admin/certificates", data={"id": cert["id"], "action": "approve"})
    ac.post("/admin/certificates", data={"id": cert["id"], "action": "issue"})
    with app.app_context():
        cert = get_db().one("SELECT * FROM certificates")
    assert cert["status"] == "issued" and cert["cert_code"].startswith("WGIC-")
    pdf = sc.get(f"/student/certificates/{cert['cert_code']}.pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    pub = app.test_client()
    assert b"Valid certificate" in pub.get(f"/verify/{cert['cert_code']}").data
    assert b"No valid certificate" in pub.get("/verify/WGIC-2026-FAKE1234").data
    ac.post("/admin/certificates", data={"id": cert["id"], "action": "revoke", "note": "test"})
    assert b"revoked" in pub.get(f"/verify/{cert['cert_code']}").data

    # ID card
    card = sc.get("/student/id-card.pdf")
    assert card.status_code == 200 and card.data.startswith(b"%PDF")
    assert b"Valid Student ID" in pub.get(f"/verify-student/{code}").data
    assert b"Amina Khan" not in pub.get(f"/verify-student/{code}").data  # name masked publicly

    # fees: admin records -> student uploads receipt -> admin verifies
    ac.post("/admin/fees", data={"action": "create", "period": "2030-01", "amount": 4000, "currency": "PKR",
                                 "course_id": course_id, "student_id": student["id"], "email_reminder": "1"})
    fees_html = sc.get("/student/fees").data.decode()
    assert "PK50ALFH5843005002716039" in fees_html and "Bin Ghazi Trader" in fees_html
    with app.app_context():
        fid = get_db().scalar("SELECT id FROM fee_records")
        mid = get_db().scalar("SELECT id FROM payment_methods WHERE kind = 'easypaisa'")
    sc.post("/student/fees", data={"fee_id": fid, "method_id": mid, "reference": "TX123",
                                   "receipt": (png_bytes(), "r.png")}, content_type="multipart/form-data")
    ac.post("/admin/fees", data={"action": "verify", "fee_id": fid})
    with app.app_context():
        assert get_db().scalar("SELECT status FROM fee_records") == "verified"

    # support ticket
    sc.post("/student/support", data={"subject": "Class time", "body": "Can we move the class?", "category": "classes"})
    with app.app_context():
        tid = get_db().scalar("SELECT id FROM tickets")
        tcode = get_db().scalar("SELECT ticket_code FROM tickets")
    assert tcode.startswith("TKT-")
    ac.post(f"/admin/tickets/{tid}", data={"body": "Yes, done.", "status": "resolved"})
    assert b"Yes, done." in sc.get(f"/student/support/{tid}").data

    # every portal page renders for each role
    for path in ["/student/", "/student/profile", "/student/id-card", "/student/courses", "/student/timetable",
                 "/student/attendance", "/student/assignments", f"/student/assignments/{aid}", "/student/exams",
                 "/student/results", "/student/progress", "/student/library", "/student/lessons", "/student/fees",
                 "/student/certificates", "/student/announcements", "/student/notifications", "/student/support"]:
        assert sc.get(path).status_code == 200, path
    for path in ["/teacher/", "/teacher/classes", f"/teacher/classes/{cls_id}/attendance", "/teacher/students",
                 "/teacher/assignments", f"/teacher/assignments/{aid}", "/teacher/exams", f"/teacher/exams/{eid}",
                 "/teacher/reviews", "/teacher/performance", "/teacher/materials", "/teacher/completions",
                 "/teacher/announcements", "/teacher/notifications", "/teacher/profile", "/teacher/support"]:
        assert tc.get(path).status_code == 200, path
    for path in ["/admin/", "/admin/admissions", "/admin/admissions?tab=rejected", "/admin/students",
                 f"/admin/students/{student['id']}", "/admin/id-cards", f"/admin/students/{student['id']}/id-card.pdf",
                 "/admin/teachers", f"/admin/teachers/{teacher['id']}", "/admin/courses", "/admin/courses/new",
                 f"/admin/courses/{course_id}", "/admin/classes", "/admin/classes/new", f"/admin/classes/{cls_id}",
                 "/admin/demos", "/admin/fees", "/admin/payment-methods", "/admin/library", "/admin/lessons",
                 "/admin/assignments", "/admin/exams", f"/admin/exams/{eid}", "/admin/results", "/admin/certificates",
                 f"/admin/certificates/{cert['id']}.pdf", "/admin/notices", "/admin/tickets", f"/admin/tickets/{tid}",
                 "/admin/testimonials", "/admin/reports", "/admin/content", "/admin/languages", "/admin/notifications",
                 "/admin/admins", "/admin/logs", "/admin/backup", "/admin/settings", "/admin/profile"]:
        assert ac.get(path).status_code == 200, path
    for path in ["/admin/students?export=xlsx", "/admin/students?export=pdf", "/admin/results?export=xlsx",
                 "/admin/fees?export=pdf", "/admin/logs?export=xlsx", "/admin/reports?export=xlsx&kind=fees"]:
        r = ac.get(path)
        assert r.status_code == 200 and (r.data[:4] in (b"%PDF", b"PK\x03\x04")), path


# ----------------------------------------------------------------------------- demo bookings
def test_demo_booking_and_confirmation(app):
    pub, ac = app.test_client(), app.test_client()
    r = pub.post("/demo", data={"name": "Yusuf", "email": "yusuf@example.org", "whatsapp": "+1 416 555 0101",
                                "country": "Canada", "timezone": "America/Toronto", "platform": "google_meet",
                                "preferred_at": "2031-03-01T10:00"})
    assert r.status_code == 302
    with app.app_context():
        d = get_db().one("SELECT * FROM demo_bookings")
    assert d["status"] == "requested" and d["preferred_at"] == "2031-03-01T15:00:00"
    login(ac, app, ADMIN_EMAIL, ADMIN_PW, admin=True)
    # cannot confirm without a teacher
    ac.post(f"/admin/demos/{d['id']}", data={"action": "confirm", "confirmed_at": "2031-03-01T20:00"})
    with app.app_context():
        assert get_db().scalar("SELECT status FROM demo_bookings") == "requested"
        db = get_db()
        import secrets as s

        tid = db.insert("users", {"email": "t2@example.org", "password_hash": "x", "role": "teacher", "status": "active",
                                  "full_name": "T Two", "session_nonce": s.token_hex(4), "created_at": now_iso()})
        db.commit()
    ac.post(f"/admin/demos/{d['id']}", data={"action": "confirm", "confirmed_at": "2031-03-01T20:00", "teacher_id": tid,
                                             "meeting_link": "https://meet.google.com/abc"})
    with app.app_context():
        assert get_db().scalar("SELECT status FROM demo_bookings") == "confirmed"
    assert any(m["to"] == "yusuf@example.org" and "confirmed" in m["subject"] for m in outbox(app))


# ----------------------------------------------------------------------------- security
def test_role_based_access(app):
    sc, tc = app.test_client(), app.test_client()
    student, _ = register_student(sc, app)
    teacher = register_teacher(tc, app)
    with app.app_context():
        db = get_db()
        db.execute("UPDATE users SET status = 'active' WHERE id IN (?, ?)", (student["id"], teacher["id"]))
        db.execute("UPDATE students SET student_code = 'WGI-S-2026-00009' WHERE user_id = ?", (student["id"],))
        db.commit()
    login(sc, app, "amina@example.org", "Passw0rd!")
    login(tc, app, "ustadh@example.org", "Teach3rPass")
    assert sc.get("/admin/").status_code == 403
    assert sc.get("/teacher/").status_code == 403
    assert tc.get("/admin/students").status_code == 403
    assert tc.get("/student/").status_code == 403
    assert app.test_client().get("/student/").status_code == 302  # anonymous -> login
    # student cannot read another user's upload
    with app.app_context():
        tphoto = get_db().scalar("SELECT photo FROM users WHERE id = ?", (teacher["id"],))
    assert sc.get(f"/media/{tphoto}").status_code == 403
    assert sc.get("/media/../../etc/passwd").status_code in (403, 404)


def test_limited_admin_permissions(app):
    with app.app_context():
        db = get_db()
        import secrets as s

        uid = db.insert("users", {"email": "fees@academy.test", "password_hash": hash_password("FeesAdmin1"), "role": "admin",
                                  "status": "active", "full_name": "Fees Admin", "session_nonce": s.token_hex(4),
                                  "created_at": now_iso()})
        db.execute("INSERT INTO admin_permissions (user_id, perm) VALUES (?, 'fees')", (uid,))
        db.commit()
    c = app.test_client()
    login(c, app, "fees@academy.test", "FeesAdmin1", admin=True)
    assert c.get("/admin/fees").status_code == 200
    assert c.get("/admin/students").status_code == 403
    assert c.get("/admin/admins").status_code == 403
    assert c.get("/admin/certificates").status_code == 403


def test_admin_requires_otp(app):
    c = app.test_client()
    r = c.post("/login", data={"email": ADMIN_EMAIL, "password": ADMIN_PW})
    assert "/login/verify" in r.location
    assert c.get("/admin/").status_code == 302  # not logged in yet
    r = c.post("/login/verify", data={"code": "000000"})
    assert b"Incorrect code" in r.data or b"expired" in r.data
    c.post("/login/verify", data={"code": last_code(app, ADMIN_EMAIL)})
    assert c.get("/admin/").status_code == 200


def test_wrong_password_lockout(app):
    c = app.test_client()
    for _ in range(5):
        c.post("/login", data={"email": ADMIN_EMAIL, "password": "nope"})
    r = c.post("/login", data={"email": ADMIN_EMAIL, "password": ADMIN_PW})
    assert b"Too many failed attempts" in r.data


def test_password_reset(app):
    c = app.test_client()
    c.post("/forgot", data={"email": ADMIN_EMAIL})
    code = last_code(app, ADMIN_EMAIL)
    r = c.post("/reset", data={"code": code, "password": "NewPassw0rd", "password2": "NewPassw0rd"})
    assert r.status_code == 302
    login(c, app, ADMIN_EMAIL, "NewPassw0rd", admin=True)


def test_csrf_and_rate_limit(tmp_path):
    app = create_app({"TESTING": True, "SECRET_KEY": "x", "DATABASE_URL": f"sqlite:///{tmp_path / 'c.db'}",
                      "UPLOAD_DIR": str(tmp_path / "u"), "SESSION_COOKIE_SECURE": False})
    with app.app_context():
        get_db().migrate()
        seed_base(get_db())
        get_db().commit()
    c = app.test_client()
    assert c.post("/login", data={"email": "a@b.co", "password": "x"}).status_code == 400  # no CSRF token
    html = c.get("/login").data.decode()
    token = re.search(r'name="_csrf" value="([^"]+)"', html).group(1)
    codes = [c.post("/login", data={"email": "a@b.co", "password": "x", "_csrf": token}).status_code for _ in range(12)]
    assert codes[0] == 200 and 429 in codes


def test_upload_validation(app):
    c = app.test_client()
    with app.app_context():
        cid = get_db().scalar("SELECT id FROM courses LIMIT 1")
    r = c.post("/admission", data={
        "full_name": "Evil Upload", "email": "evil@example.org", "whatsapp": "+92 300 0000000", "country": "PK", "city": "X",
        "course_id": cid, "education": "x", "password": "Passw0rd!", "password2": "Passw0rd!", "consent": "1",
        "photo": (io.BytesIO(b"<?php echo 1; ?>"), "shell.php")}, content_type="multipart/form-data")
    assert r.status_code == 200 and b"not allowed" in r.data
    r = c.post("/admission", data={
        "full_name": "Fake Image", "email": "fake@example.org", "whatsapp": "+92 300 0000000", "country": "PK", "city": "X",
        "course_id": cid, "education": "x", "password": "Passw0rd!", "password2": "Passw0rd!", "consent": "1",
        "photo": (io.BytesIO(b"not really a png"), "x.png")}, content_type="multipart/form-data")
    assert r.status_code == 200 and b"could not be read" in r.data


def test_backup(app):
    c = app.test_client()
    login(c, app, ADMIN_EMAIL, ADMIN_PW, admin=True)
    c.post("/admin/backup")
    html = c.get("/admin/backup").data.decode()
    name = re.search(r"(wgi-backup-[\d-]+\.json)", html).group(1)
    r = c.get(f"/admin/backup/{name}")
    assert r.status_code == 200 and b'"tables"' in r.data
