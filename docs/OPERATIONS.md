# Operations Runbook

Practical day-to-day operational procedures for running **Job Hunter** in production (`$0/mo` baseline stack).

## 1. Architecture at a Glance

| Layer | Service | Role |
|---|---|---|
| **Web & API** | Vercel Hobby | Flask WSGI (`api/index.py`), static UI, built-in Web Analytics & Speed Insights |
| **Database & Auth** | Supabase Free (`ap-south-1`) | PostgreSQL (`10` RLS tables + `plan_tier` guard trigger) + Auth |
| **Rate Limiting** | Upstash Redis | Distributed limiter state (automatic `memory://` fallback if unset/offline) |
| **Daily Crawler** | GitHub Actions (`daily.yml`) | Runs daily at `09:55 UTC` (`03:25 PM IST`), keeps Supabase awake, dispatches briefings (`--send`) |
| **Email Delivery** | `auto` failover (`Resend → Brevo → SMTP`) | 15-min `403` domain circuit-breaker; Gmail SMTP delivers until Resend domain is verified |
| **LLMs** | Gemini (primary) + Groq (backup) | Bounded batch screening & top-match kit drafting; offline keyword fallback |
| **Security Scans** | GitHub CodeQL + Dependabot | Python + JS SAST (`codeql.yml`) and `uv.lock` dependency tracking |

## 2. Health Checks

- **Shallow check:** `GET /api/health` → expects HTTP `200`, `"status": "healthy"`.
- **Deep DB check:** `GET /api/health?deep=1` → verifies `"database_status": "connected"`, `"rate_limit_backend": "redis"`, `"analytics": "vercel"`, `"version": "3.1.0"`.
- **Admin summary:** Sign in as an email listed in `ADMIN_EMAILS` and click the **Admin** pill in the footer (calls `GET /api/admin/overview`).

## 3. Dual-Admin Operations

- Both operator emails are configured as equal app admins via comma-separated `ADMIN_EMAILS`.
- Outbound SMTP sends from the configured `SMTP_USER` address (with optional forwarding to a primary operator inbox).
- On GitHub (personal repo plan limit), one owner account holds `admin` while any co-operator can be added as `write` collaborator and equal `CODEOWNER`.

## 4. Common Incidents & Recovery

- **Daily cron missed or delayed:** GitHub Actions scheduled jobs run on a best-effort queue. Trigger manually from **Actions → Daily Career Intelligence Digest → Run workflow** (`mode: multi` or `mode: user`).
- **Supabase Free 7-day pause:** Prevented automatically by the daily cron keep-alive ping. If paused after inactivity, click **Restore project** in Supabase Dashboard.
- **Email quota reached (`550 5.4.5` / `421 4.7.0`):** `mailer.py` trips the daily quota breaker cleanly while still saving dashboard digests. Switch `EMAIL_PROVIDER` / `SMTP_*` to a verified Resend/Brevo domain or Google Workspace account when exceeding 500 emails/day.
- **Bad Vercel deploy:** Roll back via **Vercel Dashboard → Deployments → Promote previous deployment**, or `git revert <sha>` on `main` (which triggers a clean rebuild).
- **Dependency security alerts:** Run `uv lock --upgrade`, execute `python run_tests.py --cov-fail-under=90`, push to `main`, and verify Dependabot returns to `0` open alerts.

## 5. Releases

Push an annotated tag `vX.Y.Z` to `main`. `.github/workflows/release.yml` automatically builds the Python sdist and wheel, runs `twine check`, computes `SHA256SUMS.txt`, and attaches artifacts to the GitHub Release.
