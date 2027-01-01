# Zero-Cost Production Activation Guide (`$0/month` Fixed Cost)

Job Hunter v2 runs immediately with **zero new environment variables** using safe local fallbacks.
When you are ready to turn on production SaaS integrations for free, fill only the rows you want in both `.env` (local/GitHub Actions) and Vercel Project Settings -> Environment Variables.

## 1. One-Time Database Migration (Optional, Free on Supabase)

Open your Supabase Dashboard -> **SQL Editor** and run [`supabase/migrations/002_product_v2.sql`](../supabase/migrations/002_product_v2.sql).
It runs inside a single atomic transaction (`BEGIN; ... COMMIT;`), is idempotent, and preserves all existing v1.2.5 rows.

## 2. Optional `$0/month` Free-Tier Matrix

| Capability | Free Service (Limit) | Env Var(s) to Add | Default If Unset |
| --- | --- | --- | --- |
| Transactional Email | [Resend](https://resend.com) (`100/day, 3,000/mo`) | `EMAIL_PROVIDER=auto`, `RESEND_API_KEY=...`, `EMAIL_FROM=Job Hunter <onboarding@resend.dev>` | Falls back to Brevo -> Gmail SMTP -> console |
| Email Overflow | [Brevo](https://www.brevo.com) (`300/day, ~9,000/mo`) | `BREVO_API_KEY=...` | Skipped |
| HTTPS Unsubscribe & Verify | Your Vercel URL | `APP_BASE_URL=https://job-hunter-web-board.vercel.app`, `EMAIL_TOKEN_SECRET=<random-32-chars>` | Uses `mailto:` header |
| Shared Rate Limit Store | [Upstash Redis](https://upstash.com) (`500k cmds/mo`) | `UPSTASH_REDIS_URL=rediss://...` | Uses in-memory limiter |
| Async Run Queue | [Upstash QStash](https://upstash.com/docs/qstash) (`1,000 msgs/day`) | `QSTASH_TOKEN=...`, `QSTASH_CURRENT_SIGNING_KEY=...` | Uses GitHub Actions or local queue |
| Error Monitoring | [Sentry](https://sentry.io) (`5,000 errors/mo`) | `SENTRY_DSN=https://...` (+ optional `pip install sentry-sdk`) | Disabled (no-op) |
| Product Analytics | [PostHog](https://posthog.com) (`1M events/mo`) | `POSTHOG_API_KEY=phc_...`, `POSTHOG_HOST=https://us.i.posthog.com` | Disabled (no-op) |
| Structured Logs | Built-in stdlib | `LOG_FORMAT=json` | Standard text logs |
| Billing (Optional) | Razorpay / Stripe (`$0/mo` fixed, tx fee only) | `BILLING_ENABLED=true` + provider keys & webhook secret | Disabled (100% free mode) |

## 3. Webhook Endpoints to Register (If Enabled)

- Email bounce/complaint webhook: `POST <APP_BASE_URL>/api/webhooks/email` (`EMAIL_WEBHOOK_SECRET`)
- QStash run callback: `POST <APP_BASE_URL>/api/webhooks/qstash` (`QSTASH_CURRENT_SIGNING_KEY`)
- Razorpay webhook: `POST <APP_BASE_URL>/api/webhooks/razorpay` (`RAZORPAY_WEBHOOK_SECRET`)
- Stripe webhook: `POST <APP_BASE_URL>/api/webhooks/stripe` (`STRIPE_WEBHOOK_SECRET`)

## 4. Verify After Deploying

Open `<APP_BASE_URL>/api/health?deep=1` and confirm:
- `"status": "healthy"`
- `"email_provider"` matches your chosen sender
- `"queue_backend"` matches your chosen queue
- `"rate_limit_backend"` is `"redis"` once `UPSTASH_REDIS_URL` is configured
