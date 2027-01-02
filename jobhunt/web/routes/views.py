"""Views, static asset serving, health checks, and authentication configuration routes."""

from __future__ import annotations

import os
import time

from flask import Blueprint, g, jsonify, make_response, render_template, request, send_file

from ...auth import get_supabase_config, require_auth
from ..state import ROOT

views_bp = Blueprint("views", __name__)


@views_bp.route("/")
@views_bp.route("/api/index.py")
def index():
    """Render main Light Mode dashboard with digest & job tracker."""
    from ... import __version__, billing

    resp = make_response(
        render_template(
            "index.html",
            app_version=__version__,
            billing_enabled=billing.is_billing_enabled(),
            plans=billing.PLAN_LIMITS,
        )
    )
    # Prevent Chrome from treating this SPA shell as a skippable intermediate page
    # in the session history chain (bfcache eligibility). The SPA re-initialises
    # auth state on every page load, so stale cached copies are undesirable.
    resp.headers["Cache-Control"] = "no-store"
    return resp


@views_bp.route("/privacy")
def privacy_page():
    """Render public Privacy Policy page."""
    return render_template("legal/privacy.html")


@views_bp.route("/terms")
def terms_page():
    """Render public Terms of Service page."""
    return render_template("legal/terms.html")


@views_bp.route("/data-deletion")
def data_deletion_page():
    """Render public Data Export & Deletion instructions page."""
    return render_template("legal/data_deletion.html")


