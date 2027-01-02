-- ==============================================================================
-- Job Hunter — Supabase PostgreSQL Multi-Tenant Persistent Memory Schema
-- Primary Key: User's Authenticated Email (email / user_email)
-- Features: Strict Tenant Isolation (RLS), Resume Studio, Notification Preferences
-- ==============================================================================

BEGIN;

-- ------------------------------------------------------------------------------
-- 1. Create User Profiles Table (Primary Key: email)
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_profiles (
    email TEXT PRIMARY KEY,
    name TEXT DEFAULT '',
    title TEXT DEFAULT '',
    education TEXT DEFAULT '',
    experience_years NUMERIC DEFAULT 0,
    skills TEXT[] DEFAULT '{}',
    target_keywords TEXT[] DEFAULT '{}',
    exclude_keywords TEXT[] DEFAULT '{}',
    profile_json JSONB DEFAULT '{}'::jsonb,
    resume_text TEXT DEFAULT '',
    resume_filename TEXT DEFAULT '',
    email_notifications_enabled BOOLEAN DEFAULT FALSE,
    notification_email TEXT DEFAULT '',
    min_score_notification NUMERIC DEFAULT 7.5,
    onboarding_completed BOOLEAN DEFAULT FALSE,
    preferred_locations TEXT[] DEFAULT '{}',
    job_types TEXT[] DEFAULT '{}',
    experience_level TEXT DEFAULT '',
    min_salary_lpa NUMERIC DEFAULT 0,
    preferred_sectors TEXT[] DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Ensure columns exist if table was previously created (safe for re-runs / migrations)
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS resume_text TEXT DEFAULT '';
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS resume_filename TEXT DEFAULT '';
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS email_notifications_enabled BOOLEAN DEFAULT FALSE;
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS notification_email TEXT DEFAULT '';
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS min_score_notification NUMERIC DEFAULT 7.5;
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS onboarding_completed BOOLEAN DEFAULT FALSE;
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS preferred_locations TEXT[] DEFAULT '{}';
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS job_types TEXT[] DEFAULT '{}';
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS experience_level TEXT DEFAULT '';
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS min_salary_lpa NUMERIC DEFAULT 0;
ALTER TABLE public.user_profiles ADD COLUMN IF NOT EXISTS preferred_sectors TEXT[] DEFAULT '{}';

-- Back-fill: mark existing users who already have real data as onboarding complete
-- (avoids forcing existing real users through setup wizard again)
UPDATE public.user_profiles
SET onboarding_completed = TRUE
WHERE onboarding_completed = FALSE
  AND name IS NOT NULL AND name != '' AND name != 'Candidate'
  AND array_length(skills, 1) > 0;

-- Performance Indexes on user_profiles
CREATE INDEX IF NOT EXISTS idx_user_profiles_updated_at ON public.user_profiles (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_profiles_created_at ON public.user_profiles (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_profiles_lower_email ON public.user_profiles (lower(email));

-- ------------------------------------------------------------------------------
-- 2. Create User Tracked Jobs Table (Keyed by user_email + job_id)
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_tracked_jobs (
    id BIGSERIAL PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES public.user_profiles(email) ON DELETE CASCADE,
    job_id TEXT NOT NULL,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT DEFAULT 'Remote/Unspecified',
    url TEXT DEFAULT '#',
    ats TEXT DEFAULT 'custom',
    score NUMERIC DEFAULT 0.0,
    reason TEXT,
    applied BOOLEAN DEFAULT FALSE,
    applied_on TIMESTAMPTZ,
    application_stage TEXT DEFAULT 'to_apply',
    notes TEXT DEFAULT '',
    salary_range TEXT DEFAULT '',
    emailed BOOLEAN DEFAULT FALSE,
    draft JSONB DEFAULT '{}'::jsonb,
    first_seen TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_user_job UNIQUE (user_email, job_id)
);

-- Safe migrations for existing deployments
ALTER TABLE public.user_tracked_jobs ADD COLUMN IF NOT EXISTS application_stage TEXT DEFAULT 'to_apply';
ALTER TABLE public.user_tracked_jobs ADD COLUMN IF NOT EXISTS notes TEXT DEFAULT '';
ALTER TABLE public.user_tracked_jobs ADD COLUMN IF NOT EXISTS salary_range TEXT DEFAULT '';

-- Backfill application_stage from applied boolean
UPDATE public.user_tracked_jobs
SET application_stage = 'applied'
WHERE applied = TRUE AND (application_stage = 'to_apply' OR application_stage IS NULL);

-- Performance Indexes on user_tracked_jobs
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_email_created ON public.user_tracked_jobs (user_email, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_email_score ON public.user_tracked_jobs (user_email, score DESC);
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_email_applied ON public.user_tracked_jobs (user_email, applied);
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_email_stage ON public.user_tracked_jobs (user_email, application_stage);
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_email_ats ON public.user_tracked_jobs (user_email, ats);
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_lower_email ON public.user_tracked_jobs (lower(user_email));
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_created_at ON public.user_tracked_jobs (created_at DESC);

-- ------------------------------------------------------------------------------
-- 3. Create User Pipeline Execution History Table
-- ------------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_pipeline_runs (
    id BIGSERIAL PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES public.user_profiles(email) ON DELETE CASCADE,
    run_timestamp TIMESTAMPTZ DEFAULT NOW(),
    jobs_scanned INTEGER DEFAULT 0,
    candidates_matched INTEGER DEFAULT 0,
    shortlisted INTEGER DEFAULT 0,
    status TEXT DEFAULT 'completed',
    logs TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Safe migration: ensure foreign key cascade exists on user_pipeline_runs for older schemas
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.user_pipeline_runs'::regclass
          AND contype = 'f'
    ) THEN
        -- Purge any orphaned runs before adding foreign key constraint
        DELETE FROM public.user_pipeline_runs
        WHERE user_email NOT IN (SELECT email FROM public.user_profiles);

        ALTER TABLE public.user_pipeline_runs
            ADD CONSTRAINT fk_user_pipeline_runs_email
            FOREIGN KEY (user_email)
            REFERENCES public.user_profiles(email)
            ON DELETE CASCADE;
    END IF;
EXCEPTION
    WHEN others THEN NULL;
END $$;

-- Performance Indexes on user_pipeline_runs
CREATE INDEX IF NOT EXISTS idx_user_pipeline_runs_email ON public.user_pipeline_runs (user_email, run_timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_user_pipeline_runs_lower_email ON public.user_pipeline_runs (lower(user_email));
CREATE INDEX IF NOT EXISTS idx_user_pipeline_runs_created_at ON public.user_pipeline_runs (created_at DESC);

-- ------------------------------------------------------------------------------
-- 4. Auto-update updated_at Trigger Function
-- ------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.handle_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trigger_user_profiles_updated_at ON public.user_profiles;
CREATE TRIGGER trigger_user_profiles_updated_at
    BEFORE UPDATE ON public.user_profiles
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS trigger_user_tracked_jobs_updated_at ON public.user_tracked_jobs;
CREATE TRIGGER trigger_user_tracked_jobs_updated_at
    BEFORE UPDATE ON public.user_tracked_jobs
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

-- ------------------------------------------------------------------------------
-- 5. Enable Row Level Security (RLS) for Strict Multi-Tenancy
-- ------------------------------------------------------------------------------
ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_tracked_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_pipeline_runs ENABLE ROW LEVEL SECURITY;

-- ------------------------------------------------------------------------------
-- 6. Row Level Security Policies (Strict Tenant Isolation)
-- ------------------------------------------------------------------------------

-- user_profiles Policies
-- Drop legacy separate policies to eliminate redundant OR evaluation overhead on SELECT
DROP POLICY IF EXISTS "Allow user to view own profile" ON public.user_profiles;
DROP POLICY IF EXISTS "Allow user to insert/update own profile" ON public.user_profiles;
DROP POLICY IF EXISTS "Allow user to manage own profile" ON public.user_profiles;
CREATE POLICY "Allow user to manage own profile"
    ON public.user_profiles FOR ALL
    USING (
        (
            lower((select auth.jwt()) ->> 'email') = lower(email)
            AND (auth_user_id IS NULL OR auth_user_id = (select auth.uid()))
        )
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (
            lower((select auth.jwt()) ->> 'email') = lower(email)
            AND (auth_user_id IS NULL OR auth_user_id = (select auth.uid()))
        )
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

-- user_tracked_jobs Policies
DROP POLICY IF EXISTS "Allow user to access own tracked jobs" ON public.user_tracked_jobs;
CREATE POLICY "Allow user to access own tracked jobs"
    ON public.user_tracked_jobs FOR ALL
    USING (
        (
            lower((select auth.jwt()) ->> 'email') = lower(user_email)
            AND (auth_user_id IS NULL OR auth_user_id = (select auth.uid()))
        )
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (
            lower((select auth.jwt()) ->> 'email') = lower(user_email)
            AND (auth_user_id IS NULL OR auth_user_id = (select auth.uid()))
        )
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

-- user_pipeline_runs Policies
DROP POLICY IF EXISTS "Allow user to access own pipeline runs" ON public.user_pipeline_runs;
CREATE POLICY "Allow user to access own pipeline runs"
    ON public.user_pipeline_runs FOR ALL
    USING (
        (
            lower((select auth.jwt()) ->> 'email') = lower(user_email)
            AND (auth_user_id IS NULL OR auth_user_id = (select auth.uid()))
        )
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (
            lower((select auth.jwt()) ->> 'email') = lower(user_email)
            AND (auth_user_id IS NULL OR auth_user_id = (select auth.uid()))
        )
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

-- ------------------------------------------------------------------------------
-- 7. Product v2 Extensions (Immutable UUID, Shared Catalog, Feedback, Billing, Audit)
-- ------------------------------------------------------------------------------
ALTER TABLE public.user_profiles
    ADD COLUMN IF NOT EXISTS auth_user_id UUID,
    ADD COLUMN IF NOT EXISTS notification_email_verified BOOLEAN DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS email_suppressed BOOLEAN DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS email_suppressed_reason TEXT DEFAULT '',
    ADD COLUMN IF NOT EXISTS plan_tier TEXT DEFAULT 'free';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_user_profiles_plan_tier'
          AND conrelid = 'public.user_profiles'::regclass
    ) THEN
        ALTER TABLE public.user_profiles
            ADD CONSTRAINT chk_user_profiles_plan_tier
            CHECK (plan_tier IN ('free', 'pro', 'team'));
    END IF;
END;
$$;

ALTER TABLE public.user_tracked_jobs
    ADD COLUMN IF NOT EXISTS auth_user_id UUID;

ALTER TABLE public.user_pipeline_runs
    ADD COLUMN IF NOT EXISTS auth_user_id UUID,
    ADD COLUMN IF NOT EXISTS run_id TEXT,
    ADD COLUMN IF NOT EXISTS queue_backend TEXT DEFAULT 'local',
    ADD COLUMN IF NOT EXISTS attempt_count INTEGER DEFAULT 1,
    ADD COLUMN IF NOT EXISTS idempotency_key TEXT,
    ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_user_profiles_auth_user_id ON public.user_profiles (auth_user_id);
CREATE INDEX IF NOT EXISTS idx_user_tracked_jobs_auth_user_id ON public.user_tracked_jobs (auth_user_id);
CREATE INDEX IF NOT EXISTS idx_user_pipeline_runs_auth_user_id ON public.user_pipeline_runs (auth_user_id);
DROP INDEX IF EXISTS public.idx_user_pipeline_runs_run_id;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'uq_user_pipeline_runs_run_id'
          AND conrelid = 'public.user_pipeline_runs'::regclass
    ) THEN
        ALTER TABLE public.user_pipeline_runs
            ADD CONSTRAINT uq_user_pipeline_runs_run_id UNIQUE (run_id);
    END IF;
END;
$$;
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_pipeline_runs_idempotency ON public.user_pipeline_runs (lower(user_email), idempotency_key) WHERE idempotency_key IS NOT NULL;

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
    TO authenticated
    USING (true);
DROP POLICY IF EXISTS "Service role writes shared jobs" ON public.jobs;
CREATE POLICY "Service role writes shared jobs"
    ON public.jobs FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

CREATE TABLE IF NOT EXISTS public.user_job_feedback (
    id BIGSERIAL PRIMARY KEY,
    user_email TEXT NOT NULL REFERENCES public.user_profiles(email) ON DELETE CASCADE,
    auth_user_id UUID,
    job_id TEXT NOT NULL,
    label TEXT NOT NULL CHECK (label IN ('up', 'down', 'irrelevant', 'stale_link', 'applied_good', 'ghost')),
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
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(user_email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    )
    WITH CHECK (
        (auth_user_id IS NOT NULL AND auth_user_id = (select auth.uid()))
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(user_email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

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
        OR (auth_user_id IS NULL AND lower((select auth.jwt()) ->> 'email') = lower(user_email))
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );
DROP POLICY IF EXISTS "Users read own usage ledger" ON public.usage_ledger;
CREATE POLICY "Users read own usage ledger"
    ON public.usage_ledger FOR SELECT
    USING (
        lower((select auth.jwt()) ->> 'email') = lower(user_email)
        OR ((select auth.jwt()) ->> 'role') = 'service_role'
    );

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
    TO service_role
    USING (true)
    WITH CHECK (true);
DROP POLICY IF EXISTS "Service role manages audit events" ON public.audit_events;
CREATE POLICY "Service role manages audit events"
    ON public.audit_events FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

CREATE TABLE IF NOT EXISTS public.billing_webhook_events (
    id BIGSERIAL PRIMARY KEY,
    provider TEXT NOT NULL CHECK (provider IN ('razorpay', 'stripe')),
    event_id TEXT NOT NULL,
    event_type TEXT NOT NULL DEFAULT '',
    user_email TEXT DEFAULT '',
    processed_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_billing_webhook_event UNIQUE (provider, event_id)
);
CREATE INDEX IF NOT EXISTS idx_billing_webhook_events_processed_at
    ON public.billing_webhook_events (processed_at DESC);
ALTER TABLE public.billing_webhook_events ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Service role manages billing webhook events" ON public.billing_webhook_events;
CREATE POLICY "Service role manages billing webhook events"
    ON public.billing_webhook_events FOR ALL
    TO service_role
    USING (true)
    WITH CHECK (true);

-- ------------------------------------------------------------------------------
-- 8. Grant Schema, Table, Sequence, and Function Access
-- ------------------------------------------------------------------------------
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;

GRANT ALL ON TABLE public.user_profiles TO authenticated, service_role;
GRANT ALL ON TABLE public.user_tracked_jobs TO authenticated, service_role;
GRANT SELECT, INSERT, UPDATE ON TABLE public.user_pipeline_runs TO authenticated;
GRANT ALL ON TABLE public.user_pipeline_runs TO service_role;
REVOKE DELETE ON TABLE public.user_pipeline_runs FROM authenticated;
GRANT SELECT ON public.jobs TO authenticated;
GRANT ALL ON public.jobs TO service_role;
GRANT ALL ON public.user_job_feedback TO authenticated, service_role;
GRANT SELECT ON public.user_subscriptions, public.usage_ledger TO authenticated;
GRANT ALL ON public.user_subscriptions, public.usage_ledger, public.email_suppressions, public.audit_events, public.billing_webhook_events TO service_role;

DROP TRIGGER IF EXISTS set_jobs_updated_at ON public.jobs;
CREATE TRIGGER set_jobs_updated_at
    BEFORE UPDATE ON public.jobs
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

DROP TRIGGER IF EXISTS set_user_subscriptions_updated_at ON public.user_subscriptions;
CREATE TRIGGER set_user_subscriptions_updated_at
    BEFORE UPDATE ON public.user_subscriptions
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

-- Prevent anon/authenticated roles from mutating privileged columns directly via PostgREST.
CREATE OR REPLACE FUNCTION public.guard_user_profile_plan_tier()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    IF current_user IN ('anon', 'authenticated') THEN
        IF TG_OP = 'INSERT' THEN
            IF COALESCE(lower(NEW.plan_tier), 'free') <> 'free' THEN
                RAISE EXCEPTION 'Only service_role may assign a paid plan_tier'
                    USING ERRCODE = '42501';
            END IF;
            IF NEW.auth_user_id IS NOT NULL AND NEW.auth_user_id <> auth.uid() THEN
                RAISE EXCEPTION 'Cannot bind profile to another auth_user_id'
                    USING ERRCODE = '42501';
            END IF;
            IF COALESCE(NEW.notification_email_verified, FALSE) IS TRUE THEN
                RAISE EXCEPTION 'Only service_role may set notification_email_verified'
                    USING ERRCODE = '42501';
            END IF;
            IF COALESCE(NEW.email_suppressed, FALSE) IS TRUE THEN
                RAISE EXCEPTION 'Only service_role may set email_suppressed'
                    USING ERRCODE = '42501';
            END IF;
        ELSIF TG_OP = 'UPDATE' THEN
            IF NEW.plan_tier IS DISTINCT FROM OLD.plan_tier THEN
                RAISE EXCEPTION 'Only service_role may modify plan_tier'
                    USING ERRCODE = '42501';
            END IF;
            IF NEW.auth_user_id IS DISTINCT FROM OLD.auth_user_id THEN
                RAISE EXCEPTION 'Only service_role may modify auth_user_id'
                    USING ERRCODE = '42501';
            END IF;
            IF NEW.notification_email_verified IS DISTINCT FROM OLD.notification_email_verified THEN
                RAISE EXCEPTION 'Only service_role may modify notification_email_verified'
                    USING ERRCODE = '42501';
            END IF;
            IF NEW.email_suppressed IS DISTINCT FROM OLD.email_suppressed THEN
                RAISE EXCEPTION 'Only service_role may modify email_suppressed'
                    USING ERRCODE = '42501';
            END IF;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_guard_user_profile_plan_tier ON public.user_profiles;
CREATE TRIGGER trg_guard_user_profile_plan_tier
    BEFORE INSERT OR UPDATE ON public.user_profiles
    FOR EACH ROW EXECUTE FUNCTION public.guard_user_profile_plan_tier();

DROP TRIGGER IF EXISTS set_usage_ledger_updated_at ON public.usage_ledger;
CREATE TRIGGER set_usage_ledger_updated_at
    BEFORE UPDATE ON public.usage_ledger
    FOR EACH ROW EXECUTE FUNCTION public.handle_updated_at();

GRANT ALL ON SEQUENCE public.user_tracked_jobs_id_seq TO authenticated, service_role;
GRANT ALL ON SEQUENCE public.user_pipeline_runs_id_seq TO authenticated, service_role;
GRANT ALL ON SEQUENCE public.user_job_feedback_id_seq TO authenticated, service_role;
GRANT USAGE, SELECT ON SEQUENCE public.usage_ledger_id_seq TO authenticated;
GRANT ALL ON SEQUENCE public.usage_ledger_id_seq TO service_role;
GRANT ALL ON SEQUENCE public.audit_events_id_seq TO service_role;
GRANT ALL ON SEQUENCE public.billing_webhook_events_id_seq TO service_role;

GRANT EXECUTE ON FUNCTION public.handle_updated_at() TO authenticated, service_role;

COMMIT;
