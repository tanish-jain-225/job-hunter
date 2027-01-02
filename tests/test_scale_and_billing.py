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
        patch("jobhunt.billing.requests.post", return_value=fake_portal),
    ):
        p_resp = client.post("/api/billing/portal", json={"customer_id": "cus_123"})
    assert p_resp.status_code == 200 and "billing.stripe.com" in p_resp.get_json()["portal_url"]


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
    with patch("jobhunt.memory._get_session", return_value=fake_get):
        m = mem.get_saas_admin_metrics()
    assert m["active_users_7d"] == 4
    assert m["active_users_30d"] == 9
    assert m["plans"] == {"free": 1, "pro": 1, "team": 0}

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
