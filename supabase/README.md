# Supabase Database Schema & Migrations

This directory holds the PostgreSQL schema, ordered migrations, and teardown script for multi-tenant cloud deployments of **Job Hunter (`v3.1.0`)**.

## Files

- **`schema.sql`** — Full idempotent fresh-install schema covering all `10` RLS-protected tables (`user_profiles`, `user_tracked_jobs`, `user_pipeline_runs`, `jobs`, `user_job_feedback`, `user_subscriptions`, `usage_ledger`, `email_suppressions`, `audit_events`, `billing_webhook_events`), `plan_tier` privilege-guard trigger, dual-safe `auth_user_id` RLS policies, indexes, `updated_at` triggers, and least-privilege grants.
- **`migrations/002_product_v2.sql`** — Upgrades v1.x deployments to v2 schema (immutable `auth_user_id`, dual-safe RLS, catalog/feedback/billing/suppression/audit tables).
- **`migrations/003_revoke_rls_auto_enable_public_exec.sql`** — Revokes `PUBLIC`/`anon`/`authenticated` `EXECUTE` privilege on `public.rls_auto_enable()` if present.
- **`migrations/004_admin_sync_and_auth_uuid_backfill.sql`** — Backfills `auth_user_id` from `auth.users` and marks confirmed Auth emails as verified.
- **`migrations/005_runs_idempotency_key.sql`** — Adds `idempotency_key` column and partial unique index on `public.user_pipeline_runs` for persistent serverless `/api/runs`.
- **`migrations/006_billing_webhook_idempotency.sql`** — Creates `public.billing_webhook_events` (RLS enabled, `service_role` only, unique `(provider, event_id)`) for durable Razorpay/Stripe webhook idempotency.
- **`migrations/007_rls_plan_tier_guard.sql`** — Adds `BEFORE INSERT OR UPDATE` trigger preventing `anon`/`authenticated` JWT roles from self-assigning or mutating `public.user_profiles.plan_tier`.
- **`migrations/008_security_and_runs_constraints.sql`** — Adds full `UNIQUE (run_id)` constraint (fixes Postgres `42P10` on `/api/runs`), `CHECK (plan_tier IN ('free','pro','team'))`, locks `auth_user_id`/`notification_email_verified`/`email_suppressed`/`plan_tier`, binds RLS `WITH CHECK` policies to caller JWT email, and revokes direct `DELETE` on `user_pipeline_runs` from `authenticated`.
- **`teardown.sql`** — Atomic destructive reset script (drops all `10` tables, sequences, triggers, and `handle_updated_at()`). **Never run on production data unless you intend a complete wipe.**

## Recommended Setup Order

1. **Brand-new project:** Run `schema.sql` once in the Supabase SQL Editor (or `python scripts/bootstrap.py --all`).
2. **Existing v1.x project:** Run `migrations/002` → `003` → `004` → `005` → `006` → `007` → `008` in order.
3. **Verify:** Confirm all `10` tables show RLS enabled and check **Database → Advisors → Security** shows `0` table/policy lints. *(Note: `auth_leaked_password_protection` is a Supabase Pro dashboard setting; on Free tier, Job Hunter performs a client-side k-anonymity check on signup instead.)*
