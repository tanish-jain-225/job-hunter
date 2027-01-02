"""Deterministic filter that runs BEFORE any LLM call.

Cost story: ~14,000+ raw records → ~200–1,200 candidates for near-zero cost,
so the LLM only ever reads jobs that passed title + location + freshness + job_type.

India-first: Empty locations = accept all Indian cities + remote + global.
Empty include_titles = accept all titles (LLM scorer decides fit).
Empty job_types = accept all employment types.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from .fetch import Job

logger = logging.getLogger(__name__)

# Remote / work-from-home detection patterns
REMOTE_HINTS = (
    "remote",
    "anywhere",
    "work from home",
    "wfh",
    "distributed",
    "work-from-home",
    "fully remote",
    "100% remote",
)

# Hybrid detection patterns
HYBRID_HINTS = (
    "hybrid",
    "flexible",
    "partial remote",
    "2 days from home",
    "3 days from home",
    "work from office",
)

# Internship detection patterns
INTERNSHIP_HINTS = (
    "intern",
    "internship",
    "trainee",
    "apprentice",
    "co-op",
    "coop",
    "summer intern",
    "winter intern",
    "graduate intern",
    "fresher",
    "entry level",
    "graduate engineer trainee",
    "trainee engineer",
    "sde intern",
    "software intern",
    "campus hire",
    "campus intern",
    "graduate trainee",
    "engineering trainee",
)

# Contract / Freelance detection patterns
CONTRACT_HINTS = (
    "contract",
    "contractor",
    "freelance",
    "freelancer",
    "consultant",
    "temporary",
    "fixed-term",
    "fixed term",
    "retainer",
    "c2c",
)

# Part-time detection patterns
PARTTIME_HINTS = (
    "part-time",
    "part time",
    "parttime",
)

# Explicit non-India restricted patterns (e.g. US/Canada/UK only roles)
NON_INDIA_RESTRICTIONS = [
    r"\b(us only|usa only|united states only|north america only|canada only|uk only|europe only|latam only|emea only)\b",
    r"\b(must reside in (the )?(us|usa|united states|canada|uk|europe))\b",
    r"\b(us citizens? only|us work authorization required|green card only)\b",
    r"\b(est|pst|cst|mst) timezone only\b",
    r"\b(remote\s*[-–(,:/]?\s*(us|usa|united states|uk|europe|americas|latam|emea|canada|north america))\b",
    r"\b(united states & canada|us & canada)\b",
    r"\bno c2c\b",
]

# Comprehensive list of Indian cities / regions for "All India" match
INDIA_LOCATIONS = [
    "india",
    "mumbai",
    "bengaluru",
    "bangalore",
    "pune",
    "hyderabad",
    "delhi",
    "new delhi",
    "ncr",
    "noida",
    "gurgaon",
    "gurugram",
    "chennai",
    "kolkata",
    "ahmedabad",
    "surat",
    "jaipur",
    "lucknow",
    "thane",
    "navi mumbai",
    "indore",
    "bhopal",
    "nagpur",
    "coimbatore",
    "kochi",
    "cochin",
    "chandigarh",
    "bhubaneswar",
    "visakhapatnam",
    "vizag",
    "vadodara",
    "baroda",
    "patna",
    "mysore",
    "mysuru",
    "hubli",
    "mangalore",
    "thiruvananthapuram",
    "trivandrum",
    "mohali",
    "panchkula",
    "ghaziabad",
    "faridabad",
    "meerut",
    "rajasthan",
    "karnataka",
    "maharashtra",
    "telangana",
    "tamilnadu",
    "tamil nadu",
    "andhra",
    "gujarat",
    "uttar pradesh",
    "haryana",
    "kerala",
    "whitefield",
    "electronic city",
    "bellandur",
    "koramangala",
    "hitec city",
    "hiteccity",
    "cyberabad",
    "gachibowli",
    "madhapur",
    "hinjewadi",
    "magarpatta",
    "manyata",
    "delhi ncr",
    "delhi-ncr",
]


def _parse_date(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    # Support numeric epoch timestamps (seconds or milliseconds)
    if isinstance(value, (int, float)):
        try:
            ts = float(value)
            if ts > 1e11:  # epoch in milliseconds
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return None

    raw_str = str(value).strip()
    if not raw_str:
        return None

    # Handle numeric strings (e.g. "1728000000" or "1728000000000")
    if raw_str.isdigit():
        try:
            ts = float(raw_str)
            if ts > 1e11:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (ValueError, OSError, OverflowError) as _exc:
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    v = raw_str.replace("Z", "+00:00")
    for fmt in (
        None,
        "%Y-%m-%d",
        "%Y-%m-%dT%H:%M:%S",
        "%Y/%m/%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%a, %d %b %Y %H:%M:%S %z",
        "%Y-%m-%d %H:%M:%S",
    ):
        try:
            dt = datetime.fromisoformat(v) if fmt is None else datetime.strptime(v, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


# Negation patterns to prevent false positives
REMOTE_NEGATIONS = ("not remote", "no remote", "non-remote", "not open to remote", "no wfh", "in-office only")
INTERN_NEGATIONS = ("not an internship", "no interns", "non-internship", "not an intern")


def _detect_job_type(j: Job) -> set[str]:
    """Infer job type(s) from title + location + description."""
    hay = f"{j.title} {j.location} {(j.description or '')[:500]}".lower()
    types: set[str] = set()

    is_remote = any(h in hay for h in REMOTE_HINTS) and not any(neg in hay for neg in REMOTE_NEGATIONS)
    is_hybrid = any(h in hay for h in HYBRID_HINTS)
    is_intern = any(
        (re.search(rf"\b{re.escape(h)}\b", hay) if len(h) <= 6 else h in hay)
        for h in INTERNSHIP_HINTS
    ) and not any(neg in hay for neg in INTERN_NEGATIONS)
    is_contract = any(
        (re.search(rf"\b{re.escape(h)}\b", hay) if len(h) <= 6 else h in hay)
        for h in CONTRACT_HINTS
    )
    is_parttime = any(h in hay for h in PARTTIME_HINTS)

    if is_remote:
        types.add("remote")
    if is_hybrid:
        types.add("hybrid")
    if is_intern:
        types.add("internship")
    if is_contract:
        types.add("contract")
    if is_parttime:
        types.add("parttime")
    if not types or ("remote" not in types and "hybrid" not in types):
        types.add("onsite")
    if not is_intern and not is_contract and not is_parttime:
        types.add("fulltime")

    return types


def _safe_compile(pattern: str, flags: int = re.I) -> re.Pattern:
    """Safely compile a regex pattern; falls back to escaping if regex syntax is invalid."""
    if not isinstance(pattern, str) or not pattern.strip():
        return re.compile(r"^$", flags)
    p_clean = pattern.strip()
    # Python 3.11+ supports possessive quantifiers (e.g. ++, *+, ?+, }+) natively.
    # In user-entered job search filters, these are almost always intended as literal
    # strings (like C++). We escape them to prevent matching arbitrary letters.
    if any(seq in p_clean for seq in ("++", "*+", "?+", "}+")):
        return re.compile(re.escape(p_clean), flags)
    try:
        return re.compile(pattern, flags)
    except re.error:
        return re.compile(re.escape(p_clean), flags)


def _matches_location(target_loc: str, text: str) -> bool:
    """Check if target location matches text, using word boundaries for short country codes."""
    if not target_loc or not text:
        return False
    if len(target_loc) <= 2:
        return bool(re.search(rf"\b{re.escape(target_loc)}\b", text, flags=re.I))
    return target_loc in text


def build_profile_filters(
    base_filters: dict[str, Any],
    profile: dict[str, Any] | None,
    *,
    escape_patterns: bool = False,
) -> dict[str, Any]:
    """Derive deterministic prefilter rules from base config and candidate profile."""
    filters = dict(base_filters or {})
    if not profile or not isinstance(profile, dict):
        return filters

    raw_targets = profile.get("target_keywords") or profile.get("target_titles") or []
    target_keys = [str(k).strip() for k in raw_targets if str(k).strip()] if isinstance(raw_targets, list) else []
    if target_keys:
        filters["include_titles"] = [re.escape(k) if escape_patterns else k for k in target_keys]

    exclude_keys = profile.get("exclude_keywords")
    if exclude_keys is None and escape_patterns:
        exclude_keys = profile.get("avoid_roles")
    if isinstance(exclude_keys, list) and (exclude_keys or target_keys):
        filters["exclude_titles"] = [
            (r"\b" + re.escape(str(k).strip()) + r"\b") if escape_patterns else str(k).strip()
            for k in exclude_keys
            if str(k).strip()
        ]
    elif target_keys and escape_patterns and exclude_keys is None:
        filters["exclude_titles"] = []

    raw_pref_locs = profile.get("preferred_locations") or []
    pref_locs = [str(loc).strip() for loc in raw_pref_locs if str(loc).strip()] if isinstance(raw_pref_locs, list) else []
    raw_loc_pref = profile.get("location_preference")
    if isinstance(raw_loc_pref, dict):
        loc_pref = str(raw_loc_pref.get("type") or "").strip().lower()
        if not pref_locs and isinstance(raw_loc_pref.get("locations"), list):
            pref_locs = [str(x).strip() for x in raw_loc_pref["locations"] if str(x).strip()]
    else:
        loc_pref = str(raw_loc_pref or "").strip().lower()
    if loc_pref == "all_india":
        filters["locations"] = ["all_india"]
    elif loc_pref == "remote_only":
        filters["locations"] = ["remote_only"]
        filters["allow_remote"] = True
    elif loc_pref in ("global", "worldwide", "all"):
        filters["locations"] = []
    elif pref_locs:
        filters["locations"] = pref_locs

    raw_job_types = profile.get("job_types") or []
    if isinstance(raw_job_types, list) and raw_job_types:
        cleaned_jts = [str(jt).strip() for jt in raw_job_types if str(jt).strip()]
        if cleaned_jts:
            filters["job_types"] = cleaned_jts

    exp_level = str(profile.get("experience_level") or "").strip()
    if exp_level in ("fresher", "0-1"):
        # Avoid widening include_titles to unrelated roles like "Junior Accountant".
        existing_exc = list(filters.get("exclude_titles", []))
        for seniority_pat in (r"\b(senior|sr\.?|staff|principal|lead|manager|director|vp|head of|architect)\b",):
            if seniority_pat not in existing_exc:
                existing_exc.append(seniority_pat)
        filters["exclude_titles"] = existing_exc
    elif exp_level == "1-3":
        existing_exc = list(filters.get("exclude_titles", []))
        existing_exc.append(r"\b(senior|staff|principal|lead|head|director|vp)\b")
        filters["exclude_titles"] = existing_exc

    return filters


def prefilter(jobs: list[Job], cfg: dict) -> list[Job]:
    inc = cfg.get("include_titles") or []
    exc = cfg.get("exclude_titles") or []

    raw_locs = cfg.get("locations") or cfg.get("location_preference") or cfg.get("preferred_locations") or []
    if isinstance(raw_locs, dict):
        loc_type = raw_locs.get("type", "")
        if loc_type in ("all_india", "remote_only"):
            raw_locs = [loc_type]
        elif loc_type in ("global", "worldwide", "all"):
            raw_locs = []
        else:
            raw_locs = raw_locs.get("locations") or []
    elif isinstance(raw_locs, str):
        raw_locs = [raw_locs]

    locs = [str(loc).lower().strip() for loc in raw_locs if str(loc).strip()]
    locs = [loc for loc in locs if loc not in ("global", "worldwide", "all")]
    is_all_india = "all_india" in locs
    is_remote_only = "remote_only" in locs and not is_all_india and all(loc in ("remote_only", "remote") for loc in locs)

    exc_locs = list(cfg.get("exclude_locations") or [])
    if is_all_india:
        exc_locs.extend(NON_INDIA_RESTRICTIONS)

    allow_remote = bool(cfg.get("allow_remote", True))
    max_age = cfg.get("max_age_days")
    job_types_filter = [jt.lower().strip() for jt in (cfg.get("job_types") or [])]
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_age) if max_age else None

    # Pre-compile patterns once with safe fallback for user-entered special characters
    # If include_titles is empty, match everything (wildcard)
    inc_re = [_safe_compile(p) for p in inc if str(p).strip()] if inc else []
    exc_re = [_safe_compile(p) for p in exc if str(p).strip()] if exc else []
    exc_locs_re = [_safe_compile(p) for p in exc_locs if str(p).strip()] if exc_locs else []

    def _match(patterns: list, text: str) -> bool:
        return any(p.search(text) for p in patterns)

    kept, stats = [], {"title": 0, "location": 0, "age": 0, "job_type": 0}
    for j in jobs:
        # Title filter: if include_titles is empty, accept all. Otherwise pattern-match.
        if inc_re and not _match(inc_re, j.title):
            stats["title"] += 1
            continue
        if exc_re and _match(exc_re, j.title):
            stats["title"] += 1
            continue

        # Location filter
        loc_lower = (j.location or "").lower()
        hay = f"{j.location} {j.title}".lower()

        if exc_locs_re and (_match(exc_locs_re, loc_lower) or _match(exc_locs_re, hay)):
            stats["location"] += 1
            continue

        if is_remote_only:
            is_remote = any(h in hay for h in REMOTE_HINTS) and not any(neg in hay for neg in REMOTE_NEGATIONS)
            if not is_remote:
                stats["location"] += 1
                continue
        elif is_all_india:
            is_in_india = any(_matches_location(loc, hay) for loc in INDIA_LOCATIONS)
            is_remote = allow_remote and any(h in hay for h in REMOTE_HINTS)
            is_hybrid = allow_remote and any(h in hay for h in HYBRID_HINTS)
            if not is_in_india and not is_remote and not is_hybrid:
                stats["location"] += 1
                continue
        elif locs:
            is_in_target = any(_matches_location(loc, hay) for loc in locs)
            is_remote = allow_remote and any(h in hay for h in REMOTE_HINTS)
            is_hybrid = allow_remote and any(h in hay for h in HYBRID_HINTS)
            if not is_remote and not is_hybrid and not is_in_target:
                stats["location"] += 1
                continue

        # Age filter
        if cutoff:
            posted = _parse_date(j.posted_at)
            if posted and posted < cutoff:
                stats["age"] += 1
                continue

        # Job type filter (only if user has specified job_types preference)
        if job_types_filter:
            detected = _detect_job_type(j)
            if not detected.intersection(set(job_types_filter)):
                stats["job_type"] += 1
                continue

        kept.append(j)

    total = len(jobs)
    logger.info(
        "  prefilter: %d -> %d (dropped title=%d location=%d stale=%d job_type=%d)",
        total,
        len(kept),
        stats["title"],
        stats["location"],
        stats["age"],
        stats["job_type"],
    )
    return kept
