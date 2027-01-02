"""Tests for dynamic .env bootstrap toolkit, caching headers, catalog TTL cache, and deploy config."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from jobhunt import bootstrap, catalog, cli_args
from jobhunt.web import create_app

ROOT = Path(__file__).resolve().parent.parent


def test_parse_env_file_and_placeholders(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment line\n"
        "GEMINI_API_KEY='real-key-123'\n"
        'SMTP_USER="ops@example.org" # inline comment\n'
        "BAD-KEY=ignored\n"
        "PLACEHOLDER_KEY=your-secret-here\n",
        encoding="utf-8",
    )
    parsed = bootstrap.parse_env_file(env_file)
    assert parsed["GEMINI_API_KEY"] == "real-key-123"
    assert parsed["SMTP_USER"] == "ops@example.org"
    assert "BAD-KEY" not in parsed
    assert bootstrap.is_placeholder_value(parsed["PLACEHOLDER_KEY"]) is True
    assert bootstrap.is_placeholder_value(parsed["GEMINI_API_KEY"]) is False
    assert bootstrap.is_placeholder_value("") is True


def test_resolve_supabase_project_ref():
    assert (
        bootstrap.resolve_supabase_project_ref({"SUPABASE_PROJECT_REF": "dnbewtbkdrxbtbgirzdt"})
        == "dnbewtbkdrxbtbgirzdt"
    )
    assert (
        bootstrap.resolve_supabase_project_ref({"SUPABASE_URL": "https://dnbewtbkdrxbtbgirzdt.supabase.co"})
        == "dnbewtbkdrxbtbgirzdt"
    )
    assert bootstrap.resolve_supabase_project_ref({"SUPABASE_URL": "https://your-project-id.supabase.co"}) == ""


def test_rewrite_repo_metadata_dry_run_and_apply(tmp_path: Path):
    (tmp_path / ".github" / "ISSUE_TEMPLATE").mkdir(parents=True)
    co = tmp_path / ".github" / "CODEOWNERS"
    ic = tmp_path / ".github" / "ISSUE_TEMPLATE" / "config.yml"
    py = tmp_path / "pyproject.toml"

    co.write_text("* @old-owner\n", encoding="utf-8")
    ic.write_text("url: https://github.com/old-owner/old-repo/blob/main/SECURITY.md\n", encoding="utf-8")
    py.write_text(
        '[project.urls]\nHomepage = "https://github.com/old-owner/old-repo"\n'
        'Repository = "https://github.com/old-owner/old-repo"\n',
        encoding="utf-8",
    )

    env = {"GITHUB_REPOSITORY": "acme-org/job-radar", "CODEOWNERS_USERS": "alice, bob"}
    dry = bootstrap.rewrite_repo_metadata(env, tmp_path, dry_run=True)
    assert dry["status"] == "dry_run"
    assert len(dry["updated"]) == 3
    assert "@old-owner" in co.read_text(encoding="utf-8")

    real = bootstrap.rewrite_repo_metadata(env, tmp_path, dry_run=False)
    assert real["status"] == "ok"
    assert "* @alice @bob" in co.read_text(encoding="utf-8")
    assert "https://github.com/acme-org/job-radar/blob/main/SECURITY.md" in ic.read_text(encoding="utf-8")
    assert 'Homepage = "https://github.com/acme-org/job-radar"' in py.read_text(encoding="utf-8")

    # Without CODEOWNERS_USERS on the same repo owner, existing co-owners are preserved
    same_owner = bootstrap.rewrite_repo_metadata({"GITHUB_REPOSITORY": "alice/job-radar"}, tmp_path, dry_run=True)
    assert ".github/CODEOWNERS" not in same_owner["updated"]


def test_sync_github_secrets_and_vercel_env_never_leak_values():
    env = {
        "GITHUB_REPOSITORY": "acme-org/job-radar",
        "GEMINI_API_KEY": "super-secret-value-xyz",
        "RESEND_API_KEY": "re_your_resend_api_key",  # placeholder -> skipped
        "SMTP_USER": "ops@acme.org",
    }
    fake_runner = MagicMock(return_value=MagicMock(returncode=0))
    with patch("jobhunt.bootstrap.shutil.which", return_value="/usr/bin/gh"):
        res = bootstrap.sync_github_secrets(env, dry_run=False, runner=fake_runner)
    assert res["status"] == "ok"
    assert "GEMINI_API_KEY" in res["synced"]
    assert "RESEND_API_KEY" in res["skipped"]
    assert "super-secret-value-xyz" not in str(res)
    # Secret passed via stdin, never in argv
    for call in fake_runner.call_args_list:
        assert "super-secret-value-xyz" not in " ".join(call.args[0])

    fake_v = MagicMock(return_value=MagicMock(returncode=0))
    with patch("jobhunt.bootstrap.shutil.which", return_value="/usr/bin/vercel"):
        vres = bootstrap.sync_vercel_env(env, target="production", dry_run=False, runner=fake_v)
    assert vres["status"] == "ok"
    assert "GEMINI_API_KEY" in vres["synced"]
    assert "super-secret-value-xyz" not in str(vres)

    bad = bootstrap.sync_vercel_env(env, target="invalid", dry_run=True)
    assert bad["status"] == "failed"


def test_apply_supabase_schema_management_api_and_psql(tmp_path: Path):
    schema = tmp_path / "schema.sql"
    schema.write_text("SELECT 1;", encoding="utf-8")

    # Management API path
    fake_post = MagicMock(return_value=MagicMock(status_code=201))
    res = bootstrap.apply_supabase_schema(
        {"SUPABASE_ACCESS_TOKEN": "sbp_real_token_123", "SUPABASE_URL": "https://dnbewtbkdrxbtbgirzdt.supabase.co"},
        schema,
        http_post=fake_post,
    )
    assert res["status"] == "ok" and res["method"] == "management_api"

    # psql path
    fake_run = MagicMock(return_value=MagicMock(returncode=0))
    with patch("jobhunt.bootstrap.shutil.which", return_value="/usr/bin/psql"):
        res2 = bootstrap.apply_supabase_schema(
            {"SUPABASE_DB_URL": "postgresql://postgres:pw@db.real.supabase.co:5432/postgres"},
            schema,
            runner=fake_run,
        )
    assert res2["status"] == "ok" and res2["method"] == "psql"

    # Skipped when unset
    res3 = bootstrap.apply_supabase_schema({}, schema)
    assert res3["status"] == "skipped"


def test_verify_deployment_checks_health_catalog_and_secret_names():
    def fake_get(url: str, timeout: int = 10):
        if "health" in url:
            return MagicMock(status_code=200, json=lambda: {"status": "healthy"})
        return MagicMock(status_code=200, json=lambda: {"source": "supabase", "jobs": [{"job_id": "1"}]})

    fake_run = MagicMock(return_value=MagicMock(returncode=0, stdout="GEMINI_API_KEY\t2027-01-01\nSMTP_USER\t2027-01-01\n"))
    with patch("jobhunt.bootstrap.shutil.which", return_value="/usr/bin/gh"):
        res = bootstrap.verify_deployment(
            {"APP_BASE_URL": "https://app.acme.org", "GITHUB_REPOSITORY": "acme-org/job-radar"},
            runner=fake_run,
            http_get=fake_get,
        )
    assert res["checks"]["health_ok"] is True
    assert res["checks"]["catalog_ok"] is True
    assert res["checks"]["github_secret_count"] == 2


def test_bootstrap_cli_parser_and_daily_yml_secrets():
    parser = cli_args.build_parser()
    args = parser.parse_args(["bootstrap", "--all", "--dry-run", "--target", "preview"])
    assert args.command == "bootstrap" and args.all is True and args.dry_run is True and args.target == "preview"

    daily_text = (ROOT / ".github" / "workflows" / "daily.yml").read_text(encoding="utf-8")
    parsed = yaml.safe_load(daily_text)
    assert isinstance(parsed, dict)
    for key in (
        "UPSTASH_REDIS_URL",
        "QSTASH_TOKEN",
        "QSTASH_CURRENT_SIGNING_KEY",
        "GH_DISPATCH_TOKEN",
        "GITHUB_REPOSITORY",
        "MAX_JOBS_TO_SCREEN",
        "MAX_PER_DIGEST",
    ):
        assert f"{key}:" in daily_text, f"Missing {key} pass-through in daily.yml"

    vercelignore = (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines()
    for excluded in ("docs", "tests", "uv.lock", ".env", "supabase"):
        assert excluded in vercelignore


def test_static_immutable_caching_and_dynamic_health_model(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SCREEN_MODEL", "gemini-2.5-flash-lite")
    app = create_app()
    client = app.test_client()

    hashed = client.get("/static/css/style.css?v=2.4.0&h=12345")
    assert hashed.status_code == 200
    assert "immutable" in hashed.headers.get("Cache-Control", "")
    assert "max-age=31536000" in hashed.headers.get("Cache-Control", "")

    plain = client.get("/static/css/style.css")
    assert plain.status_code == 200
    assert "immutable" not in plain.headers.get("Cache-Control", "")

    health = client.get("/api/health").get_json()
    assert health["llm_default_model"] == "gemini-2.5-flash-lite"


def test_catalog_supabase_ttl_cache_hits_and_clears(monkeypatch: pytest.MonkeyPatch):
    catalog.clear_catalog_cache()
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "svc")

    fake_rows = [{"job_id": "1", "title": "Engineer"}]
    with patch("jobhunt.memory.SupabaseMemory.get_public_catalog_jobs", return_value=fake_rows) as mock_get:
        first = catalog._load_supabase_catalog_jobs(limit=300)
        second = catalog._load_supabase_catalog_jobs(limit=300)
        assert first == fake_rows and second == fake_rows
        assert mock_get.call_count == 1
        catalog.clear_catalog_cache()
        catalog._load_supabase_catalog_jobs(limit=300)
        assert mock_get.call_count == 2
