"""Contract & regression tests for v2.2.0 security, webhooks, email failover, deletion, prefilter, and store fixes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import importlib
import io
import json
import socket
import time
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import jwt as pyjwt
import pytest
import requests

from jobhunt import auth, catalog, docx_parser, email_providers, observability, runs

prefilter_mod = importlib.import_module("jobhunt.prefilter")
from jobhunt.fetch import Job
from jobhunt.memory import SupabaseMemory
from jobhunt.store import Store
from jobhunt.web import create_app


def _make_docx_with_xml(xml_text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml_text.encode("utf-8"))
    return buf.getvalue()


def test_dual_admin_parity_and_invalid_entries(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ADMIN_EMAILS", " AdminA@Example.com , not-an-email , adminb@example.com ")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    admins = auth.get_admin_emails()
    assert admins == {"admina@example.com", "adminb@example.com"}
    assert auth.is_admin_email("ADMINA@example.com") is True
    assert auth.is_admin_email("adminb@example.com") is True
    assert auth.is_admin_email("user@example.com") is False


def test_email_token_secret_fails_closed_in_production(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VERCEL", "1")
    for k in ("EMAIL_TOKEN_SECRET", "FLASK_SECRET_KEY", "SUPABASE_JWT_SECRET"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError):
        email_providers.sign_action_token("unsubscribe", "u@test.com")
    assert email_providers.verify_action_token("abc.def", "unsubscribe") is None


def test_email_provider_full_auto_failover_and_brevo_parseaddr(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "auto")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("BREVO_API_KEY", "xkeysib_test")
    monkeypatch.setenv("EMAIL_FROM", "Career Radar <sender@example.com>")
    monkeypatch.setenv("SMTP_PASS", "real-app-pass")

    captured_brevo = {}

    def fake_post(url, json=None, headers=None, timeout=15):
        if "resend" in url:
            raise requests.ConnectionError("dns down")
        captured_brevo.update(json or {})
        return MagicMock(status_code=201, text="ok")

    with patch("jobhunt.email_providers.requests.post", side_effect=fake_post):
        ok, used = email_providers.send_email("Hi\r\nInject", "<p>Body</p>", "u@test.com")
    assert ok is True and used == "brevo"
    assert captured_brevo["sender"] == {"name": "Career Radar", "email": "sender@example.com"}
    assert "\r" not in captured_brevo["subject"] and "\n" not in captured_brevo["subject"]

    # When both Resend and Brevo fail in auto mode, fall back to SMTP
    with (
        patch("jobhunt.email_providers._send_via_resend", return_value=(False, "r_fail")),
        patch("jobhunt.email_providers._send_via_brevo", return_value=(False, "b_fail")),
        patch("jobhunt.email_providers.mailer.send") as m_smtp,
    ):
        ok2, used2 = email_providers.send_email("Subj", "<p>Body</p>", "u@test.com")
    assert ok2 is True and used2 == "smtp"
    assert m_smtp.called

    # Forced provider must NOT fall back to SMTP
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    with (
        patch("jobhunt.email_providers._send_via_resend", return_value=(False, "Resend 403")),
        patch("jobhunt.email_providers.mailer.send") as m_smtp2,
    ):
        ok3, err3 = email_providers.send_email("Subj", "<p>Body</p>", "u@test.com")
    assert ok3 is False and "403" in err3
    assert not m_smtp2.called


def test_svix_and_qstash_jwt_verification():
    body = b'{"type":"email.bounced","data":{"to":["b@test.com"]}}'
    raw_secret = b"0123456789abcdef0123456789abcdef"
    whsec = "whsec_" + base64.b64encode(raw_secret).decode("ascii")
    ts = str(int(time.time()))
    msg_id = "msg_123"
    signed = f"{msg_id}.{ts}.".encode("utf-8") + body
    sig = "v1," + base64.b64encode(hmac.new(raw_secret, signed, hashlib.sha256).digest()).decode("ascii")
    assert email_providers.verify_email_webhook_signature(body, sig, whsec, svix_id=msg_id, svix_timestamp=ts) is True
    assert email_providers.verify_email_webhook_signature(body, sig, whsec, svix_id=msg_id, svix_timestamp="100") is False

    q_body = b'{"run_id":"run_1","attempt_count":0}'
    bhash = base64.urlsafe_b64encode(hashlib.sha256(q_body).digest()).decode("ascii").rstrip("=")
    q_key = "super-secret-qstash-key"
    tok = pyjwt.encode({"iss": "Upstash", "body": bhash, "exp": int(time.time()) + 60}, q_key, algorithm="HS256")
    assert runs.verify_qstash_signature(q_body, tok, q_key) is True
    assert runs.verify_qstash_signature(b'{"tampered":true}', tok, q_key) is False


def test_billing_webhooks_allowlist_and_db_retry(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rp_sec")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "st_sec")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    app = create_app()
    client = app.test_client()

    # Razorpay payment.failed MUST NOT upgrade plan
    failed_payload = {
        "event": "payment.failed",
        "payload": {"subscription": {"entity": {"id": "sub_1", "notes": {"email": "u@test.com", "plan": "pro"}}}},
    }
    raw_failed = json.dumps(failed_payload).encode("utf-8")
    sig_failed = hmac.new(b"rp_sec", raw_failed, hashlib.sha256).hexdigest()
    with patch("jobhunt.memory.SupabaseMemory.upsert_user_subscription") as m_up:
        resp = client.post(
            "/api/webhooks/razorpay",
            data=raw_failed,
            content_type="application/json",
            headers={"X-Razorpay-Signature": sig_failed},
        )
        assert resp.status_code == 200 and resp.get_json()["applied"] is False
        assert not m_up.called

    # Razorpay subscription.cancelled downgrades to free; DB error returns 500 for retry
    cancel_payload = {
        "event": "subscription.cancelled",
        "payload": {"subscription": {"entity": {"id": "sub_1", "notes": {"email": "u@test.com", "plan": "pro"}}}},
    }
    raw_cancel = json.dumps(cancel_payload).encode("utf-8")
    sig_cancel = hmac.new(b"rp_sec", raw_cancel, hashlib.sha256).hexdigest()
    with (
        patch("jobhunt.memory.SupabaseMemory.record_billing_webhook_event", return_value="recorded"),
        patch("jobhunt.memory.SupabaseMemory.delete_billing_webhook_event", return_value=True) as m_del,
        patch("jobhunt.memory.SupabaseMemory.get_user_subscription", return_value={"plan": "pro", "status": "active", "external_id": "sub_1"}),
        patch("jobhunt.memory.SupabaseMemory.upsert_user_subscription", return_value=False) as m_up,
    ):
        resp2 = client.post(
            "/api/webhooks/razorpay",
            data=raw_cancel,
            content_type="application/json",
            headers={"X-Razorpay-Signature": sig_cancel},
        )
        assert resp2.status_code == 500
        assert m_del.called is True
        m_up.assert_called_once_with(
            "u@test.com",
            plan="free",
            status="cancelled",
            provider="razorpay",
            external_id="sub_1",
            current_period_end=None,
        )

    # Stripe past_due update downgrades to free
    st_payload = {
        "type": "customer.subscription.updated",
        "data": {"object": {"id": "sub_st", "status": "past_due", "customer_email": "u@test.com", "metadata": {"plan": "pro"}}},
    }
    raw_st = json.dumps(st_payload).encode("utf-8")
    ts = str(int(time.time()))
    st_sig = hmac.new(b"st_sec", f"{ts}.".encode("utf-8") + raw_st, hashlib.sha256).hexdigest()
    with (
        patch("jobhunt.memory.SupabaseMemory.record_billing_webhook_event", return_value="recorded"),
        patch("jobhunt.memory.SupabaseMemory.upsert_user_subscription", return_value=True) as m_st,
        patch("jobhunt.memory.SupabaseMemory.record_audit_event"),
    ):
        resp3 = client.post(
            "/api/webhooks/stripe",
            data=raw_st,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={ts},v1={st_sig}"},
        )
        assert resp3.status_code == 200 and resp3.get_json()["applied"] is True
        assert m_st.call_args.kwargs["plan"] == "free"
        assert m_st.call_args.kwargs["status"] == "past_due"


def test_delete_user_data_deletes_auth_suppressions_and_hashes_audit(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    mem = SupabaseMemory()
    fake = MagicMock()
    fake.get.return_value = MagicMock(status_code=200, json=lambda: [{"auth_user_id": "uid-123"}])
    fake.delete.return_value = MagicMock(status_code=204)
    fake.post.return_value = MagicMock(status_code=201)

    with patch("jobhunt.memory._get_session", return_value=fake):
        ok = mem.delete_user_data("victim@example.com")
    assert ok is True
    deleted_urls = [c.args[0] for c in fake.delete.call_args_list]
    assert any("/rest/v1/user_profiles" in u for u in deleted_urls)
    assert any("/rest/v1/email_suppressions" in u for u in deleted_urls)
    assert any("/auth/v1/admin/users/uid-123" in u for u in deleted_urls)
    audit_payload = fake.post.call_args.kwargs["json"]
    assert audit_payload["user_email"].startswith("sha256:")
    assert "victim@example.com" not in json.dumps(audit_payload)


def test_qstash_bad_attempt_count_returns_400(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", "qkey")
    app = create_app()
    client = app.test_client()
    raw = b'{"run_id":"run_1","attempt_count":"not-an-int"}'
    sig = hmac.new(b"qkey", raw, hashlib.sha256).hexdigest()
    resp = client.post("/api/webhooks/qstash", data=raw, content_type="application/json", headers={"Upstash-Signature": sig})
    assert resp.status_code == 400


def test_prefilter_no_false_in_or_get_matches_and_dict_location():
    berlin = Job(
        job_id="gh:1", ats="greenhouse", company="Acme", title="Software Engineer in Berlin",
        location="Berlin, Germany", url="https://example.com/1", description="Great role where you get to build APIs."
    )
    filters = prefilter_mod.build_profile_filters(
        {},
        {
            "target_keywords": ["Software Engineer"],
            "location_preference": {"type": "all_india"},
            "job_types": ["fulltime"],
            "experience_level": "fresher",
        },
    )
    assert prefilter_mod.prefilter([berlin], filters) == []

    # Verify "get" verb in JD does NOT classify a fulltime role as internship
    detected = prefilter_mod._detect_job_type(
        Job(
            job_id="gh:2", ats="greenhouse", company="Acme", title="Software Engineer",
            location="Remote", url="https://example.com/2",
            description="You will get ownership over backend services."
        )
    )
    assert "fulltime" in detected and "internship" not in detected


def test_store_rollback_preserves_preexisting_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    seen_file = tmp_path / "seen.json"
    j_old = Job(job_id="old:1", ats="gh", company="A", title="Old", location="Remote", url="https://a.com/1", description="")
    j_new = Job(job_id="new:2", ats="gh", company="B", title="New", location="Remote", url="https://b.com/2", description="")

    with patch("jobhunt.memory.SupabaseMemory.load_user_jobs", return_value={}):
        st = Store(seen_file, user_email="u@test.com")
    st.data["old:1"] = {"job_id": "old:1", "title": "Old", "company": "A", "url": "https://a.com/1"}
    st.save(auto_export=False)

    with patch("jobhunt.memory.SupabaseMemory.bulk_upsert_user_jobs", return_value=0):
        assert st.record([j_old, j_new], emailed=False) is False
    assert "old:1" in st.data
    assert "new:2" not in st.data


def test_catalog_ssrf_blocks_private_dns_and_mapped_ipv6():
    assert catalog._is_disallowed_ip("::ffff:127.0.0.1") is True
    assert catalog._is_disallowed_ip("::1") is True
    assert catalog.is_safe_public_url("http://example.com:8080/job")[0] is False
    with patch("jobhunt.catalog.socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]):
        ok, reason = catalog.is_safe_public_url("https://evil.example.com/job")
        assert ok is False and "private" in reason.lower()


def test_docx_blocks_doctype_past_4096_bytes():
    padding = "<!-- " + ("x" * 5000) + " -->"
    xml = (
        '<?xml version="1.0"?>' + padding + '<!DOCTYPE foo [<!ENTITY xxe "bad">]>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>"
    )
    with pytest.raises(ValueError, match="Unsafe XML"):
        docx_parser.extract_text_from_docx(_make_docx_with_xml(xml))


def test_observability_json_formatter_and_capture_failure(monkeypatch: pytest.MonkeyPatch):
    import logging

    fmt = observability.JsonLogFormatter()
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        import sys

        rec = logging.LogRecord("jobhunt", logging.ERROR, "x.py", 1, "failed %s", ("now",), sys.exc_info())
        parsed = json.loads(fmt.format(rec))
        assert parsed["msg"] == "failed now"
        assert "RuntimeError" in parsed["exc"]

    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    with patch("jobhunt.observability.requests.post", side_effect=requests.Timeout("slow")):
        assert observability.capture_event("evt", "sha256:abc") is False
