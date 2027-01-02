"""Fetch jobs from public ATS APIs with concurrency, caching, and SSRF defenses."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Iterable, Sequence

import requests
import yaml
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from .parsers import (
    Job,
    ParserFunc,
    REGISTERED_ATS,
    register_ats,
    strip_html,
    extract_salary_hint,
    is_safe_url,
    is_valid_slug,
    detect_ats_from_url,
    parse_greenhouse,
    parse_lever,
    parse_ashby,
    parse_workable,
    parse_smartrecruiters,
    parse_bamboohr,
    parse_recruitee,
    parse_breezy,
    parse_pinpoint,
)

import logging
logger = logging.getLogger(__name__)


UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) jobhunt/1.0 (personal career intelligence agent)",
    "Accept": "application/json, text/plain, */*",
}
TIMEOUT = 20

# Dict compatibility wrapper pointing to the registry
ENDPOINTS = REGISTERED_ATS

# Global in-memory cache for high-throughput ATS job pooling (TTL: 30 minutes)
_GLOBAL_ATS_CACHE: dict[str, tuple[float, list[Job]]] = {}
_ATS_CACHE_LOCK = threading.Lock()
_MAX_ATS_CACHE_SIZE = 500
_MAX_RESPONSE_BYTES = 30 * 1024 * 1024  # 30 MB hard cap per ATS response


def _prune_ats_cache(now: float, ttl: float = 1800.0) -> None:
    """Sweep expired ATS cached jobs and cap memory size. Caller must hold _ATS_CACHE_LOCK."""
    expired = [k for k, (ts, _) in _GLOBAL_ATS_CACHE.items() if now - ts >= ttl]
    for k in expired:
        _GLOBAL_ATS_CACHE.pop(k, None)
    if len(_GLOBAL_ATS_CACHE) > _MAX_ATS_CACHE_SIZE:
        excess = len(_GLOBAL_ATS_CACHE) - _MAX_ATS_CACHE_SIZE
        for k in list(_GLOBAL_ATS_CACHE.keys())[:excess]:
            _GLOBAL_ATS_CACHE.pop(k, None)


def clear_ats_cache() -> None:
    """Clear all pre-cached ATS results."""
    with _ATS_CACHE_LOCK:
        _GLOBAL_ATS_CACHE.clear()


def _safe_get(sess: Any, url: str) -> Any:
    """Perform an SSRF-safe GET following up to 3 validated redirect hops."""
    from urllib.parse import urljoin

    current = url
    for _ in range(4):
        if not is_safe_url(current):
            raise ValueError(f"Blocked unsafe redirect destination: {current}")
        resp = sess.get(current, headers=UA, timeout=TIMEOUT, allow_redirects=False)
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location") or ""
            if not loc:
                return resp
            current = urljoin(current, loc)
            continue
        return resp
    raise ValueError("Too many redirects")


def _safe_content_len(resp: Any) -> int:
    raw_bytes = getattr(resp, "content", None)
    if raw_bytes is None:
        raw_text = getattr(resp, "text", "")
        raw_bytes = raw_text.encode("utf-8") if isinstance(raw_text, str) else b""
    return len(raw_bytes)


def fetch_board(
    ats: str,
    slug: str,
    company: str | None = None,
    session: Any = None,
    use_cache: bool = True,
    cache_ttl: float = 1800.0,
) -> list[Job]:
    """Hit one company's public board with caching, retries, and SSRF validation. Returns [] on failure."""
    ats_lower = ats.lower()
    if ats_lower not in REGISTERED_ATS:
        raise ValueError(f"unknown ATS: {ats}")
    if not is_valid_slug(slug):
        print(f"  ! {ats}/{slug} -> blocked invalid company slug")
        return []

    cache_key = f"{ats_lower}:{slug}"
    now = time.time()

    # Thread-safe cache read
    with _ATS_CACHE_LOCK:
        if use_cache and cache_key in _GLOBAL_ATS_CACHE:
            ts, cached_jobs = _GLOBAL_ATS_CACHE[cache_key]
            if now - ts < cache_ttl:
                return list(cached_jobs)
            else:
                _GLOBAL_ATS_CACHE.pop(cache_key, None)

    url_tpl, parser = REGISTERED_ATS[ats_lower]
    target_url = url_tpl.format(slug=slug)

    # SSRF Defense: Validate URL destination before requesting
    if not is_safe_url(target_url):
        print(f"  ! {ats}/{slug} -> blocked unsafe destination URL: {target_url}")
        return []

    sess = session or requests
    max_retries = 2
    for attempt in range(max_retries):
        try:
            r = _safe_get(sess, target_url)
            if r.status_code == 200:
                # Guard against oversized responses (e.g., broken or malicious ATS)
                content_len = _safe_content_len(r)
                if content_len > _MAX_RESPONSE_BYTES:
                    print(f"  ! {ats}/{slug} -> response too large ({content_len // 1024} KB), skipping")
                    return []
                payload_json = r.json()
                jobs = parser(slug, company or slug, payload_json)

                # Automatic pagination support for high-volume enterprise boards (capped at 500 jobs max)
                if ats_lower == "smartrecruiters" and len(jobs) == 100:
                    offset = 100
                    while offset < 500:
                        try:
                            next_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset={offset}"
                            if not is_safe_url(next_url):
                                break
                            r_next = _safe_get(sess, next_url)
                            if r_next.status_code == 200 and _safe_content_len(r_next) <= _MAX_RESPONSE_BYTES:
                                more_jobs = parser(slug, company or slug, r_next.json())
                                if not more_jobs:
                                    break
                                jobs.extend(more_jobs)
                                if len(more_jobs) < 100:
                                    break
                                offset += 100
                            else:
                                break
                        except Exception as _exc:
                            logger.debug("SmartRecruiters pagination stopped for %s: %s", slug, _exc)
                            break

                elif ats_lower == "workable" and isinstance(payload_json, dict) and payload_json.get("nextPage"):
                    from urllib.parse import quote as _url_quote

                    next_token = str(payload_json.get("nextPage") or "")
                    while next_token and len(jobs) < 500:
                        try:
                            next_url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}?token={_url_quote(next_token, safe='')}"
                            if not is_safe_url(next_url):
                                break
                            r_next = _safe_get(sess, next_url)
                            if r_next.status_code == 200 and _safe_content_len(r_next) <= _MAX_RESPONSE_BYTES:
                                next_data = r_next.json()
                                more_jobs = parser(slug, company or slug, next_data)
                                if not more_jobs:
                                    break
                                jobs.extend(more_jobs)
                                next_token = str(next_data.get("nextPage") or "") if isinstance(next_data, dict) else ""
                            else:
                                break
                        except Exception as _exc:
                            logger.debug("Workable pagination stopped for %s: %s", slug, _exc)
                            break

                # Thread-safe cache write
                with _ATS_CACHE_LOCK:
                    if use_cache:
                        _prune_ats_cache(now, cache_ttl)
                        _GLOBAL_ATS_CACHE[cache_key] = (now, list(jobs))
                return jobs

            elif r.status_code in (429, 500, 502, 503, 504) and attempt < max_retries - 1:
                time.sleep(1.0 * (attempt + 1))
                continue
            else:
                print(f"  ! {ats}/{slug} -> HTTP {r.status_code}")
                return []
        except (requests.RequestException, KeyError, ValueError, TypeError) as e:
            if attempt < max_retries - 1:
                time.sleep(1.0 * (attempt + 1))
                continue
            print(f"  ! {ats}/{slug} -> {type(e).__name__}: {e}")
            return []
    return []


