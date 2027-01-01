"""Optional zero-cost observability: PostHog analytics, Sentry errors, and structured JSON logs."""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Any

import requests

logger = logging.getLogger(__name__)
_SENTRY_INITIALIZED = False
_INIT_LOCK = threading.Lock()


class JsonLogFormatter(logging.Formatter):
    """Minimal structured JSON log formatter enabled when LOG_FORMAT=json."""

    def format(self, record: logging.LogRecord) -> str:
        record.message = record.getMessage()
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.message,
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    """Apply structured JSON logging when LOG_FORMAT=json is configured."""
    if os.environ.get("LOG_FORMAT", "").strip().lower() != "json":
        return
    root = logging.getLogger()
    for handler in root.handlers:
        handler.setFormatter(JsonLogFormatter())


def init_sentry() -> bool:
    """Initialize Sentry SDK if SENTRY_DSN and sentry-sdk are both available (no-op otherwise)."""
    global _SENTRY_INITIALIZED
    dsn = (os.environ.get("SENTRY_DSN") or "").strip()
    if not dsn:
        return False
    with _INIT_LOCK:
        if _SENTRY_INITIALIZED:
            return True
        try:
            import sentry_sdk  # type: ignore[import-not-found]

            sentry_sdk.init(
                dsn=dsn,
                traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE") or 0.1),
                send_default_pii=False,
                environment=os.environ.get("FLASK_ENV") or ("vercel" if os.environ.get("VERCEL") == "1" else "local"),
            )
            _SENTRY_INITIALIZED = True
            return True
        except ImportError:
            logger.debug("SENTRY_DSN is set but sentry-sdk is not installed; skipping.")
            return False
        except Exception as exc:
            logger.warning("Failed to initialize Sentry: %s", exc)
            return False


def capture_event(event: str, distinct_id: str, properties: dict[str, Any] | None = None) -> bool:
    """Send a privacy-safe product event to PostHog HTTP API if POSTHOG_API_KEY is configured."""
    api_key = (os.environ.get("POSTHOG_API_KEY") or "").strip()
    if not api_key or not event or not distinct_id:
        return False
    host = (os.environ.get("POSTHOG_HOST") or "https://us.i.posthog.com").strip().rstrip("/")
    payload = {
        "api_key": api_key,
        "event": event,
        "distinct_id": distinct_id,
        "properties": properties or {},
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    try:
        resp = requests.post(f"{host}/capture/", json=payload, timeout=2.5)
        return 200 <= resp.status_code < 300
    except Exception:
        return False
