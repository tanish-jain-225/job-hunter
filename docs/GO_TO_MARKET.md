# Go-To-Market & Commercial Launch Checklist (`v3.1.0`)

Concrete steps to take **Job Hunter (`v3.1.0`)** from `$0/mo` open beta / test mode to live paid subscriptions.

## 1. Razorpay Launch (Only 3 Env Vars Needed — Auto-Activates!)
`BILLING_ENABLED` defaults to `auto`, so adding these 3 keys activates monetization, Checkout modal, Test/Live badge, and Free/Pro/Team limits automatically:

```env
RAZORPAY_KEY_ID=rzp_test_...         # switch to rzp_live_... when ready
RAZORPAY_KEY_SECRET=...
RAZORPAY_WEBHOOK_SECRET=...
```

- **Default mode (zero dashboard plan setup):** 30-day Order Checkout (`POST /v1/orders`) with HMAC + server-side amount verification and `current_period_end = now + 30d`.
- **Optional recurring mode:** Create Pro (`₹199/mo`) and Team (`₹999/mo`) Plans in Razorpay and add `RAZORPAY_PLAN_PRO` / `RAZORPAY_PLAN_TEAM`.
- **Webhook setup (Razorpay Dashboard → Settings → Webhooks):**
  - URL: `https://job-hunter-web-board.vercel.app/api/webhooks/razorpay`
  - Secret: same `RAZORPAY_WEBHOOK_SECRET`
  - Events: `payment.captured`, `subscription.activated`, `subscription.charged`, `subscription.paused`, `subscription.halted`, `subscription.cancelled`, `subscription.expired`, `subscription.pending`

## 2. Optional Global / USD Payments (Stripe)
1. Set `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, and optional `STRIPE_PRICE_PRO` / `STRIPE_PRICE_TEAM`.
2. Point Stripe webhook to `POST https://your-domain.com/api/webhooks/stripe` (`checkout.session.completed`, `invoice.paid`, `customer.subscription.updated`, `customer.subscription.deleted`).
3. Self-serve cancellations use `POST /api/billing/portal` automatically.

## 3. Custom Domain & Resend Deliverability
1. Attach your custom domain in **Vercel → Domains** and set `APP_BASE_URL=https://your-domain.com`.
2. Add and verify your domain in **Resend** (`SPF`, `DKIM`, `DMARC`).
3. Set `EMAIL_FROM="Job Hunter <briefings@your-domain.com>"`. With `EMAIL_PROVIDER=auto`, the 15-minute `403` circuit-breaker promotes Resend automatically once verified.
4. Point Resend's bounce/complaint webhook → `POST https://your-domain.com/api/webhooks/email` with `EMAIL_WEBHOOK_SECRET`.

## 4. Infrastructure Upgrade Triggers
- **Vercel Hobby → Pro (`$20/mo`):** Required by Vercel TOS when switching from free beta / test mode to live paid commercial revenue.
- **Supabase Free → Pro (`$25/mo`):** Recommended upon paying users (adds daily automated backups, removes 7-day pause, enables Auth leaked-password protection).
- **Upstash Redis:** Stays free up to `500k` commands/mo; switch to PAYG above that.

## 5. SaaS KPIs (Live Inside Admin Overview Modal)
- **Active users (`7d` / `30d`)**
- **Active plans (`Free` / `Pro` / `Team`)**
- **Estimated MRR (`INR` / `USD`) & Paid Conversion Rate (`%`)**
- **Deliverability health (`email_suppressions / user_profiles`, keep `< 2%`)**
- **Webhook reliability (`billing_webhook_events`)**
