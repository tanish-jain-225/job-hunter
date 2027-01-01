-- ==============================================================================
-- Job Hunter — Product v2 Migration (002_product_v2.sql)
-- Idempotent, backwards-compatible, atomic transaction.
-- Safe to run once in Supabase SQL Editor — existing v1.2.5 data is preserved.
-- ==============================================================================

BEGIN;

-- ------------------------------------------------------------------------------
-- 1. Immutable UUID Tenant Identity (auth_user_id) — backwards-compatible backfill
-- ------------------------------------------------------------------------------
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS auth_user_id UUID,
    ADD COLUMN IF NOT EXISTS notification_email_verified BOOLEAN DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS email_suppressed BOOLEAN DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS email_suppressed_reason TEXT DEFAULT '',
    ADD COLUMN IF NOT EXISTS plan_tier TEXT DEFAULT 'free';

ALTER TABLE public.user_tracked_jobs
    ADD COLUMN IF NOT EXISTS auth_user_id UUID;

ALTER TABLE public.user_pipeline_runs
    ADD COLUMN IF NOT EXISTS auth_user_id UUID,
    ADD COLUMN IF NOT EXISTS run_id TEXT,
    ADD COLUMN IF NOT EXISTS queue_backend TEXT DEFAULT 'local',
    ADD COLUMN IF NOT EXISTS attempt_count INTEGER DEFAULT 1,
    ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;

-- Best-effort idempotent backfill from auth.users (matching lower(email))
DO $$
BEGIN
    UPDATE public.user_profiles p
    SET auth_user_id = u.id
    FROM auth.users u
    WHERE p.auth_user_id IS NULL
      AND lower(p.email) = lower(u.email);

    UPDATE public.user_tracked_jobs j
    SET auth_user_id = p.auth_user_id
    FROM public.user_profiles p
    WHERE j.auth_user_id IS NULL
      AND p.auth_user_id IS NOT NULL
      AND lower(j.user_email) = lower(p.email);

    UPDATE public.user_pipeline_runs r
    SET auth_user_id = p.auth_user_id
    FROM public.user_profiles p
    WHERE r.auth_user_id IS NULL
      AND p.auth_user_id IS NOT NULL
      AND lower(r.user_email) = lower(p.email);
