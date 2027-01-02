"""Supabase Authentication & JWT Session Verification Module for Job Hunter.

Provides token extraction, Supabase Auth API / JWT signature validation,
caching, and a Flask @require_auth decorator to secure API endpoints.
"""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import threading
import time
import urllib.parse
from urllib.parse import urlsplit
from typing import Any, Callable, Dict, Optional

import requests
from flask import current_app, g, jsonify, request

logger = logging.getLogger(__name__)

try:
    import jwt
except ImportError:
    jwt = None  # type: ignore

# In-memory token verification cache: token_hash -> (user_dict, expires_at_epoch)
_TOKEN_CACHE: Dict[str, tuple[Dict[str, Any], float]] = {}
_TOKEN_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 60.0
_MAX_TOKEN_CACHE_SIZE = 1000


def _prune_token_cache_locked(now: float) -> None:
    """Sweep expired tokens and cap maximum memory footprint (must be called with _TOKEN_CACHE_LOCK)."""
    expired = [h for h, (_, exp) in _TOKEN_CACHE.items() if now >= exp]
    for h in expired:
        _TOKEN_CACHE.pop(h, None)
    if len(_TOKEN_CACHE) > _MAX_TOKEN_CACHE_SIZE:
        # Evict oldest excess items
        excess = len(_TOKEN_CACHE) - _MAX_TOKEN_CACHE_SIZE
        for h in list(_TOKEN_CACHE.keys())[:excess]:
            _TOKEN_CACHE.pop(h, None)


def _prune_token_cache(now: float) -> None:
    """Sweep expired tokens with thread safety."""
    with _TOKEN_CACHE_LOCK:
        _prune_token_cache_locked(now)


_ENV_LOADED = False


