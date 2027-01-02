"""Commercial billing, webhook idempotency, QStash dispatch, scale, and ATS fuzz tests (v3.0.0)."""

from __future__ import annotations

import concurrent.futures
import hashlib
import hmac
import json
import time
from unittest.mock import MagicMock, patch

import pytest
import requests

from jobhunt import billing, parsers, runs
from jobhunt.memory import SupabaseMemory
from jobhunt.web import create_app


def _make_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_real_razorpay_and_stripe_checkout_and_portal(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("APP_BASE_URL", "https://app.example.com")

    # 1. Razorpay order creation
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_123")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_secret_456")
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    fake_rzp = MagicMock(status_code=200, json=lambda: {"id": "order_123", "amount": 19900, "currency": "INR"})
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@example.com", "tok")),
        patch("jobhunt.billing.requests.post", return_value=fake_rzp) as mock_post,
    ):
        resp = client.post("/api/billing/checkout", json={"plan": "pro"})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["provider"] == "razorpay" and body["order_id"] == "order_123"
    assert mock_post.call_args.kwargs["json"]["amount"] == 19900

    # Upstream failure -> 502
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@example.com", "tok")),
        patch("jobhunt.billing.requests.post", side_effect=requests.Timeout("timeout")),
    ):
        assert client.post("/api/billing/checkout", json={"plan": "pro"}).status_code == 502

    # 2. Stripe checkout + portal
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_123")
    monkeypatch.setenv("STRIPE_PRICE_PRO", "price_pro_123")
    fake_stripe = MagicMock(status_code=200, json=lambda: {"id": "cs_123", "url": "https://checkout.stripe.com/pay/cs_123"})
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@example.com", "tok")),
        patch("jobhunt.billing.requests.post", return_value=fake_stripe),
    ):
        resp = client.post("/api/billing/checkout", json={"plan": "pro"})
    assert resp.status_code == 200 and resp.get_json()["checkout_url"].startswith("https://checkout.stripe.com/")

    fake_portal = MagicMock(status_code=200, json=lambda: {"url": "https://billing.stripe.com/p/session_1"})
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@example.com", "tok")),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"provider": "stripe", "external_id": "cus_owned", "plan": "pro", "status": "active"}),
        patch("jobhunt.billing.requests.post", return_value=fake_portal) as mock_portal,
    ):
        # Client-supplied cus_victim MUST be ignored (IDOR prevention)
        p_resp = client.post("/api/billing/portal", json={"customer_id": "cus_victim"})
    assert p_resp.status_code == 200 and "billing.stripe.com" in p_resp.get_json()["portal_url"]
    assert mock_portal.call_args.kwargs["data"]["customer"] == "cus_owned"


def test_webhook_duplicate_idempotency_and_stale_stripe_replay(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_test_123")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_wh_123")

    payload = {
        "id": "evt_dup_1",
        "type": "checkout.session.completed",
        "data": {"object": {"customer_email": "pro@example.com", "metadata": {"plan": "pro"}, "customer": "cus_1"}},
    }
    raw = json.dumps(payload).encode("utf-8")

    # Stale timestamp (> 300s old) rejected
    old_ts = int(time.time()) - 600
    old_sig = hmac.new(b"whsec_test_123", f"{old_ts}.".encode() + raw, hashlib.sha256).hexdigest()
    assert (
        client.post(
            "/api/webhooks/stripe",
            data=raw,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={old_ts},v1={old_sig}"},
        ).status_code
        == 401
    )

    # Fresh signature: first processed, second duplicate skipped
    now_ts = int(time.time())
    good_sig = hmac.new(b"whsec_test_123", f"{now_ts}.".encode() + raw, hashlib.sha256).hexdigest()
    with (
        patch.object(SupabaseMemory, "record_billing_webhook_event", side_effect=["recorded", "duplicate"]),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True) as mock_sub,
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
    ):
        r1 = client.post(
            "/api/webhooks/stripe",
            data=raw,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={now_ts},v1={good_sig}"},
        )
        r2 = client.post(
            "/api/webhooks/stripe",
            data=raw,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={now_ts},v1={good_sig}"},
        )
    assert r1.status_code == 200 and r1.get_json()["applied"] is True
    assert r2.status_code == 200 and r2.get_json()["duplicate"] is True
    assert mock_sub.call_count == 1


