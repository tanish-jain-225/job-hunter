"""Optional zero-fixed-cost billing & plan entitlement helpers.

BILLING_ENABLED defaults to false so the app remains 100% free & open source
until a merchant enables Razorpay (India/INR) or Stripe (Global/USD).
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from typing import Any

PLAN_LIMITS: dict[str, dict[str, Any]] = {
    "free": {
        "name": "Free (Open Source)",
        "price_inr_monthly": 0,
        "price_usd_monthly": 0,
        "max_custom_companies": 5,
        "max_daily_screenings": 10,
        "max_daily_runs": 2,
        "email_digest": True,
        "priority_queue": False,
    },
    "pro": {
        "name": "Pro",
        "price_inr_monthly": 199,
        "price_usd_monthly": 5,
        "max_custom_companies": 50,
        "max_daily_screenings": 50,
        "max_daily_runs": 10,
        "email_digest": True,
        "priority_queue": True,
    },
    "team": {
        "name": "Team / Placement Cell",
        "price_inr_monthly": 999,
        "price_usd_monthly": 19,
        "max_custom_companies": 250,
        "max_daily_screenings": 200,
        "max_daily_runs": 50,
        "email_digest": True,
        "priority_queue": True,
    },
}


def is_billing_enabled() -> bool:
    """Return True only when BILLING_ENABLED is explicitly turned on."""
    raw = (os.environ.get("BILLING_ENABLED") or "false").strip().lower()
    return raw in ("1", "true", "yes", "on")


def active_billing_provider() -> str:
    """Return configured payment provider ('razorpay', 'stripe', or 'none')."""
    if (os.environ.get("RAZORPAY_KEY_ID") or "").strip():
        return "razorpay"
    if (os.environ.get("STRIPE_SECRET_KEY") or "").strip():
        return "stripe"
    return "none"


def get_plan_limits(plan_tier: str | None) -> dict[str, Any]:
    """Return normalized capability limits for a given plan tier."""
    key = (plan_tier or "free").strip().lower()
    return dict(PLAN_LIMITS.get(key, PLAN_LIMITS["free"]))


def check_entitlement(plan_tier: str | None, feature: str, current_usage: int = 0) -> tuple[bool, str]:
    """Check whether a user's plan allows using a quota-limited feature.

    When BILLING_ENABLED is false, all features stay unlocked under free open-source defaults.
    """
    if not is_billing_enabled():
        return True, "billing_disabled"
    limits = get_plan_limits(plan_tier)
    limit_val = limits.get(feature)
    if isinstance(limit_val, bool):
        return (limit_val, "ok" if limit_val else f"Upgrade required for {feature}.")
    if isinstance(limit_val, int):
        if current_usage < limit_val:
            return True, "ok"
        return False, f"Plan limit reached for {feature} ({current_usage}/{limit_val})."
    return True, "ok"


def get_billing_status(plan_tier: str = "free") -> dict[str, Any]:
    """Return public-safe billing configuration summary for the dashboard UI."""
    tier = plan_tier.strip().lower() if plan_tier.strip().lower() in PLAN_LIMITS else "free"
    return {
        "billing_enabled": is_billing_enabled(),
        "provider": active_billing_provider() if is_billing_enabled() else "none",
        "current_plan": tier,
        "limits": get_plan_limits(tier),
        "plans": PLAN_LIMITS,
    }


def verify_razorpay_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    """Verify Razorpay X-Razorpay-Signature HMAC-SHA256 webhook header."""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.lower(), signature.strip().lower())


def verify_stripe_signature(
    raw_body: bytes,
    signature_header: str,
    secret: str,
    *,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify Stripe-Signature header (`t=...,v1=...`) with replay tolerance."""
    if not secret or not signature_header:
        return False
    timestamp: str | None = None
    v1_sigs: list[str] = []
    for part in signature_header.split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        v = v.strip()
        if k == "t":
            timestamp = v
        elif k == "v1":
            v1_sigs.append(v)
    if not timestamp or not v1_sigs:
        return False
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    if tolerance_seconds > 0 and abs(int(time.time()) - ts_int) > tolerance_seconds:
        return False
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected.lower(), sig.lower()) for sig in v1_sigs)


__all__ = [
    "PLAN_LIMITS",
    "is_billing_enabled",
    "active_billing_provider",
    "get_plan_limits",
    "check_entitlement",
    "get_billing_status",
    "verify_razorpay_signature",
    "verify_stripe_signature",
]