def _ats_pool_cache_path() -> Path:
    custom = os.environ.get("JOBHUNT_ATS_CACHE_PATH", "").strip()
    return Path(custom) if custom else Path("state/ats_pool_cache.json")


def _ats_pool_cache_key(company_list: Sequence[dict]) -> str:
    entries = sorted(
        f"{str(c.get('ats', '')).lower()}:{str(c.get('slug', '')).lower()}"
        for c in company_list
        if isinstance(c, dict) and c.get("ats") and c.get("slug")
    )
    return hashlib.sha256(json.dumps(entries).encode("utf-8")).hexdigest()


def _load_disk_ats_cache(cache_key: str) -> list[Job] | None:
    if os.environ.get("JOBHUNT_ATS_DISK_CACHE") != "1":
        return None
    cache_path = _ats_pool_cache_path()
    if not cache_path.is_file():
        return None
    try:
        ttl = float(os.environ.get("JOBHUNT_ATS_CACHE_TTL") or 1800)
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("hash") != cache_key:
            return None
        cached_at = float(payload.get("cached_at") or 0.0)
        if time.time() - cached_at >= ttl:
            return None
        rows = payload.get("jobs")
        if not isinstance(rows, list):
            return None
        jobs: list[Job] = []
        for row in rows:
            if isinstance(row, dict) and row.get("job_id") and row.get("title"):
                jobs.append(
                    Job(
                        job_id=str(row["job_id"]),
                        ats=str(row.get("ats", "")),
                        company=str(row.get("company", "")),
                        title=str(row.get("title", "")),
                        location=str(row.get("location", "")),
                        url=str(row.get("url", "")),
                        description=str(row.get("description", "")),
                        posted_at=row.get("posted_at"),
                        salary=row.get("salary"),
                    )
                )
        return jobs if jobs else None
    except Exception:
        return None


