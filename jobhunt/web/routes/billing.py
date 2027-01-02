"""Commercial billing status, live Razorpay/Stripe checkout, portal, and idempotent webhooks."""

from __future__ import annotations

import hashlib
import logging
import os

from flask import Blueprint, jsonify, request

from ... import billing, branding, observability
from ...auth import require_auth
from ...memory import SupabaseMemory
from ..state import get_current_user_context

logger = logging.getLogger(__name__)

billing_bp = Blueprint("billing", __name__)


def _hashed_user_id(email: str | None) -> str:
    return "sha256:" + hashlib.sha256((email or "").lower().strip().encode("utf-8")).hexdigest()[:32]


@billing_bp.route("/api/billing/status", methods=["GET"])
@require_auth
def api_billing_status():
    """Return current plan limits and whether optional billing is enabled."""
    email, token = get_current_user_context()
    plan_tier = "free"
    if email:
        memory = SupabaseMemory(token=token)
        if memory.is_configured:
            sub = memory.get_user_subscription(email, token=token)
            plan_tier = str(sub.get("plan") or "free")
    return jsonify({"status": "success", **billing.get_billing_status(plan_tier)})


@billing_bp.route("/api/billing/checkout", methods=["POST"])
@require_auth
def api_billing_checkout():
    """Create a real Razorpay Order (INR) or Stripe Checkout Session (USD) when enabled."""
    if not billing.is_billing_enabled():
        return (
            jsonify(
                {
                    "status": "error",
                    "code": "BILLING_DISABLED",
                    "message": "Billing is disabled. Job Hunter is currently running in 100% free open-source mode.",
                }
            ),
            503,
        )
    email, _ = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    plan = str(data.get("plan") or "pro").strip().lower()
    if plan not in ("pro", "team"):
        return jsonify({"status": "error", "message": "Invalid plan. Choose 'pro' or 'team'."}), 400

    provider = billing.active_billing_provider()
    base_url = branding.get_app_base_url() or request.host_url.rstrip("/")

    if provider == "razorpay" and (os.environ.get("RAZORPAY_KEY_SECRET") or "").strip():
        ok, payload = billing.create_razorpay_order(plan, email)
        if not ok:
            return jsonify({"status": "error", "code": "CHECKOUT_FAILED", "message": payload.get("error", "Checkout error")}), 502
        observability.capture_event("checkout_started", _hashed_user_id(email), {"provider": "razorpay", "plan": plan})
        return jsonify({"status": "success", "provider": "razorpay", "plan": plan, "limits": billing.get_plan_limits(plan), **payload})

    if provider == "stripe":
        ok, payload = billing.create_stripe_checkout_session(
            plan,
            email,
            success_url=f"{base_url}/?billing=success&plan={plan}",
            cancel_url=f"{base_url}/?billing=cancelled",
        )
        if not ok:
            return jsonify({"status": "error", "code": "CHECKOUT_FAILED", "message": payload.get("error", "Checkout error")}), 502
        observability.capture_event("checkout_started", _hashed_user_id(email), {"provider": "stripe", "plan": plan})
        return jsonify({"status": "success", "provider": "stripe", "plan": plan, "limits": billing.get_plan_limits(plan), **payload})

    # Metadata-only mode when BILLING_ENABLED=true without full provider credentials
    return jsonify(
        {
            "status": "success",
            "provider": provider,
            "plan": plan,
            "email": email,
            "checkout_mode": "metadata_only",
            "limits": billing.get_plan_limits(plan),
        }
    )


@billing_bp.route("/api/billing/portal", methods=["POST"])
@require_auth
def api_billing_portal():
    """Create a self-serve Stripe Billing Portal session for active subscribers."""
    if not billing.is_billing_enabled():
        return jsonify({"status": "error", "code": "BILLING_DISABLED", "message": "Billing is disabled."}), 503
    if billing.active_billing_provider() != "stripe":
        return (
            jsonify(
                {
                    "status": "error",
                    "code": "PORTAL_UNSUPPORTED",
                    "message": "Self-serve billing portal is available for Stripe subscriptions.",
                }
            ),
            501,
        )
    email, token = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    data = request.get_json(silent=True) or {}
    customer_id = str(data.get("customer_id") or "").strip()
    if not customer_id:
        mem = SupabaseMemory(token=token)
        if mem.is_configured:
            sub = mem.get_user_subscription(email, token=token)
            customer_id = str(sub.get("external_id") or "").strip()
    if not customer_id:
        return jsonify({"status": "error", "message": "No active Stripe customer found."}), 404
    base_url = branding.get_app_base_url() or request.host_url.rstrip("/")
    ok, payload = billing.create_stripe_portal_session(customer_id, return_url=f"{base_url}/")
    if not ok:
        return jsonify({"status": "error", "code": "PORTAL_FAILED", "message": payload.get("error", "Portal error")}), 502
    return jsonify({"status": "success", **payload})


_RAZORPAY_ACTIVATE = {"subscription.activated", "subscription.charged", "subscription.resumed", "payment.captured"}
_RAZORPAY_REVOKE = {"subscription.cancelled", "subscription.completed", "subscription.halted", "subscription.paused"}
_STRIPE_ACTIVATE = {
    "invoice.paid",
    "invoice.payment_succeeded",
    "checkout.session.completed",
    "customer.subscription.created",
    "customer.subscription.updated",
}
_STRIPE_REVOKE = {"customer.subscription.deleted", "customer.subscription.paused"}


