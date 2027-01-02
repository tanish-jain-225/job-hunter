# ADR 003: Pluggable Free-Tier Email Failover and Persistent Async Runs

- **Status:** Accepted
- **Date:** 2027-01

## Context

Hosting on `$0/mo` serverless infrastructure introduces ephemeral container memory, cold starts, and upstream email provider restrictions (for example, Resend requires a verified custom sending domain and rejects `@gmail.com` `From:` addresses).

## Decision

1. Route transactional email through `jobhunt/email_providers.py` with `EMAIL_PROVIDER=auto` attempting `resend → brevo → smtp → console` in order, while forced providers return errors without silently switching.
2. Persist async `/api/runs` records and `idempotency_key` deduplication in `public.user_pipeline_runs` whenever Supabase is configured, falling back to an in-memory bounded ledger (`_LOCAL_RUNS`) only in zero-`.env` local/test mode.
3. Keep built-in Vercel Web Analytics & Speed Insights as zero-key default telemetry on Vercel deployments.

## Consequences

- Zero fixed hosting cost while maintaining cross-container run visibility and reliable email dispatch.
- Operators can upgrade email or queue providers (`RESEND_API_KEY`, `BREVO_API_KEY`, `QSTASH_TOKEN`, `BILLING_ENABLED`) strictly through environment variables with no code edits.