@views_bp.route("/api/health")
def api_health():
    """Service health check endpoint for monitoring, Vercel status, and uptime verification."""
    import requests
    from ... import __version__

    is_vercel = os.environ.get("VERCEL") == "1"
    supabase_cfg = get_supabase_config()
    auth_backend_ready = bool(supabase_cfg.get("supabase_url") and supabase_cfg.get("supabase_anon_key"))
    production_misconfigured = is_vercel and not auth_backend_ready

    memory_configured = bool(
        supabase_cfg.get("supabase_url")
        and (supabase_cfg.get("supabase_anon_key") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY"))
    )

    db_status = "unconfigured"
    if memory_configured:
        db_status = "connected"
        if request.args.get("deep") == "1":
            try:
                probe_url = f"{supabase_cfg['supabase_url']}/rest/v1/"
                resp = requests.get(
                    probe_url,
                    headers={"apikey": supabase_cfg.get("supabase_anon_key") or ""},
                    timeout=1.5,
                )
                if resp.status_code in (401, 403):
                    db_status = "auth_error"
                elif resp.status_code not in (200, 404):
                    db_status = "unreachable"
            except Exception:
                db_status = "unreachable"

    from flask import current_app
    from ... import billing, branding, email_providers, runs

    has_any_env = bool(
        memory_configured
        or os.environ.get("GEMINI_API_KEY")
        or os.environ.get("GROQ_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
        or os.environ.get("SMTP_PASS")
        or os.environ.get("RESEND_API_KEY")
        or os.environ.get("BREVO_API_KEY")
    )
    mode = "vercel" if is_vercel else ("local" if has_any_env else "local-zero-env")

    return jsonify(
        {
            "status": "misconfigured" if production_misconfigured else "healthy",
            "service": "job-hunter",
            "app_name": branding.get_app_name(),
            "app_base_url": branding.get_app_base_url(),
            "github_repo": branding.get_github_repo(),
            "version": __version__,
            "environment": "vercel" if is_vercel else "local",
            "mode": mode,
            "auth_required": supabase_cfg.get("auth_required", False),
            "memory_connected": memory_configured,
            "database_status": db_status,
            "email_provider": email_providers.resolve_email_provider(),
            "queue_backend": runs.resolve_queue_backend(),
            "billing_enabled": billing.is_billing_enabled(),
            "billing_provider": billing.active_billing_provider() if billing.is_billing_enabled() else "none",
            "billing_mode": billing.billing_mode() if billing.is_billing_enabled() else "",
            "rate_limit_backend": current_app.config.get("RATELIMIT_STORAGE_BACKEND", "memory"),
            "analytics": "vercel" if is_vercel else "none",
            "llm_default_model": (os.environ.get("SCREEN_MODEL") or os.environ.get("LLM_MODEL") or "gemini-3.5-flash").strip(),
            "timestamp": time.time(),
            "utc_time": time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime()),
        }
    ), 503 if production_misconfigured else 200


@views_bp.route("/robots.txt")
def serve_robots():
    """Serve SEO robots.txt pointing to sitemap."""
    from ... import branding

    base = (branding.get_app_base_url() or request.host_url.rstrip("/")).replace("\r", "").replace("\n", "").strip()
    body = f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {base}/sitemap.xml\n"
    resp = make_response(body)
    resp.headers["Content-Type"] = "text/plain; charset=utf-8"
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@views_bp.route("/sitemap.xml")
def serve_sitemap():
    """Serve minimal public XML sitemap with escaped URLs."""
    from xml.sax.saxutils import escape as _xml_escape
    from ... import branding

    base = (branding.get_app_base_url() or request.host_url.rstrip("/")).replace("\r", "").replace("\n", "").strip().rstrip("/")
    urls = [f"{base}/", f"{base}/privacy", f"{base}/terms", f"{base}/data-deletion"]
    entries = "".join(f"<url><loc>{_xml_escape(u)}</loc></url>" for u in urls)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{entries}</urlset>'
    resp = make_response(xml)
    resp.headers["Content-Type"] = "application/xml; charset=utf-8"
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@views_bp.route("/site.webmanifest")
def serve_webmanifest():
    """Serve lightweight PWA web manifest."""
    from ... import branding

    app_name = branding.get_app_name()
    resp = jsonify(
        {
            "name": app_name,
            "short_name": app_name,
            "start_url": "/",
            "display": "standalone",
            "background_color": "#ffffff",
            "theme_color": "#0d9488",
            "icons": [
                {"src": "/static/favicon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "/logo.png", "sizes": "512x512", "type": "image/png"},
            ],
        }
    )
    resp.headers["Content-Type"] = "application/manifest+json"
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@views_bp.route("/logo.png")
def serve_logo():
    """Serve brand logo PNG across deployment root locations."""
    candidates = [
        ROOT / "assets" / "logo.png",
        ROOT / "static" / "assets" / "logo.png",
        ROOT / "static" / "logo.png",
        ROOT / "logo.png",
    ]
    for p in candidates:
        resolved = p.resolve()
        if resolved.is_file():
            return send_file(str(resolved), mimetype="image/png")
    return "", 204


@views_bp.route("/favicon.ico")
def serve_favicon():
    """Serve brand favicon (.ico preferred, falling back to logo.png)."""
    ico_candidates = [
        ROOT / "assets" / "favicon.ico",
        ROOT / "static" / "assets" / "favicon.ico",
        ROOT / "static" / "favicon.ico",
        ROOT / "favicon.ico",
    ]
    for p in ico_candidates:
        resolved = p.resolve()
        if resolved.is_file():
            return send_file(str(resolved), mimetype="image/x-icon")
    return serve_logo()


@views_bp.route("/api/auth/config")
def api_auth_config():
    """Return public Supabase configuration for client authentication initialization."""
    cfg = get_supabase_config()
    production_misconfigured = os.environ.get("VERCEL") == "1" and not (
        cfg["supabase_url"] and cfg["supabase_anon_key"]
    )
    if production_misconfigured:
        return jsonify(
            {
                "status": "error",
                "code": "AUTH_BACKEND_MISCONFIGURED",
                "message": "Authentication is temporarily unavailable. Please try again later.",
            }
        ), 503
    return jsonify(
        {
            "status": "success",
            "auth_required": cfg["auth_required"],
            "supabase_url": cfg["supabase_url"],
            "supabase_anon_key": cfg["supabase_anon_key"],
        }
    )


@views_bp.route("/api/auth/user")
@require_auth
def api_auth_user():
    """Return currently authenticated user details from session context."""
    return jsonify({"status": "success", "user": getattr(g, "user", None)})
