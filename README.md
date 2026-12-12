# WORLD GLOBAL INSTITUTE & QURAN ACADEMY — Website & LMS

*Knowledge for Every Home, Education for Everyone.*

This is a complete web application. It includes the public website, the Student Portal, the Teacher Portal and the Super Admin Portal. It supports four languages: English, Urdu, Pashto and Arabic. Urdu, Pashto and Arabic display right-to-left.

## Technology

| Layer | Choice |
|---|---|
| Backend | Python 3.11+ and Flask 3 (app factory, five blueprints) |
| Database | PostgreSQL in production; SQLite for local development. SQL migrations are in `migrations/` |
| Frontend | Server-rendered Jinja templates, a custom CSS design system (emerald, gold and white with Islamic geometry), and a small JavaScript file that respects CSP |
| PDFs | ReportLab: certificates, ID cards and table exports, with QR codes |
| Excel | openpyxl |
| Email | Any SMTP provider (Brevo, SendGrid, Mailgun, SES, Zoho, or Gmail with an App Password) |
| WhatsApp | Meta WhatsApp Cloud API, using an approved template |

Next.js was suggested. Flask was chosen instead because the whole app could then be run and tested end to end. The architecture is modular, so a React frontend could later sit on top of the same database and services.

## Project structure

```
wgi-academy/
├── wsgi.py                  # entry point (gunicorn wsgi:app)
├── requirements.txt
├── .env.example             # every configuration variable, documented
├── migrations/001_initial.sql
├── wgi/
│   ├── __init__.py          # app factory, config, hooks, error pages, protected file serving
│   ├── db.py                # SQLite/PostgreSQL layer + migration runner
│   ├── security.py          # hashing, CSRF, rate limiting, RBAC, OTPs, secure uploads, headers
│   ├── i18n.py              # EN / UR / PS / AR translations, RTL handling
│   ├── util.py              # time zones, codes, settings, audit log, pagination
│   ├── seed.py              # courses, payment methods, CEO profile, settings; demo data
│   ├── cli.py               # init-db, create-superadmin, seed-demo, backup
│   ├── services/
│   │   ├── notify.py        # SMTP email + WhatsApp Cloud API (honest status logging)
│   │   ├── workflows.py     # admission, grading, certificate workflows
│   │   ├── pdfs.py          # certificate, ID card, PDF/Excel exports
│   │   └── backup.py
│   ├── blueprints/
│   │   ├── public.py        # website, demo booking, certificate & student-ID verification
│   │   ├── auth.py          # registration, email OTP, login, admin 2FA, password reset
│   │   ├── student.py       # Student Portal
│   │   ├── teacher.py       # Teacher Portal
│   │   ├── admin.py         # Super Admin Portal
│   │   └── common.py        # file-access rules, exports
│   ├── templates/           # 96 templates (public, auth, student, teacher, admin, email)
│   └── static/              # css/style.css, js/app.js
└── tests/test_app.py        # end-to-end workflow and security tests
```

## Quick start (local)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# edit .env: set SECRET_KEY, and for local http set SESSION_COOKIE_SECURE=0 and FLASK_DEBUG=1
flask --app wsgi init-db                 # create tables, load the 9 courses, payment methods and settings
flask --app wsgi create-superadmin       # prompts for a password for Worldglobalinstitute40@gmail.com
flask --app wsgi seed-demo               # OPTIONAL: sample teacher and student accounts (example.com)
flask --app wsgi run
```

Open http://localhost:5000.

Without SMTP configured, OTP emails are not delivered. In development, set `FLASK_DEBUG=1` and `DEV_SHOW_OTP=1` and the code is shown on screen and in the console. This never works in production.

Run the tests with `python -m pytest -q`. There are 13 end-to-end tests covering the full student lifecycle, roles and security.

## Feature map

| Requirement | Where |
|---|---|
| Homepage (hero, intro, CEO, courses, demo, testimonials, mission, notices, contact, footer) | `/` |
| Four languages with RTL and a saved preference per user | language bar, `wgi/i18n.py`, `users.language` |
| Nine courses, each with its own page, plus a separate Medical Billing section | `/courses/<slug>`, `/medical-billing`, Admin → Courses |
| Fees hidden publicly by default | `courses.fee_public` (off) |
| Admission form, email OTP, pending status, admin alert, approve or reject, welcome email, portal activated | `/admission` → `/verify-email` → Admin → Admissions |
| Teacher self-registration, email OTP, pending until Super Admin approval | `/teach` → Admin → Teachers |
| Unique Student ID `WGI-S-YYYY-00001` and Teacher ID `WGI-T-…` | created on approval |
| Live classes (Zoom, Meet, WhatsApp, IMO), scheduled by admin only, weekly repeats, shown in each user's own time zone | Admin → Class Schedules |
| Free 15-minute demo, requested 24/7, confirmed by admin with a teacher assigned, email and WhatsApp notification | `/demo`, Admin → Demo Bookings |
| Library with access by enrollment; teacher uploads need admin publishing | Admin → Library, Student → Library |
| Recorded lessons (YouTube and Vimeo embeds) | Admin → Recorded Lessons |
| MCQ, timed, written and final exams; MCQs marked automatically; written answers reviewed by teacher; schedule and permissions set by admin | Teacher → Quizzes, Admin → Examinations |
| Certificate workflow (8 steps), PDF with logo, ID, QR and signature, public verification | Teacher → Course Completion, Admin → Certificates, `/verify` |
| Digital Student ID card as a printable PDF, with QR verification | Student → ID Card, `/verify-student/<id>` |
| Fees: payment methods, monthly records, receipt upload, manual verification | Admin → Fees & Payments / Payment Methods |
| Notices (public, students, teachers) and a support ticket system | Admin → Notices / Complaints |
| Search, filters, pagination, Excel and PDF export, activity log, backups | every admin list, Admin → Activity Logs / Backups |
| Admin users with fine-grained permissions | Admin → Admin Users |

## Other documents

- `DEPLOYMENT.md`: production deployment (Ubuntu with Nginx and Gunicorn, or a PaaS)
- `SECURITY.md`: security checklist
- `INTEGRATIONS.md`: what still needs credentials or assets
