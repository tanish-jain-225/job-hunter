"""Send the digest over SMTP. Gmail: use an App Password, not your login."""

from __future__ import annotations

import email.utils
import os
import re
import smtplib
import threading
import time
from email.message import EmailMessage

import logging
logger = logging.getLogger(__name__)


# Dynamic operational limits: 50,000 allows seamless scaling from Free Gmail (500/day)
# to Google Workspace (2,000/day) and Paid SMTP Relays (SES/Resend/SendGrid) with zero code edits.
MAX_DAILY_SEND: int = int(os.environ.get("MAX_DAILY_SEND") or 50000)
SMTP_TIMEOUT: int = 30

_sent_counter: int = 0
_SEND_LOCK = threading.Lock()


def is_smtp_quota_error(exc: BaseException) -> bool:
    """Return True if an SMTP exception indicates upstream daily send quota or rate exhaustion."""
    msg = str(exc or "").lower()
    quota_tokens = (
        "5.4.5",
        "4.7.0",
        "daily user sending",
        "daily sending",
        "sending limit",
        "quota exceeded",
        "exceeded your daily",
        "too many emails",
        "rate limit",
    )
    return any(tok in msg for tok in quota_tokens)


def get_sent_count() -> int:
    """Return total number of emails dispatched in this runtime process."""
    with _SEND_LOCK:
        return _sent_counter


def reset_sent_count() -> None:
    """Reset the dispatch counter (useful for unit tests)."""
    global _sent_counter
    with _SEND_LOCK:
        _sent_counter = 0


def _sanitize_header_value(value: str) -> str:
    """Strip CR/LF characters from email headers to prevent header injection (CWE-93)."""
    return str(value or "").replace("\r", " ").replace("\n", " ").strip()


def build_message(subject: str, html_body: str, to_addr: str, from_addr: str) -> EmailMessage:
    """Construct an RFC-compliant EmailMessage with plain-text fallback and deliverability headers."""
    safe_subject = _sanitize_header_value(subject)
    safe_to = _sanitize_header_value(to_addr)
    safe_from = _sanitize_header_value(from_addr)
    msg = EmailMessage()
    msg["Subject"] = safe_subject
    msg["From"] = safe_from
    msg["To"] = safe_to
    msg["Date"] = email.utils.formatdate(localtime=True)
    _, parsed_from = email.utils.parseaddr(safe_from)
    msgid_domain = parsed_from.split("@")[-1].strip() if "@" in parsed_from else None
    msg["Message-ID"] = email.utils.make_msgid(domain=msgid_domain or None)
    msg["Auto-Submitted"] = "auto-generated"
    msg["Precedence"] = "bulk"
    msg["X-Auto-Response-Suppress"] = "All"
    unsub_addr = parsed_from or safe_from
    unsub_header = f"<mailto:{unsub_addr}?subject=Unsubscribe>"
    try:
        from . import branding as _branding
        from .email_providers import build_unsubscribe_url

        if _branding.get_app_base_url():
            https_unsub = build_unsubscribe_url(safe_to)
            if https_unsub:
                unsub_header = f"<{https_unsub}>, <mailto:{unsub_addr}?subject=Unsubscribe>"
    except Exception as _exc:
        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
    msg["List-Unsubscribe"] = unsub_header
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"

    # Provide clean plain-text fallback (strip <style>/<script> blocks and decode HTML entities)
    import html as _html

    plain_text = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", html_body, flags=re.IGNORECASE | re.DOTALL)
    plain_text = _html.unescape(re.sub(r"<[^>]+>", " ", plain_text))
    plain_text = re.sub(r"\s+", " ", plain_text).strip()
    if not plain_text:
        plain_text = "Job Hunter Executive Digest. Please open in an HTML-capable email client."
    else:
        plain_text = plain_text[:2000]

    msg.set_content(plain_text)
    msg.add_alternative(html_body, subtype="html")
    return msg


