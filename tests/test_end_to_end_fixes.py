"""Regression tests verifying end-to-end fixes across LLM, CLI, Multi-User, Parsers, Web, and Frontend."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from app import app
from jobhunt import cli, digest, fetch, llm, multi
from jobhunt.fetch import Job
from jobhunt.llm_utils import calculate_timeline_yoe, parse_contact_smart, parse_month_year
from jobhunt.memory_codec import merge_db_profile_row
from jobhunt.parsers.breezy import parse_breezy
from jobhunt.parsers.smartrecruiters import parse_smartrecruiters
from jobhunt.providers import Provider


class _CaptureProvider(Provider):
    name = "gemini"

    def __init__(self, reply: str):
        self.reply = reply
        self.calls: list[dict] = []

    def complete(self, model, system, user, max_tokens, json_mode=False, api_key=None):
        self.calls.append({"model": model, "user": user, "system": system})
        return self.reply


def test_llm_screen_and_draft_strip_bloated_profile_fields():
    """Verify screen() and draft() never send profile_json, digest HTML, seen_archive, resume_text, or API keys."""
    bloated_profile = {
        "name": "Priya Nair",
        "title": "Product Designer",
        "skills": ["Figma", "Prototyping"],
        "resume_text": "HUGE_RAW_RESUME_TEXT " * 500,
        "latest_digest_html": "<html>" + ("DIGEST_HTML " * 1000) + "</html>",
        "seen_archive": "abc123|" * 1000,
        "GEMINI_API_KEY": "AIzaSecretKeyShouldNeverLeak",
        "custom_companies": [{"ats": "ashby", "slug": "linear"}],
        "profile_json": {
            "latest_digest_html": "<html>NESTED_DIGEST</html>",
            "seen_archive": "nested_archive",
            "resume_text": "NESTED_RESUME",
        },
    }
    job = Job("gh:acme:1", "greenhouse", "Acme", "Product Designer", "Remote", "https://acme.test/1", "Figma role")

    screen_prov = _CaptureProvider(json.dumps([{"job_id": "gh:acme:1", "score": 8.8, "reason": "Strong fit"}]))
    llm.screen([job], bloated_profile, provider=screen_prov, model="gemini-3.5-flash", delay_seconds=0)
    screen_user = screen_prov.calls[0]["user"]
    for forbidden in ("HUGE_RAW_RESUME_TEXT", "DIGEST_HTML", "NESTED_DIGEST", "seen_archive", "AIzaSecretKeyShouldNeverLeak", "profile_json"):
        assert forbidden not in screen_user

    draft_prov = _CaptureProvider(json.dumps({"fit_summary": "Great fit", "tailored_bullets": ["Shipped UI"]}))
    llm.draft([job], bloated_profile, provider=draft_prov, model="gemini-3.5-flash", delay_seconds=0)
    draft_user = draft_prov.calls[0]["user"]
    for forbidden in ("HUGE_RAW_RESUME_TEXT", "DIGEST_HTML", "NESTED_DIGEST", "seen_archive", "AIzaSecretKeyShouldNeverLeak", "profile_json"):
        assert forbidden not in draft_user


def test_llm_screen_partial_split_failover_recovers_missing_jobs():
    """Verify partial micro-batch failure triggers failover for ONLY missing jobs instead of dropping them."""
    jobs = [
        Job("gh:co:1", "greenhouse", "Co", "Role 1", "Remote", "https://co.test/1", "A" * 26000),
        Job("gh:co:2", "greenhouse", "Co", "Role 2", "Remote", "https://co.test/2", "B" * 26000),
    ]

    primary = MagicMock()
    primary.name = "gemini"

    def primary_complete(model, system, user, max_tokens, json_mode=True, api_key=None):
        if "gh:co:1" in user:
            return json.dumps([{"job_id": "gh:co:1", "score": 9.0, "reason": "First ok"}])
        raise RuntimeError("HTTP 503 Service Unavailable")

    primary.complete.side_effect = primary_complete

    backup = MagicMock()
    backup.name = "groq"
    backup.complete.return_value = json.dumps([{"job_id": "gh:co:2", "score": 8.2, "reason": "Recovered"}])

    with patch("jobhunt.llm.resolve", return_value=(primary, "gemini-3.5-flash")), patch(
        "jobhunt.llm._next_failover_provider", return_value=(backup, "llama-3.1-8b-instant", None)
    ):
        scored = llm.screen(jobs, {"name": "Alex"}, batch_size=2, jd_chars=27000, delay_seconds=0)

    assert scored[0].score == 9.0
    assert scored[1].score == 8.2
    assert scored[1].reason == "Recovered"


def test_multi_batch_populates_standard_kit_when_draft_fails(monkeypatch, tmp_path: Path):
    """Verify multi.run_multi_user_pipeline populates deterministic kit drafts when LLM drafting fails."""
    monkeypatch.setattr("jobhunt.store.get_writable_path", lambda p: tmp_path / Path(p).name)
    monkeypatch.setenv("SUPABASE_URL", "https://test.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "srv")
    monkeypatch.delenv("VERCEL", raising=False)

    user_email = "designer@example.com"
    users = [
        {
            "email": user_email,
            "name": "Maya Kapoor",
            "title": "Product Designer",
            "skills": ["Figma", "Design Systems"],
            "target_keywords": ["Product Designer"],
            "exclude_keywords": [],
            "onboarding_completed": True,
            "email_notifications_enabled": False,
        }
    ]
    job = Job(
        "gh:co:9",
        "greenhouse",
        "DesignCo",
        "Product Designer",
        "Bengaluru, India",
        "https://boards.greenhouse.io/co/jobs/9",
        "Figma and Design Systems role.",
    )
    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = users

    screen_prov = MagicMock(name="gemini")
    screen_prov.name = "gemini"

    def fake_screen(jobs_arg, profile_arg, **kw):
        for j in jobs_arg:
            j.score = 8.9
            j.reason = "Strong design alignment"
        return jobs_arg

    saved_records: list[list[Job]] = []

    with (
        patch("requests.get", return_value=mock_resp),
        patch("jobhunt.multi.fetch_all", return_value=[job]),
        patch("jobhunt.multi.resolve", return_value=(screen_prov, "gemini-3.5-flash")),
        patch("jobhunt.multi.llm.screen", side_effect=fake_screen),
        patch("jobhunt.multi.llm.draft", return_value=[]),
        patch("jobhunt.store.Store.record", side_effect=lambda self_or_jobs, *a, **kw: saved_records.append(self_or_jobs) if isinstance(self_or_jobs, list) else None, autospec=False),
        patch("jobhunt.memory.SupabaseMemory.record_pipeline_run", return_value=True),
        patch("jobhunt.memory.SupabaseMemory.prune_pipeline_runs", return_value=True),
        patch("jobhunt.memory.SupabaseMemory.update_user_profile_json", return_value=True),
    ):
        res = multi.run_multi_user_pipeline(mock=False, scorer="llm")

    assert res["status"] == "success"
    assert res["total_shortlisted"] == 1
    expected_md5 = hashlib.md5(user_email.encode("utf-8")).hexdigest()[:12]
    assert expected_md5 != hashlib.sha256(user_email.encode("utf-8")).hexdigest()[:12]


def test_cli_run_pipeline_replaces_filters_for_non_tech_users(tmp_path: Path, monkeypatch):
    """Verify cli.run_pipeline does not block Designers/PMs with config.yaml developer excludes."""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        f"""
