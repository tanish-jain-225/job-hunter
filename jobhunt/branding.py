"""Env-driven instance ownership & branding configuration (zero hardcoded owner).

Works seamlessly with NO `.env` file locally, auto-detects deployment domain and
repository on Vercel (`VERCEL_PROJECT_PRODUCTION_URL`, `VERCEL_GIT_REPO_OWNER/SLUG`),
and lets any fork take full ownership via environment variables alone.
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlparse


def _clean_http_url(raw: str) -> str:
    val = (raw or "").strip().rstrip("/")
    if not val:
        return ""
    parsed = urlparse(val)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return val


def get_app_name() -> str:
    """Display name of this deployment (env: APP_NAME)."""
    return (os.environ.get("APP_NAME") or "Job Hunter").strip() or "Job Hunter"


def get_app_base_url() -> str:
    """Canonical public URL for this deployment.

    Precedence:
      1. APP_NAME-style explicit APP_BASE_URL
      2. Vercel VERCEL_PROJECT_PRODUCTION_URL (auto-injected by Vercel)
      3. Vercel VERCEL_URL (preview/branch deployments)
      4. "" (local zero-.env mode)
    """
    explicit = _clean_http_url(os.environ.get("APP_BASE_URL") or "")
    if explicit:
        return explicit
    prod_host = (os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") or "").strip().strip("/")
    if prod_host:
        return _clean_http_url(prod_host if "://" in prod_host else f"https://{prod_host}")
    preview_host = (os.environ.get("VERCEL_URL") or "").strip().strip("/")
    if preview_host:
        return _clean_http_url(preview_host if "://" in preview_host else f"https://{preview_host}")
    return ""


def get_app_host() -> str:
    """Hostname portion of get_app_base_url(), or empty string when unset."""
    base = get_app_base_url()
    if not base:
        return ""
    return urlparse(base).netloc


def get_github_repo() -> str:
    """GitHub `owner/repo` slug for dispatch, releases, and source links.

    Precedence:
      1. GITHUB_REPOSITORY
      2. VERCEL_GIT_REPO_OWNER + VERCEL_GIT_REPO_SLUG (auto-injected by Vercel)
      3. "" (unset)
    """
    explicit = (os.environ.get("GITHUB_REPOSITORY") or "").strip().strip("/")
    if explicit and "/" in explicit:
        return explicit
    owner = (os.environ.get("VERCEL_GIT_REPO_OWNER") or "").strip()
    slug = (os.environ.get("VERCEL_GIT_REPO_SLUG") or "").strip()
    if owner and slug:
        return f"{owner}/{slug}"
    return ""


def get_github_repo_url() -> str:
    """Full HTTPS URL to the GitHub repository, or empty string when unset."""
    repo = get_github_repo()
    return f"https://github.com/{repo}" if repo else ""


def get_support_email() -> str:
    """Optional support/contact email (env: SUPPORT_EMAIL, fallback SMTP_USER)."""
    return (os.environ.get("SUPPORT_EMAIL") or os.environ.get("SMTP_USER") or "").strip()


def get_contact_url() -> str:
    """Privacy/security contact URL resolved from env vars without hardcoding any owner."""
    explicit = (os.environ.get("CONTACT_URL") or "").strip()
    if explicit.startswith(("https://", "http://", "mailto:")):
        return explicit
    email = get_support_email()
    if email and "@" in email:
        return f"mailto:{email}"
    repo_url = get_github_repo_url()
    if repo_url:
        return f"{repo_url}/security"
    return ""


def user_agent(component: str = "JobHunter") -> str:
    """Neutral HTTP User-Agent derived from current ownership config."""
    from . import __version__

    safe_comp = re.sub(r"[^A-Za-z0-9._-]+", "", component) or "JobHunter"
    ref = get_github_repo_url() or get_app_base_url()
    if ref:
        return f"{safe_comp}/{__version__} (+{ref})"
    return f"{safe_comp}/{__version__}"


def get_branding_context() -> dict[str, Any]:
    """Template context dict exposing env-driven ownership metadata to Jinja."""
    from . import __version__

    base_url = get_app_base_url()
    repo_url = get_github_repo_url()
    return {
        "app_version": __version__,
        "app_name": get_app_name(),
        "app_base_url": base_url,
        "app_host": get_app_host(),
        "github_repo": get_github_repo(),
        "github_repo_url": repo_url,
        "support_email": get_support_email(),
        "contact_url": get_contact_url(),
    }


__all__ = [
    "get_app_name",
    "get_app_base_url",
    "get_app_host",
    "get_github_repo",
    "get_github_repo_url",
    "get_support_email",
    "get_contact_url",
    "user_agent",
    "get_branding_context",
]
