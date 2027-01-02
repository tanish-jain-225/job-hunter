# Buyer Handoff & Flip-Private Runbook

Step-by-step operational runbook for transferring **Job Hunter (`v3.1.0`)** from the current public flagship setup to a buyer's private production environment.

## 1. Pre-Transfer Inventory (Current Live Baseline)
- **Web App:** Flask WSGI (`api/index.py`) on Vercel Hobby (zero-build JS/CSS + built-in Vercel Web Analytics & Speed Insights, immutable static caching, `1200×630` OG card, `/robots.txt`, `/sitemap.xml`, `/site.webmanifest`).
- **Database & Auth:** Supabase PostgreSQL (`10` RLS tables, migrations `002`–`007` applied incl. `billing_webhook_events` and `plan_tier` self-upgrade guard trigger, `1,500` active shared jobs in `public.jobs`).
- **Rate Limiting:** Upstash Redis (automatic in-memory fallback when unset).
- **Primary & Fallback LLMs:** Google Gemini (`gemini-3.5-flash`, multi-key rotation) + Groq fallback (`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`).
- **Email Failover:** `EMAIL_PROVIDER=auto` (`resend → brevo → smtp → console`) with 15-minute `403` domain-unverified circuit-breaker; Gmail SMTP delivers today at `$0/mo`, Resend takes over automatically once a custom domain is verified.
- **Monetization:** Wired end-to-end for **Razorpay (`INR`, test/live auto-detect, 30-day Orders + optional recurring Subscriptions)** and **Stripe (`USD` Checkout + Portal)**. Auto-activates (`BILLING_ENABLED=auto`) whenever full provider credentials are set; explicit `BILLING_ENABLED=false` forces free beta.
- **Automation:** GitHub Actions (`daily.yml` with `--send` on scheduled `multi` mode + keep-alive ping, `ci.yml`, `codeql.yml` v4, `release.yml`, `setup-db.yml`, `uptime.yml`).
- **Security Posture:** Python `3.10–3.12`, `0` open Dependabot alerts, CodeQL v4 (`python` + `javascript-typescript`), cookie CSRF guard, strict SSRF redirect checks, bounded DOCX streaming guard, fail-fast `FLASK_SECRET_KEY`, `plan_tier` DB trigger lock, server-side Razorpay amount/currency + HMAC verification, webhook idempotency inserted after DB write succeeds.

## 2. Flip Private & Transfer Checklist
1. **Flip GitHub repository to Private:** `Settings → General → Danger Zone → Change visibility → Private`.
2. **Transfer GitHub ownership** (or clone into buyer's private org/repo). Update `GITHUB_REPOSITORY` and `CODEOWNERS_USERS` in `.env`.
3. **Transfer or recreate Vercel project:** Connect buyer's private repo; `vercel.json` and `.vercelignore` deploy out of the box.
4. **Transfer or recreate Supabase project:** Transfer in Supabase Settings or create a new project and apply `supabase/schema.sql` (or run `python scripts/bootstrap.py --all`).
5. **Rotate all credentials (mandatory on handoff):**
   - `FLASK_SECRET_KEY` (32+ random bytes), `EMAIL_TOKEN_SECRET`, `EMAIL_WEBHOOK_SECRET`
   - `GEMINI_API_KEY`, optional `GROQ_API_KEY`
   - `SMTP_USER` / `SMTP_PASS` (or verified Resend/Brevo key)
   - `UPSTASH_REDIS_URL`
   - `GH_TOKEN` (fine-grained `actions: write` + `metadata: read`)
   - `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (and/or `STRIPE_*`)
   - `ADMIN_EMAILS` (replace with buyer's operator emails)
6. **Bootstrap & Verify in two commands:**
   ```bash
   python scripts/bootstrap.py --all
   python scripts/turnkey_deploy_check.py
   ```
   Confirm `GET /api/health?deep=1` returns `"status": "healthy"`, `"database_status": "connected"`, `"rate_limit_backend": "redis"`, and `GET /api/catalog/preview?limit=3` returns `3` live rows.

## 3. Honest Unit Economics (Planning Estimates)
| Scale | Vercel | Supabase | Upstash Redis | Email | LLM APIs | Est. Fixed/Mo |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Open Beta / Test Mode** | `$0` (Hobby) | `$0` (Free) | `$0` (Free) | `$0` (SMTP) | `$0` (Free tiers) | **`$0/mo`** |
| **First Paying Users** | `$20` (Pro — TOS) | `$25` (Pro — backups) | `$0` (Free) | `$0–$20` (Resend) | Usage-dependent | **`~$45–$65/mo`** |
| **~1,000 Active Users** | `$20` (Pro) | `$25+` (Pro) | `$10` (PAYG) | `$20+` (Resend/SES) | Usage-dependent (capped by `usage_ledger`) | **`~$75+/mo + LLM usage`** |

## 4. Transparent Feature Status
- **Production-ready:** Auth, RLS multi-tenancy (`10` tables + `plan_tier` guard trigger), shared ATS catalog (`111` seed boards, `9` parsers), prefilter, bounded LLM screening & kit drafting, tracker, daily briefing emails (`auto` failover + `403` circuit-breaker), Razorpay/Stripe checkout + verify + cancel + history + idempotent webhooks, admin overview with MRR KPIs, CSV/JSON export, account deletion (with best-effort subscription cancel), dynamic `.env` bootstrap.
- **Optional / External prerequisites:** Custom domain for Resend (`SPF`/`DKIM`/`DMARC`), live Razorpay/Stripe merchant keys, `QSTASH_*` (optional async callback trigger), `SENTRY_DSN` (requires installing `sentry-sdk`).
