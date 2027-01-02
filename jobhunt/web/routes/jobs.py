"""Job tracking, stage transitions, manual job creation, stats, and CSV export routes."""

from __future__ import annotations

import io
import json
import logging
from typing import Any
from pathlib import Path
from uuid import uuid4
from flask import Blueprint, jsonify, request, send_file

from ... import cli, llm
from ...auth import require_auth
from ...parsers.utils import is_valid_slug
from ...store import Store, get_user_profile_path, get_writable_path  # noqa: F401
from ..state import ROOT, enforce_rate_limit, get_current_user_context, get_store_version, get_user_profile

logger = logging.getLogger(__name__)

jobs_bp = Blueprint("jobs", __name__)


@jobs_bp.route("/api/config")
@require_auth
def api_config():
    """Return summary of active configuration and ATS boards."""
    cfg = cli._cfg(raise_on_error=False)
    filters = cfg.get("filters", {})
    companies_file = ROOT / cfg.get("companies_file", "companies.yaml")
    company_count = 0
    if companies_file.is_file():
        try:
            import yaml

            data = yaml.safe_load(companies_file.read_text(encoding="utf-8")) or {}
            company_count = len(data.get("companies", [])) if isinstance(data, dict) else len(data)
        except Exception as _exc:
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    return jsonify(
        {
            "status": "success",
            "companies_count": company_count,
            "filters": {
                "include_titles_count": len(filters.get("include_titles", [])),
                "exclude_titles_count": len(filters.get("exclude_titles", [])),
                "locations": filters.get("locations", []),
                "allow_remote": bool(filters.get("allow_remote", True)),
                "max_age_days": filters.get("max_age_days", 28),
            },
            "score_threshold": cfg.get("score_threshold", 7.0),
            "max_per_digest": cfg.get("max_per_digest", 7),
        }
    )