def _load_env_if_needed() -> None:
    """Ensure .env is loaded via jobhunt.cli helper."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    try:
        from jobhunt import cli

        cli._load_env()
        _ENV_LOADED = True
    except Exception as _exc:
        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)


def get_supabase_config() -> dict[str, Any]:
    """Return Supabase configuration dictionary from environment variables."""
    _load_env_if_needed()
    url = (os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
    anon_key = (os.environ.get("SUPABASE_ANON_KEY") or "").strip()
    jwt_secret = (os.environ.get("SUPABASE_JWT_SECRET") or "").strip()
    auth_req_env = (os.environ.get("AUTH_REQUIRED") or "").strip().lower()

    is_production = os.environ.get("VERCEL") == "1" or os.environ.get("FLASK_ENV") == "production"
    if auth_req_env in ("0", "false", "no", "off"):
        # Never allow a deployment setting to disable protection for production APIs.
        auth_required = is_production
    elif auth_req_env in ("1", "true", "yes", "on"):
        auth_required = True
    else:
        # If credentials exist, default to requiring auth; otherwise false for local dev
        auth_required = bool(url and anon_key)

    return {
        "supabase_url": url,
        "supabase_anon_key": anon_key,
        "supabase_jwt_secret": jwt_secret,
        "auth_required": auth_required,
    }


def is_auth_required() -> bool:
    """Check if authentication is active and required for API access."""
    cfg = get_supabase_config()
    return bool(cfg["auth_required"])


def _parse_supabase_cookie_val(val: str) -> Optional[str]:
    """Parse Supabase session cookie payload (handles JSON, arrays, and URL-encoding)."""
    if not val:
        return None
    try:
        raw_val = urllib.parse.unquote(val.strip())
        if raw_val.startswith('"') and raw_val.endswith('"') and len(raw_val) >= 2:
            raw_val = raw_val[1:-1]
            raw_val = urllib.parse.unquote(raw_val)
        c_data = json.loads(raw_val)
        if isinstance(c_data, dict) and c_data.get("access_token"):
            return str(c_data["access_token"])
        elif isinstance(c_data, list) and len(c_data) > 0 and isinstance(c_data[0], str):
            return str(c_data[0])
    except Exception as _exc:
        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
    return None


def extract_bearer_token() -> Optional[str]:
    """Extract Bearer access token from Authorization header or HttpOnly cookie."""
    # 1. Authorization header: "Bearer <token>" (case-insensitive, preferred)
    auth_header = request.headers.get("Authorization", "").strip()
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token

    # 2. HttpOnly cookie fallback (supports standard and Supabase SSR formats)
    for c_name in ("sb_access_token", "supabase_token"):
        cookie_token = request.cookies.get(c_name)
        if cookie_token and cookie_token.strip():
            return cookie_token.strip()

    # 3. Check parsed request.cookies for Supabase session cookies (sb-*-auth-token + chunked .0/.1)
    chunked: dict[str, list[tuple[int, str]]] = {}
    for k, v in request.cookies.items():
        if k.startswith("sb-") and k.endswith("-auth-token"):
            parsed_token = _parse_supabase_cookie_val(v)
            if parsed_token:
                return parsed_token
        elif k.startswith("sb-") and "-auth-token." in k:
            base, _, idx_str = k.rpartition(".")
            if idx_str.isdigit():
                chunked.setdefault(base, []).append((int(idx_str), v))
    for parts in chunked.values():
        joined = "".join(val for _, val in sorted(parts, key=lambda x: x[0]))
        parsed_token = _parse_supabase_cookie_val(joined)
        if parsed_token:
            return parsed_token

    # 4. Fallback: Parse raw Cookie header directly in case HTTP server / RFC 6265 parser
    # dropped unencoded JSON cookie values (e.g. Werkzeug 3.1.9+ strict parser)
    raw_cookie_header = request.headers.get("Cookie", "")
    if "sb-" in raw_cookie_header or "supabase_" in raw_cookie_header:
        for part in raw_cookie_header.split(";"):
            part = part.strip()
            if not part or "=" not in part:
                continue
            k, v = part.split("=", 1)
            k = k.strip()
            v = v.strip()
            if k in ("sb_access_token", "supabase_token") and v:
                return v
            if k.startswith("sb-") and k.endswith("-auth-token"):
                raw_token = _parse_supabase_cookie_val(v)
                if raw_token:
                    return raw_token

    return None


def verify_token(token: str) -> Optional[Dict[str, Any]]:
    """Validate a Supabase JWT token and return user profile information dict or None."""
    if not token or not isinstance(token, str):
        return None

    cfg = get_supabase_config()
    url = cfg["supabase_url"]
    anon_key = cfg["supabase_anon_key"]
    jwt_secret = cfg["supabase_jwt_secret"]

    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = time.time()

    # Check memory cache (thread-safe)
    with _TOKEN_CACHE_LOCK:
        if token_hash in _TOKEN_CACHE:
            user_info, expires_at = _TOKEN_CACHE[token_hash]
            if now < expires_at:
                return user_info
            else:
                _TOKEN_CACHE.pop(token_hash, None)

    # 1. Try local PyJWT verification if SUPABASE_JWT_SECRET is configured.
    # Supabase access tokens use the project auth endpoint as issuer and the
    # authenticated audience. Validate both when the project URL is available.
    if jwt and jwt_secret:
        try:
            decode_options = {"verify_signature": True, "verify_exp": True, "verify_aud": False}
            decode_kwargs: dict[str, Any] = {
                "algorithms": ["HS256"],
                "options": decode_options,
            }
            decoded = jwt.decode(
                token,
                jwt_secret,
                **decode_kwargs,
            )
            if not decoded.get("sub"):
                return None
            if url:
                expected_issuer = f"{url}/auth/v1"
                supplied_issuer = decoded.get("iss")
                supplied_audience = decoded.get("aud")
                if not supplied_issuer or supplied_issuer != expected_issuer:
                    return None
                if not supplied_audience or (
                    supplied_audience != "authenticated"
                    and not (isinstance(supplied_audience, list) and "authenticated" in supplied_audience)
                ):
                    return None
            user_data = {
                "id": decoded.get("sub"),
                "email": decoded.get("email"),
                "role": decoded.get("role", "authenticated"),
                "user_metadata": decoded.get("user_metadata", {}),
                "app_metadata": decoded.get("app_metadata", {}),
            }
            jwt_exp = decoded.get("exp")
            cache_exp = min(now + _CACHE_TTL_SECONDS, float(jwt_exp)) if jwt_exp else now + _CACHE_TTL_SECONDS
            with _TOKEN_CACHE_LOCK:
                _prune_token_cache_locked(now)
                _TOKEN_CACHE[token_hash] = (user_data, cache_exp)
            return user_data
        except Exception as _exc:
            # Fall through to Supabase Auth API verification
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    # 2. Verify with Supabase Auth endpoint (GET /auth/v1/user)
    if url and anon_key:
        try:
            endpoint = f"{url}/auth/v1/user"
            headers = {
                "Authorization": f"Bearer {token}",
                "apikey": anon_key,
            }
            resp = requests.get(endpoint, headers=headers, timeout=5)
            if resp.status_code == 200:
                user_obj = resp.json()
                user_data = {
                    "id": user_obj.get("id"),
                    "email": user_obj.get("email"),
                    "role": user_obj.get("role", "authenticated"),
                    "user_metadata": user_obj.get("user_metadata", {}),
                    "app_metadata": user_obj.get("app_metadata", {}),
                    "created_at": user_obj.get("created_at"),
                }
                with _TOKEN_CACHE_LOCK:
                    _prune_token_cache_locked(now)
                    _TOKEN_CACHE[token_hash] = (user_data, now + _CACHE_TTL_SECONDS)
                return user_data
        except Exception as e:
            logger.warning("[Auth] Supabase verification request failed: %s", e)
            return None

    # 3. Unsigned JWT fallback is allowed ONLY in explicit local dev opt-in, never in production.
    is_prod = os.environ.get("VERCEL") == "1" or os.environ.get("FLASK_ENV") == "production"
    allow_dev = (os.environ.get("ALLOW_INSECURE_DEV_AUTH") or "").strip().lower() in ("1", "true", "yes")
    if jwt and allow_dev and not is_prod and not is_auth_required():
        try:
            decoded = jwt.decode(token, options={"verify_signature": False})
            return {
                "id": decoded.get("sub", "dev_user"),
                "email": decoded.get("email", "dev@example.com"),
                "role": "authenticated",
            }
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            logger.debug("Ignored invalid unsigned dev JWT: %s", exc)

    return None


def clear_token_cache() -> None:
    """Clear in-memory token cache (useful for testing)."""
    with _TOKEN_CACHE_LOCK:
        _TOKEN_CACHE.clear()


def get_admin_emails() -> set[str]:
    """Return lowercase set of admin emails from ADMIN_EMAILS (comma-separated)."""
    _load_env_if_needed()
    raw = os.environ.get("ADMIN_EMAILS") or ""
    return {part.strip().lower() for part in raw.split(",") if part.strip() and "@" in part}


def is_admin_email(email: str | None) -> bool:
    """Return True if *email* is listed in ADMIN_EMAILS."""
    clean = (email or "").strip().lower()
    return bool(clean) and clean in get_admin_emails()


def require_admin(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator requiring an authenticated user whose email is in ADMIN_EMAILS."""

    @require_auth
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        user = getattr(g, "user", None) or {}
        if not is_admin_email(user.get("email")):
            return (
                jsonify(
                    {
                        "status": "error",
                        "code": "FORBIDDEN",
                        "message": "Admin access required.",
                    }
                ),
                403,
            )
        return fn(*args, **kwargs)

    return wrapper


