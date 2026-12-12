"""Base configuration data (courses, payment methods, settings) and optional demo data."""
from __future__ import annotations

import secrets

from .util import iso_in, now_iso, set_setting

COURSES = [
    dict(slug="noorani-qaida", category="quran", icon="📖", duration="2–4 months", level="Beginner",
         title_en="Noorani Qaida", title_ur="نورانی قاعدہ", title_ps="نوراني قاعده", title_ar="القاعدة النورانية",
         summary_en="The foundation of Quran reading: Arabic letters, pronunciation and joining rules.",
         summary_ur="قرآن خوانی کی بنیاد: عربی حروف، تلفظ اور جوڑنے کے قواعد۔",
         summary_ps="د قرآن لوستلو بنسټ: عربي توري، تلفظ او د یوځای کولو قواعد.",
         summary_ar="أساس قراءة القرآن: الحروف العربية ونطقها وقواعد وصلها."),
    dict(slug="quran-nazra", category="quran", icon="🕌", duration="6–12 months", level="Beginner–Intermediate",
         title_en="Quran Reading (Nazra)", title_ur="ناظرہ قرآن", title_ps="د قرآن ناظره", title_ar="تلاوة القرآن (نظرًا)",
         summary_en="Read the complete Holy Quran fluently and correctly with a qualified teacher.",
         summary_ur="اہل استاد کے ساتھ مکمل قرآنِ پاک روانی اور درستگی سے پڑھنا۔",
         summary_ps="د وړ ښوونکي سره بشپړ قرآن کریم په روانۍ او سموالي سره لوستل.",
         summary_ar="قراءة القرآن الكريم كاملاً بطلاقة وصحة مع معلم مؤهل."),
    dict(slug="hifz-ul-quran", category="quran", icon="✨", duration="2–4 years", level="All levels",
         title_en="Hifz-ul-Quran", title_ur="حفظ القرآن", title_ps="حفظ القرآن", title_ar="حفظ القرآن",
         summary_en="Structured memorisation of the Holy Quran with daily sabaq, sabqi and manzil revision.",
         summary_ur="روزانہ سبق، سبقی اور منزل کی دہرائی کے ساتھ قرآنِ پاک کا منظم حفظ۔",
         summary_ps="د ورځني سبق، سبقي او منزل تکرار سره د قرآن کریم منظم حفظ.",
         summary_ar="حفظ منهجي للقرآن الكريم مع الدرس اليومي والمراجعة."),
    dict(slug="tajweed-ul-quran", category="quran", icon="🎙️", duration="3–6 months", level="Intermediate",
         title_en="Tajweed-ul-Quran", title_ur="تجوید القرآن", title_ps="تجوید القرآن", title_ar="تجويد القرآن",
         summary_en="Rules of Tajweed: makharij, sifaat, madd, ghunnah and waqf, applied in recitation.",
         summary_ur="تجوید کے قواعد: مخارج، صفات، مد، غنہ اور وقف، تلاوت میں عملی اطلاق کے ساتھ۔",
         summary_ps="د تجوید قواعد: مخارج، صفات، مد، غنه او وقف، په تلاوت کې عملي کارونه.",
         summary_ar="أحكام التجويد: المخارج والصفات والمد والغنة والوقف مع التطبيق."),
    dict(slug="quran-translation", category="quran", icon="📜", duration="12–24 months", level="Intermediate",
         title_en="Quran Translation", title_ur="ترجمۂ قرآن", title_ps="د قرآن ژباړه", title_ar="ترجمة معاني القرآن",
         summary_en="Word-by-word and fluent translation of the Holy Quran with essential context.",
         summary_ur="ضروری سیاق و سباق کے ساتھ قرآنِ پاک کا لفظی اور بامحاورہ ترجمہ۔",
         summary_ps="د اړین شالید سره د قرآن کریم لفظي او روانه ژباړه.",
         summary_ar="ترجمة معاني القرآن الكريم كلمة بكلمة وبأسلوب سلس مع السياق اللازم."),
    dict(slug="islamic-studies", category="islamic", icon="🌙", duration="Ongoing", level="All levels",
         title_en="Islamic Studies", title_ur="اسلامی علوم", title_ps="اسلامي علوم", title_ar="الدراسات الإسلامية",
         summary_en="Aqeedah, Fiqh, Seerah, Hadith and daily duas for children and adults.",
         summary_ur="بچوں اور بڑوں کے لیے عقیدہ، فقہ، سیرت، حدیث اور روزمرہ دعائیں۔",
         summary_ps="د ماشومانو او لویانو لپاره عقیده، فقه، سیرت، حدیث او ورځنۍ دعاګانې.",
         summary_ar="العقيدة والفقه والسيرة والحديث والأدعية اليومية للصغار والكبار."),
    dict(slug="arabic-language", category="arabic", icon="🔤", duration="6–12 months", level="Beginner–Advanced",
         title_en="Arabic Language", title_ur="عربی زبان", title_ps="عربي ژبه", title_ar="اللغة العربية",
         summary_en="Read, write and understand Arabic: grammar (Nahw, Sarf), vocabulary and conversation.",
         summary_ur="عربی پڑھنا، لکھنا اور سمجھنا: نحو، صرف، ذخیرۂ الفاظ اور بول چال۔",
         summary_ps="عربي لوستل، لیکل او پوهېدل: نحو، صرف، لغتونه او خبرې اترې.",
         summary_ar="القراءة والكتابة والفهم بالعربية: النحو والصرف والمفردات والمحادثة."),
    dict(slug="other-courses", category="other", icon="🎓", duration="Varies", level="Varies",
         title_en="Other Courses", title_ur="دیگر کورسز", title_ps="نور کورسونه", title_ar="دورات أخرى",
         summary_en="Additional short courses announced by the academy from time to time.",
         summary_ur="اکیڈمی کی جانب سے وقتاً فوقتاً اعلان کردہ اضافی مختصر کورسز۔",
         summary_ps="اضافي لنډ کورسونه چې اکاډمي یې وخت ناوخت اعلانوي.",
         summary_ar="دورات قصيرة إضافية تعلنها الأكاديمية من حين لآخر."),
    dict(slug="us-medical-billing", category="professional", icon="💼", duration="3 months", level="Beginner–Professional",
         title_en="US Medical Billing", title_ur="یو ایس میڈیکل بلنگ", title_ps="د امریکا طبي بلینګ",
         title_ar="الفوترة الطبية الأمريكية",
         summary_en="Career-focused training in the US healthcare revenue cycle: claims, coding basics, denials and AR follow-up.",
         summary_ur="امریکی ہیلتھ کیئر ریونیو سائیکل کی پیشہ ورانہ تربیت: کلیمز، کوڈنگ کی بنیادیں، ڈینائلز اور اے آر فالو اپ۔",
         summary_ps="د امریکا د روغتیا پاملرنې د عاید دورې مسلکي روزنه: کلیمونه، د کوډینګ اساسات، ردونه او AR تعقیب.",
         summary_ar="تدريب مهني في دورة إيرادات الرعاية الصحية الأمريكية: المطالبات وأساسيات الترميز والرفض ومتابعة الذمم.",
         desc_en="Modules: 1) US healthcare system & insurance types (Medicare, Medicaid, commercial) · "
                 "2) Patient registration, eligibility & benefits verification · 3) Medical terminology and an introduction "
                 "to ICD-10-CM, CPT and HCPCS coding · 4) CMS-1500 / UB-04 claim forms and clearinghouses · "
                 "5) Payment posting, EOB/ERA reading · 6) Denial management and appeals · 7) Accounts receivable follow-up · "
                 "8) HIPAA compliance · 9) Practical case studies and interview preparation. "
                 "Course author: Hafeez Ullah, author of \"The Medical Billing Key\"."),
]

