"""Idempotent .env-driven bootstrap engine for Job Hunter forks and operators.

Lets any owner fork the repository, populate a local `.env` file, and automate:
  - Static repository metadata updates (CODEOWNERS, ISSUE_TEMPLATE, pyproject.toml)
  - Encrypted GitHub Actions secrets sync (`gh secret set`, values via stdin)
  - Idempotent Supabase schema setup (`psql` or Supabase Management API)
  - Encrypted Vercel environment variable sync (`vercel env add`, values via stdin)
  - Read-only deployment verification (health, catalog preview, secret key names)

Never prints secret values and never commits `.env`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests

_REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_GH_USER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_PROJECT_REF_RE = re.compile(r"^[a-z0-9]{10,40}$")

# Placeholder substrings copied from .env.example that must never be pushed as real secrets
_PLACEHOLDER_MARKERS = (
    "your-",
    "your_",
    "paste_your",
    "replace-with",
    "aizasy_paste",
    "github_pat_your",
    "sk-ant-your",
    "gsk_your",
    "re_your",
    "xkeysib_your",
    "sig_your",
    "phc_your",
    "sbp_your",
    "rzp_test_...",
    "sk_test_...",
    "whsec_...",
    "your-project-id.supabase.co",
    "your-deployment.vercel.app",
    "your-github-username",
    "yourdomain.com",
    "you@yourdomain.com",
    "your-email@gmail.com",
    "endpoint.upstash.io",
)

# Explicit allowlist of keys safe/intended to sync to GitHub Actions Secrets
GITHUB_SECRET_KEYS: tuple[str, ...] = (
    "APP_NAME",
    "APP_BASE_URL",
    "ADMIN_EMAILS",
    "SUPPORT_EMAIL",
    "CONTACT_URL",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "ANTHROPIC_API_KEY",
    "LLM_PROVIDER",
    "LLM_BASE_URL",
    "SCREEN_MODEL",
    "DRAFT_MODEL",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASS",
    "MAIL_TO",
    "EMAIL_PROVIDER",
    "EMAIL_FROM",
    "EMAIL_TOKEN_SECRET",
    "EMAIL_WEBHOOK_SECRET",
    "RESEND_API_KEY",
    "BREVO_API_KEY",
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_JWT_SECRET",
    "SUPABASE_DB_URL",
    "SUPABASE_ACCESS_TOKEN",
    "SUPABASE_PROJECT_REF",
    "UPSTASH_REDIS_URL",
    "QSTASH_TOKEN",
    "QSTASH_CURRENT_SIGNING_KEY",
    "GH_TOKEN",
    "GH_DISPATCH_TOKEN",
    "GITHUB_DAILY_WORKFLOW",
    "GITHUB_WORKFLOW_REF",
    "MAX_TRACKED_JOBS_COUNT",
    "MAX_SEEN_ARCHIVE_COUNT",
    "MAX_JOBS_TO_SCREEN",
    "MAX_PER_DIGEST",
    "MAX_DAILY_SEND",
    "LOG_FORMAT",
    "BILLING_ENABLED",
    "RAZORPAY_KEY_ID",
    "RAZORPAY_KEY_SECRET",
    "RAZORPAY_PLAN_PRO",
    "RAZORPAY_PLAN_TEAM",
)

# Explicit allowlist of runtime keys intended for Vercel Environment Variables
VERCEL_ENV_KEYS: tuple[str, ...] = (
    "APP_NAME",
    "APP_BASE_URL",
    "GITHUB_REPOSITORY",
    "ADMIN_EMAILS",
    "SUPPORT_EMAIL",
    "CONTACT_URL",
    "AUTH_REQUIRED",
    "FLASK_SECRET_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "ANTHROPIC_API_KEY",
    "LLM_PROVIDER",
    "LLM_BASE_URL",
    "SCREEN_MODEL",
    "DRAFT_MODEL",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASS",
    "EMAIL_PROVIDER",
    "EMAIL_FROM",
    "EMAIL_TOKEN_SECRET",
    "EMAIL_WEBHOOK_SECRET",
    "RESEND_API_KEY",
    "BREVO_API_KEY",
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SUPABASE_JWT_SECRET",
    "UPSTASH_REDIS_URL",
    "RATELIMIT_STORAGE_URI",
    "RUN_QUEUE_BACKEND",
    "QSTASH_TOKEN",
    "QSTASH_CURRENT_SIGNING_KEY",
    "GH_TOKEN",
    "GH_DISPATCH_TOKEN",
    "GITHUB_DAILY_WORKFLOW",
    "GITHUB_WORKFLOW_REF",
    "MAX_TRACKED_JOBS_COUNT",
    "MAX_SEEN_ARCHIVE_COUNT",
    "MAX_JOBS_TO_SCREEN",
    "MAX_PER_DIGEST",
    "LOG_FORMAT",
    "BILLING_ENABLED",
    "RAZORPAY_KEY_ID",
    "RAZORPAY_KEY_SECRET",
    "RAZORPAY_WEBHOOK_SECRET",
    "RAZORPAY_PLAN_PRO",
    "RAZORPAY_PLAN_TEAM",
    "STRIPE_SECRET_KEY",
    "STRIPE_PRICE_PRO",
    "STRIPE_PRICE_TEAM",
    "STRIPE_WEBHOOK_SECRET",
)


def parse_env_file(env_path: Path) -> dict[str, str]:
    """Parse a `.env` file into a dict without mutating `os.environ`."""
    if not env_path.is_file():
        return {}
    result: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        if (val.startswith('"') and val.endswith('"') and len(val) >= 2) or (
            val.startswith("'") and val.endswith("'") and len(val) >= 2
        ):
            val = val[1:-1]
        else:
            val = val.split("#", 1)[0].strip().strip('"').strip("'")
        result[key] = val
    return result


def is_placeholder_value(value: str) -> bool:
    """Return True if an env value is blank or matches a template placeholder."""
    val = (value or "").strip()
    if not val:
        return True
    low = val.lower()
    return any(marker in low for marker in _PLACEHOLDER_MARKERS)


def resolve_supabase_project_ref(env: dict[str, str]) -> str:
    """Resolve the Supabase project ref from `SUPABASE_PROJECT_REF` or `SUPABASE_URL`."""
    explicit = (env.get("SUPABASE_PROJECT_REF") or "").strip().lower()
    if explicit and _PROJECT_REF_RE.fullmatch(explicit):
        return explicit
    url = (env.get("SUPABASE_URL") or "").strip()
    if not url or is_placeholder_value(url):
        return ""
    host = urlparse(url).hostname or ""
    if host.endswith(".supabase.co"):
        ref = host.split(".", 1)[0].strip().lower()
        if _PROJECT_REF_RE.fullmatch(ref):
            return ref
    return ""


def _normalize_repo_slug(raw: str) -> str:
    slug = (raw or "").strip().strip("/")
    if slug.startswith("https://github.com/"):
        slug = slug[len("https://github.com/") :].strip("/")
    if slug.endswith(".git"):
        slug = slug[:-4]
    if not slug or is_placeholder_value(slug) or not _REPO_SLUG_RE.fullmatch(slug):
        return ""
    return slug


def _parse_codeowners(env: dict[str, str], repo_slug: str) -> list[str]:
    raw = (env.get("CODEOWNERS_USERS") or "").strip()
    candidates = [u.strip().lstrip("@") for u in raw.split(",") if u.strip()] if raw else [repo_slug.split("/", 1)[0]]
    valid: list[str] = []
    for user in candidates:
        if _GH_USER_RE.fullmatch(user) and user not in valid:
            valid.append(user)
    return valid


def rewrite_repo_metadata(
    env: dict[str, str],
    root: Path,
    *,
    repo: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Rewrite static GitHub/packaging owner metadata from `.env` values."""
    repo_slug = _normalize_repo_slug(repo or env.get("GITHUB_REPOSITORY", ""))
    if not repo_slug:
        return {"status": "skipped", "reason": "GITHUB_REPOSITORY missing or invalid", "updated": []}

    owners = _parse_codeowners(env, repo_slug)
    updated: list[str] = []

    # 1. .github/CODEOWNERS (preserve existing co-owners when CODEOWNERS_USERS is unset on same repo)
    codeowners_path = root / ".github" / "CODEOWNERS"
    explicit_owners = bool((env.get("CODEOWNERS_USERS") or "").strip())
    if codeowners_path.is_file() and owners:
        old_co = codeowners_path.read_text(encoding="utf-8")
        repo_owner = repo_slug.split("/", 1)[0]
        if explicit_owners or f"@{repo_owner}" not in old_co:
            owner_tokens = " ".join(f"@{u}" for u in owners)
            new_co = (
                "# Equal repository owners — pull requests require review from either owner.\n"
                f"* {owner_tokens}\n"
            )
            if old_co != new_co:
                if not dry_run:
                    codeowners_path.write_text(new_co, encoding="utf-8")
                updated.append(".github/CODEOWNERS")

    # 2. .github/ISSUE_TEMPLATE/config.yml
    issue_cfg_path = root / ".github" / "ISSUE_TEMPLATE" / "config.yml"
    if issue_cfg_path.is_file():
        old_text = issue_cfg_path.read_text(encoding="utf-8")
        new_text = re.sub(
            r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/",
            f"https://github.com/{repo_slug}/",
            old_text,
        )
        if new_text != old_text:
            if not dry_run:
                issue_cfg_path.write_text(new_text, encoding="utf-8")
            updated.append(".github/ISSUE_TEMPLATE/config.yml")

    # 3. pyproject.toml [project.urls]
    pyproject_path = root / "pyproject.toml"
    if pyproject_path.is_file():
        old_py = pyproject_path.read_text(encoding="utf-8")
        new_py = re.sub(
            r'(Homepage|Documentation|Repository)\s*=\s*"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',
            rf'\1 = "https://github.com/{repo_slug}',
            old_py,
        )
        if new_py != old_py:
            if not dry_run:
                pyproject_path.write_text(new_py, encoding="utf-8")
            updated.append("pyproject.toml")

    return {"status": "dry_run" if dry_run else "ok", "repo": repo_slug, "owners": owners, "updated": updated}


