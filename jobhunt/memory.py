"""Supabase PostgreSQL Multi-Tenant Memory & State Management Module for Job Hunter.

Provides persistent per-user storage keyed on the authenticated user's email:
- User candidate profile, uploaded resume text, & search preferences (`user_profiles`)
- Email notification preferences and toggle switches
- Tracked jobs, fit scores, application kits, & applied states (`user_tracked_jobs`)
- Pipeline execution logs & run history (`user_pipeline_runs`)

Utilizes PostgREST REST API over HTTPS with strict tenant isolation and local caching.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests

from .auth import get_supabase_config
from .memory_codec import create_blank_profile

import logging
logger = logging.getLogger(__name__)


__all__ = [
    "SupabaseMemory",
    "merge_db_profile_row",
    "create_blank_profile",
    "invalidate_user_cache",
    "clear_memory_cache",
]


_SESSION: requests.Session | None = None
_SESSION_LOCK = threading.Lock()

# Thread-safe short TTL cache for read operations
_PROFILE_CACHE: Dict[str, tuple[Dict[str, Any], float]] = {}
_JOBS_CACHE: Dict[str, tuple[Dict[str, Dict[str, Any]], float]] = {}
_CACHE_TTL = 45.0
_MAX_CACHE_ENTRIES = 500
_CACHE_LOCK = threading.Lock()


def _prune_cache_locked(cache: Dict[str, tuple[Any, float]], now: float | None = None) -> None:
    if len(cache) < _MAX_CACHE_ENTRIES:
        return
    cur = now if now is not None else time.time()
    expired = [k for k, (_, ts) in cache.items() if cur - ts > _CACHE_TTL]
    for k in expired:
        cache.pop(k, None)
    if len(cache) >= _MAX_CACHE_ENTRIES:
        oldest = sorted(cache.items(), key=lambda kv: kv[1][1])
        for k, _ in oldest[: len(cache) - _MAX_CACHE_ENTRIES + 1]:
            cache.pop(k, None)


_PROFILE_JSON_EXTRA_KEYS = (
    "latest_digest_html",
    "latest_digest_subject",
    "latest_digest_at",
    "latest_digest_shortlisted",
    "latest_digest_job_ids",
    "custom_companies",
    "seen_archive",
    "phone",
    "candidate_email",
    "github",
    "linkedin",
    "summary",
    "profile_text",
    "graduation_year",
    "portfolio",
)


def invalidate_user_cache(email: Optional[str] = None) -> None:
    """Invalidate memory cache for a specific user or all users."""
    with _CACHE_LOCK:
        if email:
            clean = email.lower().strip()
            _PROFILE_CACHE.pop(clean, None)
            _JOBS_CACHE.pop(clean, None)
        else:
            _PROFILE_CACHE.clear()
            _JOBS_CACHE.clear()


def clear_memory_cache() -> None:
    """Clear all cached profiles and jobs memory."""
    invalidate_user_cache()


from .memory_codec import merge_db_profile_row


def _get_session() -> Any:
    """Retrieve or initialize a thread-safe global requests Session for HTTP connection pooling."""
    global _SESSION
    import sys

    if "pytest" in sys.modules:
        return requests
    with _SESSION_LOCK:
        if _SESSION is None:
            from urllib3.util import Retry
            from requests.adapters import HTTPAdapter

            session = requests.Session()
            retries = Retry(total=3, backoff_factor=0.5, status_forcelist=[502, 503, 504], raise_on_status=False)
            adapter = HTTPAdapter(max_retries=retries)
            session.mount("http://", adapter)
            session.mount("https://", adapter)
            _SESSION = session
        return _SESSION


class SupabaseMemory:
    """Supabase PostgreSQL client managing persistent user memory and strict tenant isolation."""

    def __init__(self, token: Optional[str] = None):
        cfg = get_supabase_config()
        self.url = cfg.get("supabase_url", "").rstrip("/")
        self.anon_key = cfg.get("supabase_anon_key", "")
        self.service_key = (os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
        self.token = token
        self.timeout = 7.0
        self.last_error: Optional[str] = None

    @property
    def is_configured(self) -> bool:
        """Check if Supabase endpoint credentials are validly configured."""
        return bool(self.url and (self.anon_key or self.service_key))

    def _headers(self, token: Optional[str] = None, use_service_key: bool = False) -> Dict[str, str]:
        """Build authorized PostgREST HTTP headers.

        Args:
            token: Optional user-scoped JWT token. When provided and use_service_key is False,
                   this token is used — preserving Supabase Row-Level Security for that user.
            use_service_key: When True, use the SUPABASE_SERVICE_ROLE_KEY which bypasses RLS.
                   Should ONLY be True for admin/batch operations (e.g., multi-run pipeline that
                   must read all users). Never set True for user-facing reads or writes.
        """
        active_token = None if use_service_key else (token or self.token)
        if use_service_key and self.service_key:
            auth_val = f"Bearer {self.service_key}"
            key = self.service_key
        elif active_token:
            auth_val = f"Bearer {active_token}"
            key = self.anon_key or self.service_key
        else:
            auth_val = f"Bearer {self.service_key or self.anon_key}"
            key = self.service_key or self.anon_key
        return {
            "apikey": key,
            "Authorization": auth_val,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Prefer": "return=representation,resolution=merge-duplicates",
        }

    # --------------------------------------------------------------------------
    # 1. User Profiles & Candidate Studio Memory
    # --------------------------------------------------------------------------
    def get_user_profile(
        self,
        email: str,
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Retrieve user candidate profile, resume, and preferences from Supabase."""
        if not self.is_configured or not email:
            return None

        clean_email = email.lower().strip()
        now = time.time()
        with _CACHE_LOCK:
            if clean_email in _PROFILE_CACHE:
                cached_prof, exp = _PROFILE_CACHE[clean_email]
                if now < exp:
                    return dict(cached_prof)
                _PROFILE_CACHE.pop(clean_email, None)

        try:
            endpoint = f"{self.url}/rest/v1/user_profiles"
            params = {"email": f"eq.{clean_email}", "select": "*"}
            resp = _get_session().get(
                endpoint,
                headers=self._headers(token, use_service_key=use_service_key),
                params=params,
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                data = resp.json()
                if data and isinstance(data, list) and len(data) > 0:
                    row = data[0]
                    pjson = row.get("profile_json") or {}
                    if not isinstance(pjson, dict):
                        pjson = {}
                    row_name = row.get("name")
                    name_val = row_name if row_name is not None else (pjson.get("name") or "")

                    row_title = row.get("title")
                    title_val = (
                        row_title if row_title is not None else (pjson.get("title") or pjson.get("current_title") or "")
                    )

                    row_skills = row.get("skills")
                    skills_val = (
                        row_skills
                        if row_skills is not None
                        else (
                            pjson.get("skills") if pjson.get("skills") is not None else (pjson.get("core_skills") or [])
                        )
                    )

                    row_targets = row.get("target_keywords")
                    targets_val = (
                        row_targets
                        if row_targets is not None
                        else (
                            pjson.get("target_keywords")
                            if pjson.get("target_keywords") is not None
                            else (pjson.get("target_titles") or [])
                        )
                    )

                    row_excludes = row.get("exclude_keywords")
                    excludes_val = (
                        row_excludes
                        if row_excludes is not None
                        else (pjson.get("exclude_keywords") if pjson.get("exclude_keywords") is not None else [])
                    )

                    row_resume = row.get("resume_text")
                    resume_val = row_resume if row_resume is not None else (pjson.get("resume_text") or "")

                    row_filename = row.get("resume_filename")
                    filename_val = row_filename if row_filename is not None else (pjson.get("resume_filename") or "")

                    row_education = row.get("education")
                    education_val = row_education if row_education is not None else (pjson.get("education") or "")

                    row_exp_years = row.get("experience_years")
                    exp_years_val = (
                        float(row_exp_years)
                        if row_exp_years is not None
                        else (
                            float(pjson["experience_years"])
                            if pjson.get("experience_years") is not None
                            else (
                                float(pjson["years_experience"])
                                if pjson.get("years_experience") is not None
                                else 0.0
                            )
                        )
                    )

                    row_job_types = row.get("job_types")
                    job_types_val = (
                        row_job_types
                        if (row_job_types and isinstance(row_job_types, list))
                        else (pjson.get("job_types") or [])
                    )

                    row_preferred_locs = row.get("preferred_locations")
                    preferred_locs_val = (
                        row_preferred_locs
                        if (row_preferred_locs and isinstance(row_preferred_locs, list))
                        else (pjson.get("preferred_locations") or [])
                    )

                    loc_pref_val = row.get("location_preference") or pjson.get("location_preference") or {
                        "type": "specific_cities" if preferred_locs_val else "all_india",
                        "locations": preferred_locs_val,
                    }

                    notice_val = row.get("notice_period") or pjson.get("notice_period") or "30_days"

                    cur_ctc_val = (
                        row.get("current_ctc_lpa")
                        if row.get("current_ctc_lpa") is not None
                        else pjson.get("current_ctc_lpa")
                    )

                    exp_ctc_val = (
                        row.get("expected_ctc_lpa")
                        if row.get("expected_ctc_lpa") is not None
                        else (
                            pjson.get("expected_ctc_lpa")
                            if pjson.get("expected_ctc_lpa") is not None
                            else (row.get("min_salary_lpa") or pjson.get("min_salary_lpa"))
                        )
                    )

                    res_profile = {
                        **pjson,
                        **row,
                        "resume_text": resume_val,
                        "resume_filename": filename_val,
                        "email_notifications_enabled": bool(
                            row.get("email_notifications_enabled", pjson.get("email_notifications_enabled", False))
                        ),
                        "mail_mode": str(
                            pjson.get("mail_mode")
                            or row.get("mail_mode")
                            or ("daily" if row.get("email_notifications_enabled", pjson.get("email_notifications_enabled", False)) else "")
                        ).strip().lower(),
                        "notification_email": row.get("notification_email")
                        or pjson.get("notification_email")
                        or clean_email,
                        "min_score_notification": (
                            float(row["min_score_notification"])
                            if row.get("min_score_notification") is not None
                            else (
                                float(pjson["min_score_notification"])
                                if pjson.get("min_score_notification") is not None
                                else 7.5
                            )
                        ),
                        "onboarding_completed": bool(
                            row.get("onboarding_completed", pjson.get("onboarding_completed", False))
                        ),
                        "name": name_val,
                        "title": title_val,
                        "skills": skills_val,
                        "target_keywords": targets_val,
                        "exclude_keywords": excludes_val,
                        "education": education_val,
                        "experience_years": exp_years_val,
                        "job_types": job_types_val,
                        "preferred_locations": preferred_locs_val,
                        "location_preference": loc_pref_val,
                        "notice_period": notice_val,
                        "current_ctc_lpa": cur_ctc_val,
                        "expected_ctc_lpa": exp_ctc_val,
                    }
                    for dk in _PROFILE_JSON_EXTRA_KEYS:
                        if dk in pjson:
                            res_profile[dk] = pjson[dk]

                    for legacy_k in (
                        "current_title",
                        "core_skills",
                        "target_titles",
                        "exclude_titles",
                        "years_experience",
                    ):
                        res_profile.pop(legacy_k, None)

                    with _CACHE_LOCK:
                        _PROFILE_CACHE[clean_email] = (dict(res_profile), now + _CACHE_TTL)
                    return res_profile
            return None
        except Exception as e:
            print(f"[SupabaseMemory] get_user_profile error for {clean_email}: {e}")
            return None

    def upsert_user_profile(
        self,
        email: str,
        profile: Dict[str, Any],
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Upsert candidate profile, uploaded resume text, and notification preferences in Supabase."""
        if not self.is_configured or not email:
            return False

        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)

        raw_skills = profile.get("skills") if profile.get("skills") is not None else profile.get("core_skills", [])
        if isinstance(raw_skills, str):
            skills_list = [s.strip() for s in raw_skills.split(",") if s.strip()]
        elif isinstance(raw_skills, list):
            skills_list = [str(s).strip() for s in raw_skills if str(s).strip()]
        else:
            skills_list = []

        raw_targets = (
            profile.get("target_keywords")
            if profile.get("target_keywords") is not None
            else profile.get("target_titles", [])
        )
        if isinstance(raw_targets, str):
            targets_list = [s.strip() for s in raw_targets.split(",") if s.strip()]
        elif isinstance(raw_targets, list):
            targets_list = [str(s).strip() for s in raw_targets if str(s).strip()]
        else:
            targets_list = []

        raw_excludes = (
            profile.get("exclude_keywords")
            if profile.get("exclude_keywords") is not None
            else profile.get("exclude_titles", [])
        )
        if isinstance(raw_excludes, str):
            excludes_list = [s.strip() for s in raw_excludes.split(",") if s.strip()]
        elif isinstance(raw_excludes, list):
            excludes_list = [str(s).strip() for s in raw_excludes if str(s).strip()]
        else:
            excludes_list = []

        # Sanitize preferred_locations & location_preference to avoid flat database column schema violations
        raw_preferred = profile.get("preferred_locations")
        loc_pref_obj: Dict[str, Any]
        if isinstance(raw_preferred, dict):
            loc_pref_obj = raw_preferred
            locations_list = raw_preferred.get("locations") or []
        elif isinstance(raw_preferred, list):
            locations_list = [str(x).strip() for x in raw_preferred if x]
            loc_pref_raw = profile.get("location_preference")
            if isinstance(loc_pref_raw, dict):
                loc_pref_obj = loc_pref_raw
            else:
                loc_pref_obj = {
                    "type": "specific_cities" if locations_list else "all_india",
                    "locations": locations_list,
                }
        else:
            loc_pref_raw = profile.get("location_preference")
            if isinstance(loc_pref_raw, dict):
                loc_pref_obj = loc_pref_raw
                locations_list = loc_pref_raw.get("locations") or []
            elif isinstance(loc_pref_raw, str) and loc_pref_raw:
                loc_pref_obj = {"type": loc_pref_raw, "locations": []}
                locations_list = []
            else:
                loc_pref_obj = {"type": "all_india", "locations": []}
                locations_list = []

        # Sanitize job_types to always be a list of strings
        raw_job_types = profile.get("job_types") or []
        if isinstance(raw_job_types, str):
            job_types_list = [j.strip() for j in raw_job_types.split(",") if j.strip()]
        elif isinstance(raw_job_types, list):
            job_types_list = [str(j).strip() for j in raw_job_types if str(j).strip()]
        else:
            job_types_list = []

        raw_min_score = profile.get("min_score_notification")
        try:
            min_score_val = (
                float(raw_min_score) if raw_min_score is not None and str(raw_min_score).strip() != "" else None
            )
        except (ValueError, TypeError):
            min_score_val = None

        raw_notice = profile.get("notice_period") or "30_days"
        raw_cur_ctc = profile.get("current_ctc_lpa")
        raw_exp_ctc = profile.get("expected_ctc_lpa")
        try:
            cur_ctc_val = float(raw_cur_ctc) if raw_cur_ctc is not None and str(raw_cur_ctc).strip() != "" else None
        except (ValueError, TypeError):
            cur_ctc_val = None
        try:
            exp_ctc_val = float(raw_exp_ctc) if raw_exp_ctc is not None and str(raw_exp_ctc).strip() != "" else None
        except (ValueError, TypeError):
            exp_ctc_val = None

        pjson = profile.get("profile_json")
        if not isinstance(pjson, dict):
            pjson = {}

        sensitive_profile_keys = {
            key for key in pjson if any(marker in key.lower() for marker in ("api_key", "token", "secret", "password"))
        }
        pjson_merged = {
            **{key: value for key, value in pjson.items() if key not in sensitive_profile_keys},
            "resume_text": profile.get("resume_text") if profile.get("resume_text") is not None else "",
            "resume_filename": profile.get("resume_filename") if profile.get("resume_filename") is not None else "",
            "email_notifications_enabled": bool(profile.get("email_notifications_enabled", False)),
            "notification_email": profile.get("notification_email") or clean_email,
            "min_score_notification": min_score_val,
            "onboarding_completed": bool(profile.get("onboarding_completed", False)),
            "name": profile.get("name") if profile.get("name") is not None else "",
            "title": profile.get("title") if profile.get("title") is not None else "",
            "education": profile.get("education") or "",
            "experience_years": float(profile.get("experience_years") or 0),
            "skills": skills_list,
            "target_keywords": targets_list,
            "exclude_keywords": excludes_list,
            "preferred_locations": locations_list,
            "location_preference": loc_pref_obj,
            "job_types": job_types_list,
            "experience_level": profile.get("experience_level") or "",
            "notice_period": raw_notice,
            "current_ctc_lpa": cur_ctc_val,
            "expected_ctc_lpa": exp_ctc_val,
            "min_salary_lpa": float(profile.get("min_salary_lpa") or exp_ctc_val or 0),
            "preferred_sectors": profile.get("preferred_sectors") or [],
            "mail_mode": profile.get("mail_mode") or ("daily" if profile.get("email_notifications_enabled") else ""),
            "domains": profile.get("domains") or [],
            "notable_projects": profile.get("notable_projects") or [],
            "phone": profile.get("phone") or "",
            "candidate_email": profile.get("candidate_email") or profile.get("email") or clean_email,
            "github": profile.get("github") or "",
            "linkedin": profile.get("linkedin") or "",
            "summary": profile.get("summary") or profile.get("profile_text") or "",
            "profile_text": profile.get("profile_text") or profile.get("summary") or "",
            "graduation_year": profile.get("graduation_year"),
        }

        for dk in _PROFILE_JSON_EXTRA_KEYS:
            if dk in profile:
                pjson_merged[dk] = profile[dk]

        payload = {
            "email": clean_email,
            "name": profile.get("name") if profile.get("name") is not None else "",
            "title": profile.get("title") if profile.get("title") is not None else "",
            "education": profile.get("education") or "",
            "experience_years": float(profile.get("experience_years") or 0),
            "skills": skills_list,
            "target_keywords": targets_list,
            "exclude_keywords": excludes_list,
            "resume_text": profile.get("resume_text") or "",
            "resume_filename": profile.get("resume_filename") or "",
            "email_notifications_enabled": bool(profile.get("email_notifications_enabled", False)),
            "notification_email": profile.get("notification_email") or clean_email,
            "min_score_notification": min_score_val,
            "onboarding_completed": bool(profile.get("onboarding_completed", False)),
            "preferred_locations": locations_list,
            "job_types": job_types_list,
            "experience_level": profile.get("experience_level") or "",
            "min_salary_lpa": float(profile.get("min_salary_lpa") or 0),
            "preferred_sectors": profile.get("preferred_sectors") or [],
            "profile_json": pjson_merged,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            endpoint = f"{self.url}/rest/v1/user_profiles"
            headers = self._headers(token, use_service_key=use_service_key)
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            params = {"on_conflict": "email"}
            resp = _get_session().post(endpoint, headers=headers, params=params, json=payload, timeout=self.timeout)
            if resp.status_code not in (200, 201, 204):
                print(f"[SupabaseMemory] upsert_user_profile HTTP {resp.status_code}: {resp.text}")
            return resp.status_code in (200, 201, 204)
        except Exception as e:
            print(f"[SupabaseMemory] upsert_user_profile error for {clean_email}: {e}")
            return False

    def update_user_profile_json(
        self,
        email: str,
        updates: Dict[str, Any],
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Update specific keys in user profile_json (e.g. latest_digest_html, seen_archive) without overwriting other fields."""
        if not self.is_configured or not email:
            return False
        clean_email = email.lower().strip()
        try:
            existing = self.get_user_profile(clean_email, token=token, use_service_key=use_service_key) or {}
        except TypeError:
            existing = self.get_user_profile(clean_email, token=token) or {}
        merged = {**existing, **updates}
        return self.upsert_user_profile(clean_email, merged, token=token, use_service_key=use_service_key)

    def get_or_initialize_user(
        self,
        email: str,
        token: Optional[str] = None,
        user_meta: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Retrieve existing user profile or create a minimal blank stub for new users.

        For new users we only store the bare minimum needed to satisfy foreign key
        constraints (email + notification_email). All content fields (name, title,
        skills, etc.) are left empty so the UI correctly presents a blank form and
        the onboarding wizard is triggered. No fake default data is written.
        """
        clean_email = email.lower().strip()
        existing = self.get_user_profile(clean_email, token=token)
        if existing:
            return existing

        # Canonical blank stub — matches post-reset state strictly with email only.
        stub_profile = create_blank_profile(clean_email)

        self.upsert_user_profile(clean_email, stub_profile, token=token)
        return stub_profile

    # --------------------------------------------------------------------------
    # 2. Tracked Jobs Memory (Strict User Isolation)
    # --------------------------------------------------------------------------
    def load_user_jobs(
        self,
        email: str,
        limit: int = 10000,
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> Dict[str, Dict[str, Any]]:
        """Load all tracked jobs for a given user email from Supabase PostgreSQL with PostgREST pagination."""
        self.last_error = None
        if not self.is_configured or not email:
            return {}

        clean_email = email.lower().strip()
        now = time.time()
        with _CACHE_LOCK:
            if clean_email in _JOBS_CACHE:
                cached_jobs, exp = _JOBS_CACHE[clean_email]
                if now < exp:
                    return {k: dict(v) for k, v in cached_jobs.items()}
                _JOBS_CACHE.pop(clean_email, None)

        jobs_map: Dict[str, Dict[str, Any]] = {}
        try:
            endpoint = f"{self.url}/rest/v1/user_tracked_jobs"
            headers = self._headers(token, use_service_key=use_service_key)
            target_limit = max(1, int(limit))
            page_size = min(1000, target_limit)
            offset = 0
            fetched_total = 0

            while fetched_total < target_limit:
                batch_limit = min(page_size, target_limit - fetched_total)
                params = {
                    "user_email": f"eq.{clean_email}",
                    "select": "job_id,company,title,location,url,ats,score,reason,applied,applied_on,application_stage,notes,salary_range,emailed,draft,first_seen,created_at",
                    "order": "created_at.desc",
                    "limit": str(batch_limit),
                    "offset": str(offset),
                }
                resp = _get_session().get(endpoint, headers=headers, params=params, timeout=self.timeout)
                if resp.status_code != 200:
                    self.last_error = f"Supabase jobs read failed with HTTP {resp.status_code}"
                    return jobs_map
                raw_json = resp.json()
                records = raw_json if isinstance(raw_json, list) else []
                for r in records:
                    if not isinstance(r, dict):
                        continue
                    jid = r.get("job_id")
                    if jid:
                        applied = bool(r.get("applied"))
                        stage = r.get("application_stage") or ("applied" if applied else "to_apply")
                        jobs_map[jid] = {
                            "job_id": jid,
                            "company": r.get("company", ""),
                            "title": r.get("title", ""),
                            "location": r.get("location", ""),
                            "url": r.get("url", "#"),
                            "ats": r.get("ats", "custom"),
                            "score": float(r["score"]) if r.get("score") is not None else None,
                            "reason": r.get("reason"),
                            "applied": applied,
                            "applied_on": r.get("applied_on"),
                            "application_stage": stage,
                            "notes": r.get("notes") or "",
                            "salary_range": r.get("salary_range") or "",
                            "emailed": bool(r.get("emailed")),
                            "draft": r.get("draft") or {},
                            "first_seen": r.get("first_seen") or r.get("created_at"),
                        }
                fetched_total += len(records)
                if len(records) < batch_limit:
                    break
                offset += len(records)

            with _CACHE_LOCK:
                _JOBS_CACHE[clean_email] = ({k: dict(v) for k, v in jobs_map.items()}, time.time() + _CACHE_TTL)
            return jobs_map
        except Exception as e:
            self.last_error = str(e)
            print(f"[SupabaseMemory] load_user_jobs error for {clean_email}: {e}")
            return {}

    def save_user_job(
        self,
        email: str,
        job_dict: Dict[str, Any],
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Upsert a single tracked job into Supabase PostgreSQL memory."""
        if not self.is_configured or not email or not job_dict:
            return False

        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)
        self._ensure_user_profile_exists(clean_email, token)

        jid = str(job_dict.get("job_id", "")).strip()
        if not jid:
            return False

        applied = bool(job_dict.get("applied", False))
        stage = job_dict.get("application_stage") or ("applied" if applied else "to_apply")

        payload = {
            "user_email": clean_email,
            "job_id": jid,
            "company": job_dict.get("company", ""),
            "title": job_dict.get("title", ""),
            "location": job_dict.get("location", "Remote/Unspecified"),
            "url": job_dict.get("url", "#"),
            "ats": job_dict.get("ats", "custom"),
            "score": job_dict.get("score"),
            "reason": job_dict.get("reason"),
            "applied": applied,
            "applied_on": job_dict.get("applied_on"),
            "application_stage": stage,
            "notes": job_dict.get("notes") or "",
            "salary_range": job_dict.get("salary_range") or "",
            "emailed": bool(job_dict.get("emailed", False)),
            "draft": job_dict.get("draft") or {},
            "first_seen": job_dict.get("first_seen") or datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            endpoint = f"{self.url}/rest/v1/user_tracked_jobs"
            headers = self._headers(token, use_service_key=use_service_key)
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            resp = _get_session().post(
                endpoint,
                headers=headers,
                params={"on_conflict": "user_email,job_id"},
                json=payload,
                timeout=self.timeout,
            )
            return resp.status_code in (200, 201, 204)
        except Exception as e:
            print(f"[SupabaseMemory] save_user_job error for {clean_email} ({jid}): {e}")
            return False

    def bulk_upsert_user_jobs(
        self,
        email: str,
        jobs: List[Dict[str, Any]],
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> int:
        """Bulk upsert multiple jobs into Supabase PostgreSQL memory for user email."""
        if not self.is_configured or not email or not jobs:
            return 0

        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)
        self._ensure_user_profile_exists(clean_email, token)

        records = []
        now_iso = datetime.now(timezone.utc).isoformat()
        for j in jobs:
            jid = str(j.get("job_id", "")).strip()
            if not jid:
                continue
            applied = bool(j.get("applied", False))
            stage = j.get("application_stage") or ("applied" if applied else "to_apply")
            records.append(
                {
                    "user_email": clean_email,
                    "job_id": jid,
                    "company": j.get("company", ""),
                    "title": j.get("title", ""),
                    "location": j.get("location", "Remote/Unspecified"),
                    "url": j.get("url", "#"),
                    "ats": j.get("ats", "custom"),
                    "score": j.get("score"),
                    "reason": j.get("reason"),
                    "applied": applied,
                    "applied_on": j.get("applied_on"),
                    "application_stage": stage,
                    "notes": j.get("notes") or "",
                    "salary_range": j.get("salary_range") or "",
                    "emailed": bool(j.get("emailed", False)),
                    "draft": j.get("draft") or {},
                    "first_seen": j.get("first_seen") or now_iso,
                    "updated_at": now_iso,
                }
            )

        if not records:
            return 0

        inserted_count = 0
        chunk_size = 100
        for i in range(0, len(records), chunk_size):
            chunk = records[i : i + chunk_size]
            try:
                endpoint = f"{self.url}/rest/v1/user_tracked_jobs"
                headers = self._headers(token, use_service_key=use_service_key)
                headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
                resp = _get_session().post(
                    endpoint,
                    headers=headers,
                    params={"on_conflict": "user_email,job_id"},
                    json=chunk,
                    timeout=self.timeout,
                )
                if resp.status_code in (200, 201, 204):
                    inserted_count += len(chunk)
            except Exception as e:
                print(f"[SupabaseMemory] bulk_upsert_user_jobs batch error for {clean_email}: {e}")

        return inserted_count

    def set_job_applied(
        self,
        email: str,
        job_id: str,
        applied: bool = True,
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Update the applied status and application stage of a job in Supabase."""
        if not self.is_configured or not email or not job_id:
            return False

        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)
        applied_on = datetime.now(timezone.utc).isoformat() if applied else None
        stage = "applied" if applied else "to_apply"
        payload = {
            "applied": applied,
            "applied_on": applied_on,
            "application_stage": stage,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            endpoint = f"{self.url}/rest/v1/user_tracked_jobs"
            headers = self._headers(token, use_service_key=use_service_key)
            headers["Prefer"] = "return=minimal"
            params = {
                "user_email": f"eq.{clean_email}",
                "job_id": f"eq.{job_id.strip()}",
            }
            resp = _get_session().patch(endpoint, headers=headers, params=params, json=payload, timeout=self.timeout)
            return resp.status_code in (200, 204)
        except Exception as e:
            print(f"[SupabaseMemory] set_job_applied error for {clean_email} ({job_id}): {e}")
            return False

    def set_job_stage(
        self,
        email: str,
        job_id: str,
        stage: str,
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Update the application pipeline stage of a job in Supabase."""
        if not self.is_configured or not email or not job_id or not stage:
            return False

        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)
        clean_stage = stage.lower().strip()
        applied = clean_stage in ("applied", "interviewing", "offer", "rejected")
        applied_on = datetime.now(timezone.utc).isoformat() if applied else None

        payload: dict[str, Any] = {
            "application_stage": clean_stage,
            "applied": applied,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "applied_on": applied_on if applied else None,
        }

        try:
            endpoint = f"{self.url}/rest/v1/user_tracked_jobs"
            headers = self._headers(token, use_service_key=use_service_key)
            headers["Prefer"] = "return=minimal"
            params = {
                "user_email": f"eq.{clean_email}",
                "job_id": f"eq.{job_id.strip()}",
            }
            resp = _get_session().patch(endpoint, headers=headers, params=params, json=payload, timeout=self.timeout)
            return resp.status_code in (200, 204)
        except Exception as e:
            print(f"[SupabaseMemory] set_job_stage error for {clean_email} ({job_id}): {e}")
            return False

    def set_job_notes(
        self,
        email: str,
        job_id: str,
        notes: str,
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Update candidate private notes for a job in Supabase."""
        if not self.is_configured or not email or not job_id:
            return False

        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)
        payload = {
            "notes": notes or "",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            endpoint = f"{self.url}/rest/v1/user_tracked_jobs"
            headers = self._headers(token, use_service_key=use_service_key)
            headers["Prefer"] = "return=minimal"
            params = {
                "user_email": f"eq.{clean_email}",
                "job_id": f"eq.{job_id.strip()}",
            }
            resp = _get_session().patch(endpoint, headers=headers, params=params, json=payload, timeout=self.timeout)
            return resp.status_code in (200, 204)
        except Exception as e:
            print(f"[SupabaseMemory] set_job_notes error for {clean_email} ({job_id}): {e}")
            return False

    def delete_user_job(
        self,
        email: str,
        job_id: str,
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Delete a job record from Supabase PostgreSQL for user email."""
        if not self.is_configured or not email or not job_id:
            return False

        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)
        try:
            endpoint = f"{self.url}/rest/v1/user_tracked_jobs"
            headers = self._headers(token, use_service_key=use_service_key)
            params = {
                "user_email": f"eq.{clean_email}",
                "job_id": f"eq.{job_id.strip()}",
            }
            resp = _get_session().delete(endpoint, headers=headers, params=params, timeout=self.timeout)
            return resp.status_code in (200, 204)
        except Exception as e:
            print(f"[SupabaseMemory] delete_user_job error for {clean_email} ({job_id}): {e}")
            return False

    # --------------------------------------------------------------------------
    # 3. Pipeline Execution History & Memory Logs
    # --------------------------------------------------------------------------
    def record_pipeline_run(
        self,
        email: str,
        run_data: Dict[str, Any],
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Log a pipeline execution history event into Supabase PostgreSQL."""
        if not self.is_configured or not email:
            return False

        clean_email = email.lower().strip()
        self._ensure_user_profile_exists(clean_email, token)

        payload = {
            "user_email": clean_email,
            "run_timestamp": run_data.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            "jobs_scanned": int(run_data.get("scanned", 0)),
            "candidates_matched": int(run_data.get("matched", 0)),
            "shortlisted": int(run_data.get("shortlisted", 0)),
            "status": run_data.get("status", "completed"),
            "logs": run_data.get("logs", ""),
        }
        if run_data.get("run_id"):
            payload["run_id"] = str(run_data["run_id"])[:128]
        if run_data.get("queue_backend"):
            payload["queue_backend"] = str(run_data["queue_backend"])[:64]

        try:
            endpoint = f"{self.url}/rest/v1/user_pipeline_runs"
            headers = self._headers(token, use_service_key=use_service_key)
            headers["Prefer"] = "return=minimal"
            resp = _get_session().post(endpoint, headers=headers, json=payload, timeout=self.timeout)
            return resp.status_code in (200, 201, 204)
        except Exception as e:
            print(f"[SupabaseMemory] record_pipeline_run error for {clean_email}: {e}")
            return False

    def get_pipeline_history(self, email: str, limit: int = 10, token: Optional[str] = None) -> List[Dict[str, Any]]:
        """Retrieve recent pipeline run history for user email."""
        if not self.is_configured or not email:
            return []

        clean_email = email.lower().strip()
        try:
            endpoint = f"{self.url}/rest/v1/user_pipeline_runs"
            params = {
                "user_email": f"eq.{clean_email}",
                "select": "*",
                "order": "run_timestamp.desc",
                "limit": str(limit),
            }
            resp = _get_session().get(endpoint, headers=self._headers(token), params=params, timeout=self.timeout)
            if resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, list) else []
            return []
        except Exception as e:
            print(f"[SupabaseMemory] get_pipeline_history error for {clean_email}: {e}")
            return []

    def prune_pipeline_runs(
        self,
        email: str,
        keep_days: int = 30,
        token: Optional[str] = None,
        use_service_key: bool = False,
    ) -> bool:
        """Prune pipeline execution run logs older than keep_days for user email."""
        if not self.is_configured or not email:
            return False

        clean_email = email.lower().strip()
        try:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
            endpoint = f"{self.url}/rest/v1/user_pipeline_runs"
            headers = self._headers(token, use_service_key=use_service_key)
            params = {
                "user_email": f"eq.{clean_email}",
                "run_timestamp": f"lt.{cutoff}",
            }
            resp = _get_session().delete(endpoint, headers=headers, params=params, timeout=self.timeout)
            return resp.status_code in (200, 204)
        except Exception as e:
            print(f"[SupabaseMemory] prune_pipeline_runs error for {clean_email}: {e}")
            return False

    # --------------------------------------------------------------------------
    # 4. Product v2 Persistence (Account Lifecycle, Feedback, Catalog, Billing)
    # --------------------------------------------------------------------------
    def delete_user_data(self, email: str, token: Optional[str] = None) -> bool:
        """Delete user profile (cascades child records), cancel active Razorpay/Stripe sub, suppressions, and Auth record."""
        if not self.is_configured or not email:
            return False
        clean_email = email.lower().strip()
        auth_uid: Optional[str] = None
        try:
            # 0. Best-effort cancellation of any active recurring Razorpay/Stripe subscription before wiping DB row.
            if self.service_key:
                try:
                    sub = self.get_user_subscription(clean_email)
                    ext_id = str(sub.get("external_id") or "").strip()
                    prov = str(sub.get("provider") or "").lower()
                    if str(sub.get("status") or "").lower() in ("active", "trialing") and ext_id:
                        from . import billing

                        if prov == "razorpay" and ext_id.startswith("sub_"):
                            billing.cancel_razorpay_subscription(ext_id, cancel_at_cycle_end=False)
                        elif prov == "stripe" and (ext_id.startswith("sub_") or ext_id.startswith("cus_")):
                            billing.cancel_stripe_subscription(ext_id)
                except Exception as _exc:
                    logger.debug("Best-effort subscription cancel on delete failed: %s", _exc)

            # 1. Look up auth_user_id before deleting user_profiles so we can revoke Supabase Auth access too.
            if self.service_key:
                try:
                    lookup = _get_session().get(
                        f"{self.url}/rest/v1/user_profiles",
                        headers=self._headers(use_service_key=True),
                        params={"email": f"eq.{clean_email}", "select": "auth_user_id"},
                        timeout=self.timeout,
                    )
                    if lookup.status_code == 200:
                        rows = lookup.json()
                        if isinstance(rows, list) and rows and rows[0].get("auth_user_id"):
                            auth_uid = str(rows[0]["auth_user_id"]).strip()
                except Exception:
                    auth_uid = None

            # 2. Delete profile row (ON DELETE CASCADE removes tracked jobs, runs, feedback, subscriptions).
            endpoint = f"{self.url}/rest/v1/user_profiles"
            params = {"email": f"eq.{clean_email}"}
            resp = _get_session().delete(
                endpoint,
                headers=self._headers(token, use_service_key=bool(self.service_key)),
                params=params,
                timeout=self.timeout,
            )
            ok = resp.status_code in (200, 204)
            if not ok:
                return False

            # 3. Full erasure: remove any email_suppressions row for this address.
            if self.service_key:
                try:
                    _get_session().delete(
                        f"{self.url}/rest/v1/email_suppressions",
                        headers=self._headers(use_service_key=True),
                        params={"email": f"eq.{clean_email}"},
                        timeout=self.timeout,
                    )
                except Exception as _exc:
                    logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

            # 4. Delete Supabase Auth user via Admin API when service key and UID exist.
            if self.service_key and auth_uid:
                try:
                    auth_resp = _get_session().delete(
                        f"{self.url}/auth/v1/admin/users/{auth_uid}",
                        headers=self._headers(use_service_key=True),
                        timeout=self.timeout,
                    )
                    if auth_resp.status_code not in (200, 204, 404):
                        return False
                except Exception:
                    return False

            # 5. Record anonymized audit event (SHA-256 hash only — no raw deleted email retained).
            email_hash = hashlib.sha256(clean_email.encode("utf-8")).hexdigest()[:24]
            self.record_audit_event("account_deleted", user_email=f"sha256:{email_hash}", metadata={"source": "api"})
            invalidate_user_cache(clean_email)
            return True
        except Exception:
            return False

    def save_job_feedback(
        self,
        email: str,
        job_id: str,
        verdict: str,
        reason: str = "",
        token: Optional[str] = None,
    ) -> bool:
        """Upsert candidate relevance feedback into public.user_job_feedback."""
        if not self.is_configured or not email or not job_id:
            return False
        clean_email = email.lower().strip()
        try:
            endpoint = f"{self.url}/rest/v1/user_job_feedback"
            headers = self._headers(token, use_service_key=bool(self.service_key and not token))
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            payload = {
                "user_email": clean_email,
                "job_id": job_id.strip()[:200],
                "label": verdict.strip().lower(),
                "reason": reason.strip()[:300],
            }
            resp = _get_session().post(
                endpoint,
                headers=headers,
                params={"on_conflict": "user_email,job_id"},
                json=payload,
                timeout=self.timeout,
            )
            return resp.status_code in (200, 201, 204)
        except Exception:
            return False

    def get_job_feedback(self, email: str, token: Optional[str] = None) -> List[Dict[str, Any]]:
        """List candidate feedback entries from public.user_job_feedback."""
        if not self.is_configured or not email:
            return []
        clean_email = email.lower().strip()
        try:
            endpoint = f"{self.url}/rest/v1/user_job_feedback"
            params = {
                "user_email": f"eq.{clean_email}",
                "select": "job_id,label,reason,created_at",
                "order": "created_at.desc",
                "limit": "500",
            }
            resp = _get_session().get(endpoint, headers=self._headers(token), params=params, timeout=self.timeout)
            if resp.status_code != 200:
                return []
            data = resp.json()
            if not isinstance(data, list):
                return []
            return [
                {
                    "job_id": row.get("job_id", ""),
                    "verdict": row.get("label", ""),
                    "reason": row.get("reason", ""),
                    "updated_at": row.get("created_at", ""),
                }
                for row in data
            ]
        except Exception:
            return []

    def is_email_suppressed(self, email: str) -> bool:
        """Check whether email appears in public.email_suppressions."""
        if not self.is_configured or not email or not self.service_key:
            return False
        clean_email = email.lower().strip()
        try:
            endpoint = f"{self.url}/rest/v1/email_suppressions"
            params = {"email": f"eq.{clean_email}", "select": "email,reason", "limit": "1"}
            resp = _get_session().get(
                endpoint, headers=self._headers(use_service_key=True), params=params, timeout=self.timeout
            )
            if resp.status_code != 200:
                return False
            data = resp.json()
            return isinstance(data, list) and any(
                isinstance(row, dict)
                and str(row.get("email") or "").strip().lower() == clean_email
                and "reason" in row
                for row in data
            )
        except Exception:
            return False

    def suppress_email(self, email: str, reason: str = "unsubscribe", source: str = "user") -> bool:
        """Record an email suppression and best-effort mark user_profiles.email_suppressed."""
        if not self.is_configured or not email or not self.service_key:
            return False
        clean_email = email.lower().strip()
        try:
            headers = self._headers(use_service_key=True)
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            resp = _get_session().post(
                f"{self.url}/rest/v1/email_suppressions",
                headers=headers,
                params={"on_conflict": "email"},
                json={"email": clean_email, "reason": reason[:64], "source": source[:32]},
                timeout=self.timeout,
            )
            _get_session().patch(
                f"{self.url}/rest/v1/user_profiles",
                headers=self._headers(use_service_key=True),
                params={"email": f"eq.{clean_email}"},
                json={"email_suppressed": True, "email_suppressed_reason": reason[:64]},
                timeout=self.timeout,
            )
            return resp.status_code in (200, 201, 204)
        except Exception:
            return False

    def set_email_verified(self, email: str, verified: bool = True) -> bool:
        """Mark notification_email_verified on public.user_profiles."""
        if not self.is_configured or not email or not self.service_key:
            return False
        clean_email = email.lower().strip()
        invalidate_user_cache(clean_email)
        try:
            resp = _get_session().patch(
                f"{self.url}/rest/v1/user_profiles",
                headers=self._headers(use_service_key=True),
                params={"email": f"eq.{clean_email}"},
                json={"notification_email_verified": bool(verified)},
                timeout=self.timeout,
            )
            return resp.status_code in (200, 204)
        except Exception:
            return False

    def upsert_shared_jobs(self, records: List[Dict[str, Any]], chunk_size: int = 200) -> int:
        """Batch-upsert normalized postings into shared public.jobs catalog (service role)."""
        if not self.is_configured or not self.service_key or not records:
            return 0
        now_iso = datetime.now(timezone.utc).isoformat()
        written = 0
        headers = self._headers(use_service_key=True)
        headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
        endpoint = f"{self.url}/rest/v1/jobs"
        for i in range(0, len(records), chunk_size):
            batch = []
            for r in records[i : i + chunk_size]:
                jid = str(r.get("job_id") or "").strip()
                if not jid:
                    continue
                batch.append(
                    {
                        "job_id": jid,
                        "company": str(r.get("company") or "")[:200],
                        "ats": str(r.get("ats") or "unknown")[:64],
                        "title": str(r.get("title") or "")[:300],
                        "location": str(r.get("location") or "")[:250],
                        "url": str(r.get("url") or "")[:1000],
                        "description_hash": str(r.get("description_hash") or "")[:64],
                        "posted_at": r.get("posted_at") or None,
                        "last_seen_at": now_iso,
                        "is_active": bool(r.get("is_active", True)),
                        "updated_at": now_iso,
                    }
                )
            if not batch:
                continue
            try:
                resp = _get_session().post(
                    endpoint,
                    headers=headers,
                    params={"on_conflict": "job_id"},
                    json=batch,
                    timeout=self.timeout,
                )
                if resp.status_code in (200, 201, 204):
                    written += len(batch)
                else:
                    break
            except Exception:
                break
        return written

    def get_user_subscription(self, email: str, token: Optional[str] = None) -> Dict[str, Any]:
        """Return subscription row for user email or free-tier defaults."""
        default_sub: Dict[str, Any] = {"plan": "free", "status": "active", "provider": "none"}
        if not self.is_configured or not email:
            return default_sub
        clean_email = email.lower().strip()
        try:
            resp = _get_session().get(
                f"{self.url}/rest/v1/user_subscriptions",
                headers=self._headers(token, use_service_key=bool(self.service_key and not token)),
                params={"user_email": f"eq.{clean_email}", "select": "plan,status,provider,external_id,current_period_end", "limit": "1"},
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                rows = resp.json()
                if isinstance(rows, list) and rows:
                    return dict(rows[0])
            return default_sub
        except Exception:
            return default_sub

    def upsert_user_subscription(
        self,
        email: str,
        plan: str,
        status: str = "active",
        provider: str = "none",
        external_id: str = "",
        current_period_end: Optional[str] = None,
    ) -> bool:
        """Upsert user subscription and mirror plan_tier onto user_profiles (service role)."""
        if not self.is_configured or not self.service_key or not email:
            return False
        clean_email = email.lower().strip()
        try:
            headers = self._headers(use_service_key=True)
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            auth_uid: Optional[str] = None
            try:
                lookup = _get_session().get(
                    f"{self.url}/rest/v1/user_profiles",
                    headers=self._headers(use_service_key=True),
                    params={"email": f"eq.{clean_email}", "select": "auth_user_id", "limit": "1"},
                    timeout=self.timeout,
                )
                if lookup.status_code == 200 and isinstance(lookup.json(), list) and lookup.json():
                    raw_uid = lookup.json()[0].get("auth_user_id")
                    auth_uid = str(raw_uid).strip() if raw_uid else None
            except Exception as _exc:
                logger.debug("auth_user_id lookup skipped: %s", _exc)

            payload: Dict[str, Any] = {
                "user_email": clean_email,
                "plan": plan,
                "status": status,
                "provider": provider,
                "external_id": external_id[:128],
                "current_period_end": current_period_end,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            if auth_uid:
                payload["auth_user_id"] = auth_uid
            resp = _get_session().post(
                f"{self.url}/rest/v1/user_subscriptions",
                headers=headers,
                params={"on_conflict": "user_email"},
                json=payload,
                timeout=self.timeout,
            )
            if resp.status_code not in (200, 201, 204):
                return False
            patch_resp = _get_session().patch(
                f"{self.url}/rest/v1/user_profiles",
                headers=self._headers(use_service_key=True),
                params={"email": f"eq.{clean_email}"},
                json={"plan_tier": plan},
                timeout=self.timeout,
            )
            invalidate_user_cache(clean_email)
            return patch_resp.status_code in (200, 201, 204)
        except Exception:
            return False

    def list_billing_history(self, email: str, limit: int = 25) -> List[Dict[str, Any]]:
        """Return sanitized billing audit events for a single user (service role)."""
        if not self.is_configured or not self.service_key or not email:
            return []
        clean_email = email.lower().strip()
        try:
            resp = _get_session().get(
                f"{self.url}/rest/v1/audit_events",
                headers=self._headers(use_service_key=True),
                params={
                    "user_email": f"eq.{clean_email}",
                    "event_type": "in.(razorpay_verified,razorpay_webhook,stripe_webhook,subscription_cancelled)",
                    "select": "event_type,metadata_json,created_at",
                    "order": "created_at.desc",
                    "limit": str(max(1, min(limit, 100))),
                },
                timeout=self.timeout,
            )
            if resp.status_code == 200 and isinstance(resp.json(), list):
                return list(resp.json())
            return []
        except Exception:
            return []

    def get_usage_ledger(self, email: str, period_key: str, metric: str) -> int:
        """Read integer usage counter from public.usage_ledger."""
        if not self.is_configured or not self.service_key or not email:
            return 0
        try:
            resp = _get_session().get(
                f"{self.url}/rest/v1/usage_ledger",
                headers=self._headers(use_service_key=True),
                params={
                    "user_email": f"eq.{email.lower().strip()}",
                    "period_ym": f"eq.{period_key[:32]}",
                    "metric": f"eq.{metric[:64]}",
                    "select": "count",
                    "limit": "1",
                },
                timeout=self.timeout,
            )
            if resp.status_code == 200 and isinstance(resp.json(), list) and resp.json():
                return int(resp.json()[0].get("count") or 0)
            return 0
        except Exception:
            return 0

    def increment_usage_ledger(self, email: str, period_key: str, metric: str, delta: int = 1) -> int:
        """Increment a usage counter in public.usage_ledger and return new total."""
        if not self.is_configured or not self.service_key or not email or delta <= 0:
            return 0
        clean_email = email.lower().strip()
        current = self.get_usage_ledger(clean_email, period_key, metric)
        new_total = current + int(delta)
        try:
            headers = self._headers(use_service_key=True)
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            resp = _get_session().post(
                f"{self.url}/rest/v1/usage_ledger",
                headers=headers,
                params={"on_conflict": "user_email,period_ym,metric"},
                json={
                    "user_email": clean_email,
                    "period_ym": period_key[:32],
                    "metric": metric[:64],
                    "count": new_total,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
                timeout=self.timeout,
            )
            return new_total if resp.status_code in (200, 201, 204) else current
        except Exception:
            return current

    def record_audit_event(
        self,
        event_type: str,
        user_email: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Best-effort security audit event insert (service role)."""
        if not self.is_configured or not self.service_key or not event_type:
            return False
        try:
            headers = self._headers(use_service_key=True)
            headers["Prefer"] = "return=minimal"
            resp = _get_session().post(
                f"{self.url}/rest/v1/audit_events",
                headers=headers,
                json={
                    "user_email": user_email.lower().strip(),
                    "event_type": event_type[:64],
                    "metadata_json": metadata or {},
                },
                timeout=self.timeout,
            )
            return resp.status_code in (200, 201, 204)
        except Exception:
            return False

    def upsert_run_record(self, run: Dict[str, Any], token: Optional[str] = None) -> bool:
        """Persist an async /api/runs record into public.user_pipeline_runs (idempotent on run_id)."""
        if not self.is_configured or not run or not run.get("run_id") or not run.get("user_email"):
            return False
        clean_email = str(run["user_email"]).lower().strip()
        completed = run.get("completed_at")
        completed_iso: Optional[str] = None
        if isinstance(completed, (int, float)):
            completed_iso = datetime.fromtimestamp(completed, tz=timezone.utc).isoformat()
        elif isinstance(completed, str) and completed.strip():
            completed_iso = completed.strip()
        payload: Dict[str, Any] = {
            "user_email": clean_email,
            "run_id": str(run["run_id"]),
            "queue_backend": str(run.get("queue_backend") or "local"),
            "status": str(run.get("status") or "queued"),
            "attempt_count": int(run.get("attempt_count") or 0),
            "idempotency_key": run.get("idempotency_key") or None,
            "completed_at": completed_iso,
            "logs": str(run.get("error") or ""),
        }
        try:
            use_svc = bool(self.service_key and not token)
            headers = self._headers(token, use_service_key=use_svc)
            headers["Prefer"] = "resolution=merge-duplicates,return=minimal"
            resp = _get_session().post(
                f"{self.url}/rest/v1/user_pipeline_runs",
                headers=headers,
                params={"on_conflict": "run_id"},
                json=payload,
                timeout=self.timeout,
            )
            return resp.status_code in (200, 201, 204)
        except Exception:
            return False

    def get_run_record(
        self,
        run_id: str,
        *,
        user_email: Optional[str] = None,
        token: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Fetch a persisted /api/runs record by run_id (optionally scoped to user_email)."""
        if not self.is_configured or not run_id:
            return None
        params: Dict[str, str] = {
            "run_id": f"eq.{run_id.strip()}",
            "select": "run_id,user_email,status,queue_backend,idempotency_key,attempt_count,run_timestamp,completed_at,logs",
            "limit": "1",
        }
        if user_email:
            params["user_email"] = f"eq.{user_email.lower().strip()}"
        try:
            use_svc = bool(self.service_key and not token)
            resp = _get_session().get(
                f"{self.url}/rest/v1/user_pipeline_runs",
                headers=self._headers(token, use_service_key=use_svc),
                params=params,
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return None
            rows = resp.json()
            if not isinstance(rows, list) or not rows:
                return None
            row = rows[0]
            return {
                "run_id": row.get("run_id"),
                "user_email": str(row.get("user_email") or "").lower(),
                "status": row.get("status") or "queued",
                "queue_backend": row.get("queue_backend") or "local",
                "idempotency_key": row.get("idempotency_key"),
                "attempt_count": int(row.get("attempt_count") or 0),
                "created_at": row.get("run_timestamp"),
                "updated_at": row.get("run_timestamp"),
                "completed_at": row.get("completed_at"),
                "error": row.get("logs") or None,
            }
        except Exception:
            return None

    def get_run_by_idempotency(
        self,
        user_email: str,
        idempotency_key: str,
        *,
        token: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Look up an existing run by (user_email, idempotency_key)."""
        if not self.is_configured or not user_email or not idempotency_key:
            return None
        try:
            use_svc = bool(self.service_key and not token)
            resp = _get_session().get(
                f"{self.url}/rest/v1/user_pipeline_runs",
                headers=self._headers(token, use_service_key=use_svc),
                params={
                    "user_email": f"eq.{user_email.lower().strip()}",
                    "idempotency_key": f"eq.{idempotency_key.strip()[:128]}",
                    "select": "run_id,user_email,status,queue_backend,idempotency_key,attempt_count,run_timestamp,completed_at,logs",
                    "limit": "1",
                },
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return None
            rows = resp.json()
            if not isinstance(rows, list) or not rows:
                return None
            row = rows[0]
            return {
                "run_id": row.get("run_id"),
                "user_email": str(row.get("user_email") or "").lower(),
                "status": row.get("status") or "queued",
                "queue_backend": row.get("queue_backend") or "local",
                "idempotency_key": row.get("idempotency_key"),
                "attempt_count": int(row.get("attempt_count") or 0),
                "created_at": row.get("run_timestamp"),
                "updated_at": row.get("run_timestamp"),
                "completed_at": row.get("completed_at"),
                "error": row.get("logs") or None,
            }
        except Exception:
            return None

    def list_run_records(
        self,
        user_email: str,
        limit: int = 20,
        *,
        since_iso: Optional[str] = None,
        token: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List persisted /api/runs records for a user, newest first."""
        if not self.is_configured or not user_email:
            return []
        try:
            use_svc = bool(self.service_key and not token)
            params: Dict[str, str] = {
                "user_email": f"eq.{user_email.lower().strip()}",
                "run_id": "not.is.null",
                "select": "run_id,user_email,status,queue_backend,idempotency_key,attempt_count,run_timestamp,completed_at,logs",
                "order": "run_timestamp.desc",
                "limit": str(max(1, min(limit, 100))),
            }
            if since_iso:
                params["run_timestamp"] = f"gte.{since_iso}"
            resp = _get_session().get(
                f"{self.url}/rest/v1/user_pipeline_runs",
                headers=self._headers(token, use_service_key=use_svc),
                params=params,
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return []
            rows = resp.json()
            if not isinstance(rows, list):
                return []
            return [
                {
                    "run_id": row.get("run_id"),
                    "user_email": str(row.get("user_email") or "").lower(),
                    "status": row.get("status") or "queued",
                    "queue_backend": row.get("queue_backend") or "local",
                    "idempotency_key": row.get("idempotency_key"),
                    "attempt_count": int(row.get("attempt_count") or 0),
                    "created_at": row.get("run_timestamp"),
                    "updated_at": row.get("run_timestamp"),
                    "completed_at": row.get("completed_at"),
                    "error": row.get("logs") or None,
                }
                for row in rows
            ]
        except Exception:
            return []

    def get_public_catalog_jobs(self, limit: int = 300) -> List[Dict[str, Any]]:
        """Read non-PII active postings from shared public.jobs catalog (service role)."""
        if not self.is_configured or not self.service_key:
            return []
        try:
            capped = max(1, min(int(limit), 500))
            resp = _get_session().get(
                f"{self.url}/rest/v1/jobs",
                headers=self._headers(use_service_key=True),
                params={
                    "is_active": "eq.true",
                    "select": "job_id,company,ats,title,location,url,posted_at,is_active",
                    "order": "posted_at.desc.nullslast",
                    "limit": str(capped),
                },
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return []
            rows = resp.json()
            return rows if isinstance(rows, list) else []
        except Exception:
            return []

    def has_billing_webhook_event(self, provider: str, event_id: str) -> bool:
        """Return True if a billing webhook event_id has already been recorded."""
        if not self.is_configured or not self.service_key or not provider or not event_id:
            return False
        try:
            resp = _get_session().get(
                f"{self.url}/rest/v1/billing_webhook_events",
                headers=self._headers(use_service_key=True),
                params={
                    "provider": f"eq.{provider.lower().strip()}",
                    "event_id": f"eq.{event_id.strip()[:160]}",
                    "select": "id",
                    "limit": "1",
                },
                timeout=self.timeout,
            )
            return resp.status_code == 200 and isinstance(resp.json(), list) and len(resp.json()) > 0
        except Exception as exc:
            logger.debug("has_billing_webhook_event failed: %s", exc)
            return False

    def record_billing_webhook_event(
        self,
        provider: str,
        event_id: str,
        event_type: str = "",
        user_email: str = "",
    ) -> str:
        """Atomically record a billing webhook event_id for idempotency.

        Returns 'recorded', 'duplicate', or 'error' (or 'unconfigured').
        """
        if not self.is_configured or not self.service_key:
            return "unconfigured"
        if not provider or not event_id:
            return "error"
        try:
            headers = self._headers(use_service_key=True)
            headers["Prefer"] = "resolution=ignore-duplicates,return=representation"
            resp = _get_session().post(
                f"{self.url}/rest/v1/billing_webhook_events",
                headers=headers,
                params={"on_conflict": "provider,event_id"},
                json={
                    "provider": provider.lower().strip(),
                    "event_id": event_id.strip()[:160],
                    "event_type": event_type.strip()[:100],
                    "user_email": user_email.lower().strip()[:255],
                },
                timeout=self.timeout,
            )
            if resp.status_code == 409:
                return "duplicate"
            if resp.status_code in (200, 201):
                rows = resp.json()
                return "recorded" if (isinstance(rows, list) and len(rows) > 0) else "duplicate"
            return "error"
        except Exception as exc:
            logger.debug("record_billing_webhook_event failed: %s", exc)
            return "error"

    def delete_billing_webhook_event(self, provider: str, event_id: str) -> bool:
        """Remove a recorded billing webhook event row so upstream retries can re-process after DB failures."""
        if not self.is_configured or not self.service_key or not provider or not event_id:
            return False
        try:
            resp = _get_session().delete(
                f"{self.url}/rest/v1/billing_webhook_events",
                headers=self._headers(use_service_key=True),
                params={
                    "provider": f"eq.{provider.lower().strip()}",
                    "event_id": f"eq.{event_id.strip()[:160]}",
                },
                timeout=self.timeout,
            )
            return resp.status_code in (200, 204)
        except Exception as exc:
            logger.debug("delete_billing_webhook_event failed: %s", exc)
            return False

    def get_platform_stats(self) -> Dict[str, int]:
        """Return aggregate zero-PII table counts for admin overview (service role)."""
        tables = (
            "user_profiles",
            "user_tracked_jobs",
            "user_pipeline_runs",
            "jobs",
            "email_suppressions",
            "billing_webhook_events",
        )
        counts: Dict[str, int] = {t: 0 for t in tables}
        if not self.is_configured or not self.service_key:
            return counts
        headers = self._headers(use_service_key=True)
        headers["Prefer"] = "count=exact"
        for table in tables:
            try:
                resp = _get_session().get(
                    f"{self.url}/rest/v1/{table}",
                    headers=headers,
                    params={"select": "*", "limit": "0"},
                    timeout=self.timeout,
                )
                content_range = str(resp.headers.get("Content-Range") or "")
                if "/" in content_range:
                    total_str = content_range.rsplit("/", 1)[-1].strip()
                    if total_str.isdigit():
                        counts[table] = int(total_str)
            except Exception:
                continue
        return counts

    def get_saas_admin_metrics(self) -> Dict[str, Any]:
        """Return zero-PII SaaS plan breakdown & active user aggregates (service role)."""
        metrics: Dict[str, Any] = {
            "active_users_7d": 0,
            "active_users_30d": 0,
            "plans": {"free": 0, "pro": 0, "team": 0},
        }
        if not self.is_configured or not self.service_key:
            return metrics
        headers = self._headers(use_service_key=True)
        now = datetime.now(timezone.utc)
        for days, key in ((7, "active_users_7d"), (30, "active_users_30d")):
            try:
                cutoff = (now - timedelta(days=days)).isoformat()
                h = dict(headers)
                h["Prefer"] = "count=exact"
                resp = _get_session().get(
                    f"{self.url}/rest/v1/user_profiles",
                    headers=h,
                    params={"select": "email", "updated_at": f"gte.{cutoff}", "limit": "0"},
                    timeout=self.timeout,
                )
                cr = str(resp.headers.get("Content-Range") or "")
                if "/" in cr and cr.rsplit("/", 1)[-1].strip().isdigit():
                    metrics[key] = int(cr.rsplit("/", 1)[-1].strip())
            except Exception as exc:
                logger.debug("Active user metric %s failed: %s", key, exc)
        try:
            resp = _get_session().get(
                f"{self.url}/rest/v1/user_subscriptions",
                headers=headers,
                params={"select": "plan,status"},
                timeout=self.timeout,
            )
            if resp.status_code == 200 and isinstance(resp.json(), list):
                for row in resp.json():
                    plan = str(row.get("plan") or "free").lower()
                    if row.get("status") in ("active", "trialing") and plan in metrics["plans"]:
                        metrics["plans"][plan] += 1
        except Exception as exc:
            logger.debug("Plan breakdown metric failed: %s", exc)
        from . import billing

        paid_pro = int(metrics["plans"].get("pro", 0))
        paid_team = int(metrics["plans"].get("team", 0))
        paid_total = paid_pro + paid_team
        metrics["active_paid_users"] = paid_total
        metrics["estimated_mrr_inr"] = (
            paid_pro * int(billing.PLAN_LIMITS["pro"]["price_inr_monthly"])
            + paid_team * int(billing.PLAN_LIMITS["team"]["price_inr_monthly"])
        )
        metrics["estimated_mrr_usd"] = (
            paid_pro * int(billing.PLAN_LIMITS["pro"]["price_usd_monthly"])
            + paid_team * int(billing.PLAN_LIMITS["team"]["price_usd_monthly"])
        )
        stats = self.get_platform_stats()
        total_users = max(int(stats.get("user_profiles", 0)), 0)
        metrics["conversion_rate_pct"] = round((paid_total / total_users) * 100.0, 2) if total_users > 0 else 0.0
        metrics["suppressions_count"] = int(stats.get("email_suppressions", 0))
        return metrics

    # --------------------------------------------------------------------------
    # 5. Internal Helpers
    # --------------------------------------------------------------------------
    def _ensure_user_profile_exists(self, email: str, token: Optional[str] = None) -> None:
        """Ensure a base profile record exists in user_profiles to satisfy foreign keys."""
        if not self.is_configured or not email:
            return
        try:
            endpoint = f"{self.url}/rest/v1/user_profiles"
            headers = self._headers(token)
            headers["Prefer"] = "resolution=ignore-duplicates,return=minimal"
            payload = {
                "email": email.lower().strip(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            _get_session().post(endpoint, headers=headers, json=payload, timeout=self.timeout)
        except Exception as _exc:
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
