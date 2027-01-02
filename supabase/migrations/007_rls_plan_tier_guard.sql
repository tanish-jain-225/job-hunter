-- 007_rls_plan_tier_guard.sql
-- Prevent non-privileged API roles (anon / authenticated) from self-assigning or mutating
-- public.user_profiles.plan_tier directly via PostgREST. Only service_role / DB owner may change it.

CREATE OR REPLACE FUNCTION public.guard_user_profile_plan_tier()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = ''
AS $$
BEGIN
    IF current_user IN ('anon', 'authenticated') THEN
        IF TG_OP = 'INSERT' AND COALESCE(lower(NEW.plan_tier), 'free') <> 'free' THEN
            RAISE EXCEPTION 'Only service_role may assign a paid plan_tier'
                USING ERRCODE = '42501';
        ELSIF TG_OP = 'UPDATE' AND NEW.plan_tier IS DISTINCT FROM OLD.plan_tier THEN
            RAISE EXCEPTION 'Only service_role may modify plan_tier'
                USING ERRCODE = '42501';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_guard_user_profile_plan_tier ON public.user_profiles;
CREATE TRIGGER trg_guard_user_profile_plan_tier
    BEFORE INSERT OR UPDATE ON public.user_profiles
    FOR EACH ROW EXECUTE FUNCTION public.guard_user_profile_plan_tier();
