"""Company career board live verification module (`jobhunt verify`).

Audits target company career boards live against public ATS APIs to verify HTTP accessibility
and check endpoint validity across Greenhouse, Lever, Ashby, Workable, SmartRecruiters, BambooHR,
Recruitee, Breezy, and Pinpoint.
"""

from __future__ import annotations

import concurrent.futures
import logging
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
import yaml

from .branding import user_agent
from .fetch import REGISTERED_ATS
from .parsers.utils import is_safe_url, is_valid_slug

logger = logging.getLogger(__name__)


def _verify_headers() -> dict[str, str]:
    return {
        "User-Agent": user_agent("JobHunterVerify"),
        "Accept": "application/json, text/plain, */*",
    }


def check_single_board(
    company: dict, timeout: int = 10, session: requests.Session | None = None
) -> tuple[dict, bool, Any]:
    """Check a single company's ATS board endpoint with SSRF redirect-hop checks."""
    ats = str(company.get("ats", "")).lower().strip()
    slug = str(company.get("slug", "")).strip()

    if ats not in REGISTERED_ATS:
        return company, False, "Unknown ATS"

    if not slug:
        return company, False, "Missing company slug"
    if not is_valid_slug(slug):
        return company, False, "Invalid company slug"

    url_template, _ = REGISTERED_ATS[ats]
    url = url_template.format(slug=slug)
    if not is_safe_url(url):
        return company, False, "Blocked unsafe URL"
    sess = session or requests
    headers = _verify_headers()

    for attempt in range(2):
        try:
            current_url = url
            r = None
            for _hop in range(4):
                r = sess.get(current_url, headers=headers, timeout=timeout, allow_redirects=False)
                if r.status_code in (301, 302, 303, 307, 308):
                    location = str(r.headers.get("Location") or "").strip()
                    if not location:
                        return company, False, r.status_code
                    next_url = urljoin(current_url, location)
                    if not is_safe_url(next_url):
                        return company, False, "Blocked unsafe redirect"
                    current_url = next_url
                    continue
                break
            if r is not None and r.status_code == 200:
                return company, True, 200
            if attempt == 1:
                return company, False, (r.status_code if r is not None else "Too many redirects")
        except Exception as e:
            if attempt == 1:
                return company, False, str(e)[:40]
    return company, False, "Failed after retries"


def audit_company_boards(
    companies_input: list[dict] | Path | str | None = None,
    max_workers: int = 25,
    timeout: int = 7,
) -> dict[str, Any]:
    """Audit company career boards concurrently.

    Returns:
        dict containing 'total', 'valid_count', 'invalid_count', 'valid', and 'invalid' lists.
    """
    company_list: list[dict] = []

    if companies_input is None:
        companies_input = Path("companies.yaml")

    if isinstance(companies_input, (str, Path)):
        p = Path(companies_input)
        if p.is_file():
            try:
                data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                company_list = (
                    data.get("companies", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
                )
            except Exception as e:
                logger.error("Failed to load companies file %s: %s", p, e)
    elif isinstance(companies_input, list):
        company_list = [c for c in companies_input if isinstance(c, dict)]

    if not company_list:
        return {
            "total": 0,
            "valid_count": 0,
            "invalid_count": 0,
            "valid": [],
            "invalid": [],
        }

    valid: list[tuple[dict, Any]] = []
    invalid: list[tuple[dict, Any]] = []

    with requests.Session() as session:
        workers = min(max_workers, max(1, len(company_list)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(check_single_board, c, timeout=timeout, session=session) for c in company_list]
            for future in concurrent.futures.as_completed(futures):
                try:
                    c, ok, status = future.result()
                    if ok:
                        valid.append((c, status))
                    else:
                        invalid.append((c, status))
                except Exception as e:
                    logger.warning("Error checking company board: %s", e)

    return {
        "total": len(company_list),
        "valid_count": len(valid),
        "invalid_count": len(invalid),
        "valid": valid,
        "invalid": invalid,
    }
