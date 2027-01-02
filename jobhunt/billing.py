"""Optional zero-fixed-cost billing & plan entitlement helpers.

BILLING_ENABLED defaults to false so the app remains 100% free & open source
until a merchant enables Razorpay (India/INR) or Stripe (Global/USD).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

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


def create_razorpay_order(plan: str, user_email: str, *, timeout: float = 10.0) -> tuple[bool, dict[str, Any]]:
    """Create a Razorpay Order (INR) via REST API using basic auth."""
    key_id = (os.environ.get("RAZORPAY_KEY_ID") or "").strip()
    key_secret = (os.environ.get("RAZORPAY_KEY_SECRET") or "").strip()
    if not key_id or not key_secret:
        return False, {"error": "RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are required."}
    limits = get_plan_limits(plan)
    amount_paise = int(limits.get("price_inr_monthly", 0)) * 100
    if amount_paise <= 0:
        return False, {"error": "Selected plan has no paid amount."}
    payload = {
        "amount": amount_paise,
        "currency": "INR",
        "receipt": f"jh_{plan}_{int(time.time())}"[:40],
        "notes": {"email": user_email.lower().strip(), "plan": plan},
    }
    try:
        resp = requests.post(
            "https://api.razorpay.com/v1/orders",
            auth=(key_id, key_secret),
            json=payload,
            timeout=timeout,
        )
        if 200 <= resp.status_code < 300:
            data = resp.json()
            return True, {
                "order_id": data.get("id"),
                "amount": data.get("amount"),
                "currency": data.get("currency", "INR"),
                "key_id": key_id,
            }
        return False, {"error": f"Razorpay HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Razorpay order creation failed: %s", exc)
        return False, {"error": f"Razorpay request failed: {type(exc).__name__}"}


def create_stripe_checkout_session(
    plan: str,
    user_email: str,
    *,
    success_url: str,
    cancel_url: str,
    timeout: float = 10.0,
) -> tuple[bool, dict[str, Any]]:
    """Create a Stripe Checkout Subscription Session (USD) via REST API."""
    secret_key = (os.environ.get("STRIPE_SECRET_KEY") or "").strip()
    if not secret_key:
        return False, {"error": "STRIPE_SECRET_KEY is required."}
    price_env = "STRIPE_PRICE_PRO" if plan == "pro" else "STRIPE_PRICE_TEAM"
    price_id = (os.environ.get(price_env) or "").strip()
    limits = get_plan_limits(plan)
    form_data: dict[str, str] = {
        "mode": "subscription",
        "customer_email": user_email.lower().strip(),
        "success_url": success_url,
        "cancel_url": cancel_url,
        "metadata[email]": user_email.lower().strip(),
        "metadata[plan]": plan,
        "subscription_data[metadata][email]": user_email.lower().strip(),
        "subscription_data[metadata][plan]": plan,
    }
    if price_id:
        form_data["line_items[0][price]"] = price_id
        form_data["line_items[0][quantity]"] = "1"
    else:
        amount_cents = int(limits.get("price_usd_monthly", 0)) * 100
        if amount_cents <= 0:
            return False, {"error": "Selected plan has no paid amount."}
        form_data["line_items[0][price_data][currency]"] = "usd"
        form_data["line_items[0][price_data][unit_amount]"] = str(amount_cents)
        form_data["line_items[0][price_data][recurring][interval]"] = "month"
        form_data["line_items[0][price_data][product_data][name]"] = f"Job Hunter {limits.get('name', plan.title())}"
        form_data["line_items[0][quantity]"] = "1"
    try:
        resp = requests.post(
            "https://api.stripe.com/v1/checkout/sessions",
            headers={"Authorization": f"Bearer {secret_key}"},
            data=form_data,
            timeout=timeout,
        )
        if 200 <= resp.status_code < 300:
            data = resp.json()
            return True, {"session_id": data.get("id"), "checkout_url": data.get("url")}
        return False, {"error": f"Stripe HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Stripe checkout creation failed: %s", exc)
        return False, {"error": f"Stripe request failed: {type(exc).__name__}"}


def create_stripe_portal_session(
    customer_id: str,
    *,
    return_url: str,
    timeout: float = 10.0,
) -> tuple[bool, dict[str, Any]]:
    """Create a Stripe Billing Portal session for self-serve subscription management."""
    secret_key = (os.environ.get("STRIPE_SECRET_KEY") or "").strip()
    if not secret_key or not customer_id.strip():
        return False, {"error": "STRIPE_SECRET_KEY and customer_id are required."}
    try:
        resp = requests.post(
            "https://api.stripe.com/v1/billing_portal/sessions",
            headers={"Authorization": f"Bearer {secret_key}"},
            data={"customer": customer_id.strip(), "return_url": return_url},
            timeout=timeout,
        )
        if 200 <= resp.status_code < 300:
            data = resp.json()
            return True, {"portal_url": data.get("url")}
        return False, {"error": f"Stripe portal HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Stripe portal creation failed: %s", exc)
        return False, {"error": f"Stripe portal request failed: {type(exc).__name__}"}


__all__ = [
    "PLAN_LIMITS",
    "is_billing_enabled",
    "active_billing_provider",
    "get_plan_limits",
    "check_entitlement",
    "get_billing_status",
    "verify_razorpay_signature",
    "verify_stripe_signature",
    "create_razorpay_order",
    "create_stripe_checkout_session",
    "create_stripe_portal_session",
]
