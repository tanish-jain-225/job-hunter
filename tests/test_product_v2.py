"""End-to-end tests for Job Hunter Product v2 zero-cost modules, routes, and security guards."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import logging
import time
import zipfile
from unittest.mock import MagicMock, patch

import pytest

from jobhunt import billing, catalog, cli_args, docx_parser, email_providers, eval as jh_eval, mailer, observability, runs
from jobhunt.web import create_app
from jobhunt.web.routes.account import is_email_suppressed, reset_account_local_state
from jobhunt.web.routes.jobs import reset_feedback_local_state


def _make_synthetic_docx(document_xml: str | bytes, extra_files: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        data = document_xml.encode("utf-8") if isinstance(document_xml, str) else document_xml
        zf.writestr("word/document.xml", data)
        if extra_files:
            for name, content in extra_files.items():
                zf.writestr(name, content)
    return buf.getvalue()


@pytest.fixture()
def v2_client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("VERCEL", "0")
    monkeypatch.setenv("EMAIL_PROVIDER", "console")
    monkeypatch.delenv("SMTP_PASS", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    monkeypatch.delenv("BILLING_ENABLED", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("BREVO_API_KEY", raising=False)
    monkeypatch.delenv("QSTASH_TOKEN", raising=False)
    reset_account_local_state()
    reset_feedback_local_state()
    runs.reset_local_runs()
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


# ---------------------------------------------------------------------------
# DOCX Parser
# ---------------------------------------------------------------------------
def test_docx_parser_valid_and_guards():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>Jane Doe</w:t></w:r><w:tab/><w:r><w:t>Python Engineer</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>Skills: Flask, SQL</w:t></w:r></w:p></w:body></w:document>"
    )
    raw = _make_synthetic_docx(xml)
    assert docx_parser.is_valid_docx_bytes(raw)
    text = docx_parser.extract_text_from_docx(raw)
    assert "Jane Doe\tPython Engineer" in text
    assert "Skills: Flask, SQL" in text

    assert not docx_parser.is_valid_docx_bytes(b"not a zip")
    with pytest.raises(ValueError):
        docx_parser.extract_text_from_docx(b"")
    with pytest.raises(ValueError):
        docx_parser.extract_text_from_docx(b"PDF-fake")

    bad_xml = _make_synthetic_docx('<!DOCTYPE foo [<!ENTITY xxe "bar">]><w:document/>')
    with pytest.raises(ValueError, match="Unsafe XML"):
        docx_parser.extract_text_from_docx(bad_xml)

    missing_doc = io.BytesIO()
    with zipfile.ZipFile(missing_doc, "w") as zf:
        zf.writestr("other.txt", b"hello")
    with pytest.raises(ValueError, match="missing word/document.xml"):
        docx_parser.extract_text_from_docx(missing_doc.getvalue())

    empty_doc = _make_synthetic_docx(
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>'
    )
    with pytest.raises(ValueError, match="No readable text"):
        docx_parser.extract_text_from_docx(empty_doc)


# ---------------------------------------------------------------------------
# Email Providers & RFC 8058 Tokens
# ---------------------------------------------------------------------------
def test_email_tokens_and_providers(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EMAIL_TOKEN_SECRET", "unit-test-secret-123")
    monkeypatch.setenv("APP_BASE_URL", "https://example.test")

    tok = email_providers.sign_action_token("unsubscribe", "User@Example.com", ttl_seconds=60)
    assert email_providers.verify_action_token(tok, "unsubscribe") == "user@example.com"
    assert email_providers.verify_action_token(tok, "verify_email") is None
    assert email_providers.verify_action_token(tok + "x", "unsubscribe") is None
    assert email_providers.verify_action_token("invalid", "unsubscribe") is None

    expired = email_providers.sign_action_token("unsubscribe", "a@b.com", ttl_seconds=-10)
    assert email_providers.verify_action_token(expired, "unsubscribe") is None

    unsub_url = email_providers.build_unsubscribe_url("user@example.com")
    verify_url = email_providers.build_verify_url("user@example.com")
    assert unsub_url and unsub_url.startswith("https://example.test/api/unsubscribe?token=")
    assert verify_url and verify_url.startswith("https://example.test/api/email/verify?token=")

    msg = mailer.build_message("Digest", "<p>Hello</p>", "user@example.com", "sender@example.com")
    assert "https://example.test/api/unsubscribe?token=" in msg["List-Unsubscribe"]
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"

    monkeypatch.delenv("APP_BASE_URL", raising=False)
    msg_fallback = mailer.build_message("Digest", "<p>Hello</p>", "user@example.com", "sender@example.com")
    assert msg_fallback["List-Unsubscribe"] == "<mailto:sender@example.com?subject=Unsubscribe>"

    monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("BREVO_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_PASS", raising=False)
    assert email_providers.resolve_email_provider() == "console"
    ok, prov = email_providers.send_email("Subj", "<p>Hi</p>", "u@test.com")
    assert ok and prov == "console"

    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    assert email_providers.resolve_email_provider() == "resend"
    fake_resp = MagicMock(status_code=200, text="{}")
    with patch("jobhunt.email_providers.requests.post", return_value=fake_resp) as m_post:
        ok, prov = email_providers.send_email("Subj", "<p>Hi</p>", "u@test.com")
        assert ok and prov == "resend"
        assert m_post.called

    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("BREVO_API_KEY", "brevo_test")
    assert email_providers.resolve_email_provider() == "brevo"
    with patch("jobhunt.email_providers.requests.post", return_value=fake_resp):
        ok, prov = email_providers.send_email("Subj", "<p>Hi</p>", "u@test.com")
        assert ok and prov == "brevo"

    body = b'{"type":"email.bounced"}'
    sig = hmac.new(b"whsec", body, hashlib.sha256).hexdigest()
    assert email_providers.verify_email_webhook_signature(body, sig, "whsec")
    assert email_providers.verify_email_webhook_signature(body, f"sha256={sig}", "whsec")
    assert not email_providers.verify_email_webhook_signature(body, "bad", "whsec")


# ---------------------------------------------------------------------------
# Observability
# ---------------------------------------------------------------------------
def test_observability_helpers(monkeypatch: pytest.MonkeyPatch):
    fmt = observability.JsonLogFormatter()
    rec = logging.LogRecord("test", logging.INFO, __file__, 1, "hello world", (), None)
    parsed = json.loads(fmt.format(rec))
    assert parsed["level"] == "INFO" and parsed["msg"] == "hello world"

    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert observability.init_sentry() is False

    monkeypatch.delenv("POSTHOG_API_KEY", raising=False)
    assert observability.capture_event("evt", "user@test.com") is False

    monkeypatch.setenv("POSTHOG_API_KEY", "phc_test")
    with patch("jobhunt.observability.requests.post", return_value=MagicMock(status_code=200)) as m_post:
        assert observability.capture_event("evt", "user@test.com", {"k": "v"}) is True
        assert m_post.called


# ---------------------------------------------------------------------------
# Runs Queue
# ---------------------------------------------------------------------------
def test_runs_idempotency_and_qstash_signature(monkeypatch: pytest.MonkeyPatch):
    runs.reset_local_runs()
    monkeypatch.delenv("RUN_QUEUE_BACKEND", raising=False)
    monkeypatch.delenv("QSTASH_TOKEN", raising=False)
    monkeypatch.delenv("GH_DISPATCH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_DISPATCH_TOKEN", raising=False)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert runs.resolve_queue_backend() == "local"

    r1, created1 = runs.create_run("alice@example.com", idempotency_key="idem-1")
    r2, created2 = runs.create_run("alice@example.com", idempotency_key="idem-1")
    assert created1 is True and created2 is False
    assert r1["run_id"] == r2["run_id"]

    assert runs.get_run(r1["run_id"], user_email="alice@example.com") is not None
    assert runs.get_run(r1["run_id"], user_email="bob@example.com") is None
    assert len(runs.list_runs("alice@example.com")) == 1

    updated = runs.update_run(r1["run_id"], status="completed", attempt_count=1)
    assert updated and updated["status"] == "completed"

    raw = b'{"run_id":"run_1"}'
    digest = hmac.new(b"qs_key", raw, hashlib.sha256).digest()
    assert runs.verify_qstash_signature(raw, digest.hex(), "qs_key")
    assert runs.verify_qstash_signature(raw, base64.urlsafe_b64encode(digest).decode().rstrip("="), "qs_key")
    assert not runs.verify_qstash_signature(raw, "bad", "qs_key")

    monkeypatch.setenv("QSTASH_TOKEN", "qs_tok")
    monkeypatch.setenv("APP_BASE_URL", "https://app.test")
    assert runs.resolve_queue_backend() == "qstash"
    with patch("jobhunt.runs.requests.post", return_value=MagicMock(status_code=201, text="ok")):
        rq, _ = runs.create_run("carol@example.com", idempotency_key="qs-1")
        assert rq["queue_backend"] == "qstash"
    with patch("jobhunt.runs.requests.post", return_value=MagicMock(status_code=500, text="err")):
        rq_fb, _ = runs.create_run("carol@example.com", idempotency_key="qs-2")
        assert rq_fb["queue_backend"] == "qstash"
        assert rq_fb["status"] == "dispatch_failed"

    monkeypatch.delenv("QSTASH_TOKEN", raising=False)
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "gh_tok")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/job-hunter")
    assert runs.resolve_queue_backend() == "github_actions"
    with patch("jobhunt.runs.requests.post", return_value=MagicMock(status_code=204, text="")):
        rg, _ = runs.create_run("dave@example.com", idempotency_key="gh-1")
        assert rg["queue_backend"] == "github_actions"


# ---------------------------------------------------------------------------
# Billing
# ---------------------------------------------------------------------------
def test_billing_entitlements_and_webhooks(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("BILLING_ENABLED", raising=False)
    assert billing.is_billing_enabled() is False
    ok, reason = billing.check_entitlement("free", "max_custom_companies", 999)
    assert ok and reason == "billing_disabled"

    monkeypatch.setenv("BILLING_ENABLED", "true")
    assert billing.is_billing_enabled() is True
    ok, _ = billing.check_entitlement("free", "max_custom_companies", 5)
    assert ok is False
    ok, _ = billing.check_entitlement("pro", "max_custom_companies", 5)
    assert ok is True

    body = b'{"event":"subscription.charged"}'
    rp_sig = hmac.new(b"rp_sec", body, hashlib.sha256).hexdigest()
    assert billing.verify_razorpay_signature(body, rp_sig, "rp_sec")
    assert not billing.verify_razorpay_signature(body, "wrong", "rp_sec")

    ts = str(int(time.time()))
    st_sig = hmac.new(b"st_sec", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert billing.verify_stripe_signature(body, f"t={ts},v1={st_sig}", "st_sec")
    old_ts = str(int(time.time()) - 9999)
    old_sig = hmac.new(b"st_sec", f"{old_ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert not billing.verify_stripe_signature(body, f"t={old_ts},v1={old_sig}", "st_sec")


# ---------------------------------------------------------------------------
# Catalog & SSRF-Safe Link Check
# ---------------------------------------------------------------------------
def test_catalog_and_ssrf_guards():
    h1 = catalog.compute_description_hash("Hello   World")
    h2 = catalog.compute_description_hash("hello world")
    assert h1 == h2

    now = time.time()
    assert catalog.compute_days_open(now - 50 * 86400, now=now) == 50
    assert catalog.is_ghost_job_warning(50) is True
    assert catalog.is_ghost_job_warning(10) is False

    rec = catalog.normalize_job_record({"id": "j1", "ats": "greenhouse", "title": "SWE", "posted_at": now - 46 * 86400})
    assert rec["ghost_warning"] is True

    assert catalog.is_safe_public_url("file:///etc/passwd")[0] is False
    assert catalog.is_safe_public_url("http://localhost:5000/api/health")[0] is False
    assert catalog.is_safe_public_url("http://127.0.0.1/")[0] is False
    assert catalog.is_safe_public_url("http://169.254.169.254/latest/meta-data/")[0] is False
    assert catalog.is_safe_public_url("http://10.0.0.1/")[0] is False

    with (
        patch("jobhunt.catalog.is_safe_public_url", return_value=(True, "ok")),
        patch("jobhunt.catalog.requests.head", return_value=MagicMock(status_code=405)),
        patch("jobhunt.catalog.requests.get", return_value=MagicMock(status_code=200, close=lambda: None)),
    ):
        res = catalog.verify_job_link("https://boards.greenhouse.io/acme/jobs/1")
        assert res["ok"] is True and res["method"] == "GET"

    preview = catalog.preview_catalog_matches(
        {"include_titles": ["engineer"], "max_age_days": 30},
        raw_jobs=[
            {"id": "1", "title": "Software Engineer", "location": "Remote", "company": "Acme", "url": "https://a.test/1"},
            {"id": "2", "title": "Office Manager", "location": "NYC", "company": "Acme", "url": "https://a.test/2"},
        ],
    )
    assert preview["total_scanned"] == 2
    assert preview["matched_count"] == 1
    assert preview["exclusion_pct"] == 50.0


# ---------------------------------------------------------------------------
# Eval Harness
# ---------------------------------------------------------------------------
def test_eval_export_and_score(tmp_path):
    records = [
        {"job_id": "1", "prefilter_kept": True, "llm_score": 8.0, "human_label": "1", "link_open": "1"},
        {"job_id": "2", "prefilter_kept": True, "llm_score": 5.0, "human_label": "0", "link_open": "1"},
        {"job_id": "3", "prefilter_kept": False, "llm_score": 4.0, "human_label": "0", "link_open": "0"},
        {"job_id": "4", "prefilter_kept": False, "llm_score": 7.5, "human_label": "1", "link_open": "1"},
    ]
    out_csv = tmp_path / "sample.csv"
    jh_eval.export_sample(records, out_csv, kept_sample=2, excluded_sample=2, seed=1)
    assert out_csv.is_file()

    metrics = jh_eval.score_labeled_csv(out_csv)
    assert metrics["labeled_rows"] == 4
    assert metrics["tp"] == 1 and metrics["fp"] == 1 and metrics["fn"] == 1 and metrics["tn"] == 1
    assert metrics["precision"] == 0.5
    assert metrics["recall"] == 0.5
    assert metrics["false_exclusion_rate"] == 0.5
    assert metrics["open_link_rate"] == 0.75
    assert len(metrics["threshold_sweep"]) == 8

    parser = cli_args.build_parser()
    parsed = parser.parse_args(["eval", "score", "--input", str(out_csv)])
    assert parsed.command == "eval" and parsed.eval_command == "score"


# ---------------------------------------------------------------------------
# Flask Routes End-to-End
# ---------------------------------------------------------------------------
def test_legal_pages_health_and_preview(v2_client):
    for path in ("/privacy", "/terms", "/data-deletion"):
        resp = v2_client.get(path)
        assert resp.status_code == 200

    health = v2_client.get("/api/health").get_json()
    assert health["status"] == "healthy"
    assert "email_provider" in health
    assert "queue_backend" in health
    assert "billing_enabled" in health
    assert "rate_limit_backend" in health

    prev = v2_client.get("/api/catalog/preview?titles=engineer")
    assert prev.status_code == 200
    assert prev.get_json()["status"] == "success"


def test_account_email_runs_feedback_billing_and_docx_routes(v2_client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RUN_QUEUE_BACKEND", "local")
    for k in ("GH_TOKEN", "GITHUB_TOKEN", "GH_DISPATCH_TOKEN", "GITHUB_DISPATCH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("EMAIL_TOKEN_SECRET", "route-test-secret")
    monkeypatch.setenv("EMAIL_WEBHOOK_SECRET", "email-wh-secret")
    monkeypatch.setenv("QSTASH_CURRENT_SIGNING_KEY", "qs-wh-secret")
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", "rp-wh-secret")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "st-wh-secret")

    # Feedback
    fb_bad = v2_client.post("/api/jobs/feedback", json={"job_id": "j1", "verdict": "bogus"})
    assert fb_bad.status_code == 400
    fb_ok = v2_client.post("/api/jobs/feedback", json={"job_id": "j1", "verdict": "up", "reason": "great match"})
    assert fb_ok.status_code == 200
    fb_list = v2_client.get("/api/jobs/feedback").get_json()
    assert fb_list["count"] == 1

    # Verify link SSRF guard through route
    vl_bad = v2_client.post("/api/jobs/verify-link", json={"url": "http://127.0.0.1/secret"})
    assert vl_bad.status_code == 200
    assert vl_bad.get_json()["result"]["ok"] is False

    # Email verify & RFC 8058 unsubscribe
    assert v2_client.post("/api/email/verify/request").status_code == 200
    v_tok = email_providers.sign_action_token("verify_email", "dev@local.test")
    assert v2_client.get(f"/api/email/verify?token={v_tok}").status_code == 200
    assert v2_client.get("/api/email/verify?token=invalid").status_code == 400

    u_tok = email_providers.sign_action_token("unsubscribe", "dev@local.test")
    assert v2_client.get(f"/api/unsubscribe?token={u_tok}").status_code == 200
    assert is_email_suppressed("dev@local.test") is True
    assert v2_client.post("/api/unsubscribe", json={"token": u_tok}).status_code == 200

    # Email webhook signature enforcement
    raw_email = json.dumps({"type": "email.bounced", "email": "bounce@example.com"}).encode()
    assert v2_client.post("/api/webhooks/email", data=raw_email, content_type="application/json").status_code == 401
    good_email_sig = hmac.new(b"email-wh-secret", raw_email, hashlib.sha256).hexdigest()
    assert (
        v2_client.post(
            "/api/webhooks/email",
            data=raw_email,
            content_type="application/json",
            headers={"X-Webhook-Signature": good_email_sig},
        ).status_code
        == 200
    )
    assert is_email_suppressed("bounce@example.com") is True

    # Runs queue & idempotency
    r_create = v2_client.post("/api/runs", json={"mode": "daily"}, headers={"Idempotency-Key": "k-1"})
    assert r_create.status_code == 202
    run_id = r_create.get_json()["run"]["run_id"]
    r_dup = v2_client.post("/api/runs", json={"mode": "daily"}, headers={"Idempotency-Key": "k-1"})
    assert r_dup.status_code == 200
    assert r_dup.get_json()["run"]["run_id"] == run_id
    assert v2_client.get("/api/runs").status_code == 200
    assert v2_client.get(f"/api/runs/{run_id}").status_code == 200

    raw_qs = json.dumps({"run_id": run_id, "attempt_count": 0}).encode()
    assert v2_client.post("/api/webhooks/qstash", data=raw_qs, content_type="application/json").status_code == 401
    good_qs_sig = hmac.new(b"qs-wh-secret", raw_qs, hashlib.sha256).hexdigest()
    assert (
        v2_client.post(
            "/api/webhooks/qstash",
            data=raw_qs,
            content_type="application/json",
            headers={"Upstash-Signature": good_qs_sig},
        ).status_code
        == 200
    )

    # Billing status, checkout disabled/enabled, signed webhooks
    b_stat = v2_client.get("/api/billing/status").get_json()
    assert b_stat["billing_enabled"] is False
    assert v2_client.post("/api/billing/checkout", json={"plan": "pro"}).status_code == 503
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.delenv("RAZORPAY_KEY_ID", raising=False)
    monkeypatch.delenv("RAZORPAY_KEY_SECRET", raising=False)
    monkeypatch.delenv("STRIPE_SECRET_KEY", raising=False)
    assert v2_client.post("/api/billing/checkout", json={"plan": "pro"}).status_code == 503

    from jobhunt.memory import SupabaseMemory

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    raw_rp = b'{"event":"payment.captured","payload":{"payment":{"entity":{"id":"pay_1","amount":19900,"currency":"INR","notes":{"email":"u@test.com","plan":"pro"}}}}}'
    assert v2_client.post("/api/webhooks/razorpay", data=raw_rp, content_type="application/json").status_code == 401
    rp_sig = hmac.new(b"rp-wh-secret", raw_rp, hashlib.sha256).hexdigest()
    with (
        patch.object(SupabaseMemory, "record_billing_webhook_event", return_value="recorded"),
        patch.object(SupabaseMemory, "get_user_subscription", return_value={"plan": "free", "status": "active", "external_id": ""}),
        patch.object(SupabaseMemory, "upsert_user_subscription", return_value=True),
        patch.object(SupabaseMemory, "record_audit_event", return_value=True),
    ):
        assert (
            v2_client.post(
                "/api/webhooks/razorpay",
                data=raw_rp,
                content_type="application/json",
                headers={"X-Razorpay-Signature": rp_sig},
            ).status_code
            == 200
        )

    raw_st = b'{"type":"invoice.paid"}'
    assert v2_client.post("/api/webhooks/stripe", data=raw_st, content_type="application/json").status_code == 401
    ts = str(int(time.time()))
    st_sig = hmac.new(b"st-wh-secret", f"{ts}.".encode() + raw_st, hashlib.sha256).hexdigest()
    assert (
        v2_client.post(
            "/api/webhooks/stripe",
            data=raw_st,
            content_type="application/json",
            headers={"Stripe-Signature": f"t={ts},v1={st_sig}"},
        ).status_code
        == 200
    )

    # Export & Delete confirmation guard
    exp = v2_client.get("/api/account/export")
    assert exp.status_code == 200
    assert "job-hunter-export.json" in exp.headers.get("Content-Disposition", "")

    assert v2_client.delete("/api/account", json={"confirm": "NO"}).status_code == 400
    with patch.object(SupabaseMemory, "delete_user_data", return_value=True):
        assert v2_client.delete("/api/account", json={"confirm": "DELETE"}).status_code == 200

    # DOCX upload endpoint
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>Alex Rivera Python Backend Developer Bangalore 2 years</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    docx_bytes = _make_synthetic_docx(xml)
    with patch("jobhunt.llm.build_profile", return_value={"name": "Alex Rivera", "skills": ["Python"]}):
        up = v2_client.post(
            "/api/resume/upload",
            data={"file": (io.BytesIO(docx_bytes), "resume.docx")},
            content_type="multipart/form-data",
        )
        assert up.status_code == 200


def test_supabase_memory_v2_persistence_methods(monkeypatch: pytest.MonkeyPatch):
    from jobhunt.memory import SupabaseMemory

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon_key")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc_key")
    mem = SupabaseMemory()

    fake_session = MagicMock()
    fake_session.post.return_value = MagicMock(status_code=201, json=lambda: [])
    fake_session.patch.return_value = MagicMock(status_code=204, json=lambda: [])
    fake_session.delete.return_value = MagicMock(status_code=204, json=lambda: [])
    fake_session.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [{"job_id": "j1", "label": "up", "reason": "fit", "created_at": "2027-01-01T00:00:00Z"}],
    )

    with patch("jobhunt.memory._get_session", return_value=fake_session):
        assert mem.save_job_feedback("u@test.com", "j1", "up", "fit") is True
        items = mem.get_job_feedback("u@test.com")
        assert len(items) == 1 and items[0]["verdict"] == "up"
        assert mem.suppress_email("u@test.com", reason="unsubscribe", source="user") is True
        fake_session.get.return_value = MagicMock(
            status_code=200,
            json=lambda: [{"email": "u@test.com", "reason": "unsubscribe"}],
        )
        assert mem.is_email_suppressed("u@test.com") is True
        assert mem.set_email_verified("u@test.com", True) is True
        assert mem.upsert_shared_jobs([{"job_id": "j1", "ats": "greenhouse", "company": "Acme", "title": "SWE"}]) == 1
        assert mem.upsert_user_subscription("u@test.com", "pro", "active", "razorpay", "sub_1") is True
        assert mem.record_audit_event("test_evt", "u@test.com", {"ok": True}) is True
        assert mem.delete_user_data("u@test.com") is True

    fake_session.get.return_value = MagicMock(
        status_code=200,
        json=lambda: [{"plan": "pro", "status": "active", "provider": "razorpay"}],
    )
    with patch("jobhunt.memory._get_session", return_value=fake_session):
        sub = mem.get_user_subscription("u@test.com")
        assert sub["plan"] == "pro"

    # Graceful fallback when table missing (404)
    fake_session.get.return_value = MagicMock(status_code=404, json=lambda: {})
    fake_session.post.return_value = MagicMock(status_code=404, json=lambda: {})
    with patch("jobhunt.memory._get_session", return_value=fake_session):
        assert mem.get_job_feedback("u@test.com") == []
        assert mem.is_email_suppressed("u@test.com") is False
        assert mem.upsert_shared_jobs([{"job_id": "j1", "ats": "gh", "company": "A", "title": "T"}]) == 0
        assert mem.get_user_subscription("u@test.com")["plan"] == "free"

    # Platform zero-PII aggregate stats
    fake_session.get.return_value = MagicMock(status_code=200, headers={"Content-Range": "0-0/16"})
    with patch("jobhunt.memory._get_session", return_value=fake_session):
        stats = mem.get_platform_stats()
        assert stats["user_profiles"] == 16
        assert stats["jobs"] == 16


def test_email_auto_fallback_to_smtp_on_resend_error(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EMAIL_PROVIDER", "auto")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("SMTP_PASS", "real-app-pass")
    with (
        patch("jobhunt.email_providers._send_via_resend", return_value=(False, "Resend HTTP 403")),
        patch("jobhunt.email_providers.mailer.send") as m_smtp,
    ):
        ok, used = email_providers.send_email("Subj", "<p>Hi</p>", "u@test.com")
        assert ok is True and used == "smtp"
        assert m_smtp.called