PAYMENT_METHODS = [
    dict(kind="bank", label="Bank Alfalah", account_title="Bin Ghazi Trader", iban="PK50ALFH5843005002716039",
         account_number=None, instructions="Transfer the fee and upload the receipt in your portal.", sort_order=1),
    dict(kind="easypaisa", label="Easypaisa", account_title=None, account_number="0334-0600315", iban=None,
         instructions="Send to this Easypaisa account and upload a screenshot of the transaction.", sort_order=2),
    dict(kind="upaisa", label="UPaisa", account_title=None, account_number="0334-0600315", iban=None,
         instructions="Send to this UPaisa account and upload a screenshot of the transaction.", sort_order=3),
]

CEO_BIO = ("Hafeez Ullah is a Hafiz-e-Quran and has completed formal Tajweed training. He has studied Islamic "
           "education up to Darja Salisa and completed F.A. He also has computer and software skills and is the "
           "author of \"The Medical Billing Key\", a beginner's guide to US Medical Billing.")
CEO_MISSION = ("His mission is to make quality education accessible worldwide through online Quran, Hadith, "
               "Islamic education, and professional courses.")

SETTINGS = {
    "default_language": "en",
    "enabled_languages": "en,ur,ps,ar",
    "contact_whatsapp": "0334-0600315",
    "contact_email": "Worldglobalinstitute40@gmail.com",
    "admin_notify_email": "Worldglobalinstitute40@gmail.com",
    "admin_notify_whatsapp": "0334-0600315",
    "ceo_name": "Hafeez Ullah",
    "ceo_title": "CEO & Founder",
    "ceo_bio": CEO_BIO,
    "ceo_mission": CEO_MISSION,
    "signatory_name": "Hafeez Ullah, CEO & Founder",
    "logo_file": "",
    "ceo_photo_file": "",
    "signature_file": "",
    "email_enabled": "1",
    "whatsapp_enabled": "1",
    "admin_2fa_required": "1",
    "demo_duration_min": "15",
    "id_card_validity_years": "1",
}


