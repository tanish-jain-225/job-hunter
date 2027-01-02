# Go-To-Market & Commercial Launch Checklist

Concrete steps to take **Job Hunter (`v3.0.0`)** from `$0/mo` open beta to paid subscriptions.

## 1. Custom Domain & Deliverability (Required Before Scaling Email)
1. Attach your custom domain in **Vercel → Domains** and set `APP_BASE_URL=https://your-domain.com`.
2. Add your domain in **Resend** and publish the required DNS records (`SPF`, `DKIM`, `DMARC`).
3. Set `EMAIL_FROM="Job Hunter <briefings@your-domain.com>"` and `EMAIL_PROVIDER=auto` (falls back `resend → brevo → smtp → console`).
4. Configure Resend bounce/complaint webhook → `POST https://your-domain.com/api/webhooks/email` with `EMAIL_WEBHOOK_SECRET`.

## 2. Turning On Paid Subscriptions (`BILLING_ENABLED=true`)
- **India / INR (Razorpay):**
  1. Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`.
  2. Point Razorpay webhook to `POST https://your-domain.com/api/webhooks/razorpay` (events: `subscription.activated`, `subscription.charged`, `payment.captured`, `subscription.cancelled`, `subscription.halted`).
  3. Set `BILLING_ENABLED=true` on Vercel & GitHub Secrets.
- **Global / USD (Stripe):**
  1. Create recurring monthly prices for **Pro** (`$5/mo`) and **Team** (`$19/mo`) in Stripe.
  2. Set `STRIPE_SECRET_KEY`, `STRIPE_PRICE_PRO`, `STRIPE_PRICE_TEAM`, `STRIPE_WEBHOOK_SECRET`.
  3. Point Stripe webhook to `POST https://your-domain.com/api/webhooks/stripe` (events: `checkout.session.completed`, `invoice.paid`, `customer.subscription.updated`, `customer.subscription.deleted`).
  4. Set `BILLING_ENABLED=true`.
- **Self-serve cancellations:** Stripe users get `POST /api/billing/portal` automatically.

## 3. Infrastructure Upgrade Triggers
- **Supabase Free → Pro (`$25/mo`):** Upgrade when reaching paying users (adds daily automated backups, disables 7-day pause, enables Auth leaked-password protection).
- **Vercel Hobby → Pro (`$20/mo`):** Upgrade when exceeding Hobby bandwidth or commercial-use terms.
- **Upstash Redis:** Stays free up to `500k` commands/mo; switch to pay-as-you-go above that.

## 4. Core SaaS KPIs to Track (Admin Modal + Optional PostHog)
- **Activation rate:** % of signups who complete resume upload + target setup within 24h.
- **Weekly active users (`active_users_7d`):** Visible inside Admin Overview modal (`GET /api/admin/overview`).
- **Conversion to paid:** `plans.pro + plans.team` divided by total `user_profiles`.
- **Deliverability health:** `email_suppressions / user_profiles` (keep `< 2%`).
- **Webhook reliability:** `billing_webhook_events` count with zero duplicate mutations.
