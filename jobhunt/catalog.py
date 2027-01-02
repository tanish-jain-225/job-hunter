"""Shared normalized job catalog, ghost-job freshness signals, and SSRF-safe link checks."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from .parsers.models import Job
from .prefilter import prefilter

GHOST_JOB_THRESHOLD_DAYS = 45
_CATALOG_CACHE_TTL = 60.0
_CATALOG_CACHE_MAX = 4
_CATALOG_CACHE: dict[int, tuple[list[dict[str, Any]], float]] = {}
_CATALOG_CACHE_LOCK = threading.Lock()
_DEFAULT_CACHE_FILES = (
    Path("state/raw_jobs_cache.json"),
    Path("state/catalog.json"),
    Path("out/raw_jobs.json"),
)


def compute_description_hash(text: str | None) -> str:
    """Return stable SHA-256 fingerprint for normalized job description text."""
    normalized = " ".join((text or "").lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]


def compute_days_open(posted_at: str | float | int | None, now: float | None = None) -> int | None:
    """Compute how many full days a posting has been open, or None if unknown."""
    if posted_at is None or posted_at == "":
        return None
    now_ts = time.time() if now is None else now
    try:
        if isinstance(posted_at, (int, float)):
            ts = float(posted_at)
            if ts > 1e12:
                ts /= 1000.0
        else:
            raw = str(posted_at).strip()
            if raw.isdigit():
                ts = float(raw)
                if ts > 1e12:
                    ts /= 1000.0
            else:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                ts = dt.timestamp()
    except Exception:
        return None
    return max(0, int((now_ts - ts) // 86400))


def is_ghost_job_warning(days_open: int | None, threshold_days: int = GHOST_JOB_THRESHOLD_DAYS) -> bool:
    """Flag long-stale listings (>= threshold_days old) as potential ghost jobs."""
    return days_open is not None and days_open >= threshold_days


def normalize_job_record(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a raw posting dict into a catalog record with ghost-job metadata."""
    posted_at = raw.get("posted_at") or raw.get("updated_at")
    days_open = compute_days_open(posted_at)
    description = str(raw.get("description") or raw.get("text") or "")
    return {
        "job_id": str(raw.get("job_id") or raw.get("id") or ""),
        "ats": str(raw.get("ats") or "unknown").lower(),
        "company": str(raw.get("company") or ""),
        "title": str(raw.get("title") or ""),
        "location": str(raw.get("location") or ""),
        "url": str(raw.get("url") or ""),
        "posted_at": posted_at,
        "days_open": days_open,
        "ghost_warning": is_ghost_job_warning(days_open),
        "description_hash": compute_description_hash(description),
        "is_active": bool(raw.get("is_active", True)),
    }


