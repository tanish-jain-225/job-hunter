# Buyer Handoff & Flip-Private Runbook

Step-by-step operational runbook for transferring **Job Hunter** from the current public flagship setup to a buyer's private production environment in one session.

## 1. Pre-Transfer Inventory (Current Live Baseline)
- **Web App:** Flask WSGI (`api/index.py`) on Vercel Hobby (zero-build vanilla JS/CSS + built-in Vercel Web Analytics & Speed Insights).
- **Database & Auth:** Supabase PostgreSQL (`9` RLS tables, migrations `001`–`005` applied, `1,500` active shared jobs in `public.jobs`).
- **Rate Limiting:** Upstash Redis (automatic in-memory fallback when unset).
- **Primary LLM:** Google Gemini (`gemini-3.5-flash`, comma-separated multi-key rotation).
- **Fallback LLM:** Groq (`openai/gpt-oss-20b` screen, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b` draft).
- **Email:** Gmail SMTP (`smtp.gmail.com:587`); Resend/Brevo adapters implemented (Resend requires a verified custom domain or `onboarding@resend.dev`).
- **Automation:** GitHub Actions (`daily.yml` at `09:55 UTC`, `ci.yml`, `codeql.yml`, `release.yml`, `setup-db.yml`).
- **Security Posture:** Python `3.10–3.12`, `0` open Dependabot alerts, CodeQL v4 (`python` + `javascript-typescript`), cookie CSRF guard, strict SSRF checks, bounded DOCX streaming guard, production `FLASK_SECRET_KEY` fail-fast, `0` silent `except: pass` blocks.

## 2. Flip Private & Transfer Checklist
1. **Flip GitHub repository to Private:** `Settings → General → Danger Zone → Change visibility → Private`.
2. **Transfer GitHub ownership** (or clone into buyer's private org/repo). Update `GITHUB_REPOSITORY` and `CODEOWNERS_USERS` in `.env`.
3. **Transfer or recreate Vercel project:** Connect buyer's private repo; `vercel.json` and `.vercelignore` deploy out of the box.
4. **Transfer or recreate Supabase project:** Either transfer the project in Supabase Settings or create a new project and set `SUPABASE_URL` / `SUPABASE_ACCESS_TOKEN` (or `SUPABASE_DB_URL`).
5. **Rotate all credentials (mandatory on handoff):**
   - `FLASK_SECRET_KEY` (32+ random bytes) & `EMAIL_TOKEN_SECRET` & `EMAIL_WEBHOOK_SECRET`
   - `GEMINI_API_KEY`, optional `GROQ_API_KEY`
   - `SMTP_USER` / `SMTP_PASS` (or verified Resend/Brevo key)
   - `UPSTASH_REDIS_URL`
   - `GH_TOKEN` (scope strictly to fine-grained `actions: write` + `metadata: read`)
   - `ADMIN_EMAILS` (replace with buyer's operator email(s))
6. **Bootstrap in one command:**
   ```bash
   python scripts/bootstrap.py --dry-run   # preview safely (never prints secrets)
   python scripts/bootstrap.py --all       # metadata, GH Secrets, schema.sql, Vercel env, verify
   ```
7. **Verify handoff readiness:**
   ```bash
   python scripts/turnkey_deploy_check.py
   ```
   Confirm `GET /api/health?deep=1` returns `"status": "healthy"`, `"database_status": "connected"`, `"rate_limit_backend": "redis"`, and `GET /api/catalog/preview?limit=3` returns `3` live rows.

## 3. Honest Unit Economics (Planning Estimates)
| Scale | Vercel | Supabase | Upstash Redis | Email | LLM APIs | Est. Fixed/Mo |
|---|---|---|---|---|---|---|
| **Baseline / Beta** | `$0` (Hobby) | `$0` (Free) | `$0` (Free) | `$0` (Gmail SMTP / Resend free) | `$0` (Free-tier quotas) | **`$0/mo`** |
| **~100 Active Users** | `$0–$20` | `$0–$25` (Pro recommended for backups & leaked-pw protection) | `$0` (Free) | `$0–$20` (verified domain recommended) | Usage-dependent | **`~$0–$65/mo`** |
| **~1,000 Active Users** | `$20` (Pro) | `$25+` (Pro) | `$10` (Pay-as-you-go) | `$20+` (Resend/Brevo/SES) | Usage-dependent (bounded `MAX_JOBS_TO_SCREEN`) | **`~$75+/mo + LLM usage`** |

*Note: Exact LLM spend depends on per-user `MAX_JOBS_TO_SCREEN` and provider pricing; deterministic prefiltering reduces screened records substantially before any LLM call.*

## 4. Transparent Feature Status
- **Production-ready:** Auth, RLS multi-tenancy, shared ATS catalog (`111` seed boards, `9` parsers), prefilter, bounded LLM screening & kit drafting, tracker, daily briefing emails, admin overview, CSV/JSON export, account deletion, dynamic `.env` bootstrap.
- **Optional / Partial (off by default):**
  - `/api/billing/checkout` returns metadata only (no live Razorpay/Stripe checkout session creation yet); `BILLING_ENABLED=false`.
  - `/api/webhooks/qstash` updates run status to `"running"` only (does not execute a crawl inside the webhook).
  - `SENTRY_DSN` requires installing `sentry-sdk` separately.
  - `POSTHOG_API_KEY` helper has zero runtime callers (Vercel Analytics is active instead).
