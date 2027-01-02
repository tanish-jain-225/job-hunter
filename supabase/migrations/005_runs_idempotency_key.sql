-- Migration 005: Add idempotency_key and partial unique index on public.user_pipeline_runs
-- Enables persistent serverless /api/runs records with safe idempotent deduplication.
BEGIN;

ALTER TABLE public.user_pipeline_runs
    ADD COLUMN IF NOT EXISTS idempotency_key TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_user_pipeline_runs_idempotency
    ON public.user_pipeline_runs (lower(user_email), idempotency_key)
    WHERE idempotency_key IS NOT NULL;

COMMIT;
