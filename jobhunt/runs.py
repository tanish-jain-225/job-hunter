"""Idempotent pipeline run orchestration & pluggable zero-cost queue backends.

Supported RUN_QUEUE_BACKEND values:
  - auto (default): qstash -> github_actions -> local
  - qstash: Upstash QStash HTTP push queue (Free: 1,000 messages/day)
  - github_actions: GitHub Actions workflow_dispatch (Free on public repos)
  - local: Thread-safe in-memory run ledger for local dev & tests
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import threading
import time
import uuid
from typing import Any

import requests

logger = logging.getLogger(__name__)

_RUNS_LOCK = threading.Lock()
_LOCAL_RUNS: dict[str, dict[str, Any]] = {}
_IDEMPOTENCY_INDEX: dict[tuple[str, str], str] = {}
_MAX_LOCAL_RUNS = 500


def resolve_queue_backend() -> str:
    """Resolve active async run queue backend from environment."""
    configured = (os.environ.get("RUN_QUEUE_BACKEND") or "auto").strip().lower()
    if configured in ("qstash", "github_actions", "local"):
        return configured
    if (os.environ.get("QSTASH_TOKEN") or "").strip():
        return "qstash"
    if (os.environ.get("GH_DISPATCH_TOKEN") or os.environ.get("GITHUB_DISPATCH_TOKEN") or "").strip():
        return "github_actions"
    return "local"


def _prune_local_runs_unlocked() -> None:
    if len(_LOCAL_RUNS) <= _MAX_LOCAL_RUNS:
        return
    oldest = sorted(_LOCAL_RUNS.items(), key=lambda kv: float(kv[1].get("created_at", 0.0)))
    for run_id, run in oldest[: len(_LOCAL_RUNS) - _MAX_LOCAL_RUNS]:
        idem = run.get("idempotency_key")
        owner = str(run.get("user_email") or "")
        if idem:
            _IDEMPOTENCY_INDEX.pop((owner, str(idem)), None)
        _LOCAL_RUNS.pop(run_id, None)


def _dispatch_qstash(run: dict[str, Any]) -> tuple[bool, str]:
    token = (os.environ.get("QSTASH_TOKEN") or "").strip()
    target_url = (os.environ.get("QSTASH_TARGET_URL") or "").strip()
    if not target_url:
        base = (os.environ.get("APP_BASE_URL") or "").strip().rstrip("/")
        if base:
            target_url = f"{base}/api/webhooks/qstash"
    if not token or not target_url:
        return False, "QSTASH_TOKEN or QSTASH_TARGET_URL/APP_BASE_URL not configured"

    qstash_base = (os.environ.get("QSTASH_URL") or "https://qstash.upstash.io").strip().rstrip("/")
    url = f"{qstash_base}/v2/publish/{target_url}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Upstash-Retries": "2",
    }
    if run.get("idempotency_key"):
        headers["Upstash-Deduplication-Id"] = str(run["idempotency_key"])[:128]
    try:
        resp = requests.post(url, json=run, headers=headers, timeout=10)
        if 200 <= resp.status_code < 300:
            return True, "qstash"
        return False, f"QStash HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        return False, f"QStash dispatch failed: {type(exc).__name__}"


def _dispatch_github_actions(run: dict[str, Any]) -> tuple[bool, str]:
    from .branding import get_github_repo

    token = (os.environ.get("GH_DISPATCH_TOKEN") or os.environ.get("GITHUB_DISPATCH_TOKEN") or "").strip()
    repo = get_github_repo()
    workflow = (os.environ.get("GITHUB_DAILY_WORKFLOW") or "daily.yml").strip()
    ref = (os.environ.get("GITHUB_WORKFLOW_REF") or "main").strip()
    if not token:
        return False, "GH_DISPATCH_TOKEN is not configured"
    if not repo:
        return False, "GITHUB_REPOSITORY is not configured"
    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/dispatches"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = {
        "ref": ref,
        "inputs": {
            "user_email": str(run.get("user_email") or ""),
            "run_id": str(run.get("run_id") or ""),
        },
    }
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        if resp.status_code in (201, 204):
            return True, "github_actions"
        return False, f"GitHub dispatch HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        return False, f"GitHub dispatch failed: {type(exc).__name__}"


def create_run(
    user_email: str,
    *,
    idempotency_key: str | None = None,
    payload: dict[str, Any] | None = None,
    backend: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Create or return an existing idempotent pipeline run record.

    Returns (run_dict, created_bool).
    """
    owner = user_email.strip().lower()
    clean_idem = (idempotency_key or "").strip()[:128] or None
    now = time.time()

    with _RUNS_LOCK:
        if clean_idem and (owner, clean_idem) in _IDEMPOTENCY_INDEX:
            existing_id = _IDEMPOTENCY_INDEX[(owner, clean_idem)]
            existing = _LOCAL_RUNS.get(existing_id)
            if existing is not None:
                return dict(existing), False

        selected_backend = (backend or resolve_queue_backend()).strip().lower()
        run_id = f"run_{uuid.uuid4().hex[:16]}"
        record: dict[str, Any] = {
            "run_id": run_id,
            "user_email": owner,
            "status": "queued",
            "queue_backend": selected_backend,
            "idempotency_key": clean_idem,
            "attempt_count": 0,
            "payload": payload or {},
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
            "error": None,
        }
        _LOCAL_RUNS[run_id] = record
        if clean_idem:
            _IDEMPOTENCY_INDEX[(owner, clean_idem)] = run_id
        _prune_local_runs_unlocked()

    if selected_backend == "qstash":
        ok, detail = _dispatch_qstash(record)
        if not ok:
            logger.warning("QStash dispatch unavailable (%s); keeping run %s local", detail, run_id)
            update_run(run_id, queue_backend="local", error=detail)
    elif selected_backend == "github_actions":
        ok, detail = _dispatch_github_actions(record)
        if not ok:
            logger.warning("GitHub Actions dispatch unavailable (%s); keeping run %s local", detail, run_id)
            update_run(run_id, queue_backend="local", error=detail)

    final = get_run(run_id, user_email=owner) or record
    return final, True


