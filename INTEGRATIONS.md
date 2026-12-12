# Integrations and Items That Still Need Credentials or Assets

The application never claims a message was sent or a payment was verified unless that really happened. When a channel isn't configured, the message is logged with the status `not_configured`, and you can see it in Admin → Email & WhatsApp.

| # | Item | Status | What you need to do |
|---|---|---|---|
| 1 | **Transactional email (SMTP)** | Code is ready. **Credentials are required.** | Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` and `MAIL_FROM`. Without these, no OTPs are delivered, so nobody can register or sign in as admin. Use a provider such as Brevo, SendGrid, Mailgun, Amazon SES or Zoho. Gmail with an App Password works for low volume (about 500 per day). |
| 2 | **WhatsApp notifications** | Code is ready (Meta WhatsApp Cloud API). **Credentials are required.** | Create a Meta Business account, register and verify a WhatsApp Business number, create a permanent access token, and get a message template **approved** with one body variable `{{1}}`. Then set `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_TEMPLATE`. The number 0334-0600315 cannot be used with the API while it is also in the normal WhatsApp app. You need to migrate it or use a separate API number. A BSP such as Twilio or 360dialog can do this for you. |
| 3 | **Payments** (Bank Alfalah, Easypaisa, UPaisa) | Account details, receipt upload and **manual** verification work. | There is no automatic verification. Adding it would need merchant API accounts (for example Easypaisa or JazzCash merchant APIs, or a gateway such as PayFast or Safepay) and a separate integration. |
| 4 | **Academy logo** | Placeholder emblem shown | Upload it in Admin → Website Content. It then appears on the website, the certificates and the ID cards. |
| 5 | **CEO photograph** | Placeholder "HU" monogram shown | Upload it in Admin → Website Content. |
| 6 | **Authorized signature** | A signature line is printed | Upload a transparent PNG in Admin → Website Content. |
| 7 | **Testimonials** | None are shown | Add only real testimonials, with the student's permission. The form requires a consent checkbox. |
| 8 | **Translations** | All interface text is translated into 4 languages | Have **Pashto and Arabic** reviewed by a native speaker. The Admin panel is in English. Course descriptions can be edited per language. |
| 9 | **Domain and hosting** | — | Set `SITE_URL`. QR codes on certificates and ID cards point to it. |
| 10 | **Zoom / Google Meet** | Admin pastes meeting links | Meetings are not created automatically. That would need Zoom or Google Workspace API credentials. |
| 11 | **Cloud file storage** | Files are stored on the server disk (`UPLOAD_DIR`) | Use a persistent disk with backups. Moving to S3 or Cloudflare R2 storage is optional. |
| 12 | **Arabic or Urdu names on PDFs** | Names print in Latin script | The admission form asks for the name in English letters. Printing Urdu names would need an Arabic-script font and text-shaping library in ReportLab. |
| 13 | **Privacy policy and terms pages** | Not included | Provide this text. It is a legal document that should be written by you. |
