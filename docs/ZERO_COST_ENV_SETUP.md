# Zero-Cost Setup Guide (`$0/month` Fixed Cost)

Job Hunter runs cleanly in **three progressive tiers** — start with **no `.env` at all**, then add only the free services you want. Changing `.env` locally and on Vercel transfers **100% of ownership** with zero code edits.

---

## Tier 0 — Local Instant Try (No `.env`, No Signups, `$0`)

```bash
pip install -e .
python -m jobhunt check
python -m jobhunt run --mock --scorer keyword
python -m jobhunt web
```

Open `http://127.0.0.1:5000`. All pages (`/`, `/privacy`, `/terms`, `/data-deletion`), `/api/health`, `/api/catalog/preview`, PDF/DOCX/TXT upload parsing, feedback, runs, and export/delete work locally with safe in-memory/file fallbacks.

---

## Tier 1 — Essential Free Stack (Vercel Prod + Daily Radar, `$0/month`)

| Service | Where to Get It (Free Tier) | Env Var(s) | Local `.env` | Vercel | GitHub Secrets |
| --- | --- | --- | :---: | :---: | :---: |
| **Supabase** | [supabase.com](https://supabase.com) → Project Settings → API (`500 MB` DB, `50k` MAU) | `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWT_SECRET` | Yes | Yes | Yes |
| **Gemini AI** | [aistudio.google.com](https://aistudio.google.com) → Get API Key | `GEMINI_API_KEY` | Yes | Yes | Yes |
| **Email (SMTP)** | [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) (16-char App Password) | `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER`, `SMTP_PASS` | Yes | Yes | Yes |
| **GitHub Dispatch** | [github.com/settings/tokens](https://github.com/settings/tokens) (Fine-grained PAT: `actions: write` + `contents: read`) | `GH_TOKEN` | Optional | Yes | — |
| **Flask Secret** | Generate locally (command below) | `FLASK_SECRET_KEY` | Yes | Yes | — |
| **Auth Gate** | Set `true` in production | `AUTH_REQUIRED=true` | Optional | Yes | — |

New fork database setup: paste [`supabase/schema.sql`](../supabase/schema.sql) once in Supabase SQL Editor. Existing v1 databases: paste [`supabase/migrations/002_product_v2.sql`](../supabase/migrations/002_product_v2.sql) once.

Generate strong random secrets (use separate values for `FLASK_SECRET_KEY` and `EMAIL_TOKEN_SECRET`):

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

---

## Tier 2 — Ownership & Rebranding (5 Optional Vars)

Fork this repository and set these to claim complete branding, SEO/OG tags, CSP, legal contact links, footer links, and email source links without editing source code:

| Env Var | Purpose | Vercel Auto-Detect If Unset |
| --- | --- | --- |
| `APP_NAME` | Site title, legal header, digest footer | `"Job Hunter"` |
| `APP_BASE_URL` | Canonical URL, HTTPS unsubscribe & verify links | `https://$VERCEL_PROJECT_PRODUCTION_URL` |
| `GITHUB_REPOSITORY` | `owner/repo` for Actions dispatch & release links | `$VERCEL_GIT_REPO_OWNER/$VERCEL_GIT_REPO_SLUG` |
| `SUPPORT_EMAIL` | Legal privacy contact email | Falls back to `SMTP_USER` |
| `CONTACT_URL` | Explicit privacy/security URL (`https://` or `mailto:`) | Falls back to `mailto:` or `<repo>/security` |

---

## Tier 3 — Optional `$0/month` Upgrades

| Capability | Free Service & Limit | Env Var(s) | Fallback If Unset |
| --- | --- | --- | --- |
| Transactional Email | [Resend](https://resend.com) (`100/day, 3,000/mo`) | `EMAIL_PROVIDER=auto`, `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_TOKEN_SECRET` (15-min `403` circuit-breaker promotes Resend automatically once a custom domain is verified) | Brevo → SMTP → console |
| Email Overflow | [Brevo](https://www.brevo.com) (`300/day, ~9,000/mo`) | `BREVO_API_KEY` | Skipped |
| Shared Rate Limit | [Upstash Redis](https://upstash.com) (`500k cmds/mo`) | `UPSTASH_REDIS_URL=rediss://...` | In-memory limiter |
| Async Run Queue | [Upstash QStash](https://upstash.com/docs/qstash) (`1,000 msgs/day`) | `QSTASH_TOKEN`, `QSTASH_CURRENT_SIGNING_KEY` (webhook verifies JWT and dispatches GitHub Actions when configured) | GitHub Actions / local |
| Error Monitoring | Optional: [Sentry](https://sentry.io) (`5,000 errors/mo`) | `SENTRY_DSN` (+ `pip install sentry-sdk`) | Disabled (Vercel Analytics used by default) |
| Web Analytics | **Built-in Vercel Analytics & Speed Insights** (`$0/mo`, zero keys) | Enable once in Vercel Project → Analytics | Same-origin on `VERCEL=1`; disabled locally |
| Product Analytics | Optional: [PostHog](https://posthog.com) (`1M events/mo`) | `POSTHOG_API_KEY`, `POSTHOG_HOST=https://us.i.posthog.com` | Disabled (no-op) |
| Structured Logs | Built-in stdlib | `LOG_FORMAT=json` | Standard text logs |
| Monetization / Billing | Razorpay / Stripe (`$0/mo` fixed, tx fee only) | `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` (auto-activates when set; test/live auto-detected; optional `RAZORPAY_PLAN_PRO`/`TEAM`) | Free open-beta mode (`BILLING_ENABLED=auto`) |

---

## Webhook Endpoints (Only If Enabled)

- `POST <APP_BASE_URL>/api/webhooks/email` (`EMAIL_WEBHOOK_SECRET`)
- `POST <APP_BASE_URL>/api/webhooks/qstash` (`QSTASH_CURRENT_SIGNING_KEY`)
- `POST <APP_BASE_URL>/api/webhooks/razorpay` (`RAZORPAY_WEBHOOK_SECRET`)
- `POST <APP_BASE_URL>/api/webhooks/stripe` (`STRIPE_WEBHOOK_SECRET`)

---

## Verify After Deploying

Open `<APP_BASE_URL>/api/health?deep=1` and check:
- `"status": "healthy"`
- `"mode"` (`"local-zero-env"`, `"local"`, or `"vercel"`)
- `"app_name"`, `"app_base_url"`, `"github_repo"` match your ownership settings
- `"database_status": "connected"` when Supabase keys are set
- `"rate_limit_backend": "redis"` when `UPSTASH_REDIS_URL` is set
