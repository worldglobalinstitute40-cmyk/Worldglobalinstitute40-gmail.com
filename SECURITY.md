# Security Checklist

## Implemented in the code

- [x] **Password hashing:** scrypt, through Werkzeug. Passwords must have at least 8 characters, including a letter and a number.
- [x] **Email OTP verification:** compulsory for students and teachers. Codes have 6 digits, are stored as HMAC-SHA256 hashes, expire after 10 minutes, allow at most 5 attempts, and can be used only once.
- [x] **Admin two-factor authentication:** an email OTP is required after the password for every admin login. It expires after 5 minutes and can be turned off only by the Super Admin.
- [x] **Password reset:** an emailed code with a 15-minute expiry. The response never reveals whether an account exists. Resetting signs out all other sessions.
- [x] **Role-based access control:** there are separate `student`, `teacher`, `admin` and `superadmin` roles, and every route is guarded. Admins only reach the sections they were granted, and the Super Admin cannot be changed from the UI.
- [x] **Rate limiting** per IP, stored in the database: login 10 per 15 min, OTP 20 per 15 min, registration 8 per hour, demo booking 5 per hour, password reset 5 per hour, certificate verification 30 per 10 min.
- [x] **Account lockout:** 15 minutes after 5 failed logins.
- [x] **CSRF protection:** a session token on every POST request.
- [x] **Input validation:** done on the server, with length limits and allow-lists. All SQL uses parameters, and Jinja escapes output automatically.
- [x] **Secure file uploads:**
  - extensions are checked against an allow-list, with a size limit
  - images are fully decoded and re-encoded, which removes metadata and payloads
  - PDF files are checked for the correct file signature
  - stored file names are random and kept outside the web root
  - every download goes through an authorization check
- [x] **Private student data:** students cannot see each other's files. Public ID verification masks the student's name. Payment account details appear only in the logged-in Student Portal.
- [x] **Session management:** cookies are HttpOnly, SameSite=Lax and Secure, and expire after 8 hours. A per-user session nonce means that suspending a user or changing a password logs out every device.
- [x] **Security headers:** CSP with no inline scripts, HSTS, X-Frame-Options, nosniff, Referrer-Policy and Permissions-Policy.
- [x] **Activity log and audit history:** logins, approvals, grading, fees, certificates, content changes, backups and more are recorded with the IP address.
- [x] **Database backups:** from the admin panel (JSON, or a native SQLite copy) and the CLI. Use `pg_dump` in production.
- [x] **No hardcoded secrets:** every secret comes from `.env`. The Super Admin password is entered at the command line, and OTPs are hidden in the notification log.
- [x] **Certificate integrity:** a certificate cannot be issued without a passing final exam, the teacher's confirmation and Admin approval. Every step is logged, and revoked certificates show as revoked on the verification page.

## Before go-live (operator)

- [ ] Use a long random `SECRET_KEY` and keep it private.
- [ ] Serve the site over HTTPS only, with `SESSION_COOKIE_SECURE=1`.
- [ ] Choose a strong Super Admin password and secure the Gmail account itself with Google 2-Step Verification. Admin 2FA depends on that inbox.
- [ ] Configure SPF, DKIM and DMARC for the sending domain so OTP emails reach the inbox.
- [ ] Use PostgreSQL with a strong password that is not exposed to the internet.
- [ ] Schedule backups and test restoring one.
- [ ] Remove `SUPERADMIN_INITIAL_PASSWORD` from `.env` after first use.
- [ ] Do not run `seed-demo` on the production database.
- [ ] Publish a privacy policy and terms page, since the consent checkbox refers to them, and confirm guardian consent for minors.
- [ ] Keep dependencies updated (`pip list --outdated`).
