"""Commercial billing status, hardened Razorpay/Stripe checkout, verify, cancel, history, and atomic webhooks."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from flask import Blueprint, jsonify, request

from ... import billing, branding
from ...auth import require_auth
from ...memory import SupabaseMemory
from ..state import enforce_rate_limit, get_current_user_context

logger = logging.getLogger(__name__)

billing_bp = Blueprint("billing", __name__)


def _iso_from_unix(value: Any) -> str | None:
    try:
        ts = int(value)
    except (TypeError, ValueError):
        return None
    if ts <= 0:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _safe_redirect_base() -> str:
    """Return configured trusted app base URL (refuses spoofed Host headers when unset)."""
    configured = (branding.get_app_base_url() or "").strip().rstrip("/")
    if configured:
        return configured
    # Local dev / test fallback only
    if not os.environ.get("VERCEL"):
        return request.host_url.rstrip("/")
    return ""


def _extract_razorpay_entity(payload: dict[str, Any], event: str) -> tuple[dict[str, Any], bool]:
    """Return (entity_dict, is_payment_event) for Razorpay webhooks."""
    body = payload.get("payload") or {}
    sub_entity = (body.get("subscription") or {}).get("entity") or {}
    pay_entity = (body.get("payment") or {}).get("entity") or {}
    if event.startswith("payment.") and pay_entity:
        return pay_entity, True
    if sub_entity:
        return sub_entity, False
    if pay_entity:
        return pay_entity, True
    return {}, False


def _extract_stripe_plan(obj: dict[str, Any]) -> str:
    """Extract plan tier from Stripe object metadata (handles invoice.paid nesting)."""
    candidates = [
        obj.get("metadata") or {},
        (obj.get("subscription_details") or {}).get("metadata") or {},
        ((obj.get("parent") or {}).get("subscription_details") or {}).get("metadata") or {},
    ]
    for meta in candidates:
        raw = str(meta.get("plan") or "").strip().lower()
        if raw in ("free", "pro", "team"):
            return raw
    return "pro"


def _extract_stripe_email(obj: dict[str, Any]) -> str:
    candidates = [
        obj.get("customer_email"),
        (obj.get("metadata") or {}).get("email"),
        ((obj.get("subscription_details") or {}).get("metadata") or {}).get("email"),
        (((obj.get("parent") or {}).get("subscription_details") or {}).get("metadata") or {}).get("email"),
    ]
    for val in candidates:
        clean = str(val or "").strip().lower()
        if clean:
            return clean
    return ""


@billing_bp.route("/api/billing/status", methods=["GET"])
@require_auth
def api_billing_status():
    """Return current effective plan, mode (test/live), limits, and billing configuration."""
    email, token = get_current_user_context()
    plan_tier = "free"
    sub: dict[str, Any] = {}
    if email:
        memory = SupabaseMemory(token=token)
        if memory.is_configured:
            sub = memory.get_user_subscription(email, token=token)
            plan_tier = billing.effective_plan_from_subscription(sub)
    return jsonify({"status": "success", **billing.get_billing_status(plan_tier, subscription=sub)})


@billing_bp.route("/api/billing/history", methods=["GET"])
@require_auth
def api_billing_history():
    """Return sanitized subscription & billing event history for the signed-in user."""
    email, token = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    memory = SupabaseMemory(token=token)
    sub: dict[str, Any] = {"plan": "free", "status": "active", "provider": "none"}
    events: list[dict[str, Any]] = []
    if memory.is_configured:
        sub = memory.get_user_subscription(email, token=token)
        events = memory.list_billing_history(email, limit=25)
    return jsonify(
        {
            "status": "success",
            "subscription": sub,
            "effective_plan": billing.effective_plan_from_subscription(sub),
            "events": events,
        }
    )


@billing_bp.route("/api/billing/checkout", methods=["POST"])
@require_auth
def api_billing_checkout():
    """Create a live Razorpay Order/Subscription (INR) or Stripe Checkout Session (USD)."""
    enforce_rate_limit("30 per hour")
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
    base_url = _safe_redirect_base()

    if provider == "razorpay":
        ok, payload = billing.create_razorpay_checkout(plan, email)
        if not ok:
            return jsonify({"status": "error", "code": "CHECKOUT_FAILED", "message": payload.get("error", "Checkout error")}), 502
        return jsonify(
            {
                "status": "success",
                "provider": "razorpay",
                "plan": plan,
                "email": email,
                "limits": billing.get_plan_limits(plan),
                **payload,
            }
        )

    if provider == "stripe":
        if not base_url:
            return (
                jsonify(
                    {
                        "status": "error",
                        "code": "APP_BASE_URL_REQUIRED",
                        "message": "APP_BASE_URL must be configured for Stripe Checkout redirects.",
                    }
                ),
                503,
            )
        ok, payload = billing.create_stripe_checkout_session(
            plan,
            email,
            success_url=f"{base_url}/?billing=success&plan={plan}",
            cancel_url=f"{base_url}/?billing=cancelled",
        )
        if not ok:
            return jsonify({"status": "error", "code": "CHECKOUT_FAILED", "message": payload.get("error", "Checkout error")}), 502
        return jsonify({"status": "success", "provider": "stripe", "plan": plan, "limits": billing.get_plan_limits(plan), **payload})

    return (
        jsonify(
            {
                "status": "error",
                "code": "PROVIDER_NOT_CONFIGURED",
                "message": "No complete payment provider credentials are configured.",
            }
        ),
        503,
    )


@billing_bp.route("/api/billing/verify", methods=["POST"])
@require_auth
def api_billing_verify():
    """Verify Razorpay Checkout callback signature + server-side payment/subscription state with replay guard."""
    enforce_rate_limit("30 per hour")
    if not billing.is_billing_enabled():
        return jsonify({"status": "error", "code": "BILLING_DISABLED", "message": "Billing is disabled."}), 503
    if billing.active_billing_provider() != "razorpay":
        return jsonify({"status": "error", "code": "PROVIDER_MISMATCH", "message": "Razorpay is not active."}), 400
    email, _ = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401

    memory = SupabaseMemory()
    if not memory.is_configured or not memory.service_key:
        return jsonify({"status": "error", "message": "Database service role key is required."}), 503

    data = request.get_json(silent=True) or {}
    payment_id = str(data.get("razorpay_payment_id") or "").strip()
    order_id = str(data.get("razorpay_order_id") or "").strip()
    subscription_id = str(data.get("razorpay_subscription_id") or "").strip()
    signature = str(data.get("razorpay_signature") or "").strip()
    requested_plan = str(data.get("plan") or "pro").strip().lower()

    if requested_plan not in ("pro", "team"):
        return jsonify({"status": "error", "message": "Invalid plan."}), 400
    is_sub = bool(subscription_id and not order_id)
    ref_id = subscription_id if is_sub else order_id
    if not ref_id or not payment_id or not signature:
        return jsonify({"status": "error", "message": "Missing Razorpay payment verification fields."}), 400

    secret = (os.environ.get("RAZORPAY_KEY_SECRET") or "").strip()
    if not billing.verify_razorpay_checkout_signature(ref_id, payment_id, signature, secret, is_subscription=is_sub):
        return jsonify({"status": "error", "code": "INVALID_SIGNATURE", "message": "Payment signature verification failed."}), 400

    # Server-side lookup & strict binding for BOTH orders and subscriptions (never trust client plan/amount!)
    clean_caller = email.lower().strip()
    if is_sub:
        sub_ok, sub_obj = billing.fetch_razorpay_subscription(subscription_id)
        if not sub_ok:
            return jsonify({"status": "error", "code": "SUBSCRIPTION_LOOKUP_FAILED", "message": "Could not verify subscription."}), 502
        if str(sub_obj.get("status") or "").lower() not in ("active", "authenticated", "charged"):
            return jsonify({"status": "error", "code": "SUBSCRIPTION_NOT_ACTIVE", "message": "Subscription is not active."}), 400
        notes = sub_obj.get("notes") or {}
        note_email = str(notes.get("email") or "").strip().lower()
        if not note_email or note_email != clean_caller:
            return jsonify({"status": "error", "code": "USER_MISMATCH", "message": "Subscription belongs to a different account."}), 403
        plan = str(notes.get("plan") or "").strip().lower()
        if plan not in ("pro", "team"):
            return jsonify({"status": "error", "code": "INVALID_PLAN", "message": "Subscription missing valid plan metadata."}), 400
        period_end = _iso_from_unix(sub_obj.get("current_end")) or billing.period_end_after_days(30)
        replay_key = f"verify_sub:{payment_id}"
    else:
        fetched_ok, payment = billing.fetch_razorpay_payment(payment_id)
        if not fetched_ok:
            return jsonify({"status": "error", "code": "PAYMENT_LOOKUP_FAILED", "message": "Could not verify payment details."}), 502
        if str(payment.get("status") or "").lower() != "captured":
            return jsonify({"status": "error", "code": "PAYMENT_NOT_CAPTURED", "message": "Payment has not been captured yet."}), 400
        if str(payment.get("order_id") or "").strip() != order_id:
            return jsonify({"status": "error", "code": "ORDER_MISMATCH", "message": "Payment does not match order_id."}), 400
        notes = payment.get("notes") or {}
        note_email = str(notes.get("email") or "").strip().lower()
        if not note_email or note_email != clean_caller:
            return jsonify({"status": "error", "code": "USER_MISMATCH", "message": "Payment belongs to a different account."}), 403
        plan = str(notes.get("plan") or "").strip().lower()
        if plan not in ("pro", "team"):
            return jsonify({"status": "error", "code": "INVALID_PLAN", "message": "Payment missing valid plan metadata."}), 400
        if not billing.validate_razorpay_amount(plan, payment.get("amount"), payment.get("currency")):
            return jsonify({"status": "error", "code": "AMOUNT_MISMATCH", "message": "Paid amount does not match selected plan."}), 400
        period_end = billing.period_end_after_days(30)
        replay_key = f"verify_pay:{payment_id}"

    # Atomic replay guard: prevent re-submitting a past payment/order to extend access forever
    dedupe = memory.record_billing_webhook_event("razorpay", replay_key, event_type="checkout.verified", user_email=clean_caller)
    if dedupe == "duplicate":
        return jsonify({"status": "error", "code": "PAYMENT_ALREADY_USED", "message": "This payment has already been applied."}), 409
    if dedupe == "error":
        return jsonify({"status": "error", "message": "Could not record payment verification."}), 500

    ok = memory.upsert_user_subscription(
        clean_caller,
        plan=plan,
        status="active",
        provider="razorpay",
        external_id=subscription_id or order_id or payment_id,
        current_period_end=period_end,
    )
    if not ok:
        memory.delete_billing_webhook_event("razorpay", replay_key)
        return jsonify({"status": "error", "message": "Could not persist subscription activation."}), 500

    memory.record_audit_event(
        "razorpay_verified",
        user_email=clean_caller,
        metadata={"plan": plan, "payment_id": payment_id, "reference_id": ref_id, "mode": billing.billing_mode()},
    )
    return jsonify(
        {
            "status": "success",
            "plan": plan,
            "current_period_end": period_end,
            "limits": billing.get_plan_limits(plan),
        }
    )


@billing_bp.route("/api/billing/cancel", methods=["POST"])
@require_auth
def api_billing_cancel():
    """Cancel the current user's active Razorpay or Stripe subscription cleanly."""
    enforce_rate_limit("20 per hour")
    email, token = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    memory = SupabaseMemory(token=token)
    if not memory.is_configured or not memory.service_key:
        return jsonify({"status": "error", "message": "Database service role key is required."}), 503
    sub = memory.get_user_subscription(email, token=token)
    ext_id = str(sub.get("external_id") or "").strip()
    provider = str(sub.get("provider") or "none").strip().lower()

    if provider == "razorpay" and ext_id.startswith("sub_") and billing.active_billing_provider() == "razorpay":
        cancelled_ok, detail = billing.cancel_razorpay_subscription(ext_id, cancel_at_cycle_end=False)
        if not cancelled_ok:
            return jsonify({"status": "error", "code": "CANCEL_FAILED", "message": detail.get("error", "Could not cancel subscription.")}), 502
    elif provider == "stripe" and ext_id and billing.active_billing_provider() == "stripe":
        cancelled_ok, detail = billing.cancel_stripe_subscription(ext_id)
        if not cancelled_ok:
            return jsonify({"status": "error", "code": "CANCEL_FAILED", "message": detail.get("error", "Could not cancel subscription.")}), 502

    ok = memory.upsert_user_subscription(
        email,
        plan="free",
        status="cancelled",
        provider=provider,
        external_id=ext_id,
        current_period_end=None,
    )
    if not ok:
        return jsonify({"status": "error", "message": "Could not update subscription status."}), 500
    memory.record_audit_event("subscription_cancelled", user_email=email, metadata={"provider": provider, "external_id": ext_id})
    return jsonify({"status": "success", "plan": "free", "subscription_status": "cancelled"})


