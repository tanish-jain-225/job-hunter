# ADR 002: Dual-Safe RLS Tenancy and `.env`-Driven Branding

- **Status:** Accepted
- **Date:** 2027-01

## Context

Early deployments keyed Supabase tables on normalized `email` strings and contained hardcoded instance URLs/repository names across templates and headers. Re-forking required manual code edits, and email changes posed tenancy fragility.

## Decision

1. Backfill immutable `auth_user_id` UUIDs on `user_profiles`, `user_tracked_jobs`, `user_pipeline_runs`, `user_job_feedback`, and `user_subscriptions`, and enforce dual-safe RLS policies checking `auth_user_id = (select auth.uid())` when present (falling back to lowercase email only while `auth_user_id IS NULL`).
2. Centralize all instance identity (`APP_NAME`, `APP_BASE_URL`, `GITHUB_REPOSITORY`, `SUPPORT_EMAIL`, `CONTACT_URL`) in `jobhunt/branding.py` with automatic Vercel system env detection so forks transfer ownership solely through `.env`.
3. Remove automatic `service_role` retry on failed user-JWT writes/deletes so RLS rejections fail honestly.

## Consequences

- Fresh forks work locally with zero `.env` and rebrand cleanly in production via env vars alone.
- User-facing requests strictly respect PostgreSQL RLS; `SUPABASE_SERVICE_ROLE_KEY` is reserved for trusted background workers, webhooks, and account deletion via Auth Admin API.