EXCEPTION
    WHEN others THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS idx_user_profiles_auth_user_id ON public.user_profiles (auth_user_id);
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_auth_user_id ON public.user_tracked_jobs (auth_user_id);
CREATE INDEX IF NOT EXISTS idx_user_pipeline_runs_auth_user_id ON public.user_pipeline_runs (auth_user_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_pipeline_runs_run_id ON public.user_pipeline_runs (run_id) WHERE run_id IS NOT NULL;

-- Dual-safe RLS policies: honor immutable auth.uid() when populated, fall back to email during transition
DROP POLICY IF EXISTS "Allow user to manage own profile" ON public.user_profiles;
CREATE POLICY "Allow user to manage own profile"
    ON public.user_profiles FOR ALL
    USING (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

DROP POLICY IF EXISTS "Allow user to access own tracked jobs" ON public.user_tracked_jobs;
CREATE POLICY "Allow user to access own tracked jobs"
    ON public.user_tracked_jobs FOR ALL
    USING (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(user_email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(user_email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

DROP POLICY IF EXISTS "Allow user to access own pipeline runs" ON public.user_pipeline_runs;
CREATE POLICY "Allow user to access own pipeline runs"
    ON public.user_pipeline_runs FOR ALL
    USING (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(user_email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(user_email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

-- ------------------------------------------------------------------------------
-- 2. Shared Normalized Job Catalog (Instant Onboarding + Ghost-Job Age Signal)
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.jobs (
    job_id TEXT PRIMARY KEY,
    company TEXT NOT NULL,
    ats TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT DEFAULT '',
    url TEXT DEFAULT '',
    description_hash TEXT DEFAULT '',
    salary_parsed TEXT DEFAULT '',
    posted_at TIMESTAMPTZ,
    first_seen_at TIMESTAMPTZ DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ DEFAULT NOW(),
    is_active BOOLEAN DEFAULT TRUE,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_jobs_active_last_seen ON public.jobs (is_active, last_seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_ats_company ON public.jobs (ats, company);

ALTER TABLE public.jobs ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Authenticated users read active jobs" ON public.jobs;
CREATE POLICY "Authenticated users read active jobs"
    ON public.jobs FOR SELECT
    USING ((select auth.role()) = 'authenticated' OR ((select auth.jwt()) ->> 'role') = 'service_role');
DROP POLICY IF EXISTS "Service role writes shared jobs" ON public.jobs;
CREATE POLICY "Service role writes shared jobs"
    ON public.jobs FOR ALL
    USING (((select auth.jwt()) ->> 'role') = 'service_role')
    WITH CHECK (((select auth.jwt()) ->> 'role') = 'service_role');

-- ------------------------------------------------------------------------------
-- 3. Candidate Relevance Feedback (Powers Precision/Recall Tuning)
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_job_feedback (
    id BIGSERIAL PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES public.user_profiles(email) ON DELETE CASCADE,
    auth_user_id UUID,
    job_id TEXT NOT NULL,
    label TEXT NOT NULL CHECK (label IN ('relevant', 'irrelevant', 'closed', 'wrong_location')),
    reason TEXT DEFAULT '',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_user_job_feedback UNIQUE (user_email, job_id)
);

CREATE INDEX IF NOT EXISTS idx_user_job_feedback_email ON public.user_job_feedback (lower(user_email), created_at DESC);
ALTER TABLE public.user_job_feedback ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Users manage own job feedback" ON public.user_job_feedback;
CREATE POLICY "Users manage own job feedback"
    ON public.user_job_feedback FOR ALL
    USING (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR lower((select auth.jwt()) ->> 'email') = lower(user_email)
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR lower((select auth.jwt()) ->> 'email') = lower(user_email)
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

-- ------------------------------------------------------------------------------
-- 4. Subscriptions & Usage Ledger (Zero Fixed Cost Until Billing Enabled)
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_subscriptions (
    user_email TEXT PRIMARY KEY REFERENCES public.user_profiles(email) ON DELETE CASCADE,
    auth_user_id UUID,
    plan TEXT NOT NULL DEFAULT 'free' CHECK (plan IN ('free', 'pro', 'team')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'trialing', 'past_due', 'cancelled')),
    provider TEXT DEFAULT 'none',
    external_id TEXT DEFAULT '',
    current_period_end TIMESTAMPTZ,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.usage_ledger (
    id BIGSERIAL PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES public.user_profiles(email) ON DELETE CASCADE,
    period_ym TEXT NOT NULL,
    metric TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_usage_ledger UNIQUE (user_email, period_ym, metric)
);

ALTER TABLE public.user_subscriptions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.usage_ledger ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Users read own subscription" ON public.user_subscriptions;
CREATE POLICY "Users read own subscription"
    ON public.user_subscriptions FOR SELECT
    USING (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR lower((select auth.jwt()) ->> 'email') = lower(user_email)
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );
DROP POLICY IF EXISTS "Users read own usage ledger" ON public.usage_ledger;
CREATE POLICY "Users read own usage ledger"
    ON public.usage_ledger FOR SELECT
    USING (
        lower((select auth.jwt()) ->> 'email') = lower(user_email)
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

-- ------------------------------------------------------------------------------
-- 5. Email Suppression List & Security Audit Events
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.email_suppressions (
    email TEXT PRIMARY KEY,
    reason TEXT NOT NULL DEFAULT 'unsubscribe',
    source TEXT DEFAULT 'user',
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.audit_events (
    id BIGSERIAL PRIMARY KEY,
    user_email TEXT DEFAULT '',
    auth_user_id UUID,
    event_type TEXT NOT NULL,
    metadata_json JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_events_created_at ON public.audit_events (created_at DESC);
ALTER TABLE public.email_suppressions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_events ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Service role manages suppressions" ON public.email_suppressions;
CREATE POLICY "Service role manages suppressions"
    ON public.email_suppressions FOR ALL
    USING (((select auth.jwt()) ->> 'role') = 'service_role')
    WITH CHECK (((select auth.jwt()) ->> 'role') = 'service_role');
DROP POLICY IF EXISTS "Service role manages audit events" ON public.audit_events;
CREATE POLICY "Service role manages audit events"
    ON public.audit_events FOR ALL
    USING (((select auth.jwt()) ->> 'role') = 'service_role')
    WITH CHECK (((select auth.jwt()) ->> 'role') = 'service_role');

-- Grants
GRANT SELECT ON public.jobs TO authenticated;
GRANT ALL ON public.jobs TO service_role;
GRANT ALL ON public.user_job_feedback TO authenticated, service_role;
GRANT SELECT ON public.user_subscriptions, public.usage_ledger TO authenticated;
GRANT ALL ON public.user_subscriptions, public.usage_ledger, public.email_suppressions, public.audit_events TO service_role;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO authenticated, service_role;

COMMIT;
