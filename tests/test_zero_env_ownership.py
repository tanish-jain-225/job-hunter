"""Tests guaranteeing zero-.env local operation and 100% env-driven ownership transfer."""

from __future__ import annotations

import pytest

from jobhunt import __version__, branding, catalog, digest, preflight, runs
from jobhunt.web import create_app


_OWNERSHIP_AND_SECRET_KEYS = (
    "APP_NAME",
    "APP_BASE_URL",
    "VERCEL",
    "VERCEL_URL",
    "VERCEL_PROJECT_PRODUCTION_URL",
    "VERCEL_GIT_REPO_OWNER",
    "VERCEL_GIT_REPO_SLUG",
    "GITHUB_REPOSITORY",
    "SUPPORT_EMAIL",
    "CONTACT_URL",
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_JWT_SECRET",
    "AUTH_REQUIRED",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "ANTHROPIC_API_KEY",
    "SMTP_USER",
    "SMTP_PASS",
    "RESEND_API_KEY",
    "BREVO_API_KEY",
    "UPSTASH_REDIS_URL",
    "QSTASH_TOKEN",
    "SENTRY_DSN",
    "POSTHOG_API_KEY",
    "BILLING_ENABLED",
)


def _clear_all_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in _OWNERSHIP_AND_SECRET_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_zero_env_local_boot_has_no_hardcoded_owner(monkeypatch: pytest.MonkeyPatch):
    _clear_all_env(monkeypatch)
    app = create_app()
    app.config["TESTING"] = True

    with app.test_client() as client:
        for path in ("/", "/privacy", "/terms", "/data-deletion"):
            resp = client.get(path)
            assert resp.status_code == 200
            html = resp.get_data(as_text=True).lower()
            assert "tanish-jain-225" not in html
            assert "tanishjain020205" not in html
            assert "job-hunter-web-board" not in html

        health = client.get("/api/health").get_json()
        assert health["status"] == "healthy"
        assert health["mode"] == "local-zero-env"
        assert health["version"] == __version__
        assert health["auth_required"] is False
        assert health["app_base_url"] == ""
        assert health["github_repo"] == ""

        assert client.get("/api/catalog/preview").status_code == 200
        assert client.get("/api/billing/status").status_code == 200
        assert client.post("/api/runs", json={"mode": "daily"}).status_code == 202
        assert client.post("/api/jobs/feedback", json={"job_id": "j1", "verdict": "up"}).status_code == 200


def test_env_only_ownership_transfer_rebrands_entire_app(monkeypatch: pytest.MonkeyPatch):
    _clear_all_env(monkeypatch)
    monkeypatch.setenv("APP_NAME", "Acme Careers Radar")
    monkeypatch.setenv("APP_BASE_URL", "https://careers.acme.example/")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme-org/careers-radar")
    monkeypatch.setenv("SUPPORT_EMAIL", "privacy@acme.example")

    assert branding.get_app_name() == "Acme Careers Radar"
    assert branding.get_app_base_url() == "https://careers.acme.example"
    assert branding.get_app_host() == "careers.acme.example"
    assert branding.get_github_repo() == "acme-org/careers-radar"
    assert branding.get_github_repo_url() == "https://github.com/acme-org/careers-radar"
    assert branding.get_contact_url() == "mailto:privacy@acme.example"
    assert "acme-org/careers-radar" in branding.user_agent("RadarCheck")

    _, html_doc = digest.build([], 5, 0, {"tracked": 5})
    assert "https://careers.acme.example" in html_doc
    assert "Acme Careers Radar" in html_doc
    assert "job-hunter-web-board" not in html_doc

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        index_resp = client.get("/")
        assert index_resp.status_code == 200
        index_html = index_resp.get_data(as_text=True)
        assert "Acme Careers Radar" in index_html
        assert "https://careers.acme.example" in index_html
        assert "https://github.com/acme-org/careers-radar" in index_html
        assert "https://careers.acme.example" in index_resp.headers["Content-Security-Policy"]

        priv_html = client.get("/privacy").get_data(as_text=True)
        assert "privacy@acme.example" in priv_html
        assert "Acme Careers Radar" in priv_html
        assert "tanish" not in priv_html.lower()


def test_vercel_system_env_auto_detection(monkeypatch: pytest.MonkeyPatch):
    _clear_all_env(monkeypatch)
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_PROJECT_PRODUCTION_URL", "radar.forked.vercel.app")
    monkeypatch.setenv("VERCEL_GIT_REPO_OWNER", "fork-user")
    monkeypatch.setenv("VERCEL_GIT_REPO_SLUG", "my-radar")

    assert branding.get_app_base_url() == "https://radar.forked.vercel.app"
    assert branding.get_github_repo() == "fork-user/my-radar"
    assert branding.get_contact_url() == "https://github.com/fork-user/my-radar/security"

    # Production without Supabase keys MUST still fail closed (503)
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-production-secret-key-with-32-plus-bytes")
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        resp = client.get("/api/health")
        assert resp.status_code == 503
        assert resp.get_json()["status"] == "misconfigured"


def test_runs_github_dispatch_requires_repo_and_preflight_zero_env(monkeypatch: pytest.MonkeyPatch):
    _clear_all_env(monkeypatch)
    monkeypatch.setenv("GH_DISPATCH_TOKEN", "fake_pat")
    ok, msg = runs._dispatch_github_actions({"user_email": "u@test.com", "run_id": "run_1"})
    assert ok is False
    assert "GITHUB_REPOSITORY" in msg

    monkeypatch.delenv("GH_DISPATCH_TOKEN", raising=False)
    res = preflight.run_preflight_checks()
    assert res["all_ok"] is True
    assert catalog.is_safe_public_url("javascript:alert(1)")[0] is False


def test_admin_emails_role_isolation(monkeypatch: pytest.MonkeyPatch):
    from jobhunt import auth

    _clear_all_env(monkeypatch)
    monkeypatch.setenv("ADMIN_EMAILS", "admin.ops@example.com")
    assert auth.is_admin_email("admin.ops@example.com") is True
    assert auth.is_admin_email("ADMIN.OPS@EXAMPLE.COM") is True
    assert auth.is_admin_email("regular.user@example.com") is False
    assert auth.is_admin_email("") is False

    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        # Regular user (developer@local) gets 403
        assert client.get("/api/admin/overview").status_code == 403

    # Admin email gets 200 with zero-PII overview payload
    monkeypatch.setenv("ADMIN_EMAILS", "developer@local")
    with app.test_client() as client:
        resp = client.get("/api/admin/overview")
        assert resp.status_code == 200
        body = resp.get_json()
        assert body["admin_email"] == "developer@local"
        assert body["admin_count"] == 1
        assert body["analytics_backend"] == "none"
        # Local zero-.env mode MUST NOT inject Vercel Analytics script tags
        assert "/_vercel/insights/script.js" not in client.get("/").get_data(as_text=True)

    # Vercel production injects built-in free Vercel Analytics scripts
    monkeypatch.setenv("VERCEL", "1")
    with app.test_client() as client:
        html = client.get("/").get_data(as_text=True)
        assert "/_vercel/insights/script.js" in html
        assert "/_vercel/speed-insights/script.js" in html