def test_qstash_webhook_dispatches_queued_run(monkeypatch: pytest.MonkeyPatch):
    runs.reset_local_runs()
    client = _make_client(monkeypatch)
    monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", "qs_secret")
    monkeypatch.setenv("GH_TOKEN", "ghp_tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/job-hunter")

    run, _ = runs.create_run("alice@example.com")
    # Force queued status locally for dispatch check
    runs.update_run(run["run_id"], status="queued")
    raw = json.dumps({"run_id": run["run_id"], "attempt_count": 0}).encode()
    sig = hmac.new(b"qs_secret", raw, hashlib.sha256).hexdigest()

    with patch("jobhunt.runs._dispatch_github_actions", return_value=(True, "github_actions")) as mock_disp:
        resp = client.post(
            "/api/webhooks/qstash",
            data=raw,
            content_type="application/json",
            headers={"Upstash-Signature": sig},
        )
    assert resp.status_code == 200
    assert resp.get_json()["dispatched"] is True
    assert mock_disp.called


def test_concurrent_idempotent_runs_and_tenant_isolation(monkeypatch: pytest.MonkeyPatch):
    runs.reset_local_runs()
    monkeypatch.setenv("RUN_QUEUE_BACKEND", "local")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    def create_same(_i: int):
        return runs.create_run("userA@example.com", idempotency_key="same-key-99")

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(create_same, range(20)))

    ids = {r[0]["run_id"] for r in results}
    created_flags = [r[1] for r in results]
    assert len(ids) == 1
    assert created_flags.count(True) == 1
    only_id = next(iter(ids))
    assert runs.get_run(only_id, user_email="userA@example.com") is not None
    assert runs.get_run(only_id, user_email="userB@example.com") is None


