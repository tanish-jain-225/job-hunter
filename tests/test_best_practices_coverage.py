"""Targeted unit tests covering edge cases, fallbacks, and error handlers across all modules."""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import requests

from app import app, _get_store_version, _get_project_root, _get_user_pipeline_state
from jobhunt import auth, cli, memory


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    app.config["TESTING"] = True
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.setattr("jobhunt.store.get_writable_path", lambda p: tmp_path / Path(p).name)
    with app.test_client() as client:
        yield client


# ==============================================================================
# 1. app.py Edge Cases & Error Boundaries
# ==============================================================================


def test_app_get_project_root_import_error():
    with patch("builtins.__import__", side_effect=ImportError("No module named jobhunt")):
        root = _get_project_root()
        assert isinstance(root, Path)


def test_app_store_version_exception():
    mock_store = MagicMock()
    mock_store.data = None
    version = _get_store_version(mock_store)
    assert isinstance(version, str)


def test_app_user_pipeline_state_retrieval():
    st1 = _get_user_pipeline_state("user_test_state@example.com")
    assert st1["running"] is False
    assert st1["step"] == "idle"


def test_app_api_profile_post_without_email(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: (None, None))
    resp = client.post("/api/profile", json={"name": "No Email User"})
    assert resp.status_code == 400
    assert "Authenticated user email required" in resp.json["message"]


def test_app_api_profile_post_skills_extraction_from_resume_text(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("candidate_extract@example.com", "fake-token"))
    resp = client.post(
        "/api/profile",
        json={
            "name": "Alex",
            "resume_text": "Experienced building applications with Python, PostgreSQL, Docker, and REST APIs at scale.",
            "skills": [],
        },
    )
    assert resp.status_code == 200
    data = resp.json
    assert "Python" in data["profile"]["skills"]
    assert "PostgreSQL" in data["profile"]["skills"]


def test_app_api_history_endpoint(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("history_user@example.com", "token123"))
    monkeypatch.setattr("jobhunt.memory.SupabaseMemory.is_configured", True)
    monkeypatch.setattr(
        "jobhunt.memory.SupabaseMemory.get_pipeline_history",
        lambda self, email, limit=15, token=None: [{"id": 1, "jobs_scanned": 10, "status": "completed"}],
    )
    resp = client.get("/api/history")
    assert resp.status_code == 200
    assert len(resp.json["history"]) == 1


def test_app_api_jobs_stage_missing_and_not_found(client):
    # Missing job_id
    r1 = client.post("/api/jobs/stage", json={"job_id": "", "stage": "applied"})
    assert r1.status_code == 400

    # Job not found
    r2 = client.post("/api/jobs/stage", json={"job_id": "nonexistent:job:123", "stage": "interviewing"})
    assert r2.status_code == 404


def test_app_api_jobs_notes_missing_and_not_found(client):
    # Missing job_id
    r1 = client.post("/api/jobs/notes", json={"job_id": "", "notes": "notes here"})
    assert r1.status_code == 400

    # Job not found
    r2 = client.post("/api/jobs/notes", json={"job_id": "nonexistent:job:999", "notes": "notes here"})
    assert r2.status_code == 404


def test_app_api_email_test_missing_target_and_smtp(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: (None, None))
    monkeypatch.setenv("MAIL_TO", "")
    monkeypatch.setenv("SMTP_USER", "")
    monkeypatch.setattr("jobhunt.cli._load_profile", lambda *a, **kw: {})
    monkeypatch.setattr("jobhunt.memory.SupabaseMemory.get_user_profile", lambda *a, **kw: None)
    r1 = client.post("/api/email/test")
    assert r1.status_code == 400
    assert "No destination email address found" in r1.json["message"]

    # Target email provided but no email delivery provider configured
    monkeypatch.setattr("app._get_current_user_context", lambda: ("target@example.com", None))
    monkeypatch.setenv("EMAIL_PROVIDER", "auto")
    monkeypatch.setenv("RESEND_API_KEY", "")
    monkeypatch.setenv("BREVO_API_KEY", "")
    monkeypatch.setenv("SMTP_PASS", "")
    r2 = client.post("/api/email/test")
    assert r2.status_code == 400
    assert "No email delivery provider" in r2.json["message"]