@jobs_bp.route("/api/companies")
@require_auth
def api_companies():
    """Return parsed list of all supported company boards with ATS and category info."""
    cfg = cli._cfg(raise_on_error=False)
    companies_file = ROOT / cfg.get("companies_file", "companies.yaml")
    companies: list[dict] = []
    if companies_file.is_file():
        try:
            import yaml

            data = yaml.safe_load(companies_file.read_text(encoding="utf-8")) or {}
            companies = (
                data.get("companies", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            )
        except Exception as e:
            logger.warning("Failed to load companies.yaml: %s", e)

    search = request.args.get("search", "").lower().strip()
    ats_filter = request.args.get("ats", "all").lower().strip()

    filtered = []
    for c in companies:
        name = str(c.get("name", ""))
        slug = str(c.get("slug", ""))
        ats = str(c.get("ats", ""))

        if ats_filter != "all" and ats.lower() != ats_filter:
            continue
        if search and (search not in name.lower() and search not in slug.lower() and search not in ats.lower()):
            continue
        filtered.append(c)

    return jsonify(
        {
            "status": "success",
            "total": len(companies),
            "count": len(filtered),
            "companies": filtered,
        }
    )


@jobs_bp.route("/api/companies/custom", methods=["GET"])
@require_auth
def api_get_custom_companies():
    """List candidate's custom added ATS target boards."""
    email, token = get_current_user_context()
    from ...memory import SupabaseMemory

    memory = SupabaseMemory(token=token)
    custom_comps: list[dict] = []
    if email and memory.is_configured:
        prof = memory.get_user_profile(email, token=token) or {}
        pjson_raw = prof.get("profile_json")
        pjson: dict[str, Any] = pjson_raw if isinstance(pjson_raw, dict) else {}
        custom_comps = prof.get("custom_companies") or pjson.get("custom_companies") or []
    else:
        cfg = cli._cfg(raise_on_error=False)
        profile_path = get_user_profile_path(cfg.get("profile_file", "profile.json"), email)
        prof = {}
        if profile_path.is_file():
            try:
                with open(profile_path, "r", encoding="utf-8") as f:
                    prof = json.load(f)
            except Exception:
                prof = {}
        if not prof and not email:
            prof = cli._load_profile(cfg, raise_on_error=False) or {}
        custom_comps = prof.get("custom_companies") or []

    return jsonify({"status": "success", "count": len(custom_comps), "companies": custom_comps})


@jobs_bp.route("/api/companies/add", methods=["POST"])
@require_auth
def api_add_custom_company():
    """Validate and add a custom target company career board."""
    from ..state import enforce_rate_limit
    from ...fetch import detect_ats_from_url, REGISTERED_ATS
    from ...verify import check_single_board
    from ...memory import SupabaseMemory

    enforce_rate_limit("30 per hour")

    data = request.get_json(silent=True) or {}
    url = str(data.get("url") or "").strip()
    ats = str(data.get("ats") or "").strip().lower()
    slug = str(data.get("slug") or "").strip()
    name = str(data.get("name") or "").strip()

    if url:
        detected = detect_ats_from_url(url)
        if not detected:
            return jsonify({
                "status": "error",
                "message": "Could not identify ATS platform from URL. Supported: Greenhouse, Lever, Ashby, Workable, SmartRecruiters, BambooHR, Recruitee, Breezy, Pinpoint."
            }), 400
        ats = detected["ats"]
        slug = detected["slug"]
        if not name:
            name = detected["name"]

    if not ats or not slug:
        return jsonify({"status": "error", "message": "ATS type and company slug are required."}), 400

    if not is_valid_slug(slug):
        return jsonify({"status": "error", "message": "Invalid company slug format."}), 400

    if ats not in REGISTERED_ATS:
        return jsonify({"status": "error", "message": f"Unsupported ATS '{ats}'. Supported: {', '.join(REGISTERED_ATS)}"}), 400

    company_entry = {"ats": ats, "slug": slug, "name": (name or slug.replace("-", " ").title())[:120]}

    # Validate live HTTP accessibility before saving
    _, is_valid, detail = check_single_board(company_entry, timeout=5)
    if not is_valid:
        return jsonify({
            "status": "error",
            "message": f"Board validation failed for {ats}:{slug} (HTTP {detail}). Please verify the slug or URL."
        }), 400

    email, token = get_current_user_context()
    memory = SupabaseMemory(token=token)

    from ... import billing

    if email and billing.is_billing_enabled():
        existing_prof = memory.get_user_profile(email, token=token) if memory.is_configured else {}
        sub = memory.get_user_subscription(email, token=token) if memory.is_configured else {}
        plan = billing.effective_plan_from_subscription(sub)
        current_custom = list((existing_prof or {}).get("custom_companies") or [])
        already_exists = any(
            str(c.get("ats") or "").lower() == ats.lower() and str(c.get("slug") or "").lower() == slug.lower()
            for c in current_custom
        )
        if not already_exists:
            allowed, reason = billing.check_entitlement(plan, "max_custom_companies", len(current_custom))
            if not allowed:
                return jsonify({"status": "error", "code": "PLAN_LIMIT_REACHED", "message": reason}), 402

    if email and memory.is_configured:
        prof = memory.get_user_profile(email, token=token) or {}
        pjson_raw = prof.get("profile_json")
        pjson: dict[str, Any] = dict(pjson_raw) if isinstance(pjson_raw, dict) else {}
        existing = list(prof.get("custom_companies") or pjson.get("custom_companies") or [])
        existing = [c for c in existing if not (c.get("ats") == ats and c.get("slug") == slug)]
        existing.append(company_entry)
        pjson["custom_companies"] = existing
        prof["custom_companies"] = existing
        prof["profile_json"] = pjson
        if not memory.upsert_user_profile(email, prof, token=token):
            return jsonify({"status": "error", "message": "Company board could not be saved securely. Please try again."}), 503
    else:
        cfg = cli._cfg(raise_on_error=False)
        profile_path = get_user_profile_path(cfg.get("profile_file", "profile.json"), email)
        prof = {}
        if profile_path.is_file():
            try:
                with open(profile_path, "r", encoding="utf-8") as f:
                    prof = json.load(f)
            except Exception:
                prof = {}
        if not prof and not email:
            prof = cli._load_profile(cfg, raise_on_error=False) or {}
        existing = list(prof.get("custom_companies") or [])
        existing = [c for c in existing if not (c.get("ats") == ats and c.get("slug") == slug)]
        existing.append(company_entry)
        prof["custom_companies"] = existing
        try:
            profile_path.parent.mkdir(parents=True, exist_ok=True)
            with open(profile_path, "w", encoding="utf-8") as f:
                json.dump(prof, f, indent=2)
        except Exception as e:
            logger.warning("Could not cache profile locally: %s", e)

    return jsonify({
        "status": "success",
        "message": f"Successfully registered and verified {company_entry['name']} ({ats})!",
        "company": company_entry,
    })


@jobs_bp.route("/api/companies/custom", methods=["DELETE"])
@require_auth
def api_delete_custom_company():
    """Remove a custom company board from candidate tracking profile."""
    from ...memory import SupabaseMemory

    data = request.get_json(silent=True) or {}
    ats = str(data.get("ats") or "").strip().lower()
    slug = str(data.get("slug") or "").strip()

    if not ats or not slug:
        return jsonify({"status": "error", "message": "ATS and slug are required"}), 400

    email, token = get_current_user_context()
    memory = SupabaseMemory(token=token)

    if email and memory.is_configured:
        prof = memory.get_user_profile(email, token=token) or {}
        pjson_raw = prof.get("profile_json")
        pjson: dict[str, Any] = dict(pjson_raw) if isinstance(pjson_raw, dict) else {}
        existing = list(prof.get("custom_companies") or pjson.get("custom_companies") or [])
        filtered = [c for c in existing if not (str(c.get("ats")).lower() == ats and str(c.get("slug")).lower() == slug.lower())]
        pjson["custom_companies"] = filtered
        prof["custom_companies"] = filtered
        prof["profile_json"] = pjson
        if not memory.upsert_user_profile(email, prof, token=token):
            return jsonify({"status": "error", "message": "Company board could not be removed securely. Please try again."}), 503
    else:
        cfg = cli._cfg(raise_on_error=False)
        profile_path = get_user_profile_path(cfg.get("profile_file", "profile.json"), email)
        prof = {}
        if profile_path.is_file():
            try:
                with open(profile_path, "r", encoding="utf-8") as f:
                    prof = json.load(f)
            except Exception:
                prof = {}
        if not prof and not email:
            prof = cli._load_profile(cfg, raise_on_error=False) or {}
        existing = list(prof.get("custom_companies") or [])
        filtered = [c for c in existing if not (str(c.get("ats")).lower() == ats and str(c.get("slug")).lower() == slug.lower())]
        prof["custom_companies"] = filtered
        try:
            profile_path.parent.mkdir(parents=True, exist_ok=True)
            with open(profile_path, "w", encoding="utf-8") as f:
                json.dump(prof, f, indent=2)
        except Exception as e:
            logger.warning("Could not cache profile locally: %s", e)

    return jsonify({"status": "success", "message": f"Removed {ats}:{slug} from custom companies"})


@jobs_bp.route("/api/stats")
@require_auth
def api_stats():
    """Return tracker stats JSON with complete count breakdown."""
    email, token = get_current_user_context()
    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    st = Store(seen_file, user_email=email, token=token)

    # Resolve the user's actual notification threshold — from their Supabase profile
    # if available, otherwise fall back to the global config score_threshold.
    base_threshold = float(cfg.get("score_threshold", 7.0))
    user_threshold = base_threshold
    if email:
        from ...memory import SupabaseMemory
        mem = SupabaseMemory(token=token)
        if mem.is_configured:
            prof = mem.get_user_profile(email, token=token)
            if prof:
                raw = prof.get("min_score_notification") or (
                    prof.get("profile_json") or {}
                ).get("min_score_notification")
                if raw is not None:
                    try:
                        user_threshold = float(raw)
                    except (ValueError, TypeError) as _exc:
                        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    total_count = len(st.data)
    shortlisted_count = sum(1 for v in st.data.values() if (v.get("score") or 0.0) >= user_threshold)
    applied_count = sum(1 for v in st.data.values() if v.get("applied"))
    unapplied_count = total_count - applied_count

    def _row_stage(row: dict) -> str:
        return str(row.get("stage") or row.get("application_stage") or ("applied" if row.get("applied") else "to_apply")).lower().strip()

    stats = {
        "tracked": total_count,
        "emailed": sum(1 for v in st.data.values() if v.get("emailed")),
        "applied": applied_count,
        "unapplied": unapplied_count,
        "shortlisted": shortlisted_count,
        "stages": {
            "to_apply": sum(1 for v in st.data.values() if _row_stage(v) == "to_apply"),
            "applied": applied_count,
            "interviewing": sum(1 for v in st.data.values() if _row_stage(v) == "interviewing"),
            "offer": sum(1 for v in st.data.values() if _row_stage(v) == "offer"),
            "rejected": sum(1 for v in st.data.values() if _row_stage(v) == "rejected"),
        },
        "user_threshold": user_threshold,
        "version": get_store_version(st),
    }
    return jsonify(stats)


@jobs_bp.route("/api/export/csv")
@require_auth
def api_export_csv():
    """Serve job tracker data exported as CSV file download (strictly user isolated)."""
    email, token = get_current_user_context()
    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    tracker_csv = cfg.get("tracker_csv", "out/tracker.csv")
    st = Store(seen_file, user_email=email, token=token)
    # Use a request-unique artifact so concurrent serverless requests cannot overwrite one another.
    configured_path = Path(tracker_csv)
    export_path = configured_path.with_name(f".tracker-{uuid4().hex}.csv")
    csv_path = Path(st.export_csv(export_path)).resolve()

    try:
        csv_bytes = csv_path.read_bytes()
    finally:
        csv_path.unlink(missing_ok=True)

    return send_file(
        io.BytesIO(csv_bytes),
        mimetype="text/csv",
        as_attachment=True,
        download_name="tracker.csv",
    )


@jobs_bp.route("/api/jobs")
@require_auth
def api_jobs():
    """Return list of all tracked jobs with filtering and sorting support (strictly user isolated)."""
    email, token = get_current_user_context()
    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    st = Store(seen_file, user_email=email, token=token)

    status = request.args.get("status", "all").lower()
    ats_filter = request.args.get("ats", "all").lower().strip()
    search = request.args.get("search", "").lower().strip()
    min_score = request.args.get("min_score", type=float)
    sort_by = request.args.get("sort", "date").lower().strip()

    # Resolve the user's actual notification threshold for the "shortlisted" status filter.
    # This ensures the interactive board's "shortlisted" view is consistent with what
    # was included in the email briefing — both use the user's min_score_notification.
    try:
        shortlist_threshold: float = float(cfg.get("score_threshold", 7.0))
    except (ValueError, TypeError):
        shortlist_threshold = 7.0
    if email and status == "shortlisted":
        from ...memory import SupabaseMemory
        mem = SupabaseMemory(token=token)
        if mem.is_configured:
            prof = mem.get_user_profile(email, token=token)
            if prof:
                raw = prof.get("min_score_notification") or (
                    prof.get("profile_json") or {}
                ).get("min_score_notification")
                if raw is not None:
                    try:
                        shortlist_threshold = float(raw)
                    except (ValueError, TypeError) as _exc:
                        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    jobs_list = []
    for job_id, data in st.data.items():
        curr_stage = str(data.get("stage") or data.get("application_stage") or ("applied" if data.get("applied") else "to_apply")).lower().strip()
        item = {"job_id": job_id, **data, "stage": curr_stage, "application_stage": curr_stage}
        job_ats = (item.get("ats") or (job_id.split(":")[0] if ":" in job_id else "custom")).lower()

        # Filter status
        if status == "shortlisted":
            if float(item.get("score") or 0.0) < shortlist_threshold:
                continue
        elif status == "applied":
            if not item.get("applied") and curr_stage != "applied":
                continue
        elif status == "unapplied":
            if item.get("applied") or curr_stage in ("applied", "interviewing", "offer"):
                continue
        elif status in VALID_APPLICATION_STAGES:
            if curr_stage != status:
                continue

        # Filter ATS provider
        if ats_filter != "all" and job_ats != ats_filter:
            continue

        # Filter min_score
        if min_score is not None and float(item.get("score") or 0.0) < min_score:
            continue

        # Filter search text
        if search:
            skills_part = " ".join(item.get("skills") or []) if isinstance(item.get("skills"), list) else str(item.get("skills") or "")
            reasons_part = str(item.get("fit_reasons") or item.get("match_reason") or "")
            tags_part = " ".join(item.get("tags") or []) if isinstance(item.get("tags"), list) else ""
            searchable = (
                f"{item.get('company', '')} {item.get('title', '')} {item.get('location', '')} {job_ats} {skills_part} {reasons_part} {tags_part}".lower()
            )
            if search not in searchable:
                continue

        jobs_list.append(item)

    # Sort logic
    def _safe_score(j: dict) -> float:
        val = j.get("score")
        if val is None:
            return -1.0
        try:
            return float(val)
        except (ValueError, TypeError):
            return -1.0

    if sort_by == "score":
        jobs_list.sort(
            key=lambda j: (_safe_score(j), j.get("first_seen", "")),
            reverse=True,
        )
    elif sort_by == "company":
        jobs_list.sort(key=lambda j: str(j.get("company") or "").lower())
    else:  # default: date
        jobs_list.sort(key=lambda j: j.get("first_seen", ""), reverse=True)

    # Pagination — defaults are generous (200/page) so existing clients
    # that omit page/per_page still receive all their jobs in one call.
    total = len(jobs_list)
    try:
        page = max(1, int(request.args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        per_page = max(1, min(500, int(request.args.get("per_page", 200))))
    except (ValueError, TypeError):
        per_page = 200
    start = (page - 1) * per_page
    end = start + per_page
    paginated = jobs_list[start:end]
    pages = max(1, -(-total // per_page))  # ceiling division

    return jsonify({
        "status": "success",
        "total": total,
        "count": len(paginated),
        "page": page,
        "per_page": per_page,
        "pages": pages,
        "jobs": paginated,
    })



@jobs_bp.route("/api/applied", methods=["POST"])
@require_auth
def api_applied():
    """Mark or unmark a job as applied with immediate version bump."""
    email, token = get_current_user_context()
    data = request.get_json(silent=True) or {}
    raw_jid = data.get("job_id")
    job_id = raw_jid.strip() if isinstance(raw_jid, str) else ""
    raw_action = data.get("action", "mark")
    action = raw_action.lower().strip() if isinstance(raw_action, str) else "mark"

    if not job_id:
        return jsonify({"status": "error", "message": "Job ID is required"}), 400

    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    tracker_csv = cfg.get("tracker_csv", "out/tracker.csv")
    st = Store(seen_file, user_email=email, token=token)

    if action == "unmark":
        success = st.unmark_applied(job_id)
        msg_str = f"Unmarked '{job_id}' as applied."
    else:
        success = st.mark_applied(job_id)
        msg_str = f"Marked '{job_id}' as applied."

    if success:
        st.export_csv(tracker_csv)
        version = get_store_version(st)
        return jsonify(
            {
                "status": "success",
                "message": msg_str,
                "job_id": job_id,
                "applied": action != "unmark",
                "version": version,
                "stats": st.stats(),
            }
        )
    else:
        if job_id not in st.data:
            return jsonify({"status": "error", "message": f"Job ID '{job_id}' not found in tracking store."}), 404
        return jsonify({"status": "error", "message": "Job update could not be persisted. Please try again."}), 503


@jobs_bp.route("/api/delete", methods=["POST", "DELETE"])
@require_auth
def api_delete():
    """Delete a job entry from the tracking store with immediate version bump."""
    email, token = get_current_user_context()
    data = request.get_json(silent=True) or {}
    raw_jid = data.get("job_id")
    job_id = raw_jid.strip() if isinstance(raw_jid, str) else ""

    if not job_id:
        return jsonify({"status": "error", "message": "Job ID is required"}), 400

    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    tracker_csv = cfg.get("tracker_csv", "out/tracker.csv")
    st = Store(seen_file, user_email=email, token=token)

    if st.delete_job(job_id):
        st.export_csv(tracker_csv)
        version = get_store_version(st)
        return jsonify(
            {
                "status": "success",
                "message": f"Job '{job_id}' removed from tracking store.",
                "job_id": job_id,
                "version": version,
                "stats": st.stats(),
            }
        )
    else:
        if job_id not in st.data:
            return jsonify({"status": "error", "message": f"Job ID '{job_id}' not found in tracking store."}), 404
        return jsonify({"status": "error", "message": "Job deletion could not be persisted. Please try again."}), 503


VALID_APPLICATION_STAGES = {"to_apply", "applied", "interviewing", "offer", "rejected"}


@jobs_bp.route("/api/jobs/stage", methods=["POST"])
@require_auth
def api_jobs_stage():
    """Update job application pipeline stage (to_apply, applied, interviewing, offer, rejected)."""
    email, token = get_current_user_context()
    data = request.get_json(silent=True) or {}
    raw_jid = data.get("job_id")
    job_id = raw_jid.strip() if isinstance(raw_jid, str) else ""
    raw_stage = data.get("stage", "to_apply")
    stage = raw_stage.lower().strip() if isinstance(raw_stage, str) else "to_apply"

    if not job_id:
        return jsonify({"status": "error", "message": "Job ID is required"}), 400

    if stage not in VALID_APPLICATION_STAGES:
        allowed = ", ".join(sorted(VALID_APPLICATION_STAGES))
        return jsonify({"status": "error", "message": f"Invalid stage '{stage}'. Must be one of: {allowed}"}), 400

    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    tracker_csv = cfg.get("tracker_csv", "out/tracker.csv")
    st = Store(seen_file, user_email=email, token=token)

    if st.update_stage(job_id, stage):
        st.export_csv(tracker_csv)
        version = get_store_version(st)
        return jsonify(
            {
                "status": "success",
                "message": f"Updated stage for '{job_id}' to '{stage}'.",
                "job_id": job_id,
                "stage": stage,
                "applied": st.data.get(job_id, {}).get("applied", False),
                "version": version,
                "stats": st.stats(),
            }
        )
    else:
        if job_id not in st.data:
            return jsonify({"status": "error", "message": f"Job ID '{job_id}' not found."}), 404
        return jsonify({"status": "error", "message": "Stage update could not be persisted. Please try again."}), 503


@jobs_bp.route("/api/jobs/notes", methods=["POST"])
@require_auth
def api_jobs_notes():
    """Update private candidate notes for a tracked job."""
    email, token = get_current_user_context()
    data = request.get_json(silent=True) or {}
    job_id = data.get("job_id", "")
    notes = data.get("notes", "")
    if not isinstance(job_id, str) or not isinstance(notes, str):
        return jsonify({"status": "error", "message": "Job ID and notes must be strings."}), 400
    job_id = job_id.strip()[:250]
    notes = notes[:5000]

    if not job_id:
        return jsonify({"status": "error", "message": "Job ID is required"}), 400

    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    st = Store(seen_file, user_email=email, token=token)

    if st.update_notes(job_id, notes):
        version = get_store_version(st)
        return jsonify(
            {
                "status": "success",
                "message": "Notes saved.",
                "job_id": job_id,
                "notes": notes,
                "version": version,
                "stats": st.stats(),
            }
        )
    else:
        if job_id not in st.data:
            return jsonify({"status": "error", "message": f"Job ID '{job_id}' not found."}), 404
        return jsonify({"status": "error", "message": "Notes could not be persisted. Please try again."}), 503


@jobs_bp.route("/api/add", methods=["POST"])
@jobs_bp.route("/api/jobs/add", methods=["POST"])
@require_auth
def api_add():
    """Manually add a custom job entry to store with optional on-demand AI scoring."""
    from ..state import enforce_rate_limit
    from ...store_paths import sanitize_job_url

    enforce_rate_limit("30 per hour")
    email, token = get_current_user_context()
    data = request.get_json(silent=True) or {}
    title = data.get("title", "")
    company = data.get("company", "")
    if not isinstance(title, str) or not isinstance(company, str):
        return jsonify({"status": "error", "message": "Title and Company must be strings."}), 400
    title = title.strip()[:250]
    company = company.strip()[:150]

    if not title or not company:
        return jsonify({"status": "error", "message": "Title and Company are required."}), 400

    text_fields = {"location": "Remote/Unspecified", "url": "#", "ats": "custom", "description": "", "reason": "Custom opportunity added via Dashboard"}
    values = {key: data.get(key, default) for key, default in text_fields.items()}
    if any(not isinstance(value, str) for value in values.values()):
        return jsonify({"status": "error", "message": "Location, URL, ATS, description, and reason must be strings."}), 400
    location = values["location"].strip()[:150]
    raw_url = values["url"].strip()[:2048]
    url = "#" if raw_url in ("", "#") else sanitize_job_url(raw_url)
    ats = values["ats"].strip()[:50]
    description = values["description"].strip()[:50000]
    reason = values["reason"].strip()[:2000]
    raw_applied = data.get("applied", False)
    if isinstance(raw_applied, bool):
        applied = raw_applied
    elif isinstance(raw_applied, str) and raw_applied.strip().lower() in {"true", "false"}:
        applied = raw_applied.strip().lower() == "true"
    else:
        return jsonify({"status": "error", "message": "Applied must be a boolean."}), 400
    stage = data.get("stage", "applied" if applied else "to_apply")
    if not isinstance(stage, str) or stage.strip().lower() not in VALID_APPLICATION_STAGES:
        allowed = ", ".join(sorted(VALID_APPLICATION_STAGES))
        return jsonify({"status": "error", "message": f"Invalid stage. Allowed: {allowed}"}), 400
    stage = stage.strip().lower()
    expected_applied = stage in {"applied", "interviewing", "offer", "rejected"}
    if "applied" in data and applied != expected_applied:
        return jsonify({"status": "error", "message": "Applied must match the selected stage."}), 400
    applied = expected_applied

    has_explicit_score = "score" in data and data["score"] is not None and str(data["score"]).strip() != ""
    try:
        raw_score = float(data.get("score", 7.5))
        score = max(0.0, min(10.0, raw_score))
    except (TypeError, ValueError):
        score = 7.5

    draft = data.get("draft") or {}

    # On-demand AI scoring if description provided and score not explicitly set
    if description and (data.get("run_ai") or not has_explicit_score):
        cfg_temp = cli._cfg(raise_on_error=False)
        user_prof = get_user_profile(cfg_temp, email, token)
        from ...fetch import Job

        temp_job = Job(
            job_id="custom:temp:1",
            ats=ats,
            company=company,
            title=title,
            location=location,
            url=url,
            description=description,
        )
        try:
            provider, model = llm.resolve("screen")
            llm.screen([temp_job], user_prof, provider=provider, model=model, delay_seconds=0)
            if temp_job.score is not None:
                score = temp_job.score
                reason = temp_job.reason or reason
        except Exception:
            llm.keyword_screen([temp_job], user_prof)
            if temp_job.score is not None:
                score = temp_job.score
                reason = temp_job.reason or reason

        # Draft kit
        try:
            d_provider, d_model = llm.resolve("draft")
            llm.draft([temp_job], user_prof, provider=d_provider, model=d_model, delay_seconds=0)
            if temp_job.draft:
                draft = temp_job.draft
        except Exception as _exc:
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    tracker_csv = cfg.get("tracker_csv", "out/tracker.csv")
    st = Store(seen_file, user_email=email, token=token)

    job_id = st.add_job(
        title=title,
        company=company,
        location=location,
        url=url,
        ats=ats,
        score=score,
        reason=reason,
        applied=applied,
        draft=draft,
        stage=stage,
    )
    if not job_id:
        return jsonify({"status": "error", "message": "Job could not be persisted. Please try again."}), 503
    if stage and stage != "to_apply" and st.data.get(job_id, {}).get("application_stage") != stage:
        if not st.update_stage(job_id, stage):
            return jsonify({"status": "error", "message": "Job stage could not be persisted. Please try again."}), 503

    st.export_csv(tracker_csv)
    version = get_store_version(st)

    new_job_data = st.data.get(job_id, {})

    return jsonify(
        {
            "status": "success",
            "message": f"Added job '{title}' ({job_id}).",
            "job_id": job_id,
            "job": {"job_id": job_id, **new_job_data},
            "version": version,
            "stats": st.stats(),
        }
    )


@jobs_bp.route("/api/jobs/followup", methods=["POST"])
@require_auth
def api_job_followup():
    """Generate tailored follow-up outreach templates for an applied opportunity."""
    enforce_rate_limit("20 per hour")
    data = request.get_json(silent=True) or {}
    title = str(data.get("title") or "").strip()[:250]
    company = str(data.get("company") or "").strip()[:150]
    applied_on = str(data.get("applied_on") or "").strip()[:64]
    stage = str(data.get("stage") or "applied").strip()[:32]

    email, token = get_current_user_context()
    from ...memory import SupabaseMemory

    candidate_name = ""
    memory = SupabaseMemory(token=token)
    if email and memory.is_configured:
        prof = memory.get_user_profile(email, token=token) or {}
        candidate_name = prof.get("name") or ""
    if not candidate_name:
        cfg = cli._cfg(raise_on_error=False)
        prof = get_user_profile(cfg, email, token)
        candidate_name = prof.get("name") or ""

    followup_data = llm.generate_followup_note(
        job_title=title,
        company=company,
        candidate_name=candidate_name,
        applied_on=applied_on,
        stage=stage,
    )
    return jsonify({"status": "success", "followup": followup_data})


# ---------------------------------------------------------------------------
# Product v2: feedback signals, SSRF-safe link health, and catalog preview
# ---------------------------------------------------------------------------
import threading as _threading
import time as _time

_FEEDBACK_LOCK = _threading.Lock()
_LOCAL_FEEDBACK: dict[str, list[dict[str, Any]]] = {}


def get_user_feedback_list(email: str) -> list[dict[str, Any]]:
    """Return local cached feedback entries for a user (used by data export)."""
    clean = (email or "").strip().lower()
    with _FEEDBACK_LOCK:
        return [dict(item) for item in _LOCAL_FEEDBACK.get(clean, [])]


def clear_user_feedback(email: str) -> None:
    """Clear local cached feedback entries for a single user (account deletion)."""
    clean = (email or "").strip().lower()
    with _FEEDBACK_LOCK:
        _LOCAL_FEEDBACK.pop(clean, None)


def reset_feedback_local_state() -> None:
    """Clear local feedback cache (intended for unit tests)."""
    with _FEEDBACK_LOCK:
        _LOCAL_FEEDBACK.clear()


@jobs_bp.route("/api/jobs/feedback", methods=["POST"])
@require_auth
def api_job_feedback_save():
    """Record thumbs-up / thumbs-down / not-eligible / stale-link feedback on a job."""
    enforce_rate_limit("60 per hour")
    email, _ = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401

    data = request.get_json(silent=True) or {}
    job_id = str(data.get("job_id") or "").strip()[:200]
    verdict = str(data.get("verdict") or "").strip().lower()
    reason = str(data.get("reason") or "").strip()[:300]
    allowed_verdicts = {"up", "down", "irrelevant", "stale_link", "applied_good", "ghost"}
    if not job_id or verdict not in allowed_verdicts:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": f"job_id and valid verdict ({', '.join(sorted(allowed_verdicts))}) are required.",
                }
            ),
            400,
        )

    entry: dict[str, Any] = {
        "job_id": job_id,
        "verdict": verdict,
        "reason": reason,
        "updated_at": _time.time(),
    }
    clean = email.strip().lower()
    with _FEEDBACK_LOCK:
        existing = [x for x in _LOCAL_FEEDBACK.get(clean, []) if x.get("job_id") != job_id]
        existing.append(entry)
        _LOCAL_FEEDBACK[clean] = existing[-500:]

    from ...memory import SupabaseMemory

    _, token = get_current_user_context()
    memory = SupabaseMemory(token=token)
    persisted = False
    if memory.is_configured:
        persisted = memory.save_job_feedback(clean, job_id, verdict, reason, token=token)

    return jsonify({"status": "success", "feedback": entry, "persisted": persisted})


@jobs_bp.route("/api/jobs/feedback", methods=["GET"])
@require_auth
def api_job_feedback_list():
    """Return recorded feedback entries for the authenticated user."""
    email, token = get_current_user_context()
    if not email:
        return jsonify({"status": "error", "message": "Authentication required."}), 401
    from ...memory import SupabaseMemory

    memory = SupabaseMemory(token=token)
    items = memory.get_job_feedback(email, token=token) if memory.is_configured else []
    if not items:
        items = get_user_feedback_list(email)
    return jsonify({"status": "success", "count": len(items), "feedback": items})


@jobs_bp.route("/api/jobs/verify-link", methods=["POST"])
@require_auth
def api_job_verify_link():
    """SSRF-safe live check on whether a job posting link is still reachable."""
    from ...catalog import verify_job_link

    enforce_rate_limit("30 per hour")
    data = request.get_json(silent=True) or {}
    url = str(data.get("url") or "").strip()
    if not url:
        return jsonify({"status": "error", "message": "url is required."}), 400
    result = verify_job_link(url)
    return jsonify({"status": "success", "result": result})


@jobs_bp.route("/api/catalog/preview", methods=["GET"])
def api_catalog_preview():
    """Public zero-LLM preview of how deterministic filters reduce catalog noise."""
    from ...catalog import preview_catalog_matches

    raw_titles = request.args.get("titles", "").strip()
    raw_locs = request.args.get("locations", "").strip()
    raw_max_age = request.args.get("max_age_days", "28").strip()
    raw_limit = request.args.get("limit", "10").strip()
    max_age = int(raw_max_age) if raw_max_age.isdigit() else 28
    limit = int(raw_limit) if raw_limit.isdigit() else 10
    filters: dict[str, Any] = {
        "max_age_days": max(1, min(max_age, 365)),
        "allow_remote": request.args.get("allow_remote", "true").lower() != "false",
    }
    if raw_titles:
        filters["include_titles"] = [t.strip() for t in raw_titles.split(",") if t.strip()]
    if raw_locs:
        filters["locations"] = [loc.strip() for loc in raw_locs.split(",") if loc.strip()]
    preview = preview_catalog_matches(filters, limit=max(1, min(limit, 120)))
    return jsonify({"status": "success", **preview})


