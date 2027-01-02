"""Job Hunter Web Application Factory and Flask Engine."""

from __future__ import annotations

import logging
import os
from typing import Optional
from pathlib import Path

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from ..branding import get_app_base_url, get_branding_context
from ..observability import configure_logging, init_sentry
from .routes import views_bp, jobs_bp, profile_bp, pipeline_bp, account_bp, billing_bp
from .state import (
    ROOT,
    get_project_root,
    get_current_user_context,
    get_user_pipeline_state,
    set_user_pipeline_state,
    get_store_version,
    _USER_PIPELINE_STATES,
    _PIPELINE_LOCK,
)

logger = logging.getLogger(__name__)


def handle_exception(e: Exception):
    """Global exception handler converting unhandled exceptions into structured JSON responses.

    In production: returns a generic message to the client — never raw exception strings
    or stack traces, which can leak internal implementation details and credentials.
    Full details are always logged server-side regardless of environment.
    """
    if isinstance(e, HTTPException):
        return jsonify({"status": "error", "message": e.description or str(e)}), e.code
    import traceback

    logger.error("Unhandled Exception in Flask app:\n%s", traceback.format_exc())
    # In production: generic message. In development: include the error for easier debugging.
    is_prod = os.environ.get("VERCEL") == "1" or os.environ.get("FLASK_ENV") == "production"
    client_msg = "An internal error occurred. Please try again later." if is_prod else f"Internal Error: {str(e)}"
    return jsonify({"status": "error", "message": client_msg}), 500


def add_cache_headers(response):
    """Add security headers and ensure dynamic API responses are never improperly cached."""
    # Standard security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
    if request.is_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

    # Content-Security-Policy: restricts resource origins to prevent XSS/injection attacks
    # while permitting Supabase Auth JS, Google Fonts, and lazy-loaded Razorpay Checkout.
    base_url = get_app_base_url()
    img_src = f"'self' data: blob: https://*.razorpay.com {base_url}" if base_url else "'self' data: blob: https://*.razorpay.com"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' https://cdn.jsdelivr.net https://checkout.razorpay.com https://cdn.razorpay.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net; "
        "font-src 'self' https://fonts.gstatic.com; "
        f"img-src {img_src}; "
        "frame-src 'self' https://api.razorpay.com https://checkout.razorpay.com; "
        "connect-src 'self' https://*.supabase.co https://api.github.com https://api.groq.com "
        "https://generativelanguage.googleapis.com https://api.pwnedpasswords.com "
        "https://api.razorpay.com https://lumberjack.razorpay.com; "
        "object-src 'none'; "
        "frame-ancestors 'none';"
    )

    # Permissions-Policy: disable browser features not needed by this app
    response.headers["Permissions-Policy"] = 'camera=(), microphone=(), geolocation=(), payment=(self "https://checkout.razorpay.com")'

    # API cache-busting: ensure JSON responses are always fresh
    if request.path.startswith("/api/") and not request.path.endswith(".py"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif request.path.startswith("/static/"):
        # index.html appends ?h=<mtime> for content-hashed assets; safe to cache immutably.
        if request.args.get("h"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600"
    return response


def create_app(
    template_folder: Optional[str | Path] = None,
    static_folder: Optional[str | Path] = None,
) -> Flask:
    """Create and configure an instance of the Job Hunter Flask application."""
    configure_logging()
    init_sentry()
    root_dir = get_project_root()
    tmpl = str(template_folder or (root_dir / "templates"))
    stat = str(static_folder or (root_dir / "static"))

    app = Flask(
        "jobhunt.web",
        root_path=str(root_dir),
        template_folder=tmpl,
        static_folder=stat,
    )

    is_prod = os.environ.get("VERCEL") == "1" or os.environ.get("FLASK_ENV") == "production"
    secret_key = (os.environ.get("FLASK_SECRET_KEY") or "").strip()
    if is_prod and len(secret_key) < 32:
        raise RuntimeError(
            "FLASK_SECRET_KEY must be set to at least 32 characters in production (VERCEL=1 or FLASK_ENV=production)."
        )
    app.config["SECRET_KEY"] = secret_key or os.urandom(24).hex()
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
    app.config["SESSION_COOKIE_SECURE"] = is_prod
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    # Support reverse proxy headers (Vercel edge proxies) for accurate remote IP rate limiting
    try:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)  # type: ignore[method-assign]
    except Exception as _exc:
        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    # Rate limiting — gracefully degrades if flask-limiter is not installed.
    # Protects free-tier LLM quota from runaway clients or accidental loops.
    try:
        from flask_limiter import Limiter, RateLimitExceeded
        from flask_limiter.util import get_remote_address

        import sys

        if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
            rate_limit_uri = "memory://"
        else:
            rate_limit_uri = (
                os.environ.get("RATELIMIT_STORAGE_URI")
                or os.environ.get("UPSTASH_REDIS_URL")
                or os.environ.get("REDIS_URL")
                or "memory://"
            )
        limiter = Limiter(
            key_func=get_remote_address,
            app=app,
            default_limits=["500 per hour"],
            storage_uri=rate_limit_uri,
        )
        app.config["RATELIMIT_STORAGE_BACKEND"] = "redis" if rate_limit_uri.startswith(("redis://", "rediss://")) else "memory"
        # Expose the limiter so blueprint routes can apply tighter per-endpoint limits
        app.extensions["limiter"] = limiter
        logger.debug("flask-limiter enabled (default: 500 req/hour per IP)")

        @app.errorhandler(RateLimitExceeded)
        def handle_rate_limit_exceeded(e):
            return jsonify({"status": "error", "message": "Rate limit exceeded. Please wait before retrying."}), 429
    except ImportError:
        logger.debug("flask-limiter not installed — rate limiting disabled. Install with: pip install flask-limiter")

    # Dynamic content-hashed asset versioning (SHA-256 prefix, cached by mtime_ns + size)
    _hash_cache: dict[tuple[str, int, int], str] = {}

    @app.context_processor
    def inject_asset_hash():
        def asset_hash(filename: str) -> str:
            try:
                filepath = Path(app.static_folder or "") / filename
                if filepath.is_file():
                    st = filepath.stat()
                    cache_key = (filename, st.st_mtime_ns, st.st_size)
                    cached = _hash_cache.get(cache_key)
                    if cached:
                        return cached
                    import hashlib as _hashlib

                    digest = _hashlib.sha256(filepath.read_bytes()).hexdigest()[:12]
                    _hash_cache[cache_key] = digest
                    return digest
            except Exception as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
            return "103"

        return {
            "asset_hash": asset_hash,
            "is_vercel": os.environ.get("VERCEL") == "1",
            **get_branding_context(),
        }

    # Register global hooks & error handlers
    app.after_request(add_cache_headers)
    app.errorhandler(Exception)(handle_exception)

    # Register modular Blueprints
    app.register_blueprint(views_bp)
    app.register_blueprint(jobs_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(pipeline_bp)
    app.register_blueprint(account_bp)
    app.register_blueprint(billing_bp)

    return app


__all__ = [
    "create_app",
    "handle_exception",
    "add_cache_headers",
    "get_project_root",
    "get_current_user_context",
    "get_user_pipeline_state",
    "set_user_pipeline_state",
    "get_store_version",
    "_USER_PIPELINE_STATES",
    "_PIPELINE_LOCK",
    "ROOT",
]
