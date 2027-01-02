-- 008_security_and_runs_constraints.sql
-- Closes P0/P1 audit findings:
--   1. Fixes Postgres 42P10 on PostgREST `on_conflict=run_id` (full UNIQUE constraint; allows multiple NULLs).
--   2. Locks privileged user_profiles columns (plan_tier, auth_user_id, notification_email_verified, email_suppressed).
--   3. Tightens RLS WITH CHECK policies to always bind email to JWT email (prevents email pre-claim / cross-user Auth deletion).
--   4. Adds CHECK (plan_tier IN ('free','pro','team')).
--   5. Revokes direct DELETE on user_pipeline_runs from authenticated (prevents daily run quota reset).

-- 1. Full UNIQUE constraint on user_pipeline_runs.run_id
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

-- 2. Validate plan_tier domain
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

-- 3. Harden privileged column trigger on user_profiles (blocks anon/authenticated mutation)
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

-- 4. Tighten RLS policies to bind both auth_user_id AND email to caller JWT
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

DROP POLICY IF EXISTS "Users manage own feedback" ON public.user_job_feedback;
CREATE POLICY "Users manage own feedback"
    ON public.user_job_feedback FOR ALL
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

-- 5. Revoke direct DELETE on user_pipeline_runs from authenticated users (prevents daily quota reset)
REVOKE DELETE ON TABLE public.user_pipeline_runs FROM authenticated;
