-- 006_billing_webhook_idempotency.sql
-- Durable webhook replay/idempotency table for Razorpay & Stripe billing events.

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

GRANT ALL ON TABLE public.billing_webhook_events TO service_role;
GRANT ALL ON SEQUENCE public.billing_webhook_events_id_seq TO service_role;
