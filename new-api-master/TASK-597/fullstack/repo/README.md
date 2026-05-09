# Offline Driving School Ops System

This project is a fully offline operations and reputation management system for multi-site driving school training centers. The stack is Flask + SQLite + Jinja2 + HTMX (lightweight local implementation).

## Quick Start

Run everything with one command (auto-generate `.env` if missing, build, migrate, app start):

```bash
python scripts/compose_up.py
```

Manual environment setup (optional):

```bash
export SECRET_KEY="replace-with-long-random-string"
export BOOTSTRAP_ADMIN_USERNAME="bootstrap_admin"
export BOOTSTRAP_ADMIN_PASSWORD="replace-with-strong-password"
export DEMO_DEFAULT_PASSWORD="replace-with-strong-password"
export PUBLIC_REVIEW_SUBMIT_TOKEN=""
export PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR="12"
export PUBLIC_REVIEW_SITE_TOKENS="{}"
export ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN="false"
export TRUST_PROXY_HEADERS="false"
export TRUSTED_PROXY_CIDRS="127.0.0.0/8"
```

PowerShell example:

```powershell
$env:SECRET_KEY="replace-with-long-random-string"
$env:BOOTSTRAP_ADMIN_USERNAME="bootstrap_admin"
$env:BOOTSTRAP_ADMIN_PASSWORD="replace-with-strong-password"
$env:DEMO_DEFAULT_PASSWORD="replace-with-strong-password"
$env:PUBLIC_REVIEW_SUBMIT_TOKEN=""
$env:PUBLIC_REVIEW_IP_RATE_LIMIT_PER_HOUR="12"
$env:PUBLIC_REVIEW_SITE_TOKENS="{}"
$env:ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN="false"
$env:TRUST_PROXY_HEADERS="false"
$env:TRUSTED_PROXY_CIDRS="127.0.0.0/8"
$env:TRUSTED_CLIENT_IP_HEADER="X-Forwarded-For"
```

Or create `.env` from `.env.example` and run compose from the same directory.

```bash
docker compose up --build
```

The helper script fills required credentials when they are missing and replaces known placeholder/weak values with policy-compliant generated values.

Notes:
- All runtime dependencies are declared in `Dockerfile` and `docker-compose.yml`.
- No local Python install, private package source, intranet service, or external cloud API is required.

## Services List

- `web` (Flask application)
  - Container port: `5000`
  - Host access URL: `http://localhost:5000`

Common entry points:
- Login page: `http://localhost:5000/auth/login`
- Dashboard: `http://localhost:5000/`
- Finance: `http://localhost:5000/finance`
- Reputation: `http://localhost:5000/reviews`
- Tasks: `http://localhost:5000/tasks`
- Exports: `http://localhost:5000/exports`

Login accounts:
- The admin username is provided by `BOOTSTRAP_ADMIN_USERNAME`.
- The admin password is provided by `BOOTSTRAP_ADMIN_PASSWORD`.
- Demo users are not auto-created by the default startup path.

RBAC note:
- The public review flow provisions scoped `Customer` accounts (`role=Customer`) for anonymous/public submitters. This role is intentionally limited to review creation via the public channel.
- Public submit tokens should be site-scoped via `PUBLIC_REVIEW_SITE_TOKENS`.
- Set `ALLOW_GLOBAL_PUBLIC_REVIEW_TOKEN=true` only for controlled compatibility scenarios.

## Smoke Check

After startup:

1. Open `http://localhost:5000/healthz` and confirm `{"status":"ok"}`.
2. Open `http://localhost:5000/auth/login`.
3. Sign in with `BOOTSTRAP_ADMIN_USERNAME` / `BOOTSTRAP_ADMIN_PASSWORD`.

## Tests

```bash
./run_tests.sh
```

On Windows, use `run_tests.ps1` or `run_tests.bat`.

## Storage Layout

- Database schema/bootstrap: `sql/init.sql`, `sql/seed.sql`, `migrations/`
- Uploaded attachments: `instance/uploads/<entity_type>/<YYYYMM>/<entity_id>_v<version>_<uuid>.<ext>`
- Export files: `instance/exports/*.csv`