def test_landing_pricing_and_admin_saas_metrics(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    monkeypatch.setenv("BILLING_ENABLED", "false")
    html = client.get("/").get_data(as_text=True)
    assert "Free Open Beta" in html
    assert "pricing-section" in html

    monkeypatch.setenv("BILLING_ENABLED", "true")
    paid_html = client.get("/").get_data(as_text=True)
    assert "Simple, Transparent Plans" in paid_html
    assert "$5" in paid_html and "$19" in paid_html

    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.com")
    fake_metrics = {"active_users_7d": 5, "active_users_30d": 12, "plans": {"free": 10, "pro": 2, "team": 0}}
    with (
        patch("jobhunt.web.routes.account.get_current_user_context", return_value=("boss@example.com", "tok")),
        patch("jobhunt.auth.verify_token", return_value={"email": "boss@example.com", "is_admin": True}),
        patch.object(SupabaseMemory, "get_platform_stats", return_value={"user_profiles": 12, "jobs": 1500}),
        patch.object(SupabaseMemory, "get_saas_admin_metrics", return_value=fake_metrics),
    ):
        ov = client.get("/api/admin/overview", headers={"Authorization": "Bearer tok"})
    assert ov.status_code == 200
    assert ov.get_json()["saas_metrics"]["active_users_7d"] == 5


def test_all_9_ats_parsers_survive_hostile_payloads():
    hostile_inputs = [None, "", [], {}, {"jobs": "bad"}, {"postings": [None, 123, {}]}, {"results": [None]}]
    builtin_parsers = {
        "greenhouse": parsers.parse_greenhouse,
        "lever": parsers.parse_lever,
        "ashby": parsers.parse_ashby,
        "workable": parsers.parse_workable,
        "smartrecruiters": parsers.parse_smartrecruiters,
        "bamboohr": parsers.parse_bamboohr,
        "recruitee": parsers.parse_recruitee,
        "breezy": parsers.parse_breezy,
        "pinpoint": parsers.parse_pinpoint,
    }
    assert len(builtin_parsers) == 9
    for ats_name, parser_fn in builtin_parsers.items():
        for payload in hostile_inputs:
            try:
                out = parser_fn("Acme", "acme", payload)
                assert isinstance(out, list), f"{ats_name} returned non-list"
            except Exception as exc:
                pytest.fail(f"Parser {ats_name} crashed on {payload!r}: {exc}")


def test_billing_plan_limits_helper():
    assert billing.get_plan_limits("free")["max_daily_screenings"] == 10
    assert billing.get_plan_limits("pro")["priority_queue"] is True
    assert billing.get_plan_limits("team")["max_custom_companies"] == 250


def test_billing_edge_paths_and_memory_webhook_helpers(monkeypatch: pytest.MonkeyPatch):
    # Direct helper validation/error paths
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    assert billing.create_razorpay_order("pro", "a@b.com")[0] is False
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_sec")
    assert billing.create_razorpay_order("free", "a@b.com")[0] is False
    with patch("jobhunt.billing.requests.post", return_value=MagicMock(status_code=500)):
        assert billing.create_razorpay_order("pro", "a@b.com")[0] is False

    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    assert billing.create_stripe_checkout_session("pro", "a@b.com", success_url="https://x/s", cancel_url="https://x/c")[0] is False
    assert billing.create_stripe_portal_session("cus_1", return_url="https://x/")[0] is False
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test")
    monkeypatch.delenv("STRIPE_PRICE_PRO", raising=False)
    with patch("jobhunt.billing.requests.post", return_value=MagicMock(status_code=200, json=lambda: {"id": "cs_2", "url": "https://s/2"})):
        ok, data = billing.create_stripe_checkout_session("pro", "a@b.com", success_url="https://x/s", cancel_url="https://x/c")
        assert ok is True and data["session_id"] == "cs_2"
    with patch("jobhunt.billing.requests.post", return_value=MagicMock(status_code=500)):
        assert billing.create_stripe_checkout_session("pro", "a@b.com", success_url="https://x/s", cancel_url="https://x/c")[0] is False
        assert billing.create_stripe_portal_session("cus_1", return_url="https://x/")[0] is False
    with patch("jobhunt.billing.requests.post", side_effect=requests.Timeout("slow")):
        assert billing.create_stripe_checkout_session("pro", "a@b.com", success_url="https://x/s", cancel_url="https://x/c")[0] is False
        assert billing.create_stripe_portal_session("cus_1", return_url="https://x/")[0] is False

    # SupabaseMemory webhook idempotency & SaaS metrics
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    mem = SupabaseMemory()

    fake = MagicMock()
    fake.post.side_effect = [
        MagicMock(status_code=201, json=lambda: [{"id": 1}]),
        MagicMock(status_code=200, json=lambda: []),
        MagicMock(status_code=409, json=lambda: {}),
        MagicMock(status_code=500, json=lambda: {}),
        requests.Timeout("down"),
    ]
    with patch("jobhunt.memory._get_session", return_value=fake):
        assert mem.record_billing_webhook_event("stripe", "evt_1", "invoice.paid", "u@test.com") == "recorded"
        assert mem.record_billing_webhook_event("stripe", "evt_1", "invoice.paid", "u@test.com") == "duplicate"
        assert mem.record_billing_webhook_event("stripe", "evt_1", "invoice.paid", "u@test.com") == "duplicate"
        assert mem.record_billing_webhook_event("stripe", "evt_1", "invoice.paid", "u@test.com") == "error"
        assert mem.record_billing_webhook_event("stripe", "evt_1", "invoice.paid", "u@test.com") == "error"
    assert mem.record_billing_webhook_event("", "") == "error"

    fake_get = MagicMock()
    fake_get.get.side_effect = [
        MagicMock(status_code=200, headers={"Content-Range": "0-0/4"}),
        MagicMock(status_code=200, headers={"Content-Range": "0-0/9"}),
        MagicMock(
            status_code=200,
            json=lambda: [
                {"plan": "pro", "status": "active"},
                {"plan": "free", "status": "trialing"},
                {"plan": "team", "status": "cancelled"},
            ],
        ),
    ]
    with patch.object(SupabaseMemory, "get_platform_stats", return_value={"user_profiles": 10, "email_suppressions": 1}):
        with patch("jobhunt.memory._get_session", return_value=fake_get):
            m = mem.get_saas_admin_metrics()
    assert m["active_users_7d"] == 4
    assert m["active_users_30d"] == 9
    assert m["plans"] == {"free": 1, "pro": 1, "team": 0}
    assert m["active_paid_users"] == 1
    assert m["estimated_mrr_inr"] == 199
    assert m["estimated_mrr_usd"] == 5
    assert m["conversion_rate_pct"] == 10.0

    # Route edge paths (invalid plan, Razorpay portal 501, duplicate Razorpay webhook)
    client = _make_client(monkeypatch)
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_wh")
    with patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")):
        assert client.post("/api/billing/checkout", json={"plan": "enterprise"}).status_code == 400
        assert client.post("/api/billing/portal", json={}).status_code == 501
        monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
        monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test")
        with patch.object(SupabaseMemory, "get_user_subscription", return_value={}):
            assert client.post("/api/billing/portal", json={}).status_code == 404

    rzp_payload = {
        "id": "evt_r1",
        "event": "subscription.activated",
        "payload": {"subscription": {"entity": {"id": "sub_1", "notes": {"email": "u@test.com", "plan": "pro"}}}},
    }
    raw_rzp = json.dumps(rzp_payload).encode()
    sig_rzp = hmac.new(b"rzp_wh", raw_rzp, hashlib.sha256).hexdigest()
    with patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="duplicate"):
        dup_resp = client.post(
            "/api/webhooks/razorpay",
            data=raw_rzp,
            content_type="application/json",
            headers={"X-Razorpay-Signature": sig_rzp},
        )
    assert dup_resp.status_code == 200 and dup_resp.get_json()["duplicate"] is True