def require_auth(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Decorator to require valid Supabase JWT authentication on Flask route."""

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        auth_required = is_auth_required()
        # Test clients may explicitly exercise unauthenticated local flows even when
        # a test sets VERCEL to cover deployment-specific branches.
        if current_app.testing and (os.environ.get("AUTH_REQUIRED") or "").strip().lower() in {
            "0", "false", "no", "off"
        }:
            auth_required = False
        if not auth_required:
            # In dev mode with auth disabled, still extract token identity if passed
            tok = extract_bearer_token()
            user_info = verify_token(tok) if tok else None
            base_user: dict[str, Any] = dict(user_info) if user_info else {"id": "local_dev_user", "email": "developer@local", "role": "authenticated"}
            base_user["is_admin"] = is_admin_email(base_user.get("email"))
            g.user = base_user
            return fn(*args, **kwargs)

        token = extract_bearer_token()
        if not token:
            return jsonify(
                {
                    "status": "error",
                    "message": "Authentication required. Missing Bearer access token in Authorization header.",
                    "code": "UNAUTHORIZED",
                }
            ), 401

        auth_hdr = request.headers.get("Authorization", "").strip()
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not auth_hdr.lower().startswith("bearer "):
            origin = request.headers.get("Origin")
            referer = request.headers.get("Referer")
            request_origin = request.host_url.rstrip("/")
            supplied_origin = origin or (
                f"{urlsplit(referer).scheme}://{urlsplit(referer).netloc}" if referer else None
            )
            if not supplied_origin or supplied_origin.rstrip("/").casefold() != request_origin.casefold():
                return jsonify(
                    {"status": "error", "message": "Cross-site state-changing requests are not allowed.", "code": "CSRF_REJECTED"}
                ), 403

        user = verify_token(token)
        if not user:
            return jsonify(
                {
                    "status": "error",
                    "message": "Invalid or expired Supabase authentication session. Please sign in again.",
                    "code": "INVALID_TOKEN",
                }
            ), 401

        enriched = dict(user)
        enriched["is_admin"] = is_admin_email(enriched.get("email"))
        g.user = enriched
        return fn(*args, **kwargs)

    return wrapper
