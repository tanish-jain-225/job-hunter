"""Account lifecycle, GDPR data export/deletion, email verification, unsubscribe, and run queue routes."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

from flask import Blueprint, jsonify, make_response, request

from ... import cli, email_providers, runs
from ...auth import is_admin_email, require_admin, require_auth
from ...memory import SupabaseMemory
from ...observability import capture_event
from ...store import Store, get_user_profile_path
from ..state import enforce_rate_limit, get_current_user_context, get_user_profile

logger = logging.getLogger(__name__)

account_bp = Blueprint("account", __name__)

# Thread-safe local fallbacks for zero-Supabase/dev mode & unit tests
_STATE_LOCK = threading.Lock()
_EMAIL_VERIFIED: dict[str, bool] = {}
_EMAIL_SUPPRESSIONS: dict[str, str] = {}


def is_email_suppressed(email: str) -> bool:
    """Check whether an email address has been unsubscribed, bounced, or complained."""
    clean = (email or "").strip().lower()
    with _STATE_LOCK:
        if clean in _EMAIL_SUPPRESSIONS:
            return True
    memory = SupabaseMemory()
    if memory.is_configured:
        return memory.is_email_suppressed(clean)
    return False


def record_email_suppression(email: str, reason: str = "unsubscribe", source: str = "user") -> None:
    """Record a suppression entry locally and best-effort in Supabase if configured."""
    clean = (email or "").strip().lower()
    if not clean:
        return
    with _STATE_LOCK:
        _EMAIL_SUPPRESSIONS[clean] = reason
    memory = SupabaseMemory()
    if memory.is_configured:
        memory.suppress_email(clean, reason=reason, source=source)


def reset_account_local_state() -> None:
    """Reset in-memory account state (intended for unit tests)."""
    with _STATE_LOCK:
        _EMAIL_VERIFIED.clear()
        _EMAIL_SUPPRESSIONS.clear()


@account_bp.route("/api/account/export", methods=["GET"])
@require_auth
def api_account_export():
    """Export all data held for the authenticated user as a downloadable JSON archive."""
    enforce_rate_limit("10 per hour")
    email, token = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401

    cfg = cli._cfg(raise_on_error=False)
    profile = get_user_profile(cfg, email, token)
    st = Store(cfg.get("seen_file", "state/seen.json"), user_email=email, token=token)
    user_runs = runs.list_runs(email, limit=100)

    with _STATE_LOCK:
        verified = _EMAIL_VERIFIED.get(email.lower(), False)
        suppressed = email.lower() in _EMAIL_SUPPRESSIONS

    from .jobs import get_user_feedback_list

    memory = SupabaseMemory(token=token)
    feedback_items = memory.get_job_feedback(email, token=token) if memory.is_configured else []
    if not feedback_items:
        feedback_items = get_user_feedback_list(email)

    payload = {
        "schema_version": "2.0",
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "account": {
            "email": email,
            "is_admin": is_admin_email(email),
            "notification_email_verified": verified,
            "email_suppressed": suppressed,
        },
        "profile": profile,
        "tracked_jobs": st.data,
        "feedback": feedback_items,
        "pipeline_runs": user_runs,
    }
    resp = make_response(json.dumps(payload, indent=2, default=str))
    resp.headers["Content-Type"] = "application/json; charset=utf-8"
    resp.headers["Content-Disposition"] = 'attachment; filename="job-hunter-export.json"'
    capture_event("account_exported", email)
    return resp


@account_bp.route("/api/account", methods=["DELETE"])
@require_auth
def api_account_delete():
    """Delete authenticated user's profile, tracked jobs, and local cached state."""
    enforce_rate_limit("5 per hour")
    email, token = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401

    data = request.get_json(silent=True) or {}
    confirm = str(data.get("confirm") or "").strip()
    if confirm != "DELETE":
        return (
            jsonify(
                {
                    "status": "error",
                    "message": 'Confirmation required. Send JSON body {"confirm": "DELETE"}.',
                }
            ),
            400,
        )

    cfg = cli._cfg(raise_on_error=False)
    profile_path = get_user_profile_path(cfg.get("profile_file", "profile.json"), email)
    seen_path = get_user_profile_path(cfg.get("seen_file", "state/seen.json"), email)
    for path in (profile_path, seen_path):
        try:
            if path.is_file():
                path.unlink()
        except Exception as exc:
            logger.warning("Could not remove local file %s: %s", path, exc)

    memory = SupabaseMemory(token=token)
    remote_deleted = False
    if memory.is_configured:
        try:
            delete_fn = getattr(memory, "delete_user_data", None)
            if callable(delete_fn):
                remote_deleted = bool(delete_fn(email, token=token))
            else:
                memory.upsert_user_profile(
                    email,
                    {"name": "", "profile_json": {}, "custom_companies": [], "email_alerts_enabled": False},
                    token=token,
                )
                remote_deleted = True
        except Exception as exc:
            logger.warning("Remote account deletion warning for %s: %s", email, type(exc).__name__)

    with _STATE_LOCK:
        _EMAIL_VERIFIED.pop(email.lower(), None)
        _EMAIL_SUPPRESSIONS.pop(email.lower(), None)

    capture_event("account_deleted", email)
    return jsonify(
        {
            "status": "success",
            "message": "Your Job Hunter account data has been deleted.",
            "remote_deleted": remote_deleted,
        }
    )