def test_v31_razorpay_auto_mode_verify_cancel_history_and_payment_webhook(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    # Auto-activation: unset BILLING_ENABLED enables billing only when FULL key pair + webhook secret exist
    monkeypatch.delenv("BILLING_ENABLED", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_only")
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    monkeypatch.delenv("RAZORPAY_WEBHOOK_SECRET", raising=False)
    assert billing.active_billing_provider() == "none"
    assert billing.is_billing_enabled() is False

    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_sec_abc")
    assert billing.active_billing_provider() == "razorpay"
    assert billing.billing_mode() == "test"
    assert billing.is_billing_enabled() is False  # Missing webhook secret stays safe/disabled

    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "wh_rzp_31")
    assert billing.is_billing_enabled() is True

    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_xyz")
    assert billing.billing_mode() == "live"
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_abc")

    # Verify /api/billing/verify HMAC + server-side status/order/amount/email + replay guard
    order_id = "order_v31"
    pay_id = "pay_v31"
    good_sig = hmac.new(b"rzp_sec_abc", f"{order_id}|{pay_id}".encode(), hashlib.sha256).hexdigest()
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@test.com", "tok")),
        patch(
            "jobhunt.billing.fetch_razorpay_payment",
            return_value=(True, {"status": "captured", "order_id": order_id, "amount": 19900, "currency": "INR", "notes": {"email": "buyer@test.com", "plan": "pro"}}),
        ),
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True),
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
    ):
        vr = client.post(
            "/api/billing/verify",
            json={"plan": "pro", "razorpay_order_id": order_id, "razorpay_payment_id": pay_id, "razorpay_signature": good_sig},
        )
    assert vr.status_code == 200 and vr.get_json()["plan"] == "pro"

    # Replaying same payment_id returns 409 PAYMENT_ALREADY_USED
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@test.com", "tok")),
        patch(
            "jobhunt.billing.fetch_razorpay_payment",
            return_value=(True, {"status": "captured", "order_id": order_id, "amount": 19900, "currency": "INR", "notes": {"email": "buyer@test.com", "plan": "pro"}}),
        ),
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="duplicate"),
    ):
        replay = client.post(
            "/api/billing/verify",
            json={"plan": "pro", "razorpay_order_id": order_id, "razorpay_payment_id": pay_id, "razorpay_signature": good_sig},
        )
    assert replay.status_code == 409 and replay.get_json()["code"] == "PAYMENT_ALREADY_USED"

    # Underpaid amount rejected (server derives plan strictly from payment notes)
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@test.com", "tok")),
        patch(
            "jobhunt.billing.fetch_razorpay_payment",
            return_value=(True, {"status": "captured", "order_id": order_id, "amount": 100, "currency": "INR", "notes": {"email": "buyer@test.com", "plan": "team"}}),
        ),
    ):
        bad_vr = client.post(
            "/api/billing/verify",
            json={"plan": "team", "razorpay_order_id": order_id, "razorpay_payment_id": pay_id, "razorpay_signature": good_sig},
        )
    assert bad_vr.status_code == 400 and bad_vr.get_json()["code"] == "AMOUNT_MISMATCH"

    # Cancel + history
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("buyer@test.com", "tok")),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "pro", "status": "active", "provider": "razorpay", "external_id": "sub_99"}),
        patch("jobhunt.billing.cancel_razorpay_subscription", return_value=(True, {"status": "cancelled"})),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True),
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
        patch.object(SupabaseMemory, "list_billing_history", return_value=[{"event_type": "razorpay_verified", "metadata_json": {"plan": "pro"}, "created_at": "2027-01-02T00:00:00Z"}]),
    ):
        cr = client.post("/api/billing/cancel")
        hr = client.get("/api/billing/history")
    assert cr.status_code == 200 and cr.get_json()["plan"] == "free"
    assert hr.status_code == 200 and len(hr.get_json()["events"]) == 1

    # Expired subscription downgrades effectively to free
    assert billing.effective_plan_from_subscription({"plan": "pro", "status": "active", "current_period_end": "2020-01-01T00:00:00+00:00"}) == "free"
    assert billing.effective_plan_from_subscription({"plan": "pro", "status": "active", "current_period_end": "2099-01-01T00:00:00+00:00"}) == "pro"

    # Real payment.captured webhook preserves sub_xxx external_id and rolls back dedupe row on DB failure
    pay_evt = {
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"id": "pay_evt_1", "amount": 19900, "currency": "INR", "notes": {"email": "buyer@test.com", "plan": "pro"}}}},
    }
    raw = json.dumps(pay_evt).encode()
    sig = hmac.new(b"wh_rzp_31", raw, hashlib.sha256).hexdigest()
    with (
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
        patch.object(SupabaseMemory, "delete_billing_webhook_event", return_value=True) as mock_del,
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "pro", "status": "active", "external_id": "sub_keep_1"}),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=False),
    ):
        r_fail = client.post(
            "/api/webhooks/razorpay",
            data=raw,
            content_type="application/json",
            headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "evt_pay_fail"},
        )
    assert r_fail.status_code == 500
    assert mock_del.called is True  # Rolled back so Razorpay retry succeeds!

    with (
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "pro", "status": "active", "external_id": "sub_keep_1"}),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True) as mock_up_ok,
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
    ):
        r_ok = client.post(
            "/api/webhooks/razorpay",
            data=raw,
            content_type="application/json",
            headers={"X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": "evt_pay_ok"},
        )
    assert r_ok.status_code == 200 and r_ok.get_json()["applied"] is True
    assert mock_up_ok.call_args.kwargs["external_id"] == "sub_keep_1"  # Preserved sub_xxx!