@billing_bp.route("/api/billing/portal", methods=["POST"])
@require_auth
def api_billing_portal():
    """Create a self-serve Stripe Billing Portal session strictly for the caller's own customer ID."""
    enforce_rate_limit("20 per hour")
    if not billing.is_billing_enabled():
        return jsonify({"status": "error", "code": "BILLING_DISABLED", "message": "Billing is disabled."}), 503
    if billing.active_billing_provider() != "stripe":
        return (
            jsonify(
                {
                    "status": "error",
                    "code": "PORTAL_UNSUPPORTED",
                    "message": "Use /api/billing/cancel to manage Razorpay plans.",
                }
            ),
            501,
        )
    email, token = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    # Never trust client-supplied customer_id (closes IDOR vulnerability).
    mem = SupabaseMemory(token=token)
    customer_id = ""
    if mem.is_configured:
        sub = mem.get_user_subscription(email, token=token)
        if str(sub.get("provider") or "").lower() == "stripe":
            customer_id = str(sub.get("external_id") or "").strip()
    if not customer_id or not customer_id.startswith("cus_"):
        return jsonify({"status": "error", "message": "No active Stripe customer found."}), 404
    base_url = _safe_redirect_base()
    if not base_url:
        return jsonify({"status": "error", "code": "APP_BASE_URL_REQUIRED", "message": "APP_BASE_URL must be configured."}), 503
    ok, payload = billing.create_stripe_portal_session(customer_id, return_url=f"{base_url}/")
    if not ok:
        return jsonify({"status": "error", "code": "PORTAL_FAILED", "message": payload.get("error", "Portal error")}), 502
    return jsonify({"status": "success", **payload})


