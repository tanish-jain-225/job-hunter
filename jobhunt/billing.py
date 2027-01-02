"""Optional zero-fixed-cost billing & plan entitlement helpers.

BILLING_ENABLED modes:
  - 'auto' (default): automatically activates whenever valid provider credentials
    (both RAZORPAY_KEY_ID + RAZORPAY_KEY_SECRET, or STRIPE_SECRET_KEY) are present.
  - 'true' / '1' / 'yes' / 'on': force billing on.
  - 'false' / '0' / 'no' / 'off': force 100% free open-source mode.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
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

_PLACEHOLDER_MARKERS = ("your-", "replace-with", "paste-your", "rzp_test_...", "sk_test_...")


def _clean_env(name: str) -> str:
    val = (os.environ.get(name) or "").strip()
    low = val.lower()
    if not val or any(m in low for m in _PLACEHOLDER_MARKERS):
        return ""
    return val


def active_billing_provider() -> str:
    """Return configured payment provider ('razorpay', 'stripe', or 'none').

    Requires BOTH RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET for Razorpay.
    """
    if _clean_env("RAZORPAY_KEY_ID") and _clean_env("RAZORPAY_KEY_SECRET"):
        return "razorpay"
    if _clean_env("STRIPE_SECRET_KEY"):
        return "stripe"
    return "none"


def billing_mode() -> str:
    """Return 'test', 'live', or '' derived safely from provider key prefixes."""
    provider = active_billing_provider()
    if provider == "razorpay":
        key_id = _clean_env("RAZORPAY_KEY_ID")
        if key_id.startswith("rzp_live_"):
            return "live"
        if key_id.startswith("rzp_test_"):
            return "test"
        return "unknown"
    if provider == "stripe":
        sec = _clean_env("STRIPE_SECRET_KEY")
        if sec.startswith("sk_live_") or sec.startswith("rk_live_"):
            return "live"
        if sec.startswith("sk_test_") or sec.startswith("rk_test_"):
            return "test"
        return "unknown"
    return ""


def razorpay_checkout_kind(plan: str = "pro") -> str:
    """Return 'subscription' when RAZORPAY_PLAN_<PLAN> is configured, else 'order' (30-day pass)."""
    env_key = "RAZORPAY_PLAN_PRO" if plan == "pro" else "RAZORPAY_PLAN_TEAM"
    return "subscription" if _clean_env(env_key) else "order"


def is_billing_enabled() -> bool:
    """Return True when billing is explicitly enabled or auto-detected from full provider + webhook keys."""
    raw = (os.environ.get("BILLING_ENABLED") or "auto").strip().lower()
    if raw in ("0", "false", "no", "off"):
        return False
    if raw in ("1", "true", "yes", "on"):
        return True
    provider = active_billing_provider()
    if provider == "razorpay":
        return bool(_clean_env("RAZORPAY_WEBHOOK_SECRET"))
    if provider == "stripe":
        return bool(_clean_env("STRIPE_WEBHOOK_SECRET"))
    return False


def get_plan_limits(plan_tier: str | None) -> dict[str, Any]:
    """Return normalized capability limits for a given plan tier."""
    key = (plan_tier or "free").strip().lower()
    return dict(PLAN_LIMITS.get(key, PLAN_LIMITS["free"]))


def check_entitlement(plan_tier: str | None, feature: str, current_usage: int = 0) -> tuple[bool, str]:
    """Check whether a user's plan allows using a quota-limited feature.

    When billing is inactive, all features stay unlocked under free open-source defaults.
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


def period_end_after_days(days: int = 30) -> str:
    """Return ISO-8601 UTC timestamp `days` from now."""
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def is_subscription_active(sub: dict[str, Any] | None) -> bool:
    """Return True if a subscription dict represents a currently active paid plan."""
    if not sub:
        return False
    plan = str(sub.get("plan") or "free").strip().lower()
    if plan not in ("pro", "team"):
        return False
    status = str(sub.get("status") or "active").strip().lower()
    if status not in ("active", "trialing"):
        return False
    period_end = sub.get("current_period_end")
    if period_end:
        try:
            raw = str(period_end).strip()
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if dt < datetime.now(timezone.utc):
                return False
        except ValueError:
            logger.warning("Unparseable current_period_end (failing closed): %r", period_end)
            return False
    return True