def test_v31_resend_circuit_breaker_and_seo_endpoints(monkeypatch: pytest.MonkeyPatch):
    from jobhunt import email_providers

    email_providers.reset_email_circuit_breakers()
    monkeypatch.setenv("EMAIL_PROVIDER", "auto")
    monkeypatch.setenv("RESEND_API_KEY", "re_test_123")
    monkeypatch.setenv("SMTP_PASS", "app-pass-123")
    monkeypatch.delenv("BREVO_API_KEY", raising=False)

    fake_403 = MagicMock(status_code=403, text='{"message":"domain is not verified"}')
    with (
        patch("jobhunt.email_providers.requests.post", return_value=fake_403) as mock_resend,
        patch("jobhunt.email_providers.mailer.send", return_value=None) as mock_smtp,
    ):
        ok1, p1 = email_providers.send_email("Hi", "<p>Body</p>", "u@example.com")
        ok2, p2 = email_providers.send_email("Hi2", "<p>Body2</p>", "u2@example.com")
    assert ok1 is True and p1 == "smtp"
    assert ok2 is True and p2 == "smtp"
    assert mock_resend.call_count == 1  # Second call bypassed Resend via circuit breaker!
    assert mock_smtp.call_count == 2
    assert email_providers.resolve_email_provider() == "smtp"
    email_providers.reset_email_circuit_breakers()

    client = _make_client(monkeypatch)
    assert client.get("/robots.txt").status_code == 200
    assert client.get("/sitemap.xml").status_code == 200
    mf = client.get("/site.webmanifest")
    assert mf.status_code == 200 and mf.get_json()["name"]