def _save_disk_ats_cache(cache_key: str, jobs: Sequence[Job]) -> None:
    if os.environ.get("JOBHUNT_ATS_DISK_CACHE") != "1" or not jobs:
        return
    cache_path = _ats_pool_cache_path()
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        serializable = [
            {
                "job_id": j.job_id,
                "ats": j.ats,
                "company": j.company,
                "title": j.title,
                "location": j.location,
                "url": j.url,
                "description": j.description,
                "posted_at": j.posted_at,
                "salary": j.salary,
            }
            for j in jobs
        ]
        payload = {"hash": cache_key, "cached_at": time.time(), "jobs": serializable}
        tmp_path = cache_path.with_name(f"{cache_path.name}.{os.getpid()}.{time.time_ns()}.tmp")
        tmp_path.write_text(json.dumps(payload), encoding="utf-8")
        tmp_path.replace(cache_path)
    except Exception as _exc:
        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)


def fetch_all(
    companies: Sequence[dict[str, Any]] | dict[str, Any] | str | Path | Any,
    sleep: float = 0.25,
    max_workers: int = 8,
    use_cache: bool = True,
    custom_companies: Iterable[dict] | None = None,
) -> list[Job]:
    """Fetch all postings across configured ATS boards concurrently."""
    company_list: list[dict] = []
    if isinstance(companies, (str, Path)):
        p = Path(companies)
        if p.is_file():
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            company_list = (
                data.get("companies", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            )
    elif isinstance(companies, dict):
        comps = companies.get("companies")
        company_list = [c for c in comps if isinstance(c, dict)] if isinstance(comps, list) else []
    elif isinstance(companies, Iterable):
        company_list = [c for c in companies if isinstance(c, dict)]

    # Deduplicate base vs custom companies while preserving order
    base_list: list[dict] = []
    seen_base_keys: set[str] = set()
    for c in company_list:
        if isinstance(c, dict) and c.get("ats") and c.get("slug"):
            ck = f"{str(c['ats']).lower()}:{str(c['slug']).lower()}"
            if ck not in seen_base_keys:
                seen_base_keys.add(ck)
                base_list.append(c)

    custom_list: list[dict] = []
    if custom_companies:
        for cc in custom_companies:
            if isinstance(cc, dict) and cc.get("ats") and cc.get("slug"):
                ck = f"{str(cc['ats']).lower()}:{str(cc['slug']).lower()}"
                if ck not in seen_base_keys:
                    seen_base_keys.add(ck)
                    custom_list.append(cc)

    if not base_list and not custom_list:
        return []

    # On Vercel serverless, prioritize user custom boards before capping to 10 endpoints
    if os.environ.get("VERCEL") == "1":
        active_custom = custom_list[:10]
        remaining_slots = max(0, 10 - len(active_custom))
        active_base = base_list[:remaining_slots]
        total_throttled = len(active_custom) + len(active_base)
        print(
            f"  [vercel] serverless environment detected — throttling crawl to first {total_throttled} companies to prevent timeout."
        )
    else:
        active_base = base_list
        active_custom = custom_list

    jobs: list[Job] = []
    base_cache_key = _ats_pool_cache_key(active_base) if (use_cache and active_base) else ""
    base_cached_hit = False
    if use_cache and active_base:
        cached_jobs = _load_disk_ats_cache(base_cache_key)
        if cached_jobs is not None:
            print(f"  [ats-cache] hit ({len(cached_jobs)} jobs across {len(active_base)} companies)")
            jobs.extend(cached_jobs)
            base_cached_hit = True

    crawl_base = [] if base_cached_hit else active_base
    to_crawl = list(active_custom) + list(crawl_base)
    if not to_crawl:
        return jobs

    base_keys_set = {f"{str(c['ats']).lower()}:{str(c['slug']).lower()}" for c in crawl_base}
    fresh_base_jobs: list[Job] = []

    with requests.Session() as session:
        retries = Retry(total=3, backoff_factor=0.3, status_forcelist=[502, 503, 504], raise_on_status=False)
        adapter = HTTPAdapter(max_retries=retries)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        if max_workers > 1 and len(to_crawl) > 1:

            def worker(c: dict) -> tuple[dict, list[Job]]:
                try:
                    res = fetch_board(c["ats"], c["slug"], c.get("name"), session=session, use_cache=use_cache)
                except TypeError:
                    res = fetch_board(c["ats"], c["slug"], c.get("name"), session=session)
                return c, res

            with ThreadPoolExecutor(max_workers=min(max_workers, len(to_crawl))) as executor:
                futures = [executor.submit(worker, c) for c in to_crawl]
                try:
                    for future in as_completed(futures, timeout=120):
                        try:
                            c, got = future.result()
                            if got:
                                print(f"  {c.get('name') or c['slug']:<28} {len(got):>4} jobs  ({c['ats']})")
                            jobs.extend(got)
                            ck = f"{str(c['ats']).lower()}:{str(c['slug']).lower()}"
                            if ck in base_keys_set:
                                fresh_base_jobs.extend(got)
                        except Exception as e:
                            print(f"  ! worker error: {e}")
                except Exception as te:
                    print(f"  ! fetch pool finished with timeout guard ({te})")
        else:
            for c in to_crawl:
                try:
                    got = fetch_board(c["ats"], c["slug"], c.get("name"), session=session, use_cache=use_cache)
                except TypeError:
                    got = fetch_board(c["ats"], c["slug"], c.get("name"), session=session)
                if got:
                    print(f"  {c.get('name') or c['slug']:<28} {len(got):>4} jobs  ({c['ats']})")
                jobs.extend(got)
                ck = f"{str(c['ats']).lower()}:{str(c['slug']).lower()}"
                if ck in base_keys_set:
                    fresh_base_jobs.extend(got)
                if sleep > 0:
                    time.sleep(sleep)

    if use_cache and not base_cached_hit and fresh_base_jobs and base_cache_key:
        _save_disk_ats_cache(base_cache_key, fresh_base_jobs)

    return jobs


__all__ = [
    "Job",
    "ParserFunc",
    "REGISTERED_ATS",
    "ENDPOINTS",
    "UA",
    "TIMEOUT",
    "register_ats",
    "strip_html",
    "extract_salary_hint",
    "is_safe_url",
    "detect_ats_from_url",
    "clear_ats_cache",
    "fetch_board",
    "fetch_all",
    "parse_greenhouse",
    "parse_lever",
    "parse_ashby",
    "parse_workable",
    "parse_smartrecruiters",
    "parse_bamboohr",
    "parse_recruitee",
    "parse_breezy",
    "parse_pinpoint",
]