def test_app_api_email_test_delivery_exception(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("target@example.com", None))
    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_PASS", "valid-app-password")
    monkeypatch.setattr("jobhunt.mailer.send", MagicMock(side_effect=Exception("Connection refused by SMTP server")))
    r = client.post("/api/email/test")
    assert r.status_code == 500
    assert "SMTP delivery failed" in r.json["message"]


def test_app_api_run_profile_stub_guard(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("stub_user@example.com", "token"))
    monkeypatch.setattr("jobhunt.memory.SupabaseMemory.is_configured", property(lambda self: True))
    monkeypatch.setattr(
        "jobhunt.memory.SupabaseMemory.get_user_profile",
        lambda *a, **kw: {"onboarding_completed": False, "name": "", "skills": [], "target_keywords": []},
    )
    r = client.post("/api/run", json={"mock": True})
    assert r.status_code == 400
    assert "complete your candidate profile" in r.json["message"]


def test_app_api_run_pipeline_exception_handling(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("user_err@example.com", "token"))
    monkeypatch.setattr("jobhunt.memory.SupabaseMemory.is_configured", property(lambda self: True))
    monkeypatch.setattr(
        "jobhunt.memory.SupabaseMemory.get_user_profile",
        lambda *a, **kw: {
            "onboarding_completed": True,
            "name": "Tester",
            "title": "Engineer",
            "skills": ["Python"],
            "target_keywords": ["Engineer"],
            "education": "BS",
            "experience_years": 3,
            "exclude_keywords": ["Manager"],
        },
    )
    monkeypatch.setattr("jobhunt.cli.run_pipeline", MagicMock(side_effect=RuntimeError("Fatal pipeline explosion")))
    r = client.post("/api/run", json={"mock": True})
    assert r.status_code == 500
    assert "Pipeline failed" in r.json["message"]


def test_app_api_add_with_ai_scoring(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("user_add@example.com", "token"))
    monkeypatch.setattr("jobhunt.memory.SupabaseMemory.is_configured", property(lambda self: False))
    monkeypatch.setattr("jobhunt.llm.resolve", lambda stage: (MagicMock(name="prov"), "model-test"))

    def mock_screen(jobs, prof, **kwargs):
        for j in jobs:
            j.score = 8.8
            j.reason = "AI fit match"

    def mock_draft(jobs, prof, **kwargs):
        for j in jobs:
            j.draft = {"fit_summary": "Great fit summary"}

    monkeypatch.setattr("jobhunt.llm.screen", mock_screen)
    monkeypatch.setattr("jobhunt.llm.draft", mock_draft)

    r = client.post(
        "/api/jobs/add",
        json={
            "title": "Staff Infrastructure Engineer",
            "company": "Cloudflare",
            "location": "Remote",
            "description": "Distributed systems, edge computing, Go, and Linux systems engineering.",
            "run_ai": True,
        },
    )
    assert r.status_code == 200
    assert r.json["job"]["score"] == 8.8
    assert r.json["job"]["draft"]["fit_summary"] == "Great fit summary"


def test_app_api_resume_upload_pdf_multipart_and_smart_fallback(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("resume_user@example.com", "token"))
    monkeypatch.setattr("jobhunt.memory.SupabaseMemory.is_configured", property(lambda self: True))
    monkeypatch.setattr("jobhunt.memory.SupabaseMemory.upsert_user_profile", lambda *a, **kw: True)

    # Simulate LLM raising error to trigger smart local parsing
    monkeypatch.setattr("jobhunt.llm.resolve", MagicMock(side_effect=Exception("Quota exceeded")))

    fake_pdf_content = (
        b"%PDF-1.4 ... Fake PDF header ... Candidate Resume: Jane Doe. Python, SQL, REST APIs, Docker, PostgreSQL."
    )
    data = {"file": (io.BytesIO(fake_pdf_content), "jane_resume.pdf")}
    r = client.post("/api/resume/upload", data=data, content_type="multipart/form-data")
    assert r.status_code == 200
    assert r.json["profile"]["resume_filename"] == "jane_resume.pdf"
    assert "Python" in r.json["profile"]["skills"]