def test_v31_memory_billing_helpers_and_razorpay_subscriptions(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    mem = SupabaseMemory()

    # upsert_user_subscription with auth_user_id lookup + PATCH status check
    sess = MagicMock()
    sess.get.return_value = MagicMock(status_code=200, json=lambda: [{"auth_user_id": "uid-1"}])
    sess.post.return_value = MagicMock(status_code=201)
    sess.patch.return_value = MagicMock(status_code=200)
    with patch("jobhunt.memory._get_session", return_value=sess):
        assert mem.upsert_user_subscription("p@test.com", "pro", provider="razorpay", external_id="sub_1", current_period_end="2099-01-01T00:00:00+00:00") is True

    sess.post.return_value = MagicMock(status_code=500)
    with patch("jobhunt.memory._get_session", return_value=sess):
        assert mem.upsert_user_subscription("p@test.com", "pro") is False

    # list_billing_history, has_billing_webhook_event, usage_ledger
    sess.get.return_value = MagicMock(status_code=200, json=lambda: [{"event_type": "razorpay_verified", "metadata_json": {"plan": "pro"}}])
    with patch("jobhunt.memory._get_session", return_value=sess):
        assert len(mem.list_billing_history("p@test.com")) == 1
        assert mem.has_billing_webhook_event("razorpay", "evt_1") is True

    sess.get.return_value = MagicMock(status_code=200, json=lambda: [{"count": 4}])
    sess.post.return_value = MagicMock(status_code=201)
    with patch("jobhunt.memory._get_session", return_value=sess):
        assert mem.get_usage_ledger("p@test.com", "2027-01-02", "daily_screenings") == 4
        assert mem.increment_usage_ledger("p@test.com", "2027-01-02", "daily_screenings", delta=3) == 7

    # Razorpay subscription create, fetch payment, cancel, and checkout kind switch
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_sub")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_sec_sub")
    monkeypatch.setenv("RAZORPAY_PLAN_PRO", "plan_pro_123")
    assert billing.razorpay_checkout_kind("pro") == "subscription"
    with patch("jobhunt.billing.requests.post", return_value=MagicMock(status_code=200, json=lambda: {"id": "sub_123", "short_url": "https://rzp.io/i/x"})):
        ok, payload = billing.create_razorpay_checkout("pro", "p@test.com")
        assert ok is True and payload["subscription_id"] == "sub_123"
    with patch("jobhunt.billing.requests.post", return_value=MagicMock(status_code=200, json=lambda: {"status": "cancelled"})):
        ok_c, _ = billing.cancel_razorpay_subscription("sub_123")
        assert ok_c is True
    with patch("jobhunt.billing.requests.get", return_value=MagicMock(status_code=200, json=lambda: {"amount": 19900, "currency": "INR"})):
        ok_f, pay = billing.fetch_razorpay_payment("pay_123")
        assert ok_f is True and pay["amount"] == 19900

    # Timestamp normalization in runs.list_runs
    runs.reset_local_runs()
    r1, _ = runs.create_run("ts@test.com", idempotency_key="ts-1")
    assert runs._to_epoch("2027-01-02T00:00:00Z") > 0
    assert runs._to_epoch(1700000000.0) == 1700000000.0
    assert runs._to_epoch("invalid") == 0.0
    assert len(runs.list_runs("ts@test.com", since_iso="2020-01-01T00:00:00Z")) >= 1
    assert r1["run_id"]

    # Subscription verify HMAC helper & amount validator
    sub_sig = hmac.new(b"sec", b"pay_9|sub_9", hashlib.sha256).hexdigest()
    assert billing.verify_razorpay_checkout_signature("sub_9", "pay_9", sub_sig, "sec", is_subscription=True) is True
    assert billing.validate_razorpay_amount("pro", 19900, "INR") is True
    assert billing.validate_razorpay_amount("pro", 19900, "USD") is False
    assert billing.validate_razorpay_amount("free", 0, "INR") is False

    # Webhook past_due / revoke branches & route guards
    client = _make_client(monkeypatch)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "wh_p")
    monkeypatch.setenv("BILLING_ENABLED", "true")
    for evt_name, expected_status in (("subscription.halted", "past_due"), ("subscription.expired", "cancelled")):
        body = {"event": evt_name, "payload": {"subscription": {"entity": {"id": "sub_h", "notes": {"email": "h@test.com", "plan": "pro"}}}}}
        raw_b = json.dumps(body).encode()
        sig_b = hmac.new(b"wh_p", raw_b, hashlib.sha256).hexdigest()
        with (
            patch.object(SupabaseMemory, "has_billing_webhook_event", return_value=False),
            patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True) as mock_u,
            patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
            patch.object(SupabaseMemory, "record_audit_event", return_value=True),
        ):
            rr = client.post("/api/webhooks/razorpay", data=raw_b, content_type="application/json", headers={"X-Razorpay-Signature": sig_b, "X-Razorpay-Event-Id": f"e_{evt_name}"})
        assert rr.status_code == 200
        assert mock_u.call_args.kwargs["status"] == expected_status


