"""Optional billing status, checkout stub, and signed Razorpay/Stripe webhooks."""

from __future__ import annotations

import logging
import os

from flask import Blueprint, jsonify, request

from ... import billing
from ...auth import require_auth
from ...memory import SupabaseMemory
from ..state import get_current_user_context

logger = logging.getLogger(__name__)

billing_bp = Blueprint("billing", __name__)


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
    """Initiate a Razorpay or Stripe checkout session when BILLING_ENABLED=true."""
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
    data = request.get_json(silent=True) or {}
    plan = str(data.get("plan") or "pro").strip().lower()
    if plan not in ("pro", "team"):
        return jsonify({"status": "error", "message": "Invalid plan. Choose 'pro' or 'team'."}), 400
    provider = billing.active_billing_provider()
    return jsonify(
        {
            "status": "success",
            "provider": provider,
            "plan": plan,
            "email": email,
            "limits": billing.get_plan_limits(plan),
        }
    )


@billing_bp.route("/api/webhooks/razorpay", methods=["POST"])
def api_webhook_razorpay():
    """Verify Razorpay HMAC-SHA256 webhook signature before accepting billing events."""
    secret = (os.environ.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    sig = request.headers.get("X-Razorpay-Signature") or ""
    raw_body = request.get_data() or b""
    if not secret or not billing.verify_razorpay_signature(raw_body, sig, secret):
        return jsonify({"status": "error", "message": "Invalid Razorpay signature."}), 401
    payload = request.get_json(silent=True) or {}
    event = str(payload.get("event") or "unknown")
    entity = (((payload.get("payload") or {}).get("subscription") or {}).get("entity") or {})
    notes = entity.get("notes") or {}
    sub_email = str(notes.get("email") or "").strip().lower()
    sub_plan = str(notes.get("plan") or "pro").strip().lower()
    if sub_email and sub_plan in ("free", "pro", "team"):
        status = "cancelled" if "cancel" in event.lower() else "active"
        memory = SupabaseMemory()
        if memory.is_configured:
            memory.upsert_user_subscription(
                sub_email,
                plan="free" if status == "cancelled" else sub_plan,
                status=status,
                provider="razorpay",
                external_id=str(entity.get("id") or ""),
            )
            memory.record_audit_event("razorpay_webhook", user_email=sub_email, metadata={"event": event})
    logger.info("Verified Razorpay webhook event=%s", event)
    return jsonify({"status": "success", "event": event})


@billing_bp.route("/api/webhooks/stripe", methods=["POST"])
def api_webhook_stripe():
    """Verify Stripe-Signature HMAC-SHA256 header with replay protection."""
    secret = (os.environ.get("STRIPE_WEBHOOK_SECRET") or "").strip()
    sig = request.headers.get("Stripe-Signature") or ""
    raw_body = request.get_data() or b""
    if not secret or not billing.verify_stripe_signature(raw_body, sig, secret):
        return jsonify({"status": "error", "message": "Invalid Stripe signature."}), 401
    payload = request.get_json(silent=True) or {}
    event_type = str(payload.get("type") or "unknown")
    obj = ((payload.get("data") or {}).get("object") or {})
    metadata = obj.get("metadata") or {}
    sub_email = str(obj.get("customer_email") or metadata.get("email") or "").strip().lower()
    sub_plan = str(metadata.get("plan") or "pro").strip().lower()
    if sub_email and sub_plan in ("free", "pro", "team"):
        status = "cancelled" if "deleted" in event_type.lower() else "active"
        memory = SupabaseMemory()
        if memory.is_configured:
            memory.upsert_user_subscription(
                sub_email,
                plan="free" if status == "cancelled" else sub_plan,
                status=status,
                provider="stripe",
                external_id=str(obj.get("subscription") or obj.get("id") or ""),
            )
            memory.record_audit_event("stripe_webhook", user_email=sub_email, metadata={"event": event_type})
    logger.info("Verified Stripe webhook event=%s", event_type)
    return jsonify({"status": "success", "type": event_type})