def test_app_api_resume_upload_unauthenticated(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: (None, None))
    r = client.post("/api/resume/upload", json={"resume_text": "hello"})
    assert r.status_code == 401


# ==============================================================================
# 2. jobhunt/memory.py String Normalization & Error Resilience
# ==============================================================================


def test_memory_upsert_string_skills_and_targets(monkeypatch: pytest.MonkeyPatch):
    mem = memory.SupabaseMemory()
    mem.url = "https://example.supabase.co"
    mem.anon_key = "anon-key-123"

    mock_resp = MagicMock()
    mock_resp.status_code = 201
    monkeypatch.setattr(requests, "post", lambda *a, **kw: mock_resp)

    success = mem.upsert_user_profile(
        "user_str@example.com",
        {
            "name": "String Skills User",
            "skills": "Python, Go, Docker , Kubernetes",
            "target_keywords": "Backend Engineer, Systems Engineer",
            "exclude_keywords": "Manager, Director",
            "experience_years": "5",
        },
    )
    assert success is True


def test_memory_network_error_resilience(monkeypatch: pytest.MonkeyPatch):
    mem = memory.SupabaseMemory()
    mem.url = "https://example.supabase.co"
    mem.anon_key = "anon-key-123"

    def mock_get_error(*a, **kw):
        raise requests.RequestException("Timeout reaching Supabase")

    monkeypatch.setattr(requests, "get", mock_get_error)
    assert mem.get_user_profile("err_user@example.com") is None
    assert mem.load_user_jobs("err_user@example.com") == {}
    assert mem.get_pipeline_history("err_user@example.com") == []

    def mock_post_error(*a, **kw):
        raise requests.RequestException("Write timeout")

    monkeypatch.setattr(requests, "post", mock_post_error)
    assert mem.upsert_user_profile("err_user@example.com", {"name": "Test"}) is False
    assert mem.save_user_job("err_user@example.com", {"job_id": "ats:1"}) is False
    assert mem.bulk_upsert_user_jobs("err_user@example.com", [{"job_id": "ats:1"}]) == 0
    assert mem.record_pipeline_run("err_user@example.com", {}) is False


# ==============================================================================
# 3. jobhunt/cli.py CLI multi-run & Resolve Relative
# ==============================================================================


