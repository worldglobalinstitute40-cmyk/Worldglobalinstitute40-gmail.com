-- WORLD GLOBAL INSTITUTE & QURAN ACADEMY — initial schema
-- {PK} is replaced by the migration runner:
--   SQLite:     INTEGER PRIMARY KEY AUTOINCREMENT
--   PostgreSQL: SERIAL PRIMARY KEY
-- Timestamps are stored as ISO-8601 UTC strings (YYYY-MM-DDTHH:MM:SS).

CREATE TABLE users (
    id {PK},
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('superadmin','admin','teacher','student')),
    status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (status IN ('unverified','pending','active','rejected','suspended')),
    full_name TEXT NOT NULL,
    photo TEXT,
    whatsapp TEXT,
    country TEXT,
    city TEXT,
    gender TEXT,
    language TEXT NOT NULL DEFAULT 'en',
    timezone TEXT NOT NULL DEFAULT 'Asia/Karachi',
    email_verified_at TEXT,
    session_nonce TEXT NOT NULL,
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    last_login_at TEXT,
    rejection_reason TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE admin_permissions (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    perm TEXT NOT NULL,
    PRIMARY KEY (user_id, perm)
);

CREATE TABLE courses (
    id {PK},
    slug TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL DEFAULT 'quran',
    icon TEXT,
    title_en TEXT NOT NULL, title_ur TEXT, title_ps TEXT, title_ar TEXT,
    summary_en TEXT, summary_ur TEXT, summary_ps TEXT, summary_ar TEXT,
    desc_en TEXT, desc_ur TEXT, desc_ps TEXT, desc_ar TEXT,
    duration TEXT,
    level TEXT,
    fee_amount INTEGER,
    fee_currency TEXT DEFAULT 'PKR',
    fee_public INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE students (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    student_code TEXT UNIQUE,
    requested_course_id INTEGER REFERENCES courses(id),
    education TEXT,
    date_of_birth TEXT,
    guardian_name TEXT,
    notes TEXT,
    admitted_at TEXT
);

CREATE TABLE teachers (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    teacher_code TEXT UNIQUE,
    qualifications TEXT,
    islamic_qualifications TEXT,
    experience TEXT,
    certificates_file TEXT,
    courses_can_teach TEXT,
    teaching_languages TEXT,
    approved_at TEXT
);

CREATE TABLE enrollments (
    id {PK},
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    course_id INTEGER NOT NULL REFERENCES courses(id),
    teacher_id INTEGER REFERENCES users(id),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','completed','withdrawn')),
    progress INTEGER NOT NULL DEFAULT 0,
    teacher_confirmed_at TEXT,
    enrolled_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE (student_id, course_id)
);

CREATE TABLE classes (
    id {PK},
    course_id INTEGER NOT NULL REFERENCES courses(id),
    teacher_id INTEGER REFERENCES users(id),
    title TEXT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('zoom','google_meet','whatsapp','imo')),
    meeting_link TEXT,
    starts_at TEXT NOT NULL,
    duration_min INTEGER NOT NULL DEFAULT 30,
    repeat_weekly INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled','cancelled','completed')),
    notes TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE class_students (
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (class_id, student_id)
);

CREATE TABLE attendance (
    id {PK},
    class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('present','absent','late','excused')),
    marked_by INTEGER REFERENCES users(id),
    marked_at TEXT NOT NULL,
    UNIQUE (class_id, student_id, session_date)
);

CREATE TABLE assignments (
    id {PK},
    course_id INTEGER NOT NULL REFERENCES courses(id),
    teacher_id INTEGER REFERENCES users(id),
    title TEXT NOT NULL,
    instructions TEXT,
    attachment TEXT,
    due_at TEXT,
    max_marks INTEGER NOT NULL DEFAULT 10,
    created_at TEXT NOT NULL
);

CREATE TABLE submissions (
    id {PK},
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT,
    attachment TEXT,
    submitted_at TEXT NOT NULL,
    marks INTEGER,
    feedback TEXT,
    graded_by INTEGER REFERENCES users(id),
    graded_at TEXT,
    UNIQUE (assignment_id, student_id)
);

