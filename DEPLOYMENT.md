# Deployment Guide

## Option A — Ubuntu VPS (DigitalOcean, Hetzner, Contabo, AWS Lightsail)

### 1. Install the server packages

```bash
sudo apt update && sudo apt install -y python3-venv python3-pip postgresql nginx certbot python3-certbot-nginx
sudo adduser --system --group --home /srv/wgi wgi
```

### 2. Create the database

```bash
sudo -u postgres psql -c "CREATE USER wgi WITH PASSWORD 'CHANGE-ME-STRONG';"
sudo -u postgres psql -c "CREATE DATABASE wgi OWNER wgi;"
```

### 3. Install the application

```bash
sudo -u wgi -s
cd /srv/wgi && git clone <your-repo> app && cd app      # or upload the zip and unzip it
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && nano .env
```

In `.env`, set at least these values:

- `SECRET_KEY`: a random value
- `SITE_URL=https://your-domain.com`
- `DATABASE_URL=postgresql://wgi:CHANGE-ME-STRONG@localhost:5432/wgi`
- the SMTP values
- `SESSION_COOKIE_SECURE=1`
- `BEHIND_PROXY=1`
- `UPLOAD_DIR=/srv/wgi/uploads`
- `BACKUP_DIR=/srv/wgi/backups`

Then run:

```bash
flask --app wsgi init-db
flask --app wsgi create-superadmin           # Worldglobalinstitute40@gmail.com
```

Do **not** run `seed-demo` in production.

### 4. Run Gunicorn as a service

Create `/etc/systemd/system/wgi.service`:

```ini
[Unit]
Description=WGI Academy
After=network.target postgresql.service

[Service]
User=wgi
WorkingDirectory=/srv/wgi/app
EnvironmentFile=/srv/wgi/app/.env
ExecStart=/srv/wgi/app/.venv/bin/gunicorn -w 3 -b 127.0.0.1:8000 --timeout 60 wsgi:app
Restart=always

[Install]
WantedBy=multi-user.target
```

Then start it:

```bash
sudo systemctl daemon-reload && sudo systemctl enable --now wgi
```

### 5. Configure Nginx and HTTPS

Create `/etc/nginx/sites-available/wgi`:

```nginx
server {
    server_name your-domain.com www.your-domain.com;
    client_max_body_size 12M;
    location /static/ { alias /srv/wgi/app/wgi/static/; expires 7d; }
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Enable the site and request the certificate:

```bash
sudo ln -s /etc/nginx/sites-available/wgi /etc/nginx/sites-enabled/ && sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d your-domain.com -d www.your-domain.com
```

### 6. Schedule backups

Add these lines with `crontab -e` as the `wgi` user:

```cron
30 2 * * * pg_dump wgi | gzip > /srv/wgi/backups/pg-$(date +\%F).sql.gz
45 2 * * * tar czf /srv/wgi/backups/uploads-$(date +\%F).tgz -C /srv/wgi uploads
0 3 * * 0 find /srv/wgi/backups -mtime +30 -delete
```

Copy the backups to a second location, such as object storage or another server.

## Option B — PaaS (Render, Railway, Fly.io)

- Start command: `gunicorn wsgi:app`
- Add a managed PostgreSQL database and set `DATABASE_URL`.
- Set every variable from `.env.example` in the platform's dashboard.
- Mount a **persistent disk** and point `UPLOAD_DIR` and `BACKUP_DIR` at it. PaaS file systems are usually wiped on each deploy.
- Run `flask --app wsgi init-db` and `flask --app wsgi create-superadmin` once from the platform shell.

## Updating

```bash
git pull
pip install -r requirements.txt
flask --app wsgi init-db
sudo systemctl restart wgi
```

`init-db` applies only new migrations and leaves your existing data alone.
