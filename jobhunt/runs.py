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
    from . import branding

    configured = (os.environ.get("RUN_QUEUE_BACKEND") or "auto").strip().lower()
    if configured in ("qstash", "github_actions", "local"):
        return configured
    if (os.environ.get("QSTASH_TOKEN") or "").strip():
        return "qstash"
    if (
        (
            os.environ.get("GH_DISPATCH_TOKEN")
            or os.environ.get("GITHUB_DISPATCH_TOKEN")
            or os.environ.get("GH_TOKEN")
            or os.environ.get("GITHUB_TOKEN")
            or ""
        ).strip()
        and branding.get_github_repo()
    ):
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

    token = (
        os.environ.get("GH_DISPATCH_TOKEN")
        or os.environ.get("GITHUB_DISPATCH_TOKEN")
        or os.environ.get("GH_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or ""
    ).strip()
    repo = get_github_repo()
    workflow = (os.environ.get("GITHUB_DAILY_WORKFLOW") or "daily.yml").strip()
    ref = (os.environ.get("GITHUB_WORKFLOW_REF") or "main").strip()
    if not token:
        return False, "GH_DISPATCH_TOKEN or GH_TOKEN is not configured"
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
            "mode": "user",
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


def _get_memory():
    """Return SupabaseMemory instance when cloud persistence is configured."""
    try:
        from .memory import SupabaseMemory

        mem = SupabaseMemory()
        return mem if mem.is_configured else None
    except Exception:
        return None


def create_run(
    user_email: str,
    *,
    idempotency_key: str | None = None,
    payload: dict[str, Any] | None = None,
    backend: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Create or return an existing idempotent pipeline run record.

    Persists to Supabase ``user_pipeline_runs`` when configured so runs survive
    serverless cold starts; otherwise uses the thread-safe local ledger.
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

    mem = _get_memory()
    if mem is not None and clean_idem:
        remote_existing = mem.get_run_by_idempotency(owner, clean_idem)
        if remote_existing is not None:
            return remote_existing, False

    with _RUNS_LOCK:
        # Re-check local idempotency index after remote lookup to prevent TOCTOU races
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

    if mem is not None:
        mem.upsert_run_record(record)

    if selected_backend == "qstash":
        ok, detail = _dispatch_qstash(record)
        if not ok:
            logger.warning("QStash dispatch unavailable (%s); marking run %s failed", detail, run_id)
            update_run(run_id, status="dispatch_failed", queue_backend="qstash", error=detail)
    elif selected_backend == "github_actions":
        ok, detail = _dispatch_github_actions(record)
        if not ok:
            logger.warning("GitHub Actions dispatch unavailable (%s); marking run %s failed", detail, run_id)
            update_run(run_id, status="dispatch_failed", queue_backend="github_actions", error=detail)

    final = get_run(run_id, user_email=owner) or record
    return final, True


def get_run(run_id: str, *, user_email: str | None = None) -> dict[str, Any] | None:
    """Fetch a run record by ID, optionally enforcing owner isolation."""
    owner_filter = user_email.strip().lower() if user_email is not None else None
    with _RUNS_LOCK:
        run = _LOCAL_RUNS.get(run_id)
        if run is not None:
            if owner_filter is not None and run.get("user_email") != owner_filter:
                return None
            return dict(run)
    mem = _get_memory()
    if mem is not None:
        return mem.get_run_record(run_id, user_email=owner_filter)
    return None


def _to_epoch(value: Any) -> float:
    """Normalize float epoch or ISO-8601 string timestamp to UTC epoch seconds."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    raw = str(value).strip()
    if not raw:
        return 0.0
    try:
        return float(raw)
    except ValueError as exc:
        logger.debug("Timestamp %r not numeric float: %s", raw, exc)
    try:
        from datetime import datetime, timezone

        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return 0.0


def list_runs(user_email: str, limit: int = 20, *, since_iso: str | None = None) -> list[dict[str, Any]]:
    """List recent runs for a user, newest first (merges local and persisted rows)."""
    owner = user_email.strip().lower()
    capped = max(1, min(limit, 100))
    cutoff_epoch = _to_epoch(since_iso) if since_iso else None
    merged: dict[str, dict[str, Any]] = {}
    mem = _get_memory()
    if mem is not None:
        for row in mem.list_run_records(owner, limit=capped, since_iso=since_iso):
            if row.get("run_id"):
                merged[str(row["run_id"])] = row
    with _RUNS_LOCK:
        for rid, r in _LOCAL_RUNS.items():
            if r.get("user_email") == owner:
                if cutoff_epoch is not None and _to_epoch(r.get("created_at")) < cutoff_epoch:
                    continue
                merged[rid] = dict(r)
    matches = list(merged.values())
    matches.sort(key=lambda r: _to_epoch(r.get("created_at")), reverse=True)
    return matches[:capped]


def update_run(run_id: str, **updates: Any) -> dict[str, Any] | None:
    """Update mutable run fields in the run ledger and persist to Supabase when configured."""
    allowed = {"status", "queue_backend", "attempt_count", "completed_at", "error", "stats"}
    updated: dict[str, Any] | None = None
    with _RUNS_LOCK:
        run = _LOCAL_RUNS.get(run_id)
        if run is not None:
            for key, value in updates.items():
                if key in allowed:
                    run[key] = value
            run["updated_at"] = time.time()
            updated = dict(run)
    mem = _get_memory()
    if updated is not None and mem is not None:
        mem.upsert_run_record(updated)
    elif updated is None and mem is not None:
        remote = mem.get_run_record(run_id)
        if remote is not None:
            for key, value in updates.items():
                if key in allowed:
                    remote[key] = value
            mem.upsert_run_record(remote)
            updated = remote
    return updated


def verify_qstash_signature(raw_body: bytes, signature: str, signing_key: str) -> bool:
    """Verify Upstash QStash signature (HS256 JWT with body hash, or HMAC-SHA256 fallback).

    Upstash QStash sends a signed HS256 JWT in ``Upstash-Signature`` whose ``body`` claim
    contains the base64url SHA-256 hash of the raw request body. For simple test/custom
    hooks, a raw hex or base64(url) HMAC-SHA256 digest is also accepted.
    """
    if not signing_key or not signature:
        return False
    clean_sig = signature.strip()
    # 1. Real Upstash QStash JWT verification (3 dot-separated segments)
    if clean_sig.count(".") == 2:
        try:
            import jwt as pyjwt

            claims = pyjwt.decode(
                clean_sig,
                signing_key,
                algorithms=["HS256"],
                options={"require": ["exp"], "verify_aud": False},
            )
            iss = str(claims.get("iss") or "")
            if iss.lower() != "upstash":
                return False
            body_claim = str(claims.get("body") or "")
            if not body_claim:
                return False
            body_hash = hashlib.sha256(raw_body).digest()
            b64url_hash = base64.urlsafe_b64encode(body_hash).decode("ascii").rstrip("=")
            b64std_hash = base64.b64encode(body_hash).decode("ascii")
            clean_claim = body_claim.rstrip("=")
            if not (
                hmac.compare_digest(clean_claim, b64url_hash)
                or hmac.compare_digest(body_claim, b64std_hash)
            ):
                return False
            return True
        except Exception:
            return False

    # 2. Fallback: raw HMAC-SHA256 hex or base64(url) digest
    digest = hmac.new(signing_key.encode("utf-8"), raw_body, hashlib.sha256).digest()
    if hmac.compare_digest(clean_sig.lower(), digest.hex().lower()):
        return True
    b64url = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    b64std = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(clean_sig, b64url) or hmac.compare_digest(clean_sig, b64std)


def delete_user_runs(user_email: str) -> int:
    """Remove all in-memory run records and idempotency keys for a user."""
    owner = (user_email or "").strip().lower()
    removed = 0
    with _RUNS_LOCK:
        stale_ids = [rid for rid, r in _LOCAL_RUNS.items() if r.get("user_email") == owner]
        for rid in stale_ids:
            run = _LOCAL_RUNS.pop(rid, None)
            if run and run.get("idempotency_key"):
                _IDEMPOTENCY_INDEX.pop((owner, str(run["idempotency_key"])), None)
            removed += 1
        stale_keys = [k for k in _IDEMPOTENCY_INDEX if k[0] == owner]
        for k in stale_keys:
            _IDEMPOTENCY_INDEX.pop(k, None)
    return removed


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
