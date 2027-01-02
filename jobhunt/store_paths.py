"""Filesystem path resolution, URL sanitization, and atomic replace helpers for Store."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import tempfile
import time
import urllib.parse
from pathlib import Path

logger = logging.getLogger(__name__)

_WRITABLE_DIR_CACHE: set[Path] = set()
_BLOCKED_HOSTS = frozenset({"localhost", "localhost.localdomain", "metadata.google.internal"})


def _is_safe_job_link(candidate: str) -> str | None:
    """Validate candidate URL strictly against scheme, control chars, and private/metadata hosts."""
    if not candidate or any(ch in candidate for ch in ('"', "'", "<", ">", "\x00", "\r", "\n", "\t", " ")):
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
        return None
    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTS or host.endswith((".local", ".localhost", ".internal", ".arpa")):
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        ip_v4 = getattr(ip, "ipv4_mapped", None)
        target_ip = ip_v4 if ip_v4 is not None else ip
        if (
            target_ip.is_private
            or target_ip.is_loopback
            or target_ip.is_link_local
            or target_ip.is_multicast
            or target_ip.is_reserved
            or target_ip.is_unspecified
        ):
            return None
    return candidate


def sanitize_job_url(
    url: str | None,
    ats: str = "",
    job_id: str = "",
    company: str = "",
    title: str = "",
) -> str:
    """Ensure every job has a valid, safe HTTP/HTTPS apply URL."""
    clean = (url or "").strip()
    if clean and clean != "#":
        low = clean.lower()
        if not low.startswith(("javascript:", "data:", "vbscript:", "file:")):
            if low.startswith(("http://", "https://")):
                safe = _is_safe_job_link(clean)
                if safe:
                    return safe
            elif "." in clean and not clean.startswith(("/", "#")):
                safe = _is_safe_job_link(f"https://{clean}")
                if safe:
                    return safe

    effective_id = job_id or ""
    if ":" in effective_id:
        parts = effective_id.split(":", 2)
        ats_name = (ats or parts[0]).lower()
        slug = urllib.parse.quote(parts[1] if len(parts) > 1 else "", safe="._-")
        raw_id = urllib.parse.quote(parts[2] if len(parts) > 2 else "", safe="._-")

        if ats_name == "greenhouse" and slug and raw_id:
            return f"https://boards.greenhouse.io/{slug}/jobs/{raw_id}"
        elif ats_name == "lever" and slug and raw_id:
            return f"https://jobs.lever.co/{slug}/{raw_id}"
        elif ats_name == "ashby" and slug and raw_id:
            return f"https://jobs.ashbyhq.com/{slug}/{raw_id}"
        elif ats_name == "workable" and slug and raw_id:
            return f"https://apply.workable.com/{slug}/j/{raw_id}/"
        elif ats_name == "smartrecruiters" and slug and raw_id:
            return f"https://jobs.smartrecruiters.com/{slug}/{raw_id}"
        elif ats_name == "bamboohr" and slug and raw_id:
            return f"https://{slug}.bamboohr.com/careers/{raw_id}"
        elif ats_name == "recruitee" and slug and raw_id:
            return f"https://{slug}.recruitee.com/o/{raw_id}"
        elif ats_name in ("breezy", "breezyhr") and slug and raw_id:
            return f"https://{slug}.breezy.hr/p/{raw_id}"
        elif ats_name == "pinpoint" and slug and raw_id:
            return f"https://{slug}.pinpoint.work/en/postings/{raw_id}"

    query = f"{company} {title}".strip()
    if not query:
        query = "software engineering"
    full_query = f"{query} jobs apply"
    return f"https://www.google.com/search?q={urllib.parse.quote_plus(full_query)}"


def get_writable_path(path: str | Path) -> Path:
    """Resolve a path that is writable in read-only environments (like Vercel serverless)."""
    target = Path(path)
    is_vercel = os.environ.get("VERCEL") == "1"

    if is_vercel:
        tmp_dir = Path(tempfile.gettempdir()) / "jobhunt"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        return tmp_dir / target.name

    parent = target.parent if target.parent != Path(".") else Path.cwd()

    if parent in _WRITABLE_DIR_CACHE:
        return target

    parent_writable = True
    try:
        parent.mkdir(parents=True, exist_ok=True)
        test_file = parent / ".writable_test"
        test_file.touch()
        test_file.unlink()
        parent_writable = True
    except (PermissionError, OSError):
        parent_writable = False

    if parent_writable:
        _WRITABLE_DIR_CACHE.add(parent)
        return target
    else:
        tmp_dir = Path(tempfile.gettempdir()) / "jobhunt"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        return tmp_dir / target.name


def get_user_profile_path(path: str | Path, user_email: str | None) -> Path:
    """Return a profile cache path isolated to one authenticated user."""
    target = Path(path)
    if not user_email or user_email == "developer@local":
        return get_writable_path(target)
    user_hash = hashlib.md5(user_email.strip().lower().encode("utf-8")).hexdigest()[:12]
    scoped_name = f"{target.stem}_{user_hash}{target.suffix}"
    return get_writable_path(target.with_name(scoped_name))


def _atomic_replace(src: Path, dst: Path, retries: int = 4, delay: float = 0.05) -> None:
    """Safely replace dst with src, retrying transient Windows file locks."""
    for attempt in range(retries):
        try:
            os.replace(src, dst)
            return
        except OSError:
            if attempt < retries - 1:
                time.sleep(delay)
            else:
                try:
                    dst.write_bytes(src.read_bytes())
                    src.unlink(missing_ok=True)
                except Exception:
                    os.replace(src, dst)