def sync_github_secrets(
    env: dict[str, str],
    *,
    repo: str = "",
    dry_run: bool = False,
    runner: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Sync non-placeholder allowlisted `.env` keys to GitHub Actions Secrets via `gh`."""
    repo_slug = _normalize_repo_slug(repo or env.get("GITHUB_REPOSITORY", ""))
    if not repo_slug:
        return {"status": "skipped", "reason": "GITHUB_REPOSITORY missing or invalid", "synced": [], "skipped": []}
    if not dry_run and shutil.which("gh") is None:
        return {"status": "skipped", "reason": "gh CLI not found on PATH", "synced": [], "skipped": []}

    synced: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    for key in GITHUB_SECRET_KEYS:
        val = env.get(key, "")
        if is_placeholder_value(val):
            skipped.append(key)
            continue
        if dry_run:
            synced.append(key)
            continue
        proc = runner(
            ["gh", "secret", "set", key, "--repo", repo_slug],
            input=val,
            text=True,
            capture_output=True,
            check=False,
        )
        if getattr(proc, "returncode", 1) == 0:
            synced.append(key)
        else:
            failed.append(key)

    return {
        "status": "dry_run" if dry_run else ("ok" if not failed else "partial"),
        "repo": repo_slug,
        "synced": synced,
        "skipped": skipped,
        "failed": failed,
    }


def apply_supabase_schema(
    env: dict[str, str],
    schema_path: Path,
    *,
    dry_run: bool = False,
    runner: Callable[..., Any] = subprocess.run,
    http_post: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Apply idempotent `supabase/schema.sql` via `psql` or Supabase Management API."""
    if not schema_path.is_file():
        return {"status": "failed", "reason": f"Schema file missing: {schema_path}"}

    db_url = (env.get("SUPABASE_DB_URL") or "").strip()
    access_token = (env.get("SUPABASE_ACCESS_TOKEN") or "").strip()
    project_ref = resolve_supabase_project_ref(env)
    sql = schema_path.read_text(encoding="utf-8")

    # Path A: Management API (no Postgres client binary required)
    if access_token and not is_placeholder_value(access_token) and project_ref:
        endpoint = f"https://api.supabase.com/v1/projects/{project_ref}/database/query"
        if dry_run:
            return {"status": "dry_run", "method": "management_api", "project_ref": project_ref}
        post_fn = http_post or requests.post
        resp = post_fn(
            endpoint,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json={"query": sql},
            timeout=60,
        )
        if 200 <= getattr(resp, "status_code", 0) < 300:
            return {"status": "ok", "method": "management_api", "project_ref": project_ref}
        return {
            "status": "failed",
            "method": "management_api",
            "http_status": getattr(resp, "status_code", None),
        }

    # Path B: psql with SUPABASE_DB_URL
    if db_url and not is_placeholder_value(db_url):
        if dry_run:
            return {"status": "dry_run", "method": "psql"}
        if shutil.which("psql") is None:
            return {"status": "skipped", "reason": "psql binary not found on PATH"}
        proc = runner(
            ["psql", db_url, "-v", "ON_ERROR_STOP=1", "-f", str(schema_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if getattr(proc, "returncode", 1) == 0:
            return {"status": "ok", "method": "psql"}
        return {"status": "failed", "method": "psql", "returncode": getattr(proc, "returncode", 1)}

    return {
        "status": "skipped",
        "reason": "Set SUPABASE_ACCESS_TOKEN (+ SUPABASE_URL/REF) or SUPABASE_DB_URL to auto-apply schema.sql",
    }


def sync_vercel_env(
    env: dict[str, str],
    *,
    target: str = "production",
    dry_run: bool = False,
    runner: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Sync non-placeholder allowlisted `.env` keys to Vercel via `vercel env add`."""
    if target not in ("production", "preview", "development"):
        return {"status": "failed", "reason": f"Invalid Vercel target: {target}", "synced": [], "skipped": []}
    if not dry_run and shutil.which("vercel") is None:
        return {"status": "skipped", "reason": "vercel CLI not found on PATH", "synced": [], "skipped": []}

    synced: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    for key in VERCEL_ENV_KEYS:
        val = env.get(key, "")
        if is_placeholder_value(val):
            skipped.append(key)
            continue
        if dry_run:
            synced.append(key)
            continue
        proc = runner(
            ["vercel", "env", "add", key, target, "--force"],
            input=val,
            text=True,
            capture_output=True,
            check=False,
        )
        if getattr(proc, "returncode", 1) == 0:
            synced.append(key)
        else:
            failed.append(key)

    return {
        "status": "dry_run" if dry_run else ("ok" if not failed else "partial"),
        "target": target,
        "synced": synced,
        "skipped": skipped,
        "failed": failed,
    }


def verify_deployment(
    env: dict[str, str],
    *,
    repo: str = "",
    runner: Callable[..., Any] = subprocess.run,
    http_get: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Run read-only verification checks without printing any secret values."""
    get_fn = http_get or requests.get
    base_url = (env.get("APP_BASE_URL") or "").strip().rstrip("/")
    checks: dict[str, Any] = {}

    if base_url and base_url.startswith(("http://", "https://")) and not is_placeholder_value(base_url):
        try:
            health = get_fn(f"{base_url}/api/health?deep=1", timeout=10)
            checks["health_status"] = getattr(health, "status_code", None)
            checks["health_ok"] = getattr(health, "status_code", 0) == 200
        except Exception as exc:
            checks["health_ok"] = False
            checks["health_error"] = type(exc).__name__

        try:
            preview = get_fn(f"{base_url}/api/catalog/preview?limit=3", timeout=10)
            body = preview.json() if getattr(preview, "status_code", 0) == 200 else {}
            checks["catalog_ok"] = getattr(preview, "status_code", 0) == 200 and len(body.get("jobs", [])) > 0
            checks["catalog_source"] = body.get("source")
        except Exception as exc:
            checks["catalog_ok"] = False
            checks["catalog_error"] = type(exc).__name__
    else:
        checks["health_ok"] = None
        checks["reason"] = "APP_BASE_URL unset"

    repo_slug = _normalize_repo_slug(repo or env.get("GITHUB_REPOSITORY", ""))
    if repo_slug and shutil.which("gh") is not None:
        proc = runner(
            ["gh", "secret", "list", "--repo", repo_slug],
            capture_output=True,
            text=True,
            check=False,
        )
        if getattr(proc, "returncode", 1) == 0:
            names = [line.split("\t", 1)[0].strip() for line in (proc.stdout or "").splitlines() if line.strip()]
            checks["github_secret_count"] = len(names)
            checks["github_secret_names"] = names

    return {"status": "ok", "checks": checks}


def run_bootstrap(
    *,
    root: Path | None = None,
    env_file: Path | None = None,
    repo: str = "",
    vercel_target: str = "production",
    rewrite_metadata: bool = False,
    github_secrets: bool = False,
    supabase_schema: bool = False,
    vercel_env: bool = False,
    verify: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute requested bootstrap actions using only local `.env` values."""
    base_root = root or Path(__file__).resolve().parent.parent
    env_path = env_file or (base_root / ".env")
    env = parse_env_file(env_path)
    summary: dict[str, Any] = {"env_file": str(env_path), "env_keys_loaded": len(env), "dry_run": dry_run}

    if rewrite_metadata:
        summary["metadata"] = rewrite_repo_metadata(env, base_root, repo=repo, dry_run=dry_run)
    if github_secrets:
        summary["github_secrets"] = sync_github_secrets(env, repo=repo, dry_run=dry_run)
    if supabase_schema:
        summary["supabase_schema"] = apply_supabase_schema(
            env, base_root / "supabase" / "schema.sql", dry_run=dry_run
        )
    if vercel_env:
        summary["vercel_env"] = sync_vercel_env(env, target=vercel_target, dry_run=dry_run)
    if verify:
        summary["verify"] = verify_deployment(env, repo=repo)

    return summary


__all__ = [
    "GITHUB_SECRET_KEYS",
    "VERCEL_ENV_KEYS",
    "parse_env_file",
    "is_placeholder_value",
    "resolve_supabase_project_ref",
    "rewrite_repo_metadata",
    "sync_github_secrets",
    "apply_supabase_schema",
    "sync_vercel_env",
    "verify_deployment",
    "run_bootstrap",
]