def test_v31_billing_edge_branches_and_daily_run_cap(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_edge")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_sec_edge")
    monkeypatch.delenv("RAZORPAY_PLAN_PRO", raising=False)

    # billing.py edge branches (unparseable current_period_end fails closed!)
    assert billing.is_subscription_active(None) is False
    assert billing.is_subscription_active({"plan": "free", "status": "active"}) is False
    assert billing.is_subscription_active({"plan": "pro", "status": "cancelled"}) is False
    assert billing.is_subscription_active({"plan": "pro", "status": "active", "current_period_end": "not-a-date"}) is False
    assert billing.create_razorpay_order("free", "a@b.com")[0] is False
    assert billing.create_razorpay_subscription("pro", "a@b.com")[0] is False
    assert billing.cancel_razorpay_subscription("order_not_sub")[0] is False
    assert billing.verify_razorpay_checkout_signature("", "p", "s", "k") is False
    assert billing.verify_stripe_signature(b"{}", "", "sec") is False

    with patch("jobhunt.billing.requests.post", return_value=MagicMock(status_code=500)):
        assert billing.create_razorpay_order("pro", "a@b.com")[0] is False
        assert billing.cancel_razorpay_subscription("sub_123")[0] is False
    with patch("jobhunt.billing.requests.get", return_value=MagicMock(status_code=404)):
        assert billing.fetch_razorpay_payment("pay_404")[0] is False
    with patch("jobhunt.billing.requests.get", side_effect=requests.Timeout("t")):
        assert billing.fetch_razorpay_payment("pay_t")[0] is False
    with patch("jobhunt.billing.requests.post", side_effect=requests.Timeout("t")):
        assert billing.cancel_razorpay_subscription("sub_123")[0] is False

    # routes/billing.py verify error branches
    client = _make_client(monkeypatch)
    with patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")):
        assert client.post("/api/billing/verify", json={"plan": "bad"}).status_code == 400
        assert client.post("/api/billing/verify", json={"plan": "pro"}).status_code == 400
        assert client.post("/api/billing/verify", json={"plan": "pro", "razorpay_order_id": "o1", "razorpay_payment_id": "p1", "razorpay_signature": "bad"}).status_code == 400
        good_sig = hmac.new(b"rzp_sec_edge", b"o1|p1", hashlib.sha256).hexdigest()
        with patch("jobhunt.billing.fetch_razorpay_payment", return_value=(False, {"error": "down"})):
            assert client.post("/api/billing/verify", json={"plan": "pro", "razorpay_order_id": "o1", "razorpay_payment_id": "p1", "razorpay_signature": good_sig}).status_code == 502
        with patch("jobhunt.billing.fetch_razorpay_payment", return_value=(True, {"status": "captured", "order_id": "o1", "amount": 19900, "currency": "INR", "notes": {"email": "other@test.com", "plan": "pro"}})):
            assert client.post("/api/billing/verify", json={"plan": "pro", "razorpay_order_id": "o1", "razorpay_payment_id": "p1", "razorpay_signature": good_sig}).status_code == 403

    # /api/runs 402 daily cap enforced only against today's runs
    monkeypatch.setenv("BILLING_ENABLED", "true")
    with (
        patch("jobhunt.web.routes.account.get_current_user_context", return_value=("free@test.com", "tok")),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "free", "status": "active"}),
        patch("jobhunt.web.routes.account.runs.list_runs", return_value=[{"run_id": "r1"}, {"run_id": "r2"}]),
    ):
        r402 = client.post("/api/runs", json={})
    assert r402.status_code == 402 and r402.get_json()["code"] == "PLAN_LIMIT_REACHED"

    # Non-razorpay portal / billing disabled verify
    monkeypatch.setenv("BILLING_ENABLED", "false")
    with patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")):
        assert client.post("/api/billing/verify", json={}).status_code == 503
        assert client.post("/api/billing/portal", json={}).status_code == 503
