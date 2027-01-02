"""Pluggable zero-cost transactional email adapter + signed RFC 8058 tokens.

Supported EMAIL_PROVIDER values:
  - auto (default): resend -> brevo -> smtp -> console
  - resend: Resend HTTP API (free-tier limits apply)
  - brevo: Brevo HTTP API (free-tier limits apply)
  - smtp: Existing SMTPSession (Gmail / Workspace / SES / custom SMTP)
  - console: Safe dry-run logger (no external send)
"""

from __future__ import annotations

import base64
import email.utils
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any

import requests

from . import branding, mailer

logger = logging.getLogger(__name__)

_LOCAL_DEV_TOKEN_FALLBACK = "jobhunt-local-dev-token-secret"
_RESEND_CIRCUIT_COOLDOWN_SECONDS = 900.0  # 15 minutes
_resend_circuit_open_until: float = 0.0
_resend_circuit_reason: str = ""


def reset_email_circuit_breakers() -> None:
    """Reset in-process provider circuit breakers (useful for tests & hot config reload)."""
    global _resend_circuit_open_until, _resend_circuit_reason
    _resend_circuit_open_until = 0.0
    _resend_circuit_reason = ""


def is_resend_circuit_open() -> bool:
    """Return True when Resend recently returned a domain-verification 403 within cooldown."""
    return time.monotonic() < _resend_circuit_open_until


def _is_resend_domain_error(status_code: int, body: str) -> bool:
    if status_code != 403:
        return False
    low = (body or "").lower()
    return any(
        marker in low
        for marker in (
            "not verified",
            "verify a domain",
            "only send testing emails",
            "validation_error",
            "domain",
        )
    )


def _is_production() -> bool:
    return bool(
        (os.environ.get("VERCEL") or "").strip()
        or (os.environ.get("FLASK_ENV") or "").strip().lower() == "production"
    )