@billing_bp.route("/api/webhooks/razorpay", methods=["POST"])
def api_webhook_razorpay():
    """Verify Razorpay HMAC-SHA256 webhook signature with durable idempotency."""
    secret = (os.environ.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    sig = request.headers.get("X-Razorpay-Signature") or ""
    raw_body = request.get_data() or b""
    if not secret or not billing.verify_razorpay_signature(raw_body, sig, secret):
        return jsonify({"status": "error", "message": "Invalid Razorpay signature."}), 401
    payload = request.get_json(silent=True) or {}
    event = str(payload.get("event") or "unknown").strip().lower()
    entity = (((payload.get("payload") or {}).get("subscription") or {}).get("entity") or {})
    notes = entity.get("notes") or {}
    sub_email = str(notes.get("email") or "").strip().lower()
    sub_plan = str(notes.get("plan") or "pro").strip().lower()
    event_id = str(request.headers.get("X-Razorpay-Event-Id") or payload.get("id") or "").strip()

    if event in _RAZORPAY_ACTIVATE:
        new_status = "active"
        target_plan = sub_plan
    elif event in _RAZORPAY_REVOKE:
        new_status = "cancelled"
        target_plan = "free"
    else:
        logger.info("Ignoring non-mutating Razorpay webhook event=%s", event)
        return jsonify({"status": "success", "event": event, "applied": False})

    applied = False
    if sub_email and sub_plan in ("free", "pro", "team"):
        memory = SupabaseMemory()
        if memory.is_configured:
            if event_id:
                dedupe = memory.record_billing_webhook_event("razorpay", event_id, event_type=event, user_email=sub_email)
                if dedupe == "duplicate":
                    return jsonify({"status": "success", "event": event, "applied": False, "duplicate": True})
            ok = memory.upsert_user_subscription(
                sub_email,
                plan=target_plan,
                status=new_status,
                provider="razorpay",
                external_id=str(entity.get("id") or ""),
            )
            if not ok:
                return jsonify({"status": "error", "message": "Failed to persist subscription update."}), 500
            memory.record_audit_event("razorpay_webhook", user_email=sub_email, metadata={"event": event})
            if new_status == "active":
                observability.capture_event("subscription_activated", _hashed_user_id(sub_email), {"provider": "razorpay", "plan": target_plan})
            applied = True
    logger.info("Verified Razorpay webhook event=%s applied=%s", event, applied)
    return jsonify({"status": "success", "event": event, "applied": applied})


@billing_bp.route("/api/webhooks/stripe", methods=["POST"])
def api_webhook_stripe():
    """Verify Stripe-Signature HMAC-SHA256 header with replay protection and durable idempotency."""
    secret = (os.environ.get("STRIPE_WEBHOOK_SECRET") or "").strip()
    sig = request.headers.get("Stripe-Signature") or ""
    raw_body = request.get_data() or b""
    if not secret or not billing.verify_stripe_signature(raw_body, sig, secret):
        return jsonify({"status": "error", "message": "Invalid Stripe signature."}), 401
    payload = request.get_json(silent=True) or {}
    event_type = str(payload.get("type") or "unknown").strip().lower()
    event_id = str(payload.get("id") or "").strip()
    obj = ((payload.get("data") or {}).get("object") or {})
    metadata = obj.get("metadata") or {}
    sub_email = str(obj.get("customer_email") or metadata.get("email") or "").strip().lower()
    sub_plan = str(metadata.get("plan") or "pro").strip().lower()

    if event_type in _STRIPE_ACTIVATE:
        obj_status = str(obj.get("status") or "").strip().lower()
        if event_type == "customer.subscription.updated" and obj_status in (
            "past_due",
            "unpaid",
            "canceled",
            "incomplete_expired",
            "paused",
        ):
            new_status = "cancelled"
            target_plan = "free"
        else:
            new_status = "active"
            target_plan = sub_plan
    elif event_type in _STRIPE_REVOKE:
        new_status = "cancelled"
        target_plan = "free"
    else:
        logger.info("Ignoring non-mutating Stripe webhook event=%s", event_type)
        return jsonify({"status": "success", "type": event_type, "applied": False})

    applied = False
    if sub_email and sub_plan in ("free", "pro", "team"):
        memory = SupabaseMemory()
        if memory.is_configured:
            if event_id:
                dedupe = memory.record_billing_webhook_event("stripe", event_id, event_type=event_type, user_email=sub_email)
                if dedupe == "duplicate":
                    return jsonify({"status": "success", "type": event_type, "applied": False, "duplicate": True})
            ok = memory.upsert_user_subscription(
                sub_email,
                plan=target_plan,
                status=new_status,
                provider="stripe",
                external_id=str(obj.get("customer") or obj.get("subscription") or obj.get("id") or ""),
            )
            if not ok:
                return jsonify({"status": "error", "message": "Failed to persist subscription update."}), 500
            memory.record_audit_event("stripe_webhook", user_email=sub_email, metadata={"event": event_type})
            if new_status == "active":
                observability.capture_event("subscription_activated", _hashed_user_id(sub_email), {"provider": "stripe", "plan": target_plan})
            applied = True
    logger.info("Verified Stripe webhook event=%s applied=%s", event_type, applied)
    return jsonify({"status": "success", "type": event_type, "applied": applied})