class SMTPSession:
    """Manages a persistent, reusable SMTP connection across multi-user batches.

    Prevents repeated connection handshakes and TLS negotiations that can trigger
    SMTP rate-limiting or anti-abuse throttling (e.g. Gmail 421 4.7.0).
    """

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        user: str | None = None,
        password: str | None = None,
        timeout: int = SMTP_TIMEOUT,
    ):
        from .auth import _load_env_if_needed

        _load_env_if_needed()

        self.host = (host or os.getenv("SMTP_HOST") or "smtp.gmail.com").strip()
        raw_port = str(port or os.getenv("SMTP_PORT") or "587").strip()
        self.port = int(raw_port) if raw_port.isdigit() else 587
        self.user = (user or os.environ.get("SMTP_USER", "")).strip()
        self.password = (password or os.environ.get("SMTP_PASS", "")).strip()
        self.timeout = timeout
        self.server: smtplib.SMTP | None = None
        self._lock = threading.RLock()

    def connect(self) -> SMTPSession:
        """Connect and authenticate to SMTP server."""
        with self._lock:
            if not self.user or not self.password:
                raise ValueError("SMTP_USER and SMTP_PASS environment variables must not be empty.")
            if self.server is not None:
                try:
                    status = self.server.noop()[0]
                    if status == 250:
                        return self
                except Exception:
                    self.close()

            try:
                self.server = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
                self.server.starttls()
                self.server.login(self.user, self.password)
            except smtplib.SMTPAuthenticationError as e:
                print(
                    f"::error::SMTP authentication failed: {e}. If using Gmail, make sure SMTP_PASS is a 16-character App Password (myaccount.google.com/apppasswords), not your login password."
                )
                self.server = None
                raise
            except Exception as e:
                print(f"::error::SMTP connection failed ({type(e).__name__}): {e}")
                self.server = None
                raise
            return self

    def send_message(self, msg: EmailMessage) -> None:
        """Send an EmailMessage through the persistent connection with auto-reconnect."""
        global _sent_counter
        with self._lock:
            with _SEND_LOCK:
                if _sent_counter >= MAX_DAILY_SEND:
                    print(
                        f"  [Circuit Breaker] Daily send limit ({MAX_DAILY_SEND}) reached. Skipping dispatch to {msg.get('To')}."
                    )
                    return

            if self.server is None:
                self.connect()

            try:
                assert self.server is not None
                self.server.send_message(msg)
                with _SEND_LOCK:
                    _sent_counter += 1
            except smtplib.SMTPResponseException as e:
                if is_smtp_quota_error(e):
                    raise
                # Attempt one reconnection and retry
                self.connect()
                assert self.server is not None
                self.server.send_message(msg)
                with _SEND_LOCK:
                    _sent_counter += 1
            except smtplib.SMTPServerDisconnected:
                # Attempt one reconnection and retry
                self.connect()
                assert self.server is not None
                self.server.send_message(msg)
                with _SEND_LOCK:
                    _sent_counter += 1

    def close(self) -> None:
        """Safely close the SMTP connection."""
        with self._lock:
            if self.server is not None:
                try:
                    self.server.quit()
                except Exception as _exc:
                    logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
                finally:
                    self.server = None

    def __enter__(self) -> SMTPSession:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


def send(
    subject: str,
    html_body: str,
    to_email: str | None = None,
    session: SMTPSession | None = None,
) -> None:
    global _sent_counter
    from .auth import _load_env_if_needed

    _load_env_if_needed()
    user = os.environ["SMTP_USER"].strip()
    password = os.environ["SMTP_PASS"].strip()
    if not user or not password:
        raise ValueError("SMTP_USER and SMTP_PASS environment variables must not be empty.")
    to_addr = (to_email or os.getenv("MAIL_TO") or user).strip()

    with _SEND_LOCK:
        if _sent_counter >= MAX_DAILY_SEND:
            print(f"  [Circuit Breaker] Daily send limit ({MAX_DAILY_SEND}) reached. Skipping dispatch to {to_addr}.")
            return

    msg = build_message(subject, html_body, to_addr, user)

    if session is not None:
        session.send_message(msg)
        print(f"  mailed -> {to_addr}")
        return

    host = (os.getenv("SMTP_HOST") or "smtp.gmail.com").strip()
    raw_port = (os.getenv("SMTP_PORT") or "587").strip()
    port = int(raw_port) if raw_port.isdigit() else 587

    max_retries = 2
    for attempt in range(max_retries):
        try:
            with smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT) as s:
                s.starttls()
                s.login(user, password)
                s.send_message(msg)
            with _SEND_LOCK:
                _sent_counter += 1
            print(f"  mailed -> {to_addr}")
            return
        except smtplib.SMTPAuthenticationError as e:
            print(
                f"::error::SMTP authentication failed: {e}. If using Gmail, make sure SMTP_PASS is a 16-character App Password (myaccount.google.com/apppasswords), not your login password."
            )
            raise
        except Exception as e:
            if attempt < max_retries - 1:
                print(f"  ! SMTP network notice ({e}) — retrying in 2.0s ({attempt + 1}/{max_retries})...")
                time.sleep(2.0)
                continue
            print(f"::error::SMTP sending failed ({type(e).__name__}): {e}")
            raise