CREATE TABLE exams (
    id {PK},
    course_id INTEGER NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('quiz','mcq','written','final')),
    instructions TEXT,
    duration_min INTEGER NOT NULL DEFAULT 20,
    pass_percent INTEGER NOT NULL DEFAULT 50,
    max_attempts INTEGER NOT NULL DEFAULT 1,
    opens_at TEXT,
    closes_at TEXT,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','submitted','approved','closed')),
    created_by INTEGER REFERENCES users(id),
    approved_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE questions (
    id {PK},
    exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    qtype TEXT NOT NULL CHECK (qtype IN ('mcq','written')),
    body TEXT NOT NULL,
    options_json TEXT,
    correct_index INTEGER,
    marks INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE attempts (
    id {PK},
    exam_id INTEGER NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    started_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    submitted_at TEXT,
    auto_score INTEGER NOT NULL DEFAULT 0,
    manual_score INTEGER NOT NULL DEFAULT 0,
    max_score INTEGER NOT NULL DEFAULT 0,
    percent INTEGER,
    passed INTEGER,
    status TEXT NOT NULL DEFAULT 'in_progress'
        CHECK (status IN ('in_progress','awaiting_review','graded')),
    reviewed_by INTEGER REFERENCES users(id)
);

CREATE TABLE answers (
    id {PK},
    attempt_id INTEGER NOT NULL REFERENCES attempts(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    selected_index INTEGER,
    text_answer TEXT,
    marks_awarded INTEGER,
    reviewer_comment TEXT,
    UNIQUE (attempt_id, question_id)
);

CREATE TABLE library_items (
    id {PK},
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT,
    file TEXT,
    external_url TEXT,
    course_id INTEGER REFERENCES courses(id),
    access TEXT NOT NULL DEFAULT 'enrolled' CHECK (access IN ('public','students','enrolled')),
    is_published INTEGER NOT NULL DEFAULT 0,
    uploaded_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE lessons (
    id {PK},
    course_id INTEGER NOT NULL REFERENCES courses(id),
    title TEXT NOT NULL,
    video_url TEXT NOT NULL,
    description TEXT,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE certificates (
    id {PK},
    cert_code TEXT UNIQUE,
    student_id INTEGER NOT NULL REFERENCES users(id),
    course_id INTEGER NOT NULL REFERENCES courses(id),
    enrollment_id INTEGER NOT NULL REFERENCES enrollments(id),
    final_attempt_id INTEGER REFERENCES attempts(id),
    status TEXT NOT NULL DEFAULT 'requested'
        CHECK (status IN ('requested','approved','issued','rejected','revoked')),
    requested_by INTEGER REFERENCES users(id),
    requested_at TEXT NOT NULL,
    approved_by INTEGER REFERENCES users(id),
    approved_at TEXT,
    issued_by INTEGER REFERENCES users(id),
    issued_at TEXT,
    student_name_snapshot TEXT,
    course_name_snapshot TEXT,
    note TEXT,
    UNIQUE (enrollment_id)
);

CREATE TABLE payment_methods (
    id {PK},
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    account_title TEXT,
    account_number TEXT,
    iban TEXT,
    instructions TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE fee_records (
    id {PK},
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    course_id INTEGER REFERENCES courses(id),
    period TEXT NOT NULL,
    amount INTEGER NOT NULL,
    currency TEXT NOT NULL DEFAULT 'PKR',
    status TEXT NOT NULL DEFAULT 'due'
        CHECK (status IN ('due','submitted','verified','rejected','waived')),
    payment_method_id INTEGER REFERENCES payment_methods(id),
    reference TEXT,
    receipt_file TEXT,
    submitted_at TEXT,
    verified_by INTEGER REFERENCES users(id),
    verified_at TEXT,
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE demo_bookings (
    id {PK},
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    whatsapp TEXT,
    country TEXT,
    timezone TEXT,
    course_id INTEGER REFERENCES courses(id),
    platform TEXT NOT NULL,
    preferred_at TEXT NOT NULL,
    message TEXT,
    status TEXT NOT NULL DEFAULT 'requested'
        CHECK (status IN ('requested','confirmed','declined','completed')),
    teacher_id INTEGER REFERENCES users(id),
    confirmed_at TEXT,
    meeting_link TEXT,
    admin_note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE notices (
    id {PK},
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'update',
    audience TEXT NOT NULL DEFAULT 'public' CHECK (audience IN ('public','students','teachers','all_users')),
    pinned INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);

CREATE TABLE tickets (
    id {PK},
    ticket_code TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    subject TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'general',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','resolved','closed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE ticket_messages (
    id {PK},
    ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id),
    body TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE testimonials (
    id {PK},
    name TEXT NOT NULL,
    country TEXT,
    course TEXT,
    body TEXT NOT NULL,
    consent_confirmed INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE otps (
    id {PK},
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('verify_email','login_2fa','reset_password')),
    code_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    used_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE user_notifications (
    id {PK},
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT,
    link TEXT,
    read_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE notification_log (
    id {PK},
    channel TEXT NOT NULL CHECK (channel IN ('email','whatsapp')),
    recipient TEXT NOT NULL,
    subject TEXT,
    body TEXT,
    status TEXT NOT NULL CHECK (status IN ('sent','failed','not_configured')),
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE activity_log (
    id {PK},
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    entity TEXT,
    entity_id TEXT,
    details TEXT,
    ip TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE rate_hits (
    id {PK},
    bucket TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX ix_users_role_status ON users(role, status);
CREATE INDEX ix_enroll_student ON enrollments(student_id);
CREATE INDEX ix_classes_start ON classes(starts_at);
CREATE INDEX ix_attempts_student ON attempts(student_id);
CREATE INDEX ix_fee_student ON fee_records(student_id);
CREATE INDEX ix_activity_created ON activity_log(created_at);
CREATE INDEX ix_rate_bucket ON rate_hits(bucket, created_at);
CREATE INDEX ix_otps_user ON otps(user_id, purpose);
