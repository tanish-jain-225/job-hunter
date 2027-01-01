"""Pluggable zero-cost transactional email adapter + signed RFC 8058 tokens.

Supported EMAIL_PROVIDER values:
  - auto (default): resend -> brevo -> smtp -> console
  - resend: Resend HTTP API (Free: 100/day, 3,000/mo)
  - brevo: Brevo HTTP API (Free: 300/day, ~9,000/mo)
  - smtp: Existing SMTPSession (Gmail / Workspace / SES / custom SMTP)
  - console: Safe dry-run logger (no external send)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any

import requests

from . import mailer

logger = logging.getLogger(__name__)


def _token_secret() -> bytes:
    raw = (
        os.environ.get("EMAIL_TOKEN_SECRET")
        or os.environ.get("FLASK_SECRET_KEY")
        or os.environ.get("SUPABASE_JWT_SECRET")
        or "jobhunt-local-dev-token-secret"
    )
    return raw.encode("utf-8")


def sign_action_token(purpose: str, email: str, ttl_seconds: int = 86400 * 30) -> str:
    """Create a URL-safe HMAC-SHA256 signed token for email verification or unsubscribe."""
    payload = {
        "p": purpose,
        "e": email.strip().lower(),
        "exp": int(time.time()) + ttl_seconds,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_token_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_action_token(token: str, expected_purpose: str) -> str | None:
    """Validate signature, expiration, and purpose; return lowercase email or None."""
    if not token or "." not in token:
        return None
    b64, sig = token.rsplit(".", 1)
    expected_sig = hmac.new(_token_secret(), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception:
        return None
    if payload.get("p") != expected_purpose:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    email = str(payload.get("e") or "").strip().lower()
    return email or None


def build_unsubscribe_url(email: str) -> str | None:
    """Build real HTTPS RFC 8058 one-click unsubscribe URL when APP_BASE_URL is configured."""
    base = (os.environ.get("APP_BASE_URL") or "").strip().rstrip("/")
    if not base:
        return None
    tok = sign_action_token("unsubscribe", email, ttl_seconds=86400 * 365)
    return f"{base}/api/unsubscribe?token={tok}"


def build_verify_url(email: str) -> str | None:
    """Build signed email-verification URL when APP_BASE_URL is configured."""
    base = (os.environ.get("APP_BASE_URL") or "").strip().rstrip("/")
    if not base:
        return None
    tok = sign_action_token("verify_email", email, ttl_seconds=86400 * 2)
    return f"{base}/api/email/verify?token={tok}"


def resolve_email_provider() -> str:
    """Determine active email delivery provider from environment."""
    configured = (os.environ.get("EMAIL_PROVIDER") or "auto").strip().lower()
    if configured in ("resend", "brevo", "smtp", "console"):
        return configured
    if (os.environ.get("RESEND_API_KEY") or "").strip():
        return "resend"
    if (os.environ.get("BREVO_API_KEY") or "").strip():
        return "brevo"
    smtp_pass = (os.environ.get("SMTP_PASS") or "").strip()
    if smtp_pass and "your-gmail" not in smtp_pass and "paste-your" not in smtp_pass:
        return "smtp"
    return "console"


def _send_via_resend(to_addr: str, subject: str, html_body: str, unsub_url: str | None) -> tuple[bool, str]:
    api_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    from_addr = (os.environ.get("EMAIL_FROM") or "Job Hunter <onboarding@resend.dev>").strip()
    if not api_key:
        return False, "RESEND_API_KEY is not configured."
    headers: dict[str, str] = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload: dict[str, Any] = {
        "from": from_addr,
        "to": [to_addr],
        "subject": subject,
        "html": html_body,
    }
    if unsub_url:
        payload["headers"] = {
            "List-Unsubscribe": f"<{unsub_url}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
    resp = requests.post("https://api.resend.com/emails", json=payload, headers=headers, timeout=15)
    if 200 <= resp.status_code < 300:
        return True, "resend"
    return False, f"Resend HTTP {resp.status_code}: {resp.text[:240]}"


def _send_via_brevo(to_addr: str, subject: str, html_body: str, unsub_url: str | None) -> tuple[bool, str]:
    api_key = (os.environ.get("BREVO_API_KEY") or "").strip()
    sender_email = (os.environ.get("EMAIL_FROM") or os.environ.get("SMTP_USER") or "noreply@example.com").strip()
    if not api_key:
        return False, "BREVO_API_KEY is not configured."
    headers = {"api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"}
    payload: dict[str, Any] = {
        "sender": {"name": "Job Hunter", "email": sender_email},
        "to": [{"email": to_addr}],
        "subject": subject,
        "htmlContent": html_body,
    }
    if unsub_url:
        payload["headers"] = {
            "List-Unsubscribe": f"<{unsub_url}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
    resp = requests.post("https://api.brevo.com/v3/smtp/email", json=payload, headers=headers, timeout=15)
    if 200 <= resp.status_code < 300:
        return True, "brevo"
    return False, f"Brevo HTTP {resp.status_code}: {resp.text[:240]}"


def _has_smtp_credentials() -> bool:
    smtp_pass = (os.environ.get("SMTP_PASS") or "").strip()
    return bool(smtp_pass and "your-gmail" not in smtp_pass and "paste-your" not in smtp_pass)


def send_email(
    subject: str,
    html_body: str,
    to_addr: str,
    *,
    smtp_session: Any = None,
    provider: str | None = None,
) -> tuple[bool, str]:
    """Send an email using the selected provider adapter. Returns (ok, provider_or_error).

    When running in ``auto`` mode, if Resend or Brevo fails (for example, an unverified
    sender domain or upstream quota limit), automatically falls back to Gmail SMTP.
    """
    configured = (provider or os.environ.get("EMAIL_PROVIDER") or "auto").strip().lower()
    selected = (provider or resolve_email_provider()).strip().lower()
    unsub_url = build_unsubscribe_url(to_addr)

    if selected == "resend":
        ok, detail = _send_via_resend(to_addr, subject, html_body, unsub_url)
        if not ok and configured == "auto" and _has_smtp_credentials():
            logger.warning("Resend delivery failed (%s); falling back to SMTP.", detail)
            mailer.send(subject, html_body, to_email=to_addr, session=smtp_session)
            return True, "smtp"
        return ok, detail
    if selected == "brevo":
        ok, detail = _send_via_brevo(to_addr, subject, html_body, unsub_url)
        if not ok and configured == "auto" and _has_smtp_credentials():
            logger.warning("Brevo delivery failed (%s); falling back to SMTP.", detail)
            mailer.send(subject, html_body, to_email=to_addr, session=smtp_session)
            return True, "smtp"
        return ok, detail
    if selected == "smtp":
        mailer.send(subject, html_body, to_email=to_addr, session=smtp_session)
        return True, "smtp"
    logger.info("[email:console] To=%s | Subject=%s | Bytes=%d", to_addr, subject, len(html_body))
    return True, "console"


def verify_email_webhook_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    """Verify HMAC-SHA256 webhook signature (constant-time compare)."""
    if not secret or not signature:
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    clean_sig = signature.strip().removeprefix("sha256=")
    return hmac.compare_digest(digest, clean_sig)