_RAZORPAY_ACTIVATE = {"subscription.activated", "subscription.charged", "subscription.resumed", "payment.captured"}
_RAZORPAY_PAST_DUE = {"subscription.paused", "subscription.halted", "subscription.pending"}
_RAZORPAY_REVOKE = {"subscription.cancelled", "subscription.completed", "subscription.expired"}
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
    """Verify Razorpay HMAC-SHA256 webhook signature, amount/currency, and atomic idempotency."""
    secret = (os.environ.get("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    sig = request.headers.get("X-Razorpay-Signature") or ""
    raw_body = request.get_data() or b""
    if not secret or not billing.verify_razorpay_signature(raw_body, sig, secret):
        return jsonify({"status": "error", "message": "Invalid Razorpay signature."}), 401
    payload = request.get_json(silent=True) or {}
    event = str(payload.get("event") or "unknown").strip().lower()
    entity, is_payment = _extract_razorpay_entity(payload, event)
    notes = entity.get("notes") or {}
    sub_email = str(notes.get("email") or "").strip().lower()
    sub_plan = str(notes.get("plan") or "pro").strip().lower()
    fallback_id = f"{event}:{entity.get('id')}" if entity.get("id") else ""
    event_id = str(request.headers.get("X-Razorpay-Event-Id") or payload.get("id") or fallback_id).strip()

    if event in _RAZORPAY_ACTIVATE:
        new_status = "active"
        target_plan = sub_plan
        period_end = (
            billing.period_end_after_days(30)
            if is_payment
            else (_iso_from_unix(entity.get("current_end")) or billing.period_end_after_days(30))
        )
        if is_payment and not billing.validate_razorpay_amount(target_plan, entity.get("amount"), entity.get("currency")):
            logger.warning("Rejected Razorpay payment webhook with mismatched amount/currency for plan=%s", target_plan)
            return jsonify({"status": "error", "code": "AMOUNT_MISMATCH", "message": "Payment amount/currency mismatch."}), 400
    elif event in _RAZORPAY_PAST_DUE:
        new_status = "past_due"
        target_plan = "free"
        period_end = None
    elif event in _RAZORPAY_REVOKE:
        new_status = "cancelled"
        target_plan = "free"
        period_end = None
    else:
        logger.info("Ignoring non-mutating Razorpay webhook event=%s", event)
        return jsonify({"status": "success", "event": event, "applied": False})

    applied = False
    if sub_email and sub_plan in ("free", "pro", "team"):
        memory = SupabaseMemory()
        if not memory.is_configured or not memory.service_key:
            return jsonify({"status": "error", "message": "Database service role key is required."}), 503

        if event_id:
            dedupe = memory.record_billing_webhook_event("razorpay", event_id, event_type=event, user_email=sub_email)
            if dedupe == "duplicate":
                return jsonify({"status": "success", "event": event, "applied": False, "duplicate": True})
            if dedupe == "error":
                return jsonify({"status": "error", "message": "Could not record webhook event."}), 500

        # Preserve existing sub_xxx external_id when a recurring payment.captured fires after subscription.*
        existing = memory.get_user_subscription(sub_email)
        incoming_id = str(entity.get("id") or "")
        existing_id = str(existing.get("external_id") or "")
        if is_payment and existing_id.startswith("sub_") and not incoming_id.startswith("sub_"):
            final_ext_id = existing_id
        else:
            final_ext_id = incoming_id or existing_id

        # Out-of-order guard: don't let a stale payment.captured re-activate an already cancelled subscription
        if (
            is_payment
            and new_status == "active"
            and str(existing.get("status") or "").lower() == "cancelled"
            and existing_id.startswith("sub_")
        ):
            logger.info("Ignoring out-of-order Razorpay %s for cancelled sub %s", event, existing_id)
            return jsonify({"status": "success", "event": event, "applied": False, "stale": True})

        ok = memory.upsert_user_subscription(
            sub_email,
            plan=target_plan,
            status=new_status,
            provider="razorpay",
            external_id=final_ext_id,
            current_period_end=period_end,
        )
        if not ok:
            if event_id:
                memory.delete_billing_webhook_event("razorpay", event_id)
            return jsonify({"status": "error", "message": "Failed to persist subscription update."}), 500
        memory.record_audit_event(
            "razorpay_webhook",
            user_email=sub_email,
            metadata={"event": event, "plan": target_plan, "status": new_status},
        )
        applied = True
    logger.info("Verified Razorpay webhook event=%s applied=%s", event, applied)
    return jsonify({"status": "success", "event": event, "applied": applied})


@billing_bp.route("/api/webhooks/stripe", methods=["POST"])
def api_webhook_stripe():
    """Verify Stripe-Signature HMAC-SHA256 header with replay protection and atomic idempotency."""
    secret = (os.environ.get("STRIPE_WEBHOOK_SECRET") or "").strip()
    sig = request.headers.get("Stripe-Signature") or ""
    raw_body = request.get_data() or b""
    if not secret or not billing.verify_stripe_signature(raw_body, sig, secret):
        return jsonify({"status": "error", "message": "Invalid Stripe signature."}), 401
    payload = request.get_json(silent=True) or {}
    event_type = str(payload.get("type") or "unknown").strip().lower()
    obj = (payload.get("data") or {}).get("object") or {}
    fallback_id = f"{event_type}:{obj.get('id')}" if obj.get("id") else ""
    event_id = str(payload.get("id") or fallback_id).strip()
    sub_email = _extract_stripe_email(obj)
    sub_plan = _extract_stripe_plan(obj)

    period_end = _iso_from_unix(obj.get("current_period_end"))
    if event_type in _STRIPE_ACTIVATE:
        obj_status = str(obj.get("status") or "").strip().lower()
        if event_type == "checkout.session.completed" and str(obj.get("payment_status") or "").lower() not in ("paid", "no_payment_required", ""):
            return jsonify({"status": "success", "type": event_type, "applied": False, "reason": "unpaid"})
        if event_type in ("customer.subscription.created", "customer.subscription.updated") and obj_status in (
            "incomplete",
            "incomplete_expired",
            "past_due",
            "unpaid",
            "canceled",
            "paused",
        ):
            new_status = "cancelled" if obj_status in ("canceled", "incomplete_expired") else "past_due"
            target_plan = "free"
            period_end = None
        else:
            new_status = "active"
            target_plan = sub_plan
    elif event_type in _STRIPE_REVOKE:
        new_status = "cancelled"
        target_plan = "free"
        period_end = None
    else:
        logger.info("Ignoring non-mutating Stripe webhook event=%s", event_type)
        return jsonify({"status": "success", "type": event_type, "applied": False})

    applied = False
    if sub_email and sub_plan in ("free", "pro", "team"):
        memory = SupabaseMemory()
        if not memory.is_configured or not memory.service_key:
            return jsonify({"status": "error", "message": "Database service role key is required."}), 503

        if event_id:
            dedupe = memory.record_billing_webhook_event("stripe", event_id, event_type=event_type, user_email=sub_email)
            if dedupe == "duplicate":
                return jsonify({"status": "success", "type": event_type, "applied": False, "duplicate": True})
            if dedupe == "error":
                return jsonify({"status": "error", "message": "Could not record webhook event."}), 500

        ok = memory.upsert_user_subscription(
            sub_email,
            plan=target_plan,
            status=new_status,
            provider="stripe",
            external_id=str(obj.get("customer") or obj.get("subscription") or obj.get("id") or ""),
            current_period_end=period_end,
        )
        if not ok:
            if event_id:
                memory.delete_billing_webhook_event("stripe", event_id)
            return jsonify({"status": "error", "message": "Failed to persist subscription update."}), 500
        memory.record_audit_event(
            "stripe_webhook",
            user_email=sub_email,
            metadata={"event": event_type, "plan": target_plan, "status": new_status},
        )
        applied = True
    logger.info("Verified Stripe webhook event=%s applied=%s", event_type, applied)
    return jsonify({"status": "success", "type": event_type, "applied": applied})