@account_bp.route("/api/email/verify/request", methods=["POST"])
@require_auth
def api_email_verify_request():
    """Send (or generate in dev mode) a signed email verification link."""
    enforce_rate_limit("5 per hour")
    email, _ = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401

    token_str = email_providers.sign_action_token("verify_email", email, ttl_seconds=86400 * 2)
    verify_url = email_providers.build_verify_url(email) or f"/api/email/verify?token={token_str}"
    html = (
        f"<p>Verify your email for Job Hunter daily briefings:</p>"
        f'<p><a href="{verify_url}">Confirm email address</a></p>'
        f"<p>This link expires in 48 hours.</p>"
    )
    ok, detail = email_providers.send_email("Verify your Job Hunter email", html, to_addr=email)
    return jsonify(
        {
            "status": "success" if ok else "error",
            "message": "Verification email dispatched." if ok else f"Could not send email: {detail}",
            "provider": detail if ok else None,
        }
    ), 200 if ok else 502


@account_bp.route("/api/email/verify", methods=["GET"])
def api_email_verify_confirm():
    """Confirm an email address from a signed verification link."""
    token_str = str(request.args.get("token") or "").strip()
    email = email_providers.verify_action_token(token_str, "verify_email")
    if not email:
        return jsonify({"status": "error", "message": "Invalid or expired verification link."}), 400
    with _STATE_LOCK:
        _EMAIL_VERIFIED[email] = True
    memory = SupabaseMemory()
    if memory.is_configured:
        memory.set_email_verified(email, verified=True)
        memory.record_audit_event("email_verified", user_email=email)
    capture_event("email_verified", email)
    return jsonify({"status": "success", "message": "Email verified successfully.", "email": email})


@account_bp.route("/api/unsubscribe", methods=["GET", "POST"])
def api_unsubscribe():
    """RFC 8058 one-click HTTPS unsubscribe endpoint (supports POST & GET)."""
    token_str = str(request.args.get("token") or request.form.get("token") or "").strip()
    if not token_str and request.is_json:
        body = request.get_json(silent=True) or {}
        token_str = str(body.get("token") or "").strip()
    email = email_providers.verify_action_token(token_str, "unsubscribe")
    if not email:
        return jsonify({"status": "error", "message": "Invalid or expired unsubscribe token."}), 400

    record_email_suppression(email, reason="unsubscribe")
    capture_event("email_unsubscribed", email)
    if request.method == "GET":
        html = (
            "<!doctype html><html><head><title>Unsubscribed — Job Hunter</title></head>"
            "<body style='font-family:Inter,sans-serif;max-width:520px;margin:80px auto;padding:24px;'>"
            "<h1>You are unsubscribed</h1>"
            "<p>Daily email briefings have been paused for this address. "
            "You can re-enable alerts anytime inside Profile Settings.</p>"
            "<p><a href='/'>Return to Job Hunter</a></p></body></html>"
        )
        return make_response(html, 200, {"Content-Type": "text/html; charset=utf-8"})
    return jsonify({"status": "success", "message": "Unsubscribed successfully.", "email": email})