def get_run(run_id: str, *, user_email: str | None = None) -> dict[str, Any] | None:
    """Fetch a run record by ID, optionally enforcing owner isolation."""
    with _RUNS_LOCK:
        run = _LOCAL_RUNS.get(run_id)
        if run is None:
            return None
        if user_email is not None and run.get("user_email") != user_email.strip().lower():
            return None
        return dict(run)


def list_runs(user_email: str, limit: int = 20) -> list[dict[str, Any]]:
    """List recent runs for a user, newest first."""
    owner = user_email.strip().lower()
    with _RUNS_LOCK:
        matches = [dict(r) for r in _LOCAL_RUNS.values() if r.get("user_email") == owner]
    matches.sort(key=lambda r: float(r.get("created_at", 0.0)), reverse=True)
    return matches[: max(1, min(limit, 100))]


def update_run(run_id: str, **updates: Any) -> dict[str, Any] | None:
    """Update mutable run fields in the run ledger."""
    allowed = {"status", "queue_backend", "attempt_count", "completed_at", "error", "stats"}
    with _RUNS_LOCK:
        run = _LOCAL_RUNS.get(run_id)
        if run is None:
            return None
        for key, value in updates.items():
            if key in allowed:
                run[key] = value
        run["updated_at"] = time.time()
        return dict(run)


def verify_qstash_signature(raw_body: bytes, signature: str, signing_key: str) -> bool:
    """Verify QStash HMAC-SHA256 webhook signature (constant-time compare).

    Accepts either raw hex digest or base64url digest of HMAC-SHA256(signing_key, raw_body).
    """
    if not signing_key or not signature:
        return False
    digest = hmac.new(signing_key.encode("utf-8"), raw_body, hashlib.sha256).digest()
    clean_sig = signature.strip()
    if hmac.compare_digest(clean_sig.lower(), digest.hex().lower()):
        return True
    b64url = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    b64std = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(clean_sig, b64url) or hmac.compare_digest(clean_sig, b64std)


def reset_local_runs() -> None:
    """Clear the local run ledger (intended for unit tests)."""
    with _RUNS_LOCK:
        _LOCAL_RUNS.clear()
        _IDEMPOTENCY_INDEX.clear()


__all__ = [
    "resolve_queue_backend",
    "create_run",
    "get_run",
    "list_runs",
    "update_run",
    "verify_qstash_signature",
    "reset_local_runs",
]
