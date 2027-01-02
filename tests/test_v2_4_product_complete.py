"""Comprehensive tests for v2.4.0 persistent runs, entitlements, repo standards, and weak-module coverage."""

from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from jobhunt import catalog, docx_parser, email_providers, observability, runs
from jobhunt.memory import SupabaseMemory
from jobhunt.web import create_app


def _make_docx(xml_text: str, extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml_text.encode("utf-8"))
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_repo_company_standards_files_exist():
    root = Path(__file__).resolve().parent.parent
    required = [
        ".dockerignore",
        ".pre-commit-config.yaml",
        ".github/ISSUE_TEMPLATE/config.yml",
        ".github/workflows/codeql.yml",
        ".github/workflows/release.yml",
        "CONTRIBUTING.md",
        "CODE_OF_CONDUCT.md",
        "supabase/README.md",
        "supabase/migrations/005_runs_idempotency_key.sql",
        "docs/OPERATIONS.md",
        "docs/adr/001-deterministic-prefilter-before-llm.md",
        "docs/adr/002-dual-safe-rls-and-env-branding.md",
        "docs/adr/003-free-tier-queue-and-email-failover.md",
    ]
    for rel in required:
        assert (root / rel).is_file(), f"Missing repo-standard file: {rel}"


def test_csp_allows_hibp_k_anonymity_range_check():
    app = create_app()
    resp = app.test_client().get("/")
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "https://api.pwnedpasswords.com" in csp


