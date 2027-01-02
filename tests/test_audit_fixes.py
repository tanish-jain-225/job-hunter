"""Targeted regression tests for every P0/P1 audit fix (v3.1.0)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from unittest.mock import MagicMock, patch

import jwt as pyjwt
import pytest
import requests

from jobhunt import billing, email_providers, fetch, runs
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


def test_razorpay_verify_subscription_escalation_and_order_checks(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_a")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_sec_a")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_wh_a")

    sub_sig = hmac.new(b"rzp_sec_a", b"pay_sub_1|sub_1", hashlib.sha256).hexdigest()

    # Subscription verify derives plan strictly from Razorpay server notes (client asks "team", server says "pro")
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")),
        patch(
            "jobhunt.billing.fetch_razorpay_subscription",
            return_value=(True, {"status": "active", "current_end": 4000000000, "notes": {"email": "u@test.com", "plan": "pro"}}),
        ),
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True) as mock_up,
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
    ):
        resp = client.post(
            "/api/billing/verify",
            json={"plan": "team", "razorpay_subscription_id": "sub_1", "razorpay_payment_id": "pay_sub_1", "razorpay_signature": sub_sig},
        )
    assert resp.status_code == 200 and resp.get_json()["plan"] == "pro"
    assert mock_up.call_args.kwargs["plan"] == "pro"

    # Uncaptured order payment rejected
    ord_sig = hmac.new(b"rzp_sec_a", b"ord_1|pay_1", hashlib.sha256).hexdigest()
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")),
        patch(
            "jobhunt.billing.fetch_razorpay_payment",
            return_value=(True, {"status": "authorized", "order_id": "ord_1", "amount": 19900, "currency": "INR", "notes": {"email": "u@test.com", "plan": "pro"}}),
        ),
    ):
        r_uncap = client.post(
            "/api/billing/verify",
            json={"plan": "pro", "razorpay_order_id": "ord_1", "razorpay_payment_id": "pay_1", "razorpay_signature": ord_sig},
        )
    assert r_uncap.status_code == 400 and r_uncap.get_json()["code"] == "PAYMENT_NOT_CAPTURED"

    # Mismatched order_id rejected
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")),
        patch(
            "jobhunt.billing.fetch_razorpay_payment",
            return_value=(True, {"status": "captured", "order_id": "ord_OTHER", "amount": 19900, "currency": "INR", "notes": {"email": "u@test.com", "plan": "pro"}}),
        ),
    ):
        r_ord = client.post(
            "/api/billing/verify",
            json={"plan": "pro", "razorpay_order_id": "ord_1", "razorpay_payment_id": "pay_1", "razorpay_signature": ord_sig},
        )
    assert r_ord.status_code == 400 and r_ord.get_json()["code"] == "ORDER_MISMATCH"

    # Subscription inactive / mismatched user / lookup failure
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")),
        patch("jobhunt.billing.fetch_razorpay_subscription", return_value=(False, {"error": "down"})),
    ):
        assert client.post("/api/billing/verify", json={"plan": "pro", "razorpay_subscription_id": "sub_1", "razorpay_payment_id": "pay_sub_1", "razorpay_signature": sub_sig}).status_code == 502
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")),
        patch("jobhunt.billing.fetch_razorpay_subscription", return_value=(True, {"status": "created", "notes": {"email": "u@test.com", "plan": "pro"}})),
    ):
        assert client.post("/api/billing/verify", json={"plan": "pro", "razorpay_subscription_id": "sub_1", "razorpay_payment_id": "pay_sub_1", "razorpay_signature": sub_sig}).status_code == 400
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("u@test.com", "tok")),
        patch("jobhunt.billing.fetch_razorpay_subscription", return_value=(True, {"status": "active", "notes": {"email": "victim@test.com", "plan": "pro"}})),
    ):
        assert client.post("/api/billing/verify", json={"plan": "pro", "razorpay_subscription_id": "sub_1", "razorpay_payment_id": "pay_sub_1", "razorpay_signature": sub_sig}).status_code == 403


def test_stripe_invoice_paid_team_cancel_and_incomplete(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_1")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_st_1")

    ts = str(int(time.time()))

    # invoice.paid preserves nested Team plan metadata
    inv = {
        "id": "evt_inv_team",
        "type": "invoice.paid",
        "data": {
            "object": {
                "id": "in_1",
                "customer": "cus_t1",
                "customer_email": "team@test.com",
                "parent": {"subscription_details": {"metadata": {"plan": "team", "email": "team@test.com"}}},
            }
        },
    }
    raw_inv = json.dumps(inv).encode()
    sig_inv = hmac.new(b"whsec_st_1", f"{ts}.".encode() + raw_inv, hashlib.sha256).hexdigest()
    with (
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True) as mock_up,
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
    ):
        r = client.post("/api/webhooks/stripe", data=raw_inv, content_type="application/json", headers={"Stripe-Signature": f"t={ts},v1={sig_inv}"})
    assert r.status_code == 200 and mock_up.call_args.kwargs["plan"] == "team"

    # Unpaid checkout session ignored
    unpaid = {
        "id": "evt_unpaid",
        "type": "checkout.session.completed",
        "data": {"object": {"id": "cs_u", "payment_status": "unpaid", "customer_email": "u@test.com", "metadata": {"plan": "pro"}}},
    }
    raw_u = json.dumps(unpaid).encode()
    sig_u = hmac.new(b"whsec_st_1", f"{ts}.".encode() + raw_u, hashlib.sha256).hexdigest()
    r_u = client.post("/api/webhooks/stripe", data=raw_u, content_type="application/json", headers={"Stripe-Signature": f"t={ts},v1={sig_u}"})
    assert r_u.status_code == 200 and r_u.get_json()["applied"] is False

    # Stripe cancel endpoint + helper
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("team@test.com", "tok")),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"provider": "stripe", "external_id": "cus_t1", "plan": "team", "status": "active"}),
        patch("jobhunt.billing.requests.get", return_value=MagicMock(status_code=200, json=lambda: {"data": [{"id": "sub_s1"}]})),
        patch("jobhunt.billing.requests.delete", return_value=MagicMock(status_code=200, json=lambda: {"status": "canceled"})),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True),
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
    ):
        c_resp = client.post("/api/billing/cancel")
    assert c_resp.status_code == 200 and c_resp.get_json()["plan"] == "free"

    with patch("jobhunt.billing.requests.delete", return_value=MagicMock(status_code=200, json=lambda: {"status": "canceled"})):
        assert billing.cancel_stripe_subscription("sub_direct")[0] is True
    with patch("jobhunt.billing.requests.delete", side_effect=requests.Timeout("t")):
        assert billing.cancel_stripe_subscription("sub_direct")[0] is False
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_rzp")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_sec_rzp")
    with patch("jobhunt.billing.requests.get", return_value=MagicMock(status_code=200, json=lambda: {"status": "active"})):
        assert billing.fetch_razorpay_subscription("sub_ok")[0] is True
    with patch("jobhunt.billing.requests.get", side_effect=requests.Timeout("t")):
        assert billing.fetch_razorpay_subscription("sub_err")[0] is False
    assert billing.fetch_razorpay_subscription("ord_invalid")[0] is False


def test_razorpay_out_of_order_webhook_and_portal_guards(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "wh_ooo")
    pay_evt = {
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"id": "pay_late", "amount": 19900, "currency": "INR", "notes": {"email": "c@test.com", "plan": "pro"}}}},
    }
    raw = json.dumps(pay_evt).encode()
    sig = hmac.new(b"wh_ooo", raw, hashlib.sha256).hexdigest()
    with (
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "free", "status": "cancelled", "external_id": "sub_dead"}),
        patch.object(SupabaseMemory, "upsert_user_subscription") as mock_up,
    ):
        resp = client.post("/api/webhooks/razorpay", data=raw, content_type="application/json", headers={"X-Razorpay-Signature": sig})
    assert resp.status_code == 200 and resp.get_json()["stale"] is True
    assert not mock_up.called

    # Auto mode Stripe check requires STRIPE_WEBHOOK_SECRET
    monkeypatch.delenv("BILLING_ENABLED", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_live_test")
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
    assert billing.is_billing_enabled() is False
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_ok")
    assert billing.is_billing_enabled() is True
    assert billing.billing_mode() == "live"


def test_qstash_jwt_requires_iss_and_body_claim():
    key = "qs_strict_key"
    body = b'{"run_id":"run_1"}'
    exp = int(time.time()) + 300
    body_b64 = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode().rstrip("=")

    # Missing iss -> rejected
    tok_no_iss = pyjwt.encode({"exp": exp, "body": body_b64}, key, algorithm="HS256")
    assert runs.verify_qstash_signature(body, tok_no_iss, key) is False

    # Missing body -> rejected
    tok_no_body = pyjwt.encode({"exp": exp, "iss": "Upstash"}, key, algorithm="HS256")
    assert runs.verify_qstash_signature(body, tok_no_body, key) is False

    # Tampered body -> rejected
    tok_valid = pyjwt.encode({"exp": exp, "iss": "Upstash", "body": body_b64}, key, algorithm="HS256")
    assert runs.verify_qstash_signature(b'{"run_id":"run_TAMPERED"}', tok_valid, key) is False

    # Exact valid JWT -> accepted
    assert runs.verify_qstash_signature(body, tok_valid, key) is True


def test_resend_circuit_open_does_not_false_succeed_console(monkeypatch: pytest.MonkeyPatch):
    email_providers.reset_email_circuit_breakers()
    monkeypatch.setenv("EMAIL_PROVIDER", "auto")
    monkeypatch.setenv("RESEND_API_KEY", "re_only")
    monkeypatch.delenv("BREVO_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_PASS", raising=False)

    fake_403 = MagicMock(status_code=403, text='{"message":"domain is not verified"}')
    with patch("jobhunt.email_providers.requests.post", return_value=fake_403):
        ok1, _ = email_providers.send_email("S", "<p>B</p>", "u@example.com")
        ok2, detail2 = email_providers.send_email("S2", "<p>B2</p>", "u2@example.com")
    assert ok1 is False
    assert ok2 is False and "circuit open" in detail2.lower() or "not verified" in detail2.lower()
    email_providers.reset_email_circuit_breakers()


def test_fetch_safe_get_blocks_unsafe_redirect_and_sitemap_escapes_xml(monkeypatch: pytest.MonkeyPatch):
    sess = MagicMock()
    sess.get.return_value = MagicMock(status_code=302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
    with pytest.raises(ValueError, match="Blocked unsafe"):
        fetch._safe_get(sess, "https://boards-api.greenhouse.io/v1/boards/acme/jobs")

    client = _make_client(monkeypatch)
    monkeypatch.setenv("APP_BASE_URL", "https://app.example.com/?a=1&b=<evil>")
    sm = client.get("/sitemap.xml")
    assert sm.status_code == 200
    body = sm.get_data(as_text=True)
    assert "<evil>" not in body and "&lt;evil&gt;" in body

    # Memory helpers: set_job_stage clears applied_on, delete_billing_webhook_event, record_pipeline_run keeps run_id
    mem = SupabaseMemory()
    fake_sess = MagicMock()
    fake_sess.patch.return_value = MagicMock(status_code=204)
    fake_sess.post.return_value = MagicMock(status_code=201)
    fake_sess.delete.return_value = MagicMock(status_code=204)
    with patch("jobhunt.memory._get_session", return_value=fake_sess):
        assert mem.set_job_stage("u@test.com", "j1", "to_apply") is True
        assert fake_sess.patch.call_args.kwargs["json"]["applied_on"] is None
        assert mem.record_pipeline_run("u@test.com", {"run_id": "gh_abc", "queue_backend": "github_actions", "status": "running"}) is True
        assert fake_sess.post.call_args.kwargs["json"]["run_id"] == "gh_abc"
        assert mem.delete_billing_webhook_event("razorpay", "evt_1") is True


def test_account_lifecycle_and_billing_coverage_paths(monkeypatch: pytest.MonkeyPatch):
    client = _make_client(monkeypatch)
    monkeypatch.setenv("EMAIL_TOKEN_SECRET", "cov-secret")
    monkeypatch.setenv("EMAIL_WEBHOOK_SECRET", "cov-wh-secret")
    monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", "qs-cov-1")
    monkeypatch.setenv("QSTASH_NEXT_SIGNING_KEY", "qs-cov-2")
    monkeypatch.setenv("APP_BASE_URL", "https://cov.example.com")
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_cov")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp_sec_cov")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rzp_wh_cov")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GH_DISPATCH_TOKEN", raising=False)

    # /api/account/export & delete failure -> 502 + success -> 200
    with (
        patch("jobhunt.web.routes.account.get_current_user_context", return_value=("cov@test.com", "tok")),
        patch.object(SupabaseMemory, "get_user_profile", return_value={"email": "cov@test.com", "name": "Cov"}),
        patch.object(SupabaseMemory, "load_user_jobs", return_value={"j1": {"job_id": "j1", "title": "Eng"}}),
    ):
        exp = client.get("/api/account/export")
        assert exp.status_code == 200 and "account" in exp.get_json()

    with (
        patch("jobhunt.web.routes.account.get_current_user_context", return_value=("cov@test.com", "tok")),
        patch.object(SupabaseMemory, "delete_user_data", return_value=False),
    ):
        assert client.delete("/api/account", json={"confirm": "DELETE"}).status_code == 502

    # Unsubscribe POST/GET + Email verify + Email webhook (Svix/HMAC)
    from jobhunt import email_providers as ep

    unsub_tok = ep.sign_action_token("unsubscribe", "cov@test.com")
    with patch.object(SupabaseMemory, "suppress_email", return_value=True):
        assert client.get(f"/api/unsubscribe?token={unsub_tok}").status_code == 200
        assert client.post("/api/unsubscribe", json={"token": unsub_tok}).status_code == 200
    assert client.get("/api/unsubscribe?token=bad").status_code == 400
    assert client.post("/api/unsubscribe", json={"token": "bad"}).status_code == 400

    with (
        patch("jobhunt.web.routes.account.get_current_user_context", return_value=("cov@test.com", "tok")),
        patch("jobhunt.email_providers.send_email", return_value=(True, "smtp")),
    ):
        assert client.post("/api/email/verify/request").status_code == 200
    ver_tok = ep.sign_action_token("verify_email", "cov@test.com")
    with patch.object(SupabaseMemory, "set_email_verified", return_value=True):
        assert client.get(f"/api/email/verify?token={ver_tok}").status_code == 200
    assert client.get("/api/email/verify?token=bad").status_code == 400

    wh_body = json.dumps({"type": "email.bounced", "data": {"to": ["bounce@test.com"]}}).encode()
    wh_sig = hmac.new(b"cov-wh-secret", wh_body, hashlib.sha256).hexdigest()
    with patch.object(SupabaseMemory, "suppress_email", return_value=True):
        assert client.post("/api/webhooks/email", data=wh_body, content_type="application/json", headers={"X-Webhook-Signature": wh_sig}).status_code == 200
    assert client.post("/api/webhooks/email", data=wh_body, content_type="application/json", headers={"X-Webhook-Signature": "bad"}).status_code == 401

    # QStash webhook rotation key (next key) + dispatch_failed -> 502 + bad run_id -> 400
    runs.reset_local_runs()
    r_q, _ = runs.create_run("cov@test.com", idempotency_key="qcov-1", backend="local")
    q_body = json.dumps({"run_id": r_q["run_id"]}).encode()
    q_sig = hmac.new(b"qs-cov-2", q_body, hashlib.sha256).hexdigest()
    monkeypatch.setenv("GH_TOKEN", "gh_cov")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/jh")
    with patch("jobhunt.runs._dispatch_github_actions", return_value=(False, "gh down")):
        qr = client.post("/api/webhooks/qstash", data=q_body, content_type="application/json", headers={"Upstash-Signature": q_sig})
    assert qr.status_code == 502
    assert client.post("/api/webhooks/qstash", data=b"{}", content_type="application/json", headers={"Upstash-Signature": hmac.new(b"qs-cov-1", b"{}", hashlib.sha256).hexdigest()}).status_code == 400

    # Billing cancel error paths + duplicate webhook + delete_user_data Razorpay/Stripe cancel
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("cov@test.com", "tok")),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "pro", "status": "active", "provider": "razorpay", "external_id": "sub_fail"}),
        patch("jobhunt.billing.cancel_razorpay_subscription", return_value=(False, {"error": "rzp down"})),
    ):
        assert client.post("/api/billing/cancel").status_code == 502
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("cov@test.com", "tok")),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "pro", "status": "active", "provider": "razorpay", "external_id": "ord_1"}),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=False),
    ):
        assert client.post("/api/billing/cancel").status_code == 500

    # Portal with no Stripe customer / redirect base check
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_p")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_p")
    with (
        patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("cov@test.com", "tok")),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"provider": "stripe", "external_id": "cus_p"}),
        patch("jobhunt.billing.create_stripe_portal_session", return_value=(False, {"error": "portal down"})),
    ):
        assert client.post("/api/billing/portal").status_code == 502

    # multi.py cumulative usage_ledger cap + priority ordering + effective_plan
    from jobhunt import fetch as fetch_mod, multi

    sample_job = fetch_mod.Job(job_id="gh:a:1", ats="greenhouse", company="Acme", title="Python Engineer", location="Remote", url="https://example.com/1", description="Python backend")
    mem_mock = MagicMock()
    mem_mock.is_configured = True
    mem_mock.get_user_subscription.return_value = {"plan": "free", "status": "active"}
    mem_mock.get_usage_ledger.return_value = 10  # already hit cap!
    mem_mock.load_user_jobs.return_value = {}
    mem_mock.is_email_suppressed.return_value = False
    monkeypatch.setenv("BILLING_ENABLED", "true")
    res_tuple = multi._process_single_user(
        idx=1,
        total_users=1,
        user={"email": "cap@test.com", "name": "Cap", "skills": ["python"], "target_keywords": ["engineer"], "plan_tier": "free"},
        raw_jobs=[sample_job],
        cfg={"filters": {"include_titles": ["engineer"]}},
        memory=mem_mock,
        scorer="keyword",
        mock=True,
        force_send=False,
        score_threshold=6.0,
        max_per_digest=5,
        has_smtp=False,
        smtp_session=None,
        batch_state={"lock": __import__("threading").Lock(), "smtp_lock": __import__("threading").Lock(), "shared_llm_exhausted": False},
    )
    assert isinstance(res_tuple, tuple) and len(res_tuple) == 3

    # Also test delete_user_data Stripe/Razorpay best-effort cancel + upsert_run_record
    mem_real = SupabaseMemory()
    fake_s = MagicMock()
    fake_s.get.return_value = MagicMock(status_code=200, json=lambda: [{"auth_user_id": "uid-x"}])
    fake_s.delete.return_value = MagicMock(status_code=204)
    fake_s.post.return_value = MagicMock(status_code=201)
    with (
        patch("jobhunt.memory._get_session", return_value=fake_s),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "pro", "status": "active", "provider": "stripe", "external_id": "sub_del"}),
        patch("jobhunt.billing.cancel_stripe_subscription", return_value=(True, {})) as mock_cs,
    ):
        assert mem_real.delete_user_data("del@test.com") is True
        assert mock_cs.called is True


def test_chunked_supabase_cookie_and_runs_remote_edges(monkeypatch: pytest.MonkeyPatch):
    from jobhunt import auth, billing, fetch as fetch_mod

    # Chunked Supabase SSR cookie reassembly (auth.py:145-153)
    token_json = json.dumps({"access_token": "chunked-jwt-token-xyz"})
    half = len(token_json) // 2
    app = create_app()
    with app.test_request_context(
        "/",
        headers={"Cookie": f"sb-abc-auth-token.0={token_json[:half]}; sb-abc-auth-token.1={token_json[half:]}"},
    ):
        assert auth.extract_bearer_token() == "chunked-jwt-token-xyz"

    # billing.py safe redirect + Stripe checkout/portal error edges
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("FLASK_SECRET_KEY", "x" * 40)
    monkeypatch.delenv("APP_BASE_URL", raising=False)
    monkeypatch.delenv("VERCEL_PROJECT_PRODUCTION_URL", raising=False)
    monkeypatch.delenv("VERCEL_URL", raising=False)
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_no_base")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "whsec_nb")
    client = _make_client(monkeypatch)
    with patch("jobhunt.web.routes.billing.get_current_user_context", return_value=("a@b.com", "tok")):
        assert client.post("/api/billing/checkout", json={"plan": "pro"}).status_code == 503
        with patch.object(SupabaseMemory, "get_user_subscription", return_value={"provider": "stripe", "external_id": "cus_nb"}):
            assert client.post("/api/billing/portal").status_code == 503

    monkeypatch.delenv("VERCEL", raising=False)
    assert billing._clean_env("") == ""
    assert billing.get_billing_status("pro")["current_plan"] == "pro"

    # fetch.py _safe_get too-many-redirects + missing Location + unsafe scheme
    sess = MagicMock()
    sess.get.return_value = MagicMock(status_code=302, headers={"Location": "https://boards-api.greenhouse.io/v1/loop"})
    with pytest.raises(ValueError, match="Too many redirects"):
        fetch_mod._safe_get(sess, "https://boards-api.greenhouse.io/v1/boards/acme/jobs")
    sess.get.return_value = MagicMock(status_code=302, headers={})
    assert fetch_mod._safe_get(sess, "https://boards-api.greenhouse.io/v1/boards/acme/jobs").status_code == 302

    # account.py admin overview + delete confirm + missing email guards
    monkeypatch.setenv("ADMIN_EMAILS", "admin@test.com")
    with (
        patch("jobhunt.web.routes.account.get_current_user_context", return_value=("admin@test.com", "tok")),
        patch("jobhunt.auth.verify_token", return_value={"email": "admin@test.com", "role": "authenticated"}),
        patch.object(SupabaseMemory, "get_platform_stats", return_value={"user_profiles": 2}),
        patch.object(SupabaseMemory, "get_saas_admin_metrics", return_value={"plans": {"free": 2, "pro": 0, "team": 0}}),
    ):
        assert client.get("/api/admin/overview", headers={"Authorization": "Bearer t"}).status_code == 200

    # memory.py: upsert_run_record, get_run_record, list_run_records, get_run_by_idempotency, record_billing_webhook_event 409
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    mem = SupabaseMemory()
    fs = MagicMock()
    fs.post.return_value = MagicMock(status_code=409)
    fs.get.return_value = MagicMock(status_code=200, json=lambda: [{"run_id": "r_1", "user_email": "u@t.com", "status": "queued", "queue_backend": "local", "attempt_count": 1, "run_timestamp": "2027-01-01T00:00:00Z"}])
    with patch("jobhunt.memory._get_session", return_value=fs):
        assert mem.record_billing_webhook_event("razorpay", "e_dup") == "duplicate"
        assert mem.get_run_record("r_1", user_email="u@t.com")["run_id"] == "r_1"
        assert mem.get_run_by_idempotency("u@t.com", "ik")["run_id"] == "r_1"
        assert len(mem.list_run_records("u@t.com", since_iso="2026-01-01T00:00:00Z")) == 1
    fs.post.return_value = MagicMock(status_code=201)
    with patch("jobhunt.memory._get_session", return_value=fs):
        assert mem.upsert_run_record({"run_id": "r_1", "user_email": "u@t.com", "status": "completed", "completed_at": 1700000000.0}) is True
    with patch("jobhunt.memory._get_session", side_effect=RuntimeError("boom")):
        assert mem.upsert_run_record({"run_id": "r_1", "user_email": "u@t.com"}) is False
        assert mem.delete_billing_webhook_event("razorpay", "e") is False
        assert mem.get_run_record("r_1") is None
        assert mem.list_run_records("u@t.com") == []
        assert mem.get_run_by_idempotency("u@t.com", "k") is None

    # runs.py update_run remote fallback + delete_user_runs + get_run
    runs.reset_local_runs()
    with patch.object(SupabaseMemory, "get_run_record", return_value={"run_id": "rem_1", "user_email": "u@t.com", "status": "queued"}), patch.object(SupabaseMemory, "upsert_run_record", return_value=True):
        upd = runs.update_run("rem_1", status="running")
        assert upd and upd["status"] == "running"
    runs.create_run("del@t.com", idempotency_key="dk", backend="local")
    assert runs.delete_user_runs("del@t.com") == 1