def _strip_crlf(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").strip()


def _token_secret() -> bytes:
    raw = (
        (os.environ.get("EMAIL_TOKEN_SECRET") or "").strip()
        or (os.environ.get("FLASK_SECRET_KEY") or "").strip()
        or (os.environ.get("SUPABASE_JWT_SECRET") or "").strip()
    )
    if raw:
        return raw.encode("utf-8")
    if _is_production():
        raise RuntimeError(
            "No signing secret configured. Set EMAIL_TOKEN_SECRET, FLASK_SECRET_KEY, or SUPABASE_JWT_SECRET in production."
        )
    return _LOCAL_DEV_TOKEN_FALLBACK.encode("utf-8")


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
    try:
        secret = _token_secret()
    except RuntimeError:
        logger.error("Cannot verify action token: signing secret is not configured in production.")
        return None
    b64, sig = token.rsplit(".", 1)
    expected_sig = hmac.new(secret, b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if not isinstance(payload, dict):
            return None
        exp = int(payload.get("exp", 0))
    except Exception:
        return None
    if payload.get("p") != expected_purpose:
        return None
    if exp < int(time.time()):
        return None
    addr = str(payload.get("e") or "").strip().lower()
    return addr or None


def build_unsubscribe_url(email: str) -> str | None:
    """Build real HTTPS RFC 8058 one-click unsubscribe URL when a base URL is configured."""
    base = (branding.get_app_base_url() or "").strip().rstrip("/")
    if not base:
        return None
    try:
        tok = sign_action_token("unsubscribe", email, ttl_seconds=86400 * 365)
    except RuntimeError:
        return None
    return f"{base}/api/unsubscribe?token={tok}"


def build_verify_url(email: str) -> str | None:
    """Build signed email-verification URL when a base URL is configured."""
    base = (branding.get_app_base_url() or "").strip().rstrip("/")
    if not base:
        return None
    try:
        tok = sign_action_token("verify_email", email, ttl_seconds=86400 * 2)
    except RuntimeError:
        return None
    return f"{base}/api/email/verify?token={tok}"


def resolve_email_provider() -> str:
    """Determine active email delivery provider from environment."""
    configured = (os.environ.get("EMAIL_PROVIDER") or "auto").strip().lower()
    if configured in ("resend", "brevo", "smtp", "console"):
        return configured
    if (os.environ.get("RESEND_API_KEY") or "").strip() and not is_resend_circuit_open():
        return "resend"
    if (os.environ.get("BREVO_API_KEY") or "").strip():
        return "brevo"
    if _has_smtp_credentials():
        return "smtp"
    return "console"


def _has_smtp_credentials() -> bool:
    smtp_pass = (os.environ.get("SMTP_PASS") or "").strip()
    return bool(smtp_pass and "your-gmail" not in smtp_pass and "paste-your" not in smtp_pass)


def _send_via_resend(to_addr: str, subject: str, html_body: str, unsub_url: str | None) -> tuple[bool, str]:
    global _resend_circuit_open_until, _resend_circuit_reason
    api_key = (os.environ.get("RESEND_API_KEY") or "").strip()
    app_name = branding.get_app_name()
    from_addr = _strip_crlf(os.environ.get("EMAIL_FROM") or f"{app_name} <onboarding@resend.dev>")
    if not api_key:
        return False, "RESEND_API_KEY is not configured."
    headers: dict[str, str] = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload: dict[str, Any] = {
        "from": from_addr,
        "to": [_strip_crlf(to_addr)],
        "subject": _strip_crlf(subject),
        "html": html_body,
    }
    if unsub_url:
        payload["headers"] = {
            "List-Unsubscribe": f"<{_strip_crlf(unsub_url)}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
    try:
        resp = requests.post("https://api.resend.com/emails", json=payload, headers=headers, timeout=15)
    except requests.RequestException as exc:
        return False, f"Resend request error: {exc}"
    if 200 <= resp.status_code < 300:
        _resend_circuit_open_until = 0.0
        _resend_circuit_reason = ""
        return True, "resend"
    detail = f"Resend HTTP {resp.status_code}: {resp.text[:240]}"
    if _is_resend_domain_error(resp.status_code, resp.text):
        _resend_circuit_open_until = time.monotonic() + _RESEND_CIRCUIT_COOLDOWN_SECONDS
        _resend_circuit_reason = detail
        logger.warning(
            "Opening Resend circuit breaker for %ds (domain unverified); failing over to next provider.",
            int(_RESEND_CIRCUIT_COOLDOWN_SECONDS),
        )
    return False, detail


def _send_via_brevo(to_addr: str, subject: str, html_body: str, unsub_url: str | None) -> tuple[bool, str]:
    api_key = (os.environ.get("BREVO_API_KEY") or "").strip()
    raw_from = _strip_crlf(os.environ.get("EMAIL_FROM") or os.environ.get("SMTP_USER") or "noreply@example.com")
    display_name, parsed_email = email.utils.parseaddr(raw_from)
    sender_email = parsed_email or raw_from
    sender_name = display_name or branding.get_app_name()
    if not api_key:
        return False, "BREVO_API_KEY is not configured."
    headers = {"api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"}
    payload: dict[str, Any] = {
        "sender": {"name": _strip_crlf(sender_name), "email": _strip_crlf(sender_email)},
        "to": [{"email": _strip_crlf(to_addr)}],
        "subject": _strip_crlf(subject),
        "htmlContent": html_body,
    }
    if unsub_url:
        payload["headers"] = {
            "List-Unsubscribe": f"<{_strip_crlf(unsub_url)}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
    try:
        resp = requests.post("https://api.brevo.com/v3/smtp/email", json=payload, headers=headers, timeout=15)
    except requests.RequestException as exc:
        return False, f"Brevo request error: {exc}"
    if 200 <= resp.status_code < 300:
        return True, "brevo"
    return False, f"Brevo HTTP {resp.status_code}: {resp.text[:240]}"


def _send_via_smtp_safe(subject: str, html_body: str, to_addr: str, smtp_session: Any = None) -> tuple[bool, str]:
    try:
        mailer.send(_strip_crlf(subject), html_body, to_email=_strip_crlf(to_addr), session=smtp_session)
        return True, "smtp"
    except Exception as exc:
        return False, f"SMTP error: {exc}"


def send_email(
    subject: str,
    html_body: str,
    to_addr: str,
    *,
    smtp_session: Any = None,
    provider: str | None = None,
) -> tuple[bool, str]:
    """Send an email using the selected provider adapter. Returns (ok, provider_or_error).

    When running in ``auto`` mode, attempts configured providers in order:
    resend -> brevo -> smtp -> console.
    """
    clean_to = _strip_crlf(to_addr)
    clean_subject = _strip_crlf(subject)
    configured = (provider or os.environ.get("EMAIL_PROVIDER") or "auto").strip().lower()
    if configured not in ("auto", "resend", "brevo", "smtp", "console"):
        configured = "auto"
    unsub_url = build_unsubscribe_url(clean_to)

    if configured == "console":
        logger.info("[email:console] To=%s | Subject=%s | Bytes=%d", clean_to, clean_subject, len(html_body))
        return True, "console"
    if configured == "smtp":
        return _send_via_smtp_safe(clean_subject, html_body, clean_to, smtp_session=smtp_session)
    if configured == "resend":
        return _send_via_resend(clean_to, clean_subject, html_body, unsub_url)
    if configured == "brevo":
        return _send_via_brevo(clean_to, clean_subject, html_body, unsub_url)

    # auto mode: full fallback chain resend -> brevo -> smtp -> console
    errors: list[str] = []
    if (os.environ.get("RESEND_API_KEY") or "").strip():
        if is_resend_circuit_open():
            logger.debug("Resend circuit open (%s); skipping directly to next provider.", _resend_circuit_reason[:80])
            errors.append(_resend_circuit_reason or "Resend circuit open (domain unverified)")
        else:
            ok, detail = _send_via_resend(clean_to, clean_subject, html_body, unsub_url)
            if ok:
                return True, detail
            logger.warning("Resend delivery failed (%s); trying next provider.", detail)
            errors.append(detail)
    if (os.environ.get("BREVO_API_KEY") or "").strip():
        ok, detail = _send_via_brevo(clean_to, clean_subject, html_body, unsub_url)
        if ok:
            return True, detail
        logger.warning("Brevo delivery failed (%s); trying next provider.", detail)
        errors.append(detail)
    if _has_smtp_credentials():
        ok, detail = _send_via_smtp_safe(clean_subject, html_body, clean_to, smtp_session=smtp_session)
        if ok:
            return True, detail
        logger.warning("SMTP fallback failed (%s).", detail)
        errors.append(detail)
    if errors:
        return False, "; ".join(errors)
    logger.info("[email:console] To=%s | Subject=%s | Bytes=%d", clean_to, clean_subject, len(html_body))
    return True, "console"


def verify_svix_signature(
    raw_body: bytes,
    svix_id: str,
    svix_timestamp: str,
    svix_signature: str,
    secret: str,
    *,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify Resend/Svix webhook signatures (v1,<base64> over id.timestamp.body)."""
    if not secret or not svix_id or not svix_timestamp or not svix_signature:
        return False
    try:
        ts = int(svix_timestamp.strip())
    except (TypeError, ValueError):
        return False
    if abs(int(time.time()) - ts) > tolerance_seconds:
        return False
    raw_secret = secret.strip()
    if raw_secret.startswith("whsec_"):
        try:
            key = base64.b64decode(raw_secret[len("whsec_") :])
        except Exception:
            return False
    else:
        key = raw_secret.encode("utf-8")
    signed_content = f"{svix_id.strip()}.{ts}.".encode("utf-8") + raw_body
    expected_b64 = base64.b64encode(hmac.new(key, signed_content, hashlib.sha256).digest()).decode("ascii")
    for part in svix_signature.split():
        if "," not in part:
            continue
        ver, sig_val = part.split(",", 1)
        if ver.strip() == "v1" and hmac.compare_digest(sig_val.strip(), expected_b64):
            return True
    return False


def verify_email_webhook_signature(
    raw_body: bytes,
    signature: str,
    secret: str,
    *,
    svix_id: str = "",
    svix_timestamp: str = "",
    tolerance_seconds: int = 300,
) -> bool:
    """Verify Svix/Resend signatures (when svix headers present) or raw HMAC-SHA256."""
    if not secret or not signature:
        return False
    if svix_id and svix_timestamp:
        return verify_svix_signature(
            raw_body, svix_id, svix_timestamp, signature, secret, tolerance_seconds=tolerance_seconds
        )
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    clean_sig = signature.strip().removeprefix("sha256=")
    return hmac.compare_digest(digest, clean_sig)