def test_runs_persistent_supabase_crud_and_idempotency(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")
    mem = SupabaseMemory()

    stored_row = {
        "run_id": "run_remote1",
        "user_email": "alice@example.com",
        "status": "queued",
        "queue_backend": "local",
        "idempotency_key": "idem-abc",
        "attempt_count": 0,
        "run_timestamp": "2027-01-02T00:00:00Z",
        "completed_at": None,
        "logs": "",
    }
    fake = MagicMock()
    fake.post.return_value = MagicMock(status_code=201)
    fake.get.return_value = MagicMock(status_code=200, json=lambda: [stored_row])

    with patch("jobhunt.memory._get_session", return_value=fake):
        assert mem.upsert_run_record({"run_id": "run_remote1", "user_email": "alice@example.com", "status": "queued"}) is True
        fetched = mem.get_run_record("run_remote1", user_email="alice@example.com")
        assert fetched is not None and fetched["run_id"] == "run_remote1"
        by_idem = mem.get_run_by_idempotency("alice@example.com", "idem-abc")
        assert by_idem is not None and by_idem["idempotency_key"] == "idem-abc"
        listed = mem.list_run_records("alice@example.com", limit=10)
        assert len(listed) == 1 and listed[0]["run_id"] == "run_remote1"

    # End-to-end runs.create_run returns remote idempotent record without creating duplicate
    with patch("jobhunt.runs._get_memory", return_value=mem), patch.object(mem, "get_run_by_idempotency", return_value=fetched):
        run, created = runs.create_run("alice@example.com", idempotency_key="idem-abc")
        assert created is False and run["run_id"] == "run_remote1"

    # Cross-user lookup returns None when Supabase scopes by user_email
    with patch("jobhunt.runs._get_memory", return_value=mem), patch.object(mem, "get_run_record", return_value=None):
        assert runs.get_run("run_remote1", user_email="other@example.com") is None


def test_billing_entitlement_enforcement_on_companies_add(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("BILLING_ENABLED", "true")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    app = create_app()
    client = app.test_client()

    existing_boards = [{"ats": "greenhouse", "slug": f"co{i}", "name": f"Co {i}"} for i in range(5)]
    with (
        patch("jobhunt.web.routes.jobs.get_current_user_context", return_value=("u@test.com", "tok")),
        patch("jobhunt.verify.check_single_board", return_value=("greenhouse", True, 200)),
        patch("jobhunt.memory.SupabaseMemory.get_user_profile", return_value={"custom_companies": existing_boards}),
        patch("jobhunt.memory.SupabaseMemory.get_user_subscription", return_value={"plan": "free"}),
    ):
        resp = client.post("/api/companies/add", json={"ats": "greenhouse", "slug": "newco", "name": "New Co"})
        assert resp.status_code == 402
        assert "max_custom_companies" in resp.get_json()["message"]

    # Unlocked when BILLING_ENABLED=false
    monkeypatch.setenv("BILLING_ENABLED", "false")
    with (
        patch("jobhunt.web.routes.jobs.get_current_user_context", return_value=("u@test.com", "tok")),
        patch("jobhunt.verify.check_single_board", return_value=("greenhouse", True, 200)),
        patch("jobhunt.memory.SupabaseMemory.get_user_profile", return_value={"custom_companies": existing_boards}),
        patch("jobhunt.memory.SupabaseMemory.upsert_user_profile", return_value=True),
    ):
        resp2 = client.post("/api/companies/add", json={"ats": "greenhouse", "slug": "newco", "name": "New Co"})
        assert resp2.status_code == 200


def test_catalog_edge_paths_and_verify_link_states():
    assert catalog.compute_days_open(None) is None
    assert catalog.compute_days_open("not-a-date") is None
    assert catalog.compute_days_open("2020-01-01T00:00:00Z") is not None
    assert catalog.compute_days_open(1577836800000) is not None  # ms epoch

    with patch("jobhunt.catalog.is_safe_public_url", return_value=(True, "ok")):
        with patch("jobhunt.catalog.requests.head", return_value=MagicMock(status_code=302)):
            r = catalog.verify_job_link("https://example.com/job")
            assert r["ok"] is True and r["status_code"] == 302
        with patch("jobhunt.catalog.requests.head", return_value=MagicMock(status_code=404)):
            r2 = catalog.verify_job_link("https://example.com/job")
            assert r2["ok"] is False and r2["status_code"] == 404
        with patch("jobhunt.catalog.requests.head", side_effect=requests.Timeout("slow")):
            r3 = catalog.verify_job_link("https://example.com/job")
            assert r3["ok"] is False and r3["status_code"] is None


def test_docx_parser_error_and_whitespace_paths():
    assert docx_parser.is_valid_docx_bytes(b"") is False
    assert docx_parser.is_valid_docx_bytes(b"not-a-zip") is False
    with pytest.raises(ValueError, match="empty"):
        docx_parser.extract_text_from_docx(b"")
    with pytest.raises(ValueError, match="5MB"):
        docx_parser.extract_text_from_docx(b"x" * (docx_parser.MAX_DOCX_BYTES + 1))
    with pytest.raises(ValueError, match="valid DOCX"):
        docx_parser.extract_text_from_docx(b"not-a-zip")
    with pytest.raises(ValueError, match="corrupted"):
        docx_parser.extract_text_from_docx(b"PK\x03\x04corrupt")

    # Missing document.xml
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("other.xml", b"<x/>")
    with pytest.raises(ValueError, match="missing word/document.xml"):
        docx_parser.extract_text_from_docx(buf.getvalue())

    # Broken XML
    with pytest.raises(ValueError, match="parse DOCX"):
        docx_parser.extract_text_from_docx(_make_docx("<w:document><unclosed>"))

    # Valid with tab + br + cr
    xml = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body><w:p><w:r><w:t>Hello</w:t><w:tab/><w:t>World</w:t><w:br/><w:t>Line2</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    out = docx_parser.extract_text_from_docx(_make_docx(xml))
    assert "Hello\tWorld\nLine2" in out


def test_observability_configure_logging_and_sentry(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    observability.configure_logging()
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert observability.init_sentry() is False

    fake_sentry = MagicMock()
    monkeypatch.setenv("SENTRY_DSN", "https://pub@sentry.io/1")
    observability._SENTRY_INITIALIZED = False
    with patch.dict(sys.modules, {"sentry_sdk": fake_sentry}):
        assert observability.init_sentry() is True
        assert fake_sentry.init.called
    observability._SENTRY_INITIALIZED = False


def test_email_providers_placeholder_and_corrupt_token(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SMTP_PASS", "your-gmail-app-password")
    assert email_providers._has_smtp_credentials() is False
    monkeypatch.setenv("EMAIL_PROVIDER", "resend")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    ok, msg = email_providers.send_email("Subj", "<p>Hi</p>", "u@test.com")
    assert ok is False and "RESEND_API_KEY" in msg
    assert email_providers.verify_action_token("invalid", "verify_email") is None


def test_account_delete_returns_502_on_remote_failure(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    app = create_app()
    client = app.test_client()
    with (
        patch("jobhunt.web.routes.account.get_current_user_context", return_value=("u@test.com", "tok")),
        patch("jobhunt.memory.SupabaseMemory.delete_user_data", return_value=False),
    ):
        resp = client.delete("/api/account", json={"confirm": "DELETE"})
        assert resp.status_code == 502
        assert resp.get_json()["remote_deleted"] is False


def test_catalog_preview_supabase_fallback_and_jobs_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")

    sample_rows = [
        {
            "job_id": "gh:acme:1",
            "company": "Acme",
            "ats": "greenhouse",
            "title": "Software Engineer",
            "location": "Remote",
            "url": "https://boards.greenhouse.io/acme/jobs/1",
            "posted_at": "2027-01-01T12:00:00+00:00",
            "is_active": True,
        }
    ]
    mem = SupabaseMemory()
    fake = MagicMock()
    fake.get.return_value = MagicMock(status_code=200, json=lambda: sample_rows)
    with patch("jobhunt.memory._get_session", return_value=fake):
        rows = mem.get_public_catalog_jobs(limit=25)
    assert len(rows) == 1
    assert rows[0]["job_id"] == "gh:acme:1"
    call_params = fake.get.call_args.kwargs["params"]
    assert call_params["is_active"] == "eq.true"
    assert "user_email" not in call_params["select"]

    with patch("jobhunt.catalog._load_supabase_catalog_jobs", return_value=sample_rows):
        preview = catalog.preview_catalog_matches(
            {"max_age_days": 365},
            limit=25,
            root_dir=tmp_path,
        )
    assert preview["source"] == "supabase"
    assert preview["jobs"] == preview["sample"]
    assert len(preview["jobs"]) == 1

    app = create_app()
    client = app.test_client()
    with patch("jobhunt.catalog._load_local_catalog_jobs", return_value=([], "")), patch(
        "jobhunt.catalog._load_supabase_catalog_jobs", return_value=sample_rows
    ):
        resp = client.get("/api/catalog/preview?limit=25&max_age_days=365")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["source"] == "supabase"
    assert len(body["jobs"]) == 1
    assert len(body["sample"]) == 1