def _is_disallowed_ip(ip_str: str) -> bool:
    """Block private, loopback, link-local, multicast, reserved, unspecified, and mapped IPv4 IPs."""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    ip_v4 = getattr(ip, "ipv4_mapped", None)
    if ip_v4 is not None and (
        ip_v4.is_private
        or ip_v4.is_loopback
        or ip_v4.is_link_local
        or ip_v4.is_multicast
        or ip_v4.is_reserved
        or ip_v4.is_unspecified
    ):
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def is_safe_public_url(url: str) -> tuple[bool, str]:
    """Validate that a URL uses http/https on standard ports and resolves only to public IPs."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() not in ("http", "https"):
        return False, "Only http and https URLs are allowed."
    if parsed.username is not None or parsed.password is not None:
        return False, "Credentials in URLs are not allowed."
    if parsed.port is not None and parsed.port not in (80, 443):
        return False, "Only standard HTTP/HTTPS ports (80, 443) are allowed."
    host = parsed.hostname
    if not host:
        return False, "URL hostname is missing."
    lower_host = host.lower().rstrip(".")
    if (
        lower_host in ("localhost", "localhost.localdomain", "metadata.google.internal")
        or lower_host.endswith((".local", ".localhost", ".internal", ".arpa"))
    ):
        return False, "Localhost and internal hostnames are blocked."

    try:
        ip_literal = ipaddress.ip_address(lower_host)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(str(ip_literal)):
            return False, "Private or loopback IP addresses are blocked."
        return True, "ok"

    try:
        addr_info = socket.getaddrinfo(
            lower_host,
            parsed.port or (443 if parsed.scheme.lower() == "https" else 80),
            proto=socket.IPPROTO_TCP,
        )
    except socket.gaierror:
        return False, "Could not resolve hostname."
    if not addr_info:
        return False, "Hostname resolved to no addresses."
    for entry in addr_info:
        ip_str = str(entry[4][0])
        if _is_disallowed_ip(ip_str):
            return False, "Hostname resolves to a disallowed private or loopback IP."
    return True, "ok"


def verify_job_link(url: str, *, timeout: float = 4.0) -> dict[str, Any]:
    """Perform an SSRF-safe live reachability check on a job posting URL."""
    safe, reason = is_safe_public_url(url)
    if not safe:
        return {"url": url, "ok": False, "status_code": None, "reason": reason, "method": None}

    from .branding import user_agent

    headers = {"User-Agent": user_agent("JobHunterLinkChecker")}
    try:
        resp = requests.head(url, headers=headers, allow_redirects=False, timeout=timeout)
        method = "HEAD"
        if resp.status_code in (403, 405, 501):
            resp = requests.get(url, headers=headers, allow_redirects=False, timeout=timeout, stream=True)
            method = "GET"
            resp.close()
        is_redirect = resp.status_code in (301, 302, 303, 307, 308)
        ok = (200 <= resp.status_code < 400) or is_redirect
        return {
            "url": url,
            "ok": ok,
            "status_code": resp.status_code,
            "reason": "live" if ok else f"HTTP {resp.status_code}",
            "method": method,
        }
    except Exception as exc:
        return {
            "url": url,
            "ok": False,
            "status_code": None,
            "reason": f"unreachable ({type(exc).__name__})",
            "method": "HEAD",
        }


def _load_local_catalog_jobs(root_dir: Path | None = None) -> tuple[list[dict[str, Any]], str]:
    base = root_dir or Path(os.environ.get("JOBHUNT_ROOT") or Path(__file__).resolve().parent.parent)
    for rel in _DEFAULT_CACHE_FILES:
        path = base / rel
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, list) and data:
                    return data, str(rel)
                if isinstance(data, dict) and isinstance(data.get("jobs"), list) and data["jobs"]:
                    return data["jobs"], str(rel)
            except Exception:
                continue
    return [], ""


def clear_catalog_cache() -> None:
    """Clear the in-process Supabase catalog preview cache."""
    with _CATALOG_CACHE_LOCK:
        _CATALOG_CACHE.clear()


def _load_supabase_catalog_jobs(limit: int = 300) -> list[dict[str, Any]]:
    capped = max(1, min(int(limit), 500))
    now = time.monotonic()
    with _CATALOG_CACHE_LOCK:
        cached = _CATALOG_CACHE.get(capped)
        if cached and now < cached[1]:
            return list(cached[0])
    try:
        from .memory import SupabaseMemory

        mem = SupabaseMemory()
        if not mem.is_configured or not mem.service_key:
            return []
        rows = mem.get_public_catalog_jobs(limit=capped)
    except Exception:
        return []
    if rows:
        with _CATALOG_CACHE_LOCK:
            if len(_CATALOG_CACHE) >= _CATALOG_CACHE_MAX:
                oldest_key = min(_CATALOG_CACHE, key=lambda k: _CATALOG_CACHE[k][1])
                _CATALOG_CACHE.pop(oldest_key, None)
            _CATALOG_CACHE[capped] = (list(rows), now + _CATALOG_CACHE_TTL)
    return rows


def _load_catalog_jobs(root_dir: Path | None = None, *, limit: int = 300) -> tuple[list[dict[str, Any]], str]:
    local_jobs, local_source = _load_local_catalog_jobs(root_dir=root_dir)
    if local_jobs:
        return local_jobs, local_source

    supa_jobs = _load_supabase_catalog_jobs(limit=limit)
    if supa_jobs:
        return supa_jobs, "supabase"

    from .mock import fetch_all_mock

    mock_jobs = [
        {
            "job_id": j.job_id,
            "ats": j.ats,
            "company": j.company,
            "title": j.title,
            "location": j.location,
            "url": j.url,
            "posted_at": j.posted_at,
            "description": j.description,
        }
        for j in fetch_all_mock()
    ]
    return mock_jobs, "mock_sample"


def preview_catalog_matches(
    filters: dict[str, Any] | None = None,
    *,
    raw_jobs: list[dict[str, Any]] | None = None,
    limit: int = 10,
    root_dir: Path | None = None,
) -> dict[str, Any]:
    """Run zero-LLM deterministic prefilter preview against cached or Supabase catalog jobs."""
    source = "provided"
    if raw_jobs is None:
        raw_jobs, source = _load_catalog_jobs(root_dir=root_dir, limit=max(300, limit))

    job_objs: list[Job] = []
    for item in raw_jobs:
        raw_posted = item.get("posted_at") or item.get("updated_at")
        posted_str = str(raw_posted).strip() if raw_posted not in (None, "") else None
        job_objs.append(
            Job(
                job_id=str(item.get("job_id") or item.get("id") or ""),
                ats=str(item.get("ats") or "unknown"),
                company=str(item.get("company") or ""),
                title=str(item.get("title") or ""),
                location=str(item.get("location") or ""),
                url=str(item.get("url") or ""),
                description=str(item.get("description") or ""),
                posted_at=posted_str,
            )
        )

    matched = prefilter(job_objs, filters or {})
    total = len(job_objs)
    excluded = max(0, total - len(matched))
    exclusion_pct = round((excluded / total) * 100.0, 2) if total > 0 else 0.0

    preview_items = []
    for j in matched[: max(1, min(limit, 120))]:
        days_open = compute_days_open(j.posted_at)
        preview_items.append(
            {
                "job_id": j.job_id,
                "ats": j.ats,
                "company": j.company,
                "title": j.title,
                "location": j.location,
                "url": j.url,
                "days_open": days_open,
                "ghost_warning": is_ghost_job_warning(days_open),
            }
        )

    return {
        "source": source,
        "total_scanned": total,
        "matched_count": len(matched),
        "excluded_count": excluded,
        "exclusion_pct": exclusion_pct,
        "sample": preview_items,
        "jobs": preview_items,
    }


__all__ = [
    "GHOST_JOB_THRESHOLD_DAYS",
    "compute_description_hash",
    "compute_days_open",
    "is_ghost_job_warning",
    "normalize_job_record",
    "is_safe_public_url",
    "verify_job_link",
    "preview_catalog_matches",
    "clear_catalog_cache",
]