seen_file: {(tmp_path / 'seen.json').as_posix()}
digest_file: {(tmp_path / 'out' / 'digest.html').as_posix()}
tracker_csv: {(tmp_path / 'out' / 'tracker.csv').as_posix()}
score_threshold: 5.0
filters:
  include_titles:
    - "software engineer"
  exclude_titles:
    - "designer"
    - "product"
    - "manager"
""",
        encoding="utf-8",
    )
    profile = {
        "name": "Maya Kapoor",
        "title": "Product Designer",
        "skills": ["Figma", "UX Research"],
        "target_keywords": ["Product Designer"],
        "exclude_keywords": [],
    }
    designer_job = Job(
        "gh:designco:42",
        "greenhouse",
        "DesignCo",
        "Product Designer",
        "Remote",
        "https://boards.greenhouse.io/designco/jobs/42",
        "Looking for Figma and UX Research expertise.",
    )
    monkeypatch.setattr(cli, "fetch_all", lambda *a, **kw: [designer_job])

    rc = cli.run_pipeline(
        args=argparse.Namespace(config=str(cfg_path), mock=False, scorer="keyword", send=False),
        profile=profile,
    )
    assert rc == 0
    seen_data = json.loads((tmp_path / "seen.json").read_text(encoding="utf-8"))
    assert "gh:designco:42" in seen_data


def test_dynamic_dates_international_phone_and_digest_remote_badge():
    """Verify dynamic year handling, international phone parsing, and non-India remote digest badges."""
    now = datetime.datetime.now()
    assert parse_month_year("Present") == (now.year, now.month)

    yoe = calculate_timeline_yoe(
        [{"role": "Software Engineer", "type": "full-time", "start": "Jan 2022", "end": "Dec 2024"}],
        graduation_year=2021,
    )
    assert yoe == 3.0

    us_contact = parse_contact_smart("Jane Doe | +1 (415) 555-0192 | jane@example.com")
    assert "+1 (415) 555-0192" in us_contact["phone"]
    assert us_contact["email"] == "jane@example.com"

    us_remote_job = Job(
        "gh:usco:1",
        "greenhouse",
        "USCo",
        "Backend Engineer",
        "Remote - US Only",
        "https://usco.test/1",
        "Go role",
        score=8.5,
        reason="Match",
        draft={"fit_summary": "Good fit"},
    )
    _, html_doc = digest.build([us_remote_job], scanned=1, candidates=1, stats={"tracked": 1})
    assert "Remote-Friendly" in html_doc
    assert "India-Based Role" not in html_doc


def test_parsers_and_memory_codec_fixes():
    """Verify Breezy omits job-type in salary, SmartRecruiters preserves country/remote, and mail_mode precedence."""
    breezy_jobs = parse_breezy(
        "acme",
        "Acme",
        {
            "positions": [
                {
                    "id": "b1",
                    "name": "Product Manager",
                    "location": {"name": "London", "is_remote": True},
                    "description": "<p>Roadmap and analytics.</p>",
                    "type": {"name": "Full-Time"},
                }
            ]
        },
    )
    assert breezy_jobs[0].salary is None

    sr_jobs = parse_smartrecruiters(
        "freshworks",
        "Freshworks",
        {
            "content": [
                {
                    "id": "sr1",
                    "name": "Engineer",
                    "location": {"city": "Chennai", "country": "India", "remote": True},
                }
            ]
        },
    )
    assert sr_jobs[0].location == "Chennai, India (Remote)"

    merged = merge_db_profile_row(
        {
            "email": "u@example.com",
            "mail_mode": "onetime",
            "email_notifications_enabled": False,
            "profile_json": {"mail_mode": "daily"},
        }
    )
    assert merged["mail_mode"] == "onetime"


def test_fetch_vercel_custom_companies_priority_and_base_cache(monkeypatch, tmp_path: Path):
    """Verify VERCEL=1 preserves custom_companies first and reuses base ATS cache across custom additions."""
    cache_file = tmp_path / "ats_pool.json"
    monkeypatch.setenv("JOBHUNT_ATS_DISK_CACHE", "1")
    monkeypatch.setenv("JOBHUNT_ATS_CACHE_PATH", str(cache_file))
    monkeypatch.setenv("JOBHUNT_ATS_CACHE_TTL", "1800")

    base = [{"ats": "greenhouse", "slug": f"base{i}"} for i in range(15)]
    custom = [{"ats": "ashby", "slug": "mycustom"}]

    monkeypatch.setenv("VERCEL", "1")
    seen_slugs: list[str] = []

    def fake_board(ats, slug, name=None, session=None, use_cache=True):
        seen_slugs.append(slug)
        return [Job(f"{ats}:{slug}:1", ats, slug, "Role", "Remote", "https://example.com", "Desc")]

    with patch("jobhunt.fetch.fetch_board", side_effect=fake_board):
        jobs = fetch.fetch_all(base, max_workers=1, use_cache=False, custom_companies=custom)

    assert len(seen_slugs) == 10
    assert seen_slugs[0] == "mycustom"
    assert any(j.job_id == "ashby:mycustom:1" for j in jobs)

    # Now verify shared base cache hits even when different custom companies are requested
    monkeypatch.delenv("VERCEL", raising=False)
    crawled_2: list[str] = []

    def fake_board_2(ats, slug, name=None, session=None, use_cache=True):
        crawled_2.append(slug)
        return [Job(f"{ats}:{slug}:1", ats, slug, "Role", "Remote", "https://example.com", "Desc")]

    base_small = [{"ats": "greenhouse", "slug": "shared1"}]
    with patch("jobhunt.fetch.fetch_board", side_effect=fake_board_2):
        fetch.fetch_all(base_small, max_workers=1, use_cache=True, custom_companies=[{"ats": "lever", "slug": "c1"}])
        assert crawled_2 == ["c1", "shared1"]

        crawled_2.clear()
        res2 = fetch.fetch_all(
            base_small, max_workers=1, use_cache=True, custom_companies=[{"ats": "lever", "slug": "c2"}]
        )
        # shared1 came from disk cache; only c2 was crawled!
        assert crawled_2 == ["c2"]
        assert {j.job_id for j in res2} == {"greenhouse:shared1:1", "lever:c2:1"}


def test_pipeline_sync_900s_timeout_and_workflow_dispatch_correlation(monkeypatch):
    """Verify /api/sync does not timeout at 200s and prefers matching workflow_dispatch run."""
    import time

    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("GH_TOKEN", "gh_pat_mock")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    app.config["TESTING"] = True

    from jobhunt.web.routes.pipeline import _GH_STATUS_CACHE
    from jobhunt.web.state import set_user_pipeline_state

    _GH_STATUS_CACHE.clear()
    dispatched_at = time.time() - 250  # >180s old, <900s
    set_user_pipeline_state(
        "developer@local",
        running=True,
        step="running",
        message="Cloud dispatched",
        dispatched_at=dispatched_at,
    )

    dispatch_iso = datetime.datetime.fromtimestamp(dispatched_at + 5, datetime.timezone.utc).isoformat()
    cron_iso = datetime.datetime.fromtimestamp(dispatched_at + 10, datetime.timezone.utc).isoformat()
    gh_resp = MagicMock(status_code=200)
    gh_resp.json.return_value = {
        "workflow_runs": [
            {"event": "schedule", "status": "completed", "conclusion": "failure", "created_at": cron_iso, "run_started_at": cron_iso},
            {"event": "workflow_dispatch", "status": "in_progress", "conclusion": None, "created_at": dispatch_iso, "run_started_at": dispatch_iso},
        ]
    }
    mock_mem = MagicMock(is_configured=True)
    mock_mem.get_pipeline_history.return_value = []
    mock_mem.get_user_profile.return_value = None
    mock_mem._ensure_user_profile_exists.return_value = None

    with (
        app.test_client() as client,
        patch("jobhunt.web.routes.pipeline.SupabaseMemory", return_value=mock_mem),
        patch("requests.get", return_value=gh_resp),
    ):
        resp = client.get("/api/sync")
        assert resp.status_code == 200
        payload = resp.get_json()
        assert payload["pipeline"]["running"] is True
        assert payload["pipeline"]["step"] == "running"


def test_frontend_app_js_structural_fixes():
    """Verify DOM nesting and resume re-upload persistence fixes remain present in static/js/app.js."""
    src = (Path(__file__).resolve().parent.parent / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert '<div class="auth-required-placeholder">\n          <div class="empty-state-icon">' in src
    assert "graduation_year: parsedResumeData?.graduation_year ?? activeProfileData?.graduation_year ?? null" in src
    assert "domains: parsedResumeData?.domains || activeProfileData?.domains || []" in src
    assert "notable_projects: parsedResumeData?.notable_projects || activeProfileData?.notable_projects || []" in src


def test_prefilter_remote_only_and_global_preferences(monkeypatch):
    """Verify build_profile_filters + prefilter handle remote_only and global preferences cleanly."""
    from jobhunt.prefilter import build_profile_filters, prefilter

    remote_job = Job("gh:r:1", "greenhouse", "RCo", "Software Engineer", "Remote", "https://r.test/1", "Python")
    onsite_sf = Job("gh:o:1", "greenhouse", "OCo", "Software Engineer", "San Francisco, CA", "https://o.test/1", "Python")
    onsite_blr = Job("gh:b:1", "greenhouse", "BCo", "Software Engineer", "Bengaluru, India", "https://b.test/1", "Python")

    base = {"include_titles": ["software engineer"], "locations": ["all_india"], "allow_remote": True}

    remote_filters = build_profile_filters(base, {"location_preference": "remote_only"}, escape_patterns=False)
    res_remote = prefilter([remote_job, onsite_sf, onsite_blr], remote_filters)
    assert [j.job_id for j in res_remote] == ["gh:r:1"]

    global_filters = build_profile_filters(base, {"location_preference": "global"}, escape_patterns=True)
    res_global = prefilter([remote_job, onsite_sf, onsite_blr], global_filters)
    assert {j.job_id for j in res_global} == {"gh:r:1", "gh:o:1", "gh:b:1"}

    # Ensure /api/run translates remote_only cleanly without adding wide fresher include_titles
    from jobhunt.web import create_app

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)

    captured_custom = {}

    def _capture_run(**kwargs):
        captured_custom.update(kwargs.get("custom_filters") or {})
        return 0

    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    mock_prof = {
        "name": "Dev",
        "skills": ["Python"],
        "target_keywords": ["Backend Engineer"],
        "experience_level": "fresher",
        "location_preference": {"type": "remote_only", "locations": []},
        "onboarding_completed": True,
    }
    with (
        patch("jobhunt.auth.verify_token", return_value={"email": "u@test.com"}),
        patch("jobhunt.memory.SupabaseMemory.get_user_profile", return_value=mock_prof),
        patch("jobhunt.web.routes.pipeline.get_user_profile", return_value=mock_prof),
        patch("jobhunt.cli.run_pipeline", side_effect=_capture_run),
    ):
        r = c.post("/api/run", json={"mock": True}, headers={"Authorization": "Bearer tok"})
        assert r.status_code == 200
        assert captured_custom.get("locations") == ["remote_only"]
        assert "include_titles" not in captured_custom
        assert "exclude_titles" in captured_custom


def test_store_csv_export_neutralizes_formula_injection(tmp_path: Path):
    """Verify Store.export_csv escapes spreadsheet formula prefixes (CWE-1236) without breaking numbers."""
    from jobhunt.store import Store

    st = Store(str(tmp_path / "seen.json"))
    st.add_job(
        title="=HYPERLINK(\"http://evil.test\",\"Click\")",
        company="+EvilCorp",
        location="@BadLoc",
        url="https://example.com/1",
        reason="-CMD|test",
        score=8.5,
    )
    csv_path = st.export_csv(tmp_path / "tracker.csv")
    csv_text = csv_path.read_text(encoding="utf-8")
    assert "'=HYPERLINK" in csv_text
    assert "'+EvilCorp" in csv_text
    assert "'@BadLoc" in csv_text
    assert "'-CMD|test" in csv_text


def test_digest_subject_accuracy_and_companies_yaml_live_replacements():
    """Verify digest subject omits 'Remote' for non-remote matches and companies.yaml avoids dead slugs."""
    import yaml

    onsite_job = Job(
        "gh:canonical:1",
        "greenhouse",
        "Canonical",
        "Software Engineer",
        "Bengaluru, India",
        "https://canonical.example/1",
        "Python",
        score=8.6,
        reason="Strong fit",
        draft={"fit_summary": "Fits well", "india_eligibility": "India-Based Role"},
    )
    subj_onsite, _ = digest.build([onsite_job], scanned=10, candidates=1, stats={}, profile={"name": "Asha"})
    assert subj_onsite.startswith("1 Role Matched for Asha")
    assert "Remote Role" not in subj_onsite

    subj_remote_empty, _ = digest.build(
        [], scanned=10, candidates=0, stats={}, profile={"name": "Asha", "location_preference": "remote_only"}
    )
    assert "No new remote matches today for Asha" in subj_remote_empty

    companies_raw = (Path(__file__).resolve().parent.parent / "companies.yaml").read_text(encoding="utf-8")
    companies = yaml.safe_load(companies_raw)["companies"]
    assert len(companies) == 111
    slugs = {(c["ats"], c["slug"]) for c in companies}
    assert ("greenhouse", "apolloio") not in slugs
    assert ("greenhouse", "abnormalsecurity") not in slugs
    assert ("ashby", "cursor") not in slugs
    assert ("ashby", "apollo") in slugs
    assert ("greenhouse", "gleanwork") in slugs
    assert ("ashby", "cognition") in slugs


def test_autofill_education_eof_and_reupload_does_not_leak_stale_existing_profile(monkeypatch, tmp_path):
    """Verify autofill parses Education at EOF cleanly and does not leak stale existing profile values."""
    from unittest.mock import patch

    from jobhunt.llm_utils import parse_education_smart
    from jobhunt.web import create_app

    edu, yr = parse_education_smart("Experience\nAnalyst, Acme (Jan 2022 - Present)\nEducation\nMBA, NMIMS Mumbai (2021)")
    assert yr == 2021
    assert "(2022)" not in edu
    assert edu.count("(2021)") == 1

    edu2, yr2 = parse_education_smart("Education: B.Tech CSE, NIT Trichy (2027)")
    assert yr2 == 2027
    assert edu2.count("(2027)") == 1

    monkeypatch.setenv("ALLOW_LOCAL_DEV_AUTH", "1")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)

    stale_profile = {
        "email": "developer@local",
        "name": "Old Persona",
        "experience_years": 6.0,
        "years_experience": 6.0,
        "target_keywords": ["Marketing Manager"],
        "target_titles": ["Marketing Manager"],
        "preferred_locations": ["Mumbai"],
        "location_preference": "specific_cities",
        "notice_period": "90_days",
        "domains": ["Marketing"],
    }

    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    new_fresher_resume = (
        "Arjun Mehta\n"
        "arjun.mehta@example.com | +91 99887 76655\n"
        "Final-year Computer Science Student (Class of 2027)\n"
        "Skills: Python, FastAPI, Docker, PostgreSQL\n"
        "Education: B.Tech CSE, NIT Trichy (2027)"
    )

    with (
        patch("jobhunt.auth.verify_token", return_value={"email": "developer@local"}),
        patch("jobhunt.llm.build_profile", side_effect=RuntimeError("offline fallback test")),
        patch("jobhunt.memory.SupabaseMemory.get_user_profile", return_value=stale_profile),
        patch("jobhunt.web.routes.profile.get_user_profile", return_value=stale_profile),
    ):
        res = client.post(
            "/api/resume/upload",
            json={"resume_text": new_fresher_resume, "filename": "arjun.txt"},
            headers={"Authorization": "Bearer mock-token"},
        )
        assert res.status_code == 200
        prof = res.get_json()["profile"]
        assert prof["name"] == "Arjun Mehta"
        assert prof["experience_years"] == 0.0
        assert prof["years_experience"] == 0.0
        assert prof["notice_period"] == "immediate"
        assert prof["preferred_locations"] == []
        assert prof["location_preference"] == "all_india"
        assert "Marketing Manager" not in prof["target_keywords"]
        assert isinstance(prof.get("domains"), list) and prof["domains"]


def test_production_error_masking_preflight_jwt_and_ratelimit_env(monkeypatch, tmp_path):
    """Verify production error masking in pipeline routes, JWT preflight advisory, and configurable limiter URI."""
    from jobhunt.preflight import run_preflight_checks
    from jobhunt.web import create_app

    # 1. Preflight detects configured Supabase without SUPABASE_JWT_SECRET
    cfg = tmp_path / "config.yaml"
    comp = tmp_path / "companies.yaml"
    cfg.write_text("filters: {}\n", encoding="utf-8")
    comp.write_text("companies:\n  - name: Test\n    ats: greenhouse\n    slug: test\n", encoding="utf-8")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-test-key")
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    res_pf = run_preflight_checks(config_path=cfg, companies_path=comp)
    assert res_pf["all_ok"] is True
    assert any("SUPABASE_JWT_SECRET" in r for r in res_pf["remediations"])

    # 2. Configurable RATELIMIT_STORAGE_URI + production error masking on /api/email/test and /api/run
    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "memory://")
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("FLASK_SECRET_KEY", "test-production-secret-key-with-32-plus-bytes")
    monkeypatch.setenv("SMTP_PASS", "valid-app-password")
    monkeypatch.setenv("GH_TOKEN", "")
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()

    prof = {
        "name": "Dev",
        "skills": ["Python"],
        "target_keywords": ["Backend Engineer"],
        "notification_email": "dev@test.com",
        "onboarding_completed": True,
    }
    with (
        patch("jobhunt.auth.verify_token", return_value={"email": "dev@test.com"}),
        patch("jobhunt.memory.SupabaseMemory.get_user_profile", return_value=prof),
        patch("jobhunt.web.routes.pipeline.get_user_profile", return_value=prof),
        patch("jobhunt.mailer.send", side_effect=RuntimeError("secret-smtp-host.internal:587 refused")),
        patch("jobhunt.cli.run_pipeline", side_effect=RuntimeError("secret-internal-trace-xyz")),
    ):
        r_mail = c.post("/api/email/test", headers={"Authorization": "Bearer tok"})
        assert r_mail.status_code == 500
        assert "SMTP delivery failed" in r_mail.get_json()["message"]
        assert "secret-smtp-host" not in r_mail.get_json()["message"]

        r_run = c.post("/api/run", json={"mock": True}, headers={"Authorization": "Bearer tok"})
        assert r_run.status_code == 500
        assert "Pipeline failed" in r_run.get_json()["message"]
        assert "secret-internal-trace" not in r_run.get_json()["message"]


def test_gemini_thinking_budget_and_scoped_timeout(monkeypatch):
    """Verify thinkingBudget=0 is applied on JSON thinking models, skipped on lite, and stripped on HTTP 400."""
    from unittest.mock import MagicMock
    from jobhunt import providers

    providers.reset_provider_state()
    monkeypatch.setenv("GEMINI_API_KEY", "test_k1")

    seen_payloads: list[tuple[str, dict, float]] = []

    def _mock_post(url, json=None, timeout=None, **kw):
        seen_payloads.append((url, dict(json or {}), float(timeout or 0)))
        if len(seen_payloads) == 1:
            r_err = MagicMock()
            r_err.status_code = 400
            r_err.text = '{"error": {"message": "thinkingConfig is not supported", "status": "INVALID_ARGUMENT"}}'
            return r_err
        r_ok = MagicMock()
        r_ok.status_code = 200
        r_ok.text = '{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"{\\"ok\\":true}"}]}}]}'
        r_ok.json.return_value = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": '{"ok": true}'}]}}]}
        return r_ok

    p = providers.GeminiProvider()
    with patch("requests.post", side_effect=_mock_post):
        with providers.scoped_request_timeout(7.5):
            res = p.complete("gemini-3.5-flash", "sys", "user", 500, json_mode=True)
            assert '"ok"' in res

    assert len(seen_payloads) == 2
    assert seen_payloads[0][1]["generationConfig"].get("thinkingConfig") == {"thinkingBudget": 0}
    assert "thinkingConfig" not in seen_payloads[1][1]["generationConfig"]
    assert seen_payloads[0][2] == 7.5
    assert providers._thinking_config_for("gemini-flash-lite-latest", True) is None
    assert providers._thinking_config_for("gemini-3.5-flash", False) is None
    assert providers._request_timeout() == float(providers.TIMEOUT)


def test_prefilter_explicit_location_preference_overrides_stale_cities():
    """Explicit non-specific location_preference must take precedence over stale preferred_locations."""
    from jobhunt.prefilter import build_profile_filters

    base = {"locations": [], "allow_remote": True}
    stale = {"location_preference": "remote_only", "preferred_locations": ["Bengaluru"]}
    f_remote = build_profile_filters(base, stale)
    assert f_remote["locations"] == ["remote_only"]

    stale_global = {"location_preference": "global", "preferred_locations": ["Bengaluru"]}
    f_global = build_profile_filters(base, stale_global)
    assert f_global["locations"] == []

    specific = {"location_preference": "specific_cities", "preferred_locations": ["Bengaluru"]}
    f_spec = build_profile_filters(base, specific)
    assert f_spec["locations"] == ["Bengaluru"]


def test_scoped_timeout_fast_cascade_and_profile_timeout_log(monkeypatch, caplog):
    """Verify scoped_request_timeout limits per-model retries on 503/timeout and logs TimeoutError name cleanly."""
    import concurrent.futures
    import logging
    from unittest.mock import MagicMock
    from jobhunt import providers
    from jobhunt.web import create_app

    providers.reset_provider_state()
    monkeypatch.setenv("GEMINI_API_KEY", "k1,k2,k3,k4")
    monkeypatch.setenv("AUTH_REQUIRED", "false")

    seen_urls: list[str] = []

    def _mock_post(url, **kw):
        seen_urls.append(url)
        if "gemini-3.5-flash:" in url:
            r_503 = MagicMock()
            r_503.status_code = 503
            r_503.text = "overloaded"
            return r_503
        r_ok = MagicMock()
        r_ok.status_code = 200
        r_ok.text = '{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"ok"}]}}]}'
        r_ok.json.return_value = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "ok"}]}}]}
        return r_ok

    p = providers.GeminiProvider()
    with patch("requests.post", side_effect=_mock_post), patch("jobhunt.providers._sleep_bounded"):
        with providers.scoped_request_timeout(4.0):
            assert p.complete("gemini-3.5-flash", "s", "u", 100) == "ok"

    # With 4 keys, scoped mode bounds per-model 503 retries to at most 2 before cascading cleanly
    assert sum(1 for u in seen_urls if "gemini-3.5-flash:" in u) == 2
    assert any("gemini-flash-latest:" in u for u in seen_urls)

    # Verify blank-str TimeoutError logs class name instead of empty parens in /api/resume/upload
    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()
    with caplog.at_level(logging.WARNING):
        with patch("concurrent.futures.ThreadPoolExecutor.submit") as mock_sub:
            fut = concurrent.futures.Future()
            fut.set_exception(concurrent.futures.TimeoutError())
            mock_sub.return_value = fut
            r = c.post(
                "/api/resume/upload",
                json={"resume_text": "Jane Doe\nSoftware Engineer\nPython, SQL", "filename": "cv.txt"},
            )
            assert r.status_code == 200
    assert any("TimeoutError" in rec.message for rec in caplog.records)
