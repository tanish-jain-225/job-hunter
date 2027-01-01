-- Migration 004: Backfill auth_user_id from auth.users and mark verified Auth emails (mirrors live DB migration).
BEGIN;

DO $$
BEGIN
    UPDATE public.user_profiles p
    SET auth_user_id = u.id
    FROM auth.users u
    WHERE p.auth_user_id IS NULL
      AND lower(p.email) = lower(u.email);

    UPDATE public.user_profiles p
    SET notification_email_verified = TRUE
    FROM auth.users u
    WHERE lower(p.email) = lower(u.email)
      AND u.email_confirmed_at IS NOT NULL
      AND COALESCE(p.notification_email_verified, FALSE) = FALSE;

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

COMMIT;