def effective_plan_from_subscription(sub: dict[str, Any] | None) -> str:
    """Return effective plan tier ('free', 'pro', or 'team'), downgrading expired/cancelled rows."""
    if is_subscription_active(sub):
        return str((sub or {}).get("plan") or "free").strip().lower()
    return "free"


def get_billing_status(
    plan_tier: str = "free",
    subscription: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Return public-safe billing configuration summary for the dashboard UI."""
    enabled = is_billing_enabled()
    provider = active_billing_provider() if enabled else "none"
    tier = plan_tier.strip().lower() if plan_tier.strip().lower() in PLAN_LIMITS else "free"
    sub = subscription or {}
    return {
        "billing_enabled": enabled,
        "provider": provider,
        "mode": billing_mode() if enabled else "",
        "razorpay_checkout_kind": razorpay_checkout_kind("pro") if provider == "razorpay" else "",
        "current_plan": tier,
        "subscription_status": str(sub.get("status") or "active"),
        "current_period_end": sub.get("current_period_end"),
        "subscription_provider": str(sub.get("provider") or "none"),
        "limits": get_plan_limits(tier),
        "plans": PLAN_LIMITS,
    }


def validate_razorpay_amount(plan: str, amount_paise: Any, currency: Any) -> bool:
    """Validate paid INR amount in paise against PLAN_LIMITS."""
    if plan not in ("pro", "team"):
        return False
    expected_paise = int(PLAN_LIMITS[plan].get("price_inr_monthly", 0)) * 100
    if expected_paise <= 0:
        return False
    if str(currency or "").strip().upper() != "INR":
        return False
    try:
        return int(amount_paise) == expected_paise
    except (TypeError, ValueError):
        return False


def verify_razorpay_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    """Verify Razorpay X-Razorpay-Signature HMAC-SHA256 webhook header."""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.lower(), signature.strip().lower())


def verify_razorpay_checkout_signature(
    reference_id: str,
    payment_id: str,
    signature: str,
    secret: str,
    *,
    is_subscription: bool = False,
) -> bool:
    """Verify Razorpay Checkout callback signature (order_id|payment_id or payment_id|subscription_id)."""
    if not reference_id or not payment_id or not signature or not secret:
        return False
    message = f"{payment_id.strip()}|{reference_id.strip()}" if is_subscription else f"{reference_id.strip()}|{payment_id.strip()}"
    expected = hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()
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
    """Create a Razorpay Order (INR, 30-day pass) via REST API using basic auth."""
    key_id = _clean_env("RAZORPAY_KEY_ID")
    key_secret = _clean_env("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret:
        return False, {"error": "RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are required."}
    limits = get_plan_limits(plan)
    amount_paise = int(limits.get("price_inr_monthly", 0)) * 100
    if amount_paise <= 0:
        return False, {"error": "Selected plan has no paid amount."}
    payload = {
        "amount": amount_paise,
        "currency": "INR",
        "receipt": f"jh_{plan}_{int(time.time())}_{uuid.uuid4().hex[:6]}"[:40],
        "notes": {"email": user_email.lower().strip(), "plan": plan, "billing_kind": "order"},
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
                "checkout_kind": "order",
                "mode": billing_mode(),
            }
        return False, {"error": f"Razorpay HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Razorpay order creation failed: %s", exc)
        return False, {"error": f"Razorpay request failed: {type(exc).__name__}"}


def create_razorpay_subscription(plan: str, user_email: str, *, timeout: float = 10.0) -> tuple[bool, dict[str, Any]]:
    """Create a recurring Razorpay Subscription when RAZORPAY_PLAN_<PLAN> is configured."""
    key_id = _clean_env("RAZORPAY_KEY_ID")
    key_secret = _clean_env("RAZORPAY_KEY_SECRET")
    plan_env = "RAZORPAY_PLAN_PRO" if plan == "pro" else "RAZORPAY_PLAN_TEAM"
    plan_id = _clean_env(plan_env)
    if not key_id or not key_secret or not plan_id:
        return False, {"error": f"RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, and {plan_env} are required."}
    payload = {
        "plan_id": plan_id,
        "total_count": 120,
        "customer_notify": 1,
        "notes": {"email": user_email.lower().strip(), "plan": plan, "billing_kind": "subscription"},
    }
    try:
        resp = requests.post(
            "https://api.razorpay.com/v1/subscriptions",
            auth=(key_id, key_secret),
            json=payload,
            timeout=timeout,
        )
        if 200 <= resp.status_code < 300:
            data = resp.json()
            return True, {
                "subscription_id": data.get("id"),
                "short_url": data.get("short_url"),
                "key_id": key_id,
                "checkout_kind": "subscription",
                "mode": billing_mode(),
            }
        return False, {"error": f"Razorpay subscription HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Razorpay subscription creation failed: %s", exc)
        return False, {"error": f"Razorpay request failed: {type(exc).__name__}"}


def create_razorpay_checkout(plan: str, user_email: str, *, timeout: float = 10.0) -> tuple[bool, dict[str, Any]]:
    """Use Razorpay Subscription if RAZORPAY_PLAN_* is set, otherwise create a 30-day Order."""
    if razorpay_checkout_kind(plan) == "subscription":
        return create_razorpay_subscription(plan, user_email, timeout=timeout)
    return create_razorpay_order(plan, user_email, timeout=timeout)


def fetch_razorpay_payment(payment_id: str, *, timeout: float = 10.0) -> tuple[bool, dict[str, Any]]:
    """Fetch payment details server-side from Razorpay to verify amount/currency/notes."""
    key_id = _clean_env("RAZORPAY_KEY_ID")
    key_secret = _clean_env("RAZORPAY_KEY_SECRET")
    if not key_id or not key_secret or not payment_id.strip():
        return False, {"error": "Razorpay credentials and payment_id are required."}
    try:
        resp = requests.get(
            f"https://api.razorpay.com/v1/payments/{payment_id.strip()}",
            auth=(key_id, key_secret),
            timeout=timeout,
        )
        if 200 <= resp.status_code < 300:
            return True, dict(resp.json() or {})
        return False, {"error": f"Razorpay HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Razorpay payment fetch failed: %s", exc)
        return False, {"error": f"Razorpay request failed: {type(exc).__name__}"}


def cancel_razorpay_subscription(
    subscription_id: str,
    *,
    cancel_at_cycle_end: bool = False,
    timeout: float = 10.0,
) -> tuple[bool, dict[str, Any]]:
    """Cancel an active Razorpay subscription via REST API."""
    key_id = _clean_env("RAZORPAY_KEY_ID")
    key_secret = _clean_env("RAZORPAY_KEY_SECRET")
    sub_id = (subscription_id or "").strip()
    if not key_id or not key_secret or not sub_id.startswith("sub_"):
        return False, {"error": "Valid Razorpay subscription_id and credentials are required."}
    try:
        resp = requests.post(
            f"https://api.razorpay.com/v1/subscriptions/{sub_id}/cancel",
            auth=(key_id, key_secret),
            json={"cancel_at_cycle_end": 1 if cancel_at_cycle_end else 0},
            timeout=timeout,
        )
        if 200 <= resp.status_code < 300:
            return True, dict(resp.json() or {})
        return False, {"error": f"Razorpay cancel HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Razorpay cancel failed: %s", exc)
        return False, {"error": f"Razorpay cancel request failed: {type(exc).__name__}"}


def create_stripe_checkout_session(
    plan: str,
    user_email: str,
    *,
    success_url: str,
    cancel_url: str,
    timeout: float = 10.0,
) -> tuple[bool, dict[str, Any]]:
    """Create a Stripe Checkout Subscription Session (USD) via REST API."""
    secret_key = _clean_env("STRIPE_SECRET_KEY")
    if not secret_key:
        return False, {"error": "STRIPE_SECRET_KEY is required."}
    price_env = "STRIPE_PRICE_PRO" if plan == "pro" else "STRIPE_PRICE_TEAM"
    price_id = _clean_env(price_env)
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


def fetch_razorpay_subscription(subscription_id: str, *, timeout: float = 10.0) -> tuple[bool, dict[str, Any]]:
    """Fetch subscription details server-side from Razorpay to verify status/notes."""
    key_id = _clean_env("RAZORPAY_KEY_ID")
    key_secret = _clean_env("RAZORPAY_KEY_SECRET")
    sub_id = (subscription_id or "").strip()
    if not key_id or not key_secret or not sub_id.startswith("sub_"):
        return False, {"error": "Razorpay credentials and valid subscription_id are required."}
    try:
        resp = requests.get(
            f"https://api.razorpay.com/v1/subscriptions/{sub_id}",
            auth=(key_id, key_secret),
            timeout=timeout,
        )
        if 200 <= resp.status_code < 300:
            return True, dict(resp.json() or {})
        return False, {"error": f"Razorpay HTTP {resp.status_code}"}
    except requests.RequestException as exc:
        logger.warning("Razorpay subscription fetch failed: %s", exc)
        return False, {"error": f"Razorpay request failed: {type(exc).__name__}"}


def cancel_stripe_subscription(subscription_id: str, *, timeout: float = 10.0) -> tuple[bool, dict[str, Any]]:
    """Cancel an active Stripe subscription (or all active subs for a customer_id)."""
    secret_key = _clean_env("STRIPE_SECRET_KEY")
    ext_id = (subscription_id or "").strip()
    if not secret_key or not ext_id:
        return False, {"error": "STRIPE_SECRET_KEY and subscription/customer ID are required."}
    try:
        if ext_id.startswith("sub_"):
            resp = requests.delete(
                f"https://api.stripe.com/v1/subscriptions/{ext_id}",
                headers={"Authorization": f"Bearer {secret_key}"},
                timeout=timeout,
            )
            if 200 <= resp.status_code < 300:
                return True, dict(resp.json() or {})
            return False, {"error": f"Stripe cancel HTTP {resp.status_code}"}
        if ext_id.startswith("cus_"):
            lst = requests.get(
                "https://api.stripe.com/v1/subscriptions",
                headers={"Authorization": f"Bearer {secret_key}"},
                params={"customer": ext_id, "status": "active", "limit": "10"},
                timeout=timeout,
            )
            if lst.status_code != 200:
                return False, {"error": f"Stripe list HTTP {lst.status_code}"}
            items = (lst.json() or {}).get("data") or []
            for item in items:
                sid = str(item.get("id") or "").strip()
                if sid.startswith("sub_"):
                    requests.delete(
                        f"https://api.stripe.com/v1/subscriptions/{sid}",
                        headers={"Authorization": f"Bearer {secret_key}"},
                        timeout=timeout,
                    )
            return True, {"cancelled_count": len(items)}
        return False, {"error": "Unrecognized Stripe identifier."}
    except requests.RequestException as exc:
        logger.warning("Stripe cancel failed: %s", exc)
        return False, {"error": f"Stripe cancel request failed: {type(exc).__name__}"}


def create_stripe_portal_session(
    customer_id: str,
    *,
    return_url: str,
    timeout: float = 10.0,
) -> tuple[bool, dict[str, Any]]:
    """Create a Stripe Billing Portal session for self-serve subscription management."""
    secret_key = _clean_env("STRIPE_SECRET_KEY")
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
    "billing_mode",
    "razorpay_checkout_kind",
    "get_plan_limits",
    "check_entitlement",
    "period_end_after_days",
    "is_subscription_active",
    "effective_plan_from_subscription",
    "get_billing_status",
    "validate_razorpay_amount",
    "verify_razorpay_signature",
    "verify_razorpay_checkout_signature",
    "verify_stripe_signature",
    "create_razorpay_order",
    "create_razorpay_subscription",
    "create_razorpay_checkout",
    "fetch_razorpay_payment",
    "fetch_razorpay_subscription",
    "cancel_razorpay_subscription",
    "cancel_stripe_subscription",
    "create_stripe_checkout_session",
    "create_stripe_portal_session",
]