@account_bp.route("/api/webhooks/email", methods=["POST"])
def api_email_webhook():
    """Receive bounce/complaint webhooks from Resend/Brevo and suppress affected emails."""
    secret = (os.environ.get("EMAIL_WEBHOOK_SECRET") or "").strip()
    sig = request.headers.get("X-Webhook-Signature") or request.headers.get("Svix-Signature") or ""
    raw_body = request.get_data() or b""
    if not secret or not email_providers.verify_email_webhook_signature(raw_body, sig, secret):
        return jsonify({"status": "error", "message": "Invalid webhook signature."}), 401

    payload: dict[str, Any] = request.get_json(silent=True) or {}
    event_type = str(payload.get("type") or payload.get("event") or "").lower()
    email = str(payload.get("email") or (payload.get("data") or {}).get("to") or "").strip().lower()
    if isinstance((payload.get("data") or {}).get("to"), list) and payload["data"]["to"]:
        email = str(payload["data"]["to"][0]).strip().lower()

    if email and any(tok in event_type for tok in ("bounce", "complaint", "spam", "unsubscribe")):
        record_email_suppression(email, reason=event_type[:64], source="webhook")
        return jsonify({"status": "success", "suppressed": True, "email": email})
    return jsonify({"status": "success", "suppressed": False})


@account_bp.route("/api/runs", methods=["POST"])
@require_auth
def api_create_run():
    """Enqueue an idempotent asynchronous pipeline run for the authenticated user."""
    enforce_rate_limit("20 per hour")
    email, _ = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401

    idem_key = request.headers.get("Idempotency-Key") or None
    data = request.get_json(silent=True) or {}
    run, created = runs.create_run(email, idempotency_key=idem_key, payload=data if isinstance(data, dict) else {})
    return jsonify({"status": "success", "created": created, "run": run}), 202 if created else 200


@account_bp.route("/api/runs", methods=["GET"])
@require_auth
def api_list_runs():
    """List recent pipeline runs for the authenticated user."""
    email, _ = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    limit_raw = request.args.get("limit", "20")
    limit = int(limit_raw) if limit_raw.isdigit() else 20
    return jsonify({"status": "success", "runs": runs.list_runs(email, limit=limit)})


@account_bp.route("/api/runs/<run_id>", methods=["GET"])
@require_auth
def api_get_run(run_id: str):
    """Fetch status of a single run owned by the authenticated user."""
    email, _ = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    run = runs.get_run(run_id, user_email=email)
    if not run:
        return jsonify({"status": "error", "message": "Run not found."}), 404
    return jsonify({"status": "success", "run": run})


@account_bp.route("/api/webhooks/qstash", methods=["POST"])
def api_qstash_webhook():
    """Receive QStash signed callback and update run status."""
    signing_key = (os.environ.get("QSTASH_CURRENT_SIGNING_KEY") or os.environ.get("QSTASH_SIGNING_KEY") or "").strip()
    sig = request.headers.get("Upstash-Signature") or request.headers.get("X-QStash-Signature") or ""
    raw_body = request.get_data() or b""
    if not signing_key or not runs.verify_qstash_signature(raw_body, sig, signing_key):
        return jsonify({"status": "error", "message": "Invalid QStash signature."}), 401

    payload = request.get_json(silent=True) or {}
    run_id = str(payload.get("run_id") or "").strip()
    if not run_id:
        return jsonify({"status": "error", "message": "run_id is required."}), 400
    updated = runs.update_run(run_id, status="running", attempt_count=int(payload.get("attempt_count", 0)) + 1)
    if not updated:
        return jsonify({"status": "error", "message": "Run not found."}), 404
    return jsonify({"status": "success", "run": updated})


@account_bp.route("/api/admin/overview", methods=["GET"])
@require_admin
def api_admin_overview():
    """Admin-only operational summary restricted to ADMIN_EMAILS."""
    from ... import billing, branding, email_providers, runs as run_mod
    from ...auth import get_admin_emails

    is_vercel = os.environ.get("VERCEL") == "1"
    memory = SupabaseMemory()
    stats = memory.get_platform_stats() if memory.is_configured else {}

    return jsonify(
        {
            "status": "success",
            "admin_email": (get_current_user_context()[0] or "").lower(),
            "admin_count": len(get_admin_emails()),
            "app_name": branding.get_app_name(),
            "app_base_url": branding.get_app_base_url(),
            "github_repo": branding.get_github_repo(),
            "email_provider": email_providers.resolve_email_provider(),
            "queue_backend": run_mod.resolve_queue_backend(),
            "analytics_backend": "vercel" if is_vercel else "none",
            "billing_enabled": billing.is_billing_enabled(),
            "redis_configured": bool(
                (os.environ.get("UPSTASH_REDIS_URL") or os.environ.get("RATELIMIT_STORAGE_URI") or "").strip()
            ),
            "groq_configured": bool((os.environ.get("GROQ_API_KEY") or "").strip()),
            "gemini_configured": bool((os.environ.get("GEMINI_API_KEY") or "").strip()),
            "stats": stats,
        }
    )