def test_cli_cmd_multi_run(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("jobhunt.multi.run_multi_user_pipeline", lambda **kw: {"status": "success"})
    args = MagicMock()
    args.config = None
    args.mock = True
    args.scorer = "keyword"
    args.send = False
    exit_code = cli.cmd_multi_run(args)
    assert exit_code == 0


def test_cli_resolve_relative_vercel(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VERCEL", "1")
    p = cli._resolve_relative("config.example.yaml")
    assert isinstance(p, Path)


# ==============================================================================
# 4. jobhunt/auth.py Caching & Expiry
# ==============================================================================


def test_auth_token_cache_expiration():
    auth.clear_token_cache()
    token = "test_token_cache_123"
    token_hash = auth.hashlib.sha256(token.encode("utf-8")).hexdigest()

    # Place an expired token in cache
    auth._TOKEN_CACHE[token_hash] = ({"id": "cached_user", "email": "cached@example.com"}, auth.time.time() - 10)

    # verify_token should evict expired entry
    _ = auth.verify_token(token)
    assert token_hash not in auth._TOKEN_CACHE


# ==============================================================================
# 5. Real-Time Store Versioning & Stage/Notes Reactivity
# ==============================================================================


def test_store_version_reacts_to_stage_and_notes():
    mock_store = MagicMock()
    mock_store.data = {
        "greenhouse:stripe:101": {
            "applied": True,
            "application_stage": "applied",
            "score": 8.5,
            "notes": "",
            "first_seen": "2026-08-20T10:00:00",
        }
    }
    v1 = _get_store_version(mock_store)

    # 1. Moving to Interviewing stage must produce a distinct version hash
    mock_store.data["greenhouse:stripe:101"]["application_stage"] = "interviewing"
    v2 = _get_store_version(mock_store)
    assert v1 != v2

    # 2. Adding notes must produce a distinct version hash
    mock_store.data["greenhouse:stripe:101"]["notes"] = "Phone screen completed"
    v3 = _get_store_version(mock_store)
    assert v2 != v3
    assert v1 != v3


def test_api_jobs_notes_returns_version_and_stats(client, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("app._get_current_user_context", lambda: ("notes_user@example.com", "token123"))
    monkeypatch.setattr("jobhunt.store.Store.update_notes", lambda self, jid, n: True)
    resp = client.post("/api/jobs/notes", json={"job_id": "greenhouse:stripe:101", "notes": "Top fit"})
    assert resp.status_code == 200
    data = resp.json
    assert data["status"] == "success"
    assert "version" in data
    assert "stats" in data
    assert data["notes"] == "Top fit"


# ==============================================================================
# 6. Critical Coverage Boosters (Views, Clean, State, Prefilter, CLI)
# ==============================================================================


def test_views_serve_favicon_fallback_and_auth_misconfigured(client, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    # 1. Favicon fallback when favicon.ico is absent
    fake_root = tmp_path / "fake_root"
    (fake_root / "static" / "assets").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("jobhunt.web.routes.views.ROOT", fake_root)
    # Neither favicon nor logo
    resp = client.get("/favicon.ico")
    assert resp.status_code == 204

    # With logo only
    logo_file = fake_root / "static" / "assets" / "logo.png"
    logo_file.write_bytes(b"\x89PNG\r\n\x1a\n")
    resp_logo = client.get("/favicon.ico")
    assert resp_logo.status_code == 200

    # 2. API Auth Config misconfiguration on Vercel
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_ANON_KEY", raising=False)
    resp_cfg = client.get("/api/auth/config")
    assert resp_cfg.status_code == 503
    assert resp_cfg.json["code"] == "AUTH_BACKEND_MISCONFIGURED"


def test_clean_workspace_scratch_dir(tmp_path: Path):
    from jobhunt.clean import find_cleanable_files
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()
    scratch_file = scratch_dir / "transient_file.txt"
    scratch_file.write_text("temporary")
    cleanables = find_cleanable_files(tmp_path)
    assert scratch_file in cleanables


def test_state_profile_path_read_and_circular_log_buffer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import json
    from jobhunt.web.state import (
        get_user_profile,
        publish_user_pipeline_log,
        get_user_pipeline_logs,
        clear_user_pipeline_logs,
        _MAX_LOGS_PER_USER,
    )
    # 1. Profile file read fallback in get_user_profile
    fake_profile = tmp_path / "profile.json"
    fake_profile.write_text(json.dumps({"name": "File Profile User", "target_roles": ["SDE"]}), encoding="utf-8")
    cfg = {"profile_file": str(fake_profile)}
    monkeypatch.setattr("jobhunt.store.get_user_profile_path", lambda pf, email: fake_profile)
    p = get_user_profile(cfg, email="test_file_user@example.com", token=None)
    assert p.get("name") == "File Profile User"

    # Corrupt profile file handling
    fake_profile.write_text("{corrupt-json", encoding="utf-8")
    p_bad = get_user_profile(cfg, email="test_bad_user@example.com", token=None)
    assert p_bad == {}

    # 2. Circular log buffer max limit
    user_email = "circular_logger@example.com"
    clear_user_pipeline_logs(user_email)
    for i in range(_MAX_LOGS_PER_USER + 15):
        publish_user_pipeline_log(user_email, f"Log message {i}")
    logs = get_user_pipeline_logs(user_email)
    assert len(logs) == _MAX_LOGS_PER_USER
    assert logs[-1] == f"Log message {_MAX_LOGS_PER_USER + 14}"
    clear_user_pipeline_logs(user_email)
    assert len(get_user_pipeline_logs(user_email)) == 0


def test_prefilter_all_india_dict_and_location_heuristics():
    from jobhunt.fetch import Job
    from jobhunt.prefilter import prefilter, _detect_job_type

    # Job type heuristics
    contract_types = _detect_job_type(Job(job_id="c1", ats="lever", company="C", title="Contract React Developer", location="Remote", url="#", description=""))
    assert "contract" in contract_types
    parttime_types = _detect_job_type(Job(job_id="p1", ats="lever", company="P", title="Part-time Technical Writer", location="Remote", url="#", description=""))
    assert "parttime" in parttime_types

    # Prefilter with dict location preferences: all_india vs specific
    cfg_all_india = {
        "location_preference": {"type": "all_india"},
        "include_titles": ["Engineer"],
        "allow_remote": True,
    }
    jobs = [
        Job(job_id="1", ats="lever", company="A", title="Backend Engineer", location="Bengaluru, Karnataka, India", url="#", description=""),
        Job(job_id="2", ats="lever", company="B", title="Software Engineer", location="London, UK", url="#", description=""),
        Job(job_id="3", ats="lever", company="C", title="Frontend Engineer", location="Anywhere (100% Remote)", url="#", description=""),
        Job(job_id="4", ats="lever", company="D", title="Staff Engineer", location="US Only - Must reside in USA", url="#", description=""),
    ]
    survived = prefilter(jobs, cfg_all_india)
    survived_ids = [j.job_id for j in survived]
    assert "1" in survived_ids
    assert "2" not in survived_ids
    assert "3" in survived_ids
    assert "4" not in survived_ids

    # Location preference with specific location list dict
    cfg_specific = {
        "location_preference": {"type": "specific", "locations": ["pune"]},
        "include_titles": ["Engineer"],
        "allow_remote": False,
    }
    pune_job = Job(job_id="5", ats="lever", company="E", title="QA Engineer", location="Pune, India", url="#", description="")
    survived_spec = prefilter([pune_job], cfg_specific)
    assert len(survived_spec) == 1


def test_cli_run_supabase_sync_success_and_empty_branches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import argparse
    from jobhunt.fetch import Job

    mock_mem = MagicMock()
    mock_mem.is_configured = True
    monkeypatch.setattr("jobhunt.cli.SupabaseMemory", lambda token=None: mock_mem)
    monkeypatch.setattr("jobhunt.cli.fetch_all", lambda *a, **k: [
        Job(job_id="g:1", ats="greenhouse", company="Stripe", title="SDE II", location="Remote", url="#", description="Go")
    ])
    monkeypatch.setattr("jobhunt.cli._build_and_send_digest", lambda *a, **k: ("Subject", "<html>Digest</html>"))

    # Case 1: not jobs (empty new jobs)
    monkeypatch.setattr("jobhunt.cli.prefilter", lambda jobs, cfg: [])
    args_empty = argparse.Namespace(
        companies=str(tmp_path / "companies.yaml"),
        profile=str(tmp_path / "profile.json"),
        send=False,
        dry_run=True,
        scorer="keyword",
        user_email="sync_empty@example.com",
        token="tok123",
        to_email=None,
    )
    (tmp_path / "companies.yaml").write_text("companies: []", encoding="utf-8")
    ret_empty = cli.run_pipeline(
        args=args_empty,
        user_email="sync_empty@example.com",
        token="tok123",
        mock=True,
    )
    assert ret_empty == 0
    assert mock_mem.update_user_profile_json.called
    assert mock_mem.record_pipeline_run.called

    # Case 2: successful job run with shortlist
    mock_mem.reset_mock()
    monkeypatch.setattr("jobhunt.cli.prefilter", lambda jobs, cfg: jobs)
    monkeypatch.setattr("jobhunt.cli._screen_jobs", lambda jobs, profile, args, cfg: None)
    monkeypatch.setattr("jobhunt.cli._select_shortlist", lambda jobs, cfg, profile=None: (jobs, jobs))
    monkeypatch.setattr("jobhunt.cli._draft_kits", lambda *a, **k: None)

    ret_success = cli.run_pipeline(
        args=args_empty,
        user_email="sync_empty@example.com",
        token="tok123",
        mock=True,
    )
    assert ret_success == 0
    assert mock_mem.update_user_profile_json.called
    assert mock_mem.record_pipeline_run.called