def seed_base(db) -> None:
    for i, c in enumerate(COURSES):
        if not db.scalar("SELECT 1 FROM courses WHERE slug = ?", (c["slug"],)):
            db.insert("courses", {**c, "sort_order": i + 1, "created_at": now_iso()})
    if not db.scalar("SELECT COUNT(*) AS n FROM payment_methods"):
        for p in PAYMENT_METHODS:
            db.insert("payment_methods", {**p, "enabled": 1})
    for k, v in SETTINGS.items():
        if db.scalar("SELECT 1 FROM settings WHERE key = ?", (k,)) is None:
            set_setting(db, k, v)
    db.commit()


def seed_demo(db) -> dict:
    """Create clearly-labelled DEMO accounts (example.com) for trying the portals locally."""
    from .security import hash_password
    from .util import next_sequential_code

    pw = secrets.token_urlsafe(9)
    created = {}

    def mk(email, role, name, **extra):
        uid = db.scalar("SELECT id FROM users WHERE email = ?", (email,))
        if uid:
            db.update("users", uid, {"password_hash": hash_password(pw), "status": "active"})
            return uid
        return db.insert("users", {
            "email": email, "password_hash": hash_password(pw), "role": role, "status": "active",
            "full_name": name, "whatsapp": "+1 555 0100", "country": extra.get("country", "Pakistan"),
            "city": extra.get("city", "Peshawar"), "language": extra.get("language", "en"),
            "timezone": extra.get("timezone", "Asia/Karachi"), "email_verified_at": now_iso(),
            "session_nonce": secrets.token_hex(8), "created_at": now_iso(), "gender": extra.get("gender"),
        })

    t_id = mk("demo.teacher@example.com", "teacher", "Demo Teacher (Sample)", gender="male")
    if not db.scalar("SELECT 1 FROM teachers WHERE user_id = ?", (t_id,)):
        db.execute("INSERT INTO teachers (user_id, teacher_code, qualifications, islamic_qualifications, experience, "
                   "courses_can_teach, teaching_languages, approved_at) VALUES (?,?,?,?,?,?,?,?)",
                   (t_id, next_sequential_code(db, "teachers", "teacher_code", "WGI-T"), "BA (sample)",
                    "Hafiz, Tajweed (sample)", "5 years (sample)", "Noorani Qaida, Tajweed-ul-Quran", "Urdu,Pashto,English",
                    now_iso()))
    s_id = mk("demo.student@example.com", "student", "Demo Student (Sample)", country="United Kingdom",
              city="London", timezone="Europe/London")
    if not db.scalar("SELECT 1 FROM students WHERE user_id = ?", (s_id,)):
        db.execute("INSERT INTO students (user_id, student_code, requested_course_id, education, admitted_at) "
                   "VALUES (?,?,?,?,?)", (s_id, next_sequential_code(db, "students", "student_code", "WGI-S"),
                                         1, "Grade 8 (sample)", now_iso()))
    course_id = db.scalar("SELECT id FROM courses WHERE slug = 'tajweed-ul-quran'")
    if not db.scalar("SELECT 1 FROM enrollments WHERE student_id = ? AND course_id = ?", (s_id, course_id)):
        db.insert("enrollments", {"student_id": s_id, "course_id": course_id, "teacher_id": t_id,
                                  "enrolled_at": now_iso(), "progress": 35})
        cid = db.insert("classes", {"course_id": course_id, "teacher_id": t_id, "title": "Tajweed — Lesson (sample)",
                                    "platform": "zoom", "meeting_link": "https://zoom.us/j/0000000000",
                                    "starts_at": iso_in(days=1), "duration_min": 30, "repeat_weekly": 1,
                                    "created_at": now_iso()})
        db.execute("INSERT INTO class_students (class_id, student_id) VALUES (?, ?)", (cid, s_id))
        db.insert("notices", {"title": "Sample notice: Admissions open", "body": "This is sample demo content. "
                              "Replace it from the admin panel.", "category": "admission", "audience": "public",
                              "pinned": 1, "is_published": 1, "created_at": now_iso()})
    db.commit()
    created.update({"password": pw, "teacher": "demo.teacher@example.com", "student": "demo.student@example.com"})
    return created
