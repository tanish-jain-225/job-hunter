"""Pipeline execution, real-time synchronization, history, digest, and email test routes."""

from __future__ import annotations

import logging
import json
import os
import re
import threading
import time
from pathlib import Path
from flask import Blueprint, current_app, jsonify, request, send_file

from ... import cli, digest
from ...auth import require_auth
from ...fetch import Job
from ...memory import SupabaseMemory
from ...store import Store, extract_seen_archive, get_user_profile_path, get_writable_path
from ..state import (
    ROOT,
    enforce_rate_limit,
    get_current_user_context,
    get_store_version,
    get_user_pipeline_state,
    set_user_pipeline_state,
    publish_user_pipeline_log,
    get_user_pipeline_logs,
    clear_user_pipeline_logs,
    get_user_profile,
    sanitize_profile_for_response,
)
from .profile import is_profile_complete

pipeline_bp = Blueprint("pipeline", __name__)
logger = logging.getLogger(__name__)

_GH_STATUS_CACHE: dict[str, tuple[float, list]] = {}


@pipeline_bp.route("/api/pipeline/stream")
@require_auth
def api_pipeline_stream():
    """Stream real-time pipeline execution logs to connected client via Server-Sent Events (SSE)."""
    import json
    from flask import Response, stream_with_context

    email, _ = get_current_user_context()

    def generate():
        last_idx = 0
        max_idle_ticks = 180  # ~90 seconds safety cutoff
        idle_ticks = 0

        # Emit initial synchronization payload
        initial_st = get_user_pipeline_state(email)
        yield f"data: {json.dumps({'type': 'init', 'pipeline': initial_st})}\n\n"

        while idle_ticks < max_idle_ticks:
            logs = get_user_pipeline_logs(email)
            st = get_user_pipeline_state(email)

            if len(logs) > last_idx:
                for line in logs[last_idx:]:
                    yield f"data: {json.dumps({'type': 'log', 'log': line, 'step': st.get('step', 'running'), 'running': st.get('running', False)})}\n\n"
                last_idx = len(logs)
                idle_ticks = 0
            else:
                idle_ticks += 1
                if idle_ticks % 100 == 0:
                    yield ": ping\n\n"

            if not st.get("running") and last_idx >= len(logs):
                yield f"data: {json.dumps({'type': 'done', 'pipeline': st})}\n\n"
                break

            time.sleep(0.1)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@pipeline_bp.route("/api/sync")
@require_auth
def api_sync():
    """High-speed real-time synchronization endpoint for client zero-refresh sync."""
    email, token = get_current_user_context()
    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    st = Store(seen_file, user_email=email, token=token)

    # Fetch user profile first; only bootstrap a minimal FK-safe stub for brand-new users.
    memory = SupabaseMemory(token=token)
    user_profile = None
    if email and memory.is_configured:
        user_profile = memory.get_user_profile(email, token=token)
        if not user_profile:
            memory._ensure_user_profile_exists(email, token=token)
            user_profile = memory.get_user_profile(email, token=token)
    if not user_profile and not (email and memory.is_configured):
        raw_local = get_user_profile(cfg, email, token)
        if raw_local:
            raw_local.setdefault("onboarding_completed", True)
            user_profile = raw_local

    score_threshold = float(cfg.get("score_threshold", 7.0))
    total_count = len(st.data)
    shortlisted_count = 0
    applied_count = 0
    unapplied_count = 0
    ats_counts: dict[str, int] = {}

    # Resolve user's actual notification threshold from their profile
    # (already fetched above into user_profile) — fall back to config threshold.
    user_score_threshold = score_threshold
    if user_profile:
        raw_threshold = user_profile.get("min_score_notification") or (
            user_profile.get("profile_json") or {}
        ).get("min_score_notification")
        if raw_threshold is not None:
            try:
                user_score_threshold = float(raw_threshold)
            except (ValueError, TypeError) as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    for jid, item in st.data.items():
        score = item.get("score") or 0.0
        applied = bool(item.get("applied"))
        job_ats = (item.get("ats") or (jid.split(":")[0] if ":" in jid else "custom")).lower()

        if score >= user_score_threshold:
            shortlisted_count += 1

        if applied:
            applied_count += 1
        else:
            unapplied_count += 1

        ats_counts[job_ats] = ats_counts.get(job_ats, 0) + 1

    stats = {
        "tracked": total_count,
        "emailed": sum(1 for v in st.data.values() if v.get("emailed")),
        "applied": applied_count,
        "unapplied": unapplied_count,
        "shortlisted": shortlisted_count,
        "user_threshold": user_score_threshold,
    }

    # Fetch active in-memory pipeline state or sync latest remote run from Supabase
    pipe_state = get_user_pipeline_state(email, token=token)
    req_dispatched_at = request.args.get("dispatched_at", type=float)
    dispatched_at = req_dispatched_at or pipe_state.get("dispatched_at") or 0.0
    if req_dispatched_at and not pipe_state.get("dispatched_at"):
        pipe_state["dispatched_at"] = req_dispatched_at
        pipe_state["running"] = True
        pipe_state["step"] = "running"
        pipe_state["mode"] = "github_actions"

    if email and memory.is_configured:
        try:
            recent_runs = memory.get_pipeline_history(email, limit=1, token=token)
            if recent_runs and isinstance(recent_runs, list) and len(recent_runs) > 0:
                last_run = recent_runs[0]
                run_ts_raw = str(last_run.get("run_timestamp") or "")

                # Check if this run occurred after the latest on-demand dispatch
                is_newer = False
                if run_ts_raw and dispatched_at:
                    try:
                        from datetime import datetime

                        clean_ts = run_ts_raw.replace("Z", "+00:00")
                        run_dt = datetime.fromisoformat(clean_ts).timestamp()
                        if run_dt >= (dispatched_at - 5):  # 5s clock skew tolerance
                            is_newer = True
                    except Exception:
                        is_newer = True
                elif not dispatched_at:
                    is_newer = False

                remote_status = str(last_run.get("status") or "").lower()
                remote_is_active = remote_status in {"queued", "running", "dispatched", "in_progress"}

                gh_token = (
                    os.environ.get("GH_TOKEN")
                    or os.environ.get("GITHUB_TOKEN")
                    or os.environ.get("GITHUB_PAT")
                    or ""
                ).strip()
                v_owner = os.environ.get("VERCEL_GIT_REPO_OWNER")
                v_slug = os.environ.get("VERCEL_GIT_REPO_SLUG")
                v_repo = f"{v_owner}/{v_slug}" if (v_owner and v_slug) else None
                repo_name = (os.environ.get("GITHUB_REPOSITORY") or v_repo or "").strip()

                if is_newer and remote_status in {"failed", "error"}:
                    run_logs = last_run.get("logs") or "Cloud Radar failed while processing this run."
                    pipe_state["running"] = False
                    pipe_state["step"] = "error"
                    pipe_state["message"] = run_logs
                    pipe_state.pop("dispatched_at", None)
                    set_user_pipeline_state(email, running=False, step="error", message=run_logs, exit_code=1)
                elif is_newer and not remote_is_active:
                    run_logs = (
                        last_run.get("logs")
                        or f"Cloud Radar completed: {last_run.get('shortlisted', 0)} shortlisted out of {last_run.get('jobs_scanned', 0)} scanned."
                    )
                    pipe_state["last_remote_run"] = run_ts_raw
                    pipe_state["running"] = False
                    pipe_state["step"] = "completed"
                    pipe_state["message"] = run_logs
                    pipe_state.pop("dispatched_at", None)
                    set_user_pipeline_state(email, running=False, step="completed", message=run_logs)
                elif is_newer and remote_is_active:
                    pipe_state["running"] = True
                    pipe_state["step"] = "running"
                    pipe_state["mode"] = "github_actions"
                    pipe_state["message"] = "Cloud Radar is running. Results will appear when screening is complete."
                elif dispatched_at and (time.time() - dispatched_at) > 900:
                    # Hard ceiling (15 minutes) even if workflow polling still shows active.
                    run_logs = "Cloud Radar status timed out. Check GitHub Actions for the worker result."
                    pipe_state["running"] = False
                    pipe_state["step"] = "error"
                    pipe_state["message"] = run_logs
                    pipe_state.pop("dispatched_at", None)
                    set_user_pipeline_state(email, running=False, step="error", message=run_logs, exit_code=1)
                elif pipe_state.get("running"):
                    # Check GitHub Actions API for live workflow execution state
                    gh_confirmed = False
                    if gh_token and repo_name:
                        try:
                            import requests

                            now_ts = time.time()
                            cached_ts, cached_runs = _GH_STATUS_CACHE.get(repo_name, (0.0, []))
                            runs_data = []

                            if now_ts - cached_ts < 15.0 and cached_runs:
                                runs_data = cached_runs
                            else:
                                gh_url = (
                                    f"https://api.github.com/repos/{repo_name}/actions/workflows/daily.yml/runs?per_page=50"
                                )
                                gh_headers = {
                                    "Authorization": f"Bearer {gh_token}",
                                    "Accept": "application/vnd.github+json",
                                    "User-Agent": "Job-Hunter-Web-App",
                                }
                                gh_r = requests.get(gh_url, headers=gh_headers, timeout=4)
                                if gh_r.status_code == 200:
                                    runs_data = gh_r.json().get("workflow_runs", [])
                                    _GH_STATUS_CACHE[repo_name] = (now_ts, runs_data)
                                else:
                                    logger.warning("GitHub Actions run polling returned %s", gh_r.status_code)
                        except Exception as gh_e:
                            logger.warning("Could not fetch GitHub Actions status: %s", gh_e)

                        if runs_data:
                            from datetime import datetime

                            selected_run = None
                            if dispatched_at:
                                matching_runs = []
                                for r in runs_data:
                                    run_created_raw = str(
                                        r.get("run_started_at") or r.get("created_at") or ""
                                    )
                                    if not run_created_raw:
                                        continue
                                    try:
                                        clean_gh_ts = run_created_raw.replace("Z", "+00:00")
                                        gh_dt = datetime.fromisoformat(clean_gh_ts).timestamp()
                                        if gh_dt >= (dispatched_at - 15):
                                            matching_runs.append((r.get("event") == "workflow_dispatch", gh_dt, r))
                                    except Exception:
                                        matching_runs.append((r.get("event") == "workflow_dispatch", 0.0, r))
                                if matching_runs:
                                    matching_runs.sort(key=lambda item: (item[0], item[1]), reverse=True)
                                    selected_run = matching_runs[0][2]
                            else:
                                selected_run = runs_data[0]

                            if not selected_run:
                                pipe_state["running"] = True
                                pipe_state["step"] = "running"
                                pipe_state["message"] = (
                                    "Cloud Radar: Workflow dispatching in GitHub Actions cloud..."
                                )
                            else:
                                gh_confirmed = True
                                top_run = selected_run
                                gh_status = top_run.get("status")  # queued, in_progress, completed
                                gh_conclusion = top_run.get("conclusion")  # success, failure, etc.
                                if gh_status in ("queued", "in_progress"):
                                    pipe_state["running"] = True
                                    pipe_state["step"] = "running"
                                    pipe_state["message"] = (
                                        f"Cloud Radar ({gh_status}): Crawling 111 ATS company boards in GitHub Actions cloud..."
                                    )
                                elif gh_status == "completed":
                                    if gh_conclusion == "success":
                                        pipe_state["running"] = False
                                        pipe_state["step"] = "completed"
                                        pipe_state["message"] = (
                                            "Cloud Radar completed! 111 company boards crawled and candidate fits evaluated."
                                        )
                                        pipe_state.pop("dispatched_at", None)
                                        set_user_pipeline_state(
                                            email,
                                            running=False,
                                            step="completed",
                                            message=pipe_state["message"],
                                        )
                                    else:
                                        pipe_state["running"] = False
                                        pipe_state["step"] = "error"
                                        pipe_state["message"] = (
                                            f"GitHub Actions completed with status: {gh_conclusion}"
                                        )
                                        pipe_state.pop("dispatched_at", None)
                                        set_user_pipeline_state(
                                            email, running=False, step="error", message=pipe_state["message"]
                                        )

                    if not gh_confirmed and dispatched_at and (time.time() - dispatched_at) > 180:
                        run_logs = "Cloud Radar status timed out. Check GitHub Actions for the worker result."
                        pipe_state["running"] = False
                        pipe_state["step"] = "error"
                        pipe_state["message"] = run_logs
                        pipe_state.pop("dispatched_at", None)
                        set_user_pipeline_state(email, running=False, step="error", message=run_logs, exit_code=1)
        except Exception as _exc:
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    version = get_store_version(st)

    return jsonify(
        {
            "status": "success",
            "version": version,
            "stats": stats,
            "ats_counts": ats_counts,
            "pipeline": pipe_state,
            "user_email": email,
            "user_profile": sanitize_profile_for_response(user_profile),
            "memory_connected": memory.is_configured,
            "timestamp": time.time(),
        }
    )


def _sanitize_digest_html(html_str: str) -> str:
    """Ensure no legacy tracker counts or unwanted metrics leak in digest briefings."""
    if not html_str or not isinstance(html_str, str):
        return html_str
    # Strip Tracker td column from briefing header meta bar
    cleaned = re.sub(
        r"<td[^>]*class=[\"'][^\"']*meta-table-col[^\"']*[\"'][^>]*>\s*Tracker:\s*<b>.*?</b>\s*total seen\s*</td>",
        "",
        html_str,
        flags=re.IGNORECASE | re.DOTALL,
    )
    cleaned = re.sub(
        r"<td[^>]*>\s*Tracker:\s*<b>.*?</b>\s*total seen\s*</td>",
        "",
        cleaned,
        flags=re.IGNORECASE | re.DOTALL,
    )
    cleaned = re.sub(
        r"Tracker:\s*<b>\d+</b>\s*total seen",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned


@pipeline_bp.route("/api/digest")
@require_auth
def api_digest():
    """Serve latest out/digest.html file or dynamically generate personalized digest from Store data."""
    email, token = get_current_user_context()
    cfg = cli._cfg(raise_on_error=False)
    digest_file = cfg.get("digest_file", "out/digest.html")
    # Explicit rebuild flags
    explicit_force = (
        request.args.get("force") is not None
        or request.args.get("live") is not None
        or request.args.get("rebuild") is not None
    )

    memory = SupabaseMemory(token=token)
    remote_profile = None
    profile_data = None
    if email and memory.is_configured:
        remote_profile = memory.get_user_profile(email, token=token)
        if remote_profile:
            profile_data = remote_profile.get("profile_json") or remote_profile

    # 1. Authoritative check: If user profile contains the authentic latest digest HTML from email/pipeline
    # and explicit rebuild is not requested, serve it immediately with zero latency and zero drift!
    if remote_profile and not explicit_force:
        latest_html = remote_profile.get("latest_digest_html")
        if not latest_html and isinstance(remote_profile.get("profile_json"), dict):
            latest_html = remote_profile["profile_json"].get("latest_digest_html")
        if latest_html and isinstance(latest_html, str) and len(latest_html.strip()) > 50:
            return _sanitize_digest_html(latest_html), 200, {"Content-Type": "text/html"}

    seen_file = cfg.get("seen_file", "state/seen.json")
    st = Store(seen_file, user_email=email, token=token)

    writable_path = get_writable_path(digest_file)
    root_path = ROOT / digest_file
    # A repository-level digest is shared state and must never be served to an authenticated user.
    target = None
    if not email:
        target = writable_path if writable_path.is_file() else root_path

    # 2. If static file exists locally, explicit_force is not requested, and no cache-buster ?t= was passed
    if target and target.is_file() and not explicit_force and request.args.get("t") is None:
        try:
            content = Path(target).read_text(encoding="utf-8")
            return _sanitize_digest_html(content), 200, {"Content-Type": "text/html"}
        except Exception:
            return send_file(str(Path(target).resolve()), mimetype="text/html")

    # 3. Dynamic generation (first run, explicit force_rebuild, or unpopulated cache)
    from ... import digest
    from ...fetch import Job

    # Default to 0 for scanned/candidates — these get overwritten from latest_run if available.
    # Using len(st.data) as fallback was misleading: it shows store size, not crawl count.
    scanned_count = 0
    candidates_count = 0
    latest_run = None

    if email and memory.is_configured:
        recent_runs = memory.get_pipeline_history(email, limit=1, token=token)
        # Fallback: pipeline writes used service_role; retry with service key if JWT read was empty
        if recent_runs and isinstance(recent_runs, list) and len(recent_runs) > 0:
            latest_run = recent_runs[0]
            if latest_run.get("jobs_scanned"):
                scanned_count = int(latest_run["jobs_scanned"])
            if latest_run.get("candidates_matched"):
                candidates_count = int(latest_run["candidates_matched"])

    if not profile_data:
        profile_path = get_user_profile_path(cfg.get("profile_file", "profile.json"), email)
        if profile_path.is_file():
            try:
                profile_data = json.loads(profile_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                profile_data = {}
        else:
            profile_data = get_user_profile(cfg, email, token)

    shortlisted_in_run = None
    if latest_run and "shortlisted" in latest_run:
        try:
            shortlisted_in_run = int(latest_run["shortlisted"])
        except (ValueError, TypeError):
            shortlisted_in_run = None

    # Resolve user's actual notification threshold for the dynamic fallback path.
    # Previously this used cfg.get("min_score", 8.0) — but "min_score" doesn't exist
    # in config.yaml (only "score_threshold" does), so it always resolved to 8.0,
    # causing jobs scored 7.0–7.9 to be silently dropped from the digest fallback.
    base_score_threshold = float(cfg.get("score_threshold", 7.0))
    min_score_target = base_score_threshold
    if profile_data:
        raw_pjson = profile_data.get("profile_json")
        pjson = raw_pjson if isinstance(raw_pjson, dict) else {}
        raw = profile_data.get("min_score_notification") or pjson.get("min_score_notification")
        if raw is not None and str(raw).strip() != "":
            try:
                min_score_target = float(raw)
            except (ValueError, TypeError) as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    jobs_list: list[Job] = []
    # If the latest pipeline run completed with 0 shortlisted jobs, STRICTLY preserve 0 matches.
    # Never pull stale historical jobs from store into today's briefing!
    if shortlisted_in_run == 0:
        jobs_list = []
    elif remote_profile and remote_profile.get("latest_digest_job_ids"):
        # Select exact jobs recorded for the latest briefing (only those clearing user threshold)
        for jid in (remote_profile.get("latest_digest_job_ids") or []):
            if jid in st.data:
                d = st.data[jid]
                if (d.get("score") or 0) >= min_score_target:
                    jobs_list.append(
                        Job(
                            job_id=jid,
                            ats=jid.split(":")[0] if ":" in jid else "jobhunt",
                            company=d.get("company", ""),
                            title=d.get("title", ""),
                            location=d.get("location", ""),
                            url=d.get("url", "#"),
                            description="",
                            score=d.get("score"),
                            reason=d.get("reason"),
                            draft=d.get("draft") or {},
                        )
                    )
    else:
        for jid, d in st.data.items():
            if (d.get("score") or 0) >= min_score_target and not d.get("applied"):
                jobs_list.append(
                    Job(
                        job_id=jid,
                        ats=jid.split(":")[0] if ":" in jid else "jobhunt",
                        company=d.get("company", ""),
                        title=d.get("title", ""),
                        location=d.get("location", ""),
                        url=d.get("url", "#"),
                        description="",
                        score=d.get("score"),
                        reason=d.get("reason"),
                        draft=d.get("draft") or {},
                    )
                )
        jobs_list.sort(key=lambda x: x.score if x.score is not None else -1.0, reverse=True)
        if shortlisted_in_run is not None and shortlisted_in_run > 0:
            jobs_list = jobs_list[:shortlisted_in_run]
        else:
            jobs_list = jobs_list[:7]

    subject, html_content = digest.build(
        jobs_list,
        scanned=scanned_count,
        candidates=candidates_count,
        stats=st.stats(),
        profile=profile_data,
    )
    html_content = _sanitize_digest_html(html_content)
    # Avoid writing authenticated per-user digests into a shared file on disk.
    if not email:
        try:
            digest.write(html_content, digest_file)
        except Exception as _exc:
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    # Cache this dynamically generated briefing into user profile in Supabase
    if email and memory.is_configured:
        try:
            digest_meta = {
                "latest_digest_html": html_content,
                "latest_digest_subject": subject,
                "latest_digest_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                "latest_digest_shortlisted": len(jobs_list),
                "latest_digest_job_ids": [j.job_id for j in jobs_list],
            }
            memory.update_user_profile_json(email, digest_meta, token=token, use_service_key=False)
        except Exception as _exc:
            logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    return html_content, 200, {"Content-Type": "text/html"}


@pipeline_bp.route("/api/run", methods=["POST"])
@require_auth
def api_run():
    """Trigger job search pipeline with personalized user criteria and email notification toggle.

    Rate limited to 5 calls/hour/IP (when flask-limiter is installed) to protect
    free-tier LLM quota from runaway clients or accidental retry loops.
    """
    enforce_rate_limit("5 per hour")
    data = request.get_json(silent=True) or {}
    use_mock = bool(data.get("mock", False))
    is_vercel = os.environ.get("VERCEL") == "1"

    email, token = get_current_user_context()
    cli._load_env()
    memory = SupabaseMemory(token=token)

    clear_user_pipeline_logs(email)
    publish_user_pipeline_log(email, "Initializing Job Hunter autonomous radar...")

    now_utc = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    set_user_pipeline_state(
        email,
        running=True,
        step="running",
        message="Scanning ATS boards and fetching job listings...",
        last_run=now_utc,
    )

    # Check user's candidate profile & email notification toggle preference
    user_profile = None
    if email and memory.is_configured:
        user_profile = memory.get_user_profile(email, token=token)
    if not user_profile:
        if not (email and memory.is_configured):
            cfg_temp = cli._cfg(raise_on_error=False)
            user_profile = get_user_profile(cfg_temp, email, token)

    # Guard: block pipeline if candidate profile is still empty/incomplete
    profile_is_stub = not user_profile or not is_profile_complete(user_profile)
    if profile_is_stub:
        set_user_pipeline_state(
            email,
            running=False,
            step="idle",
            exit_code=0,
            message="System ready. Click 'Run Job Hunt Now' to start scanning.",
        )
        return jsonify(
            {
                "status": "error",
                "message": "Please complete your candidate profile before running the job hunt pipeline.",
            }
        ), 400

    if email:
        from datetime import datetime, timezone
        from ... import billing, runs as run_mod

        if billing.is_billing_enabled():
            sub = memory.get_user_subscription(email, token=token) if memory.is_configured else {}
            plan = billing.effective_plan_from_subscription(sub)
            today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00+00:00")
            today_runs = len(run_mod.list_runs(email, limit=100, since_iso=today_iso))
            allowed, reason = billing.check_entitlement(plan, "max_daily_runs", today_runs)
            if not allowed:
                set_user_pipeline_state(email, running=False, step="idle", exit_code=0, message=reason)
                return jsonify({"status": "error", "code": "PLAN_LIMIT_REACHED", "message": reason}), 402

    target_email = email or ""
    if user_profile:
        target_email = user_profile.get("notification_email") or email or ""

    profile_dict = dict(user_profile) if user_profile else {}
    if user_profile:
        pjson = user_profile.get("profile_json") or {}
        if not isinstance(pjson, dict):
            pjson = {}
        profile_dict["current_title"] = user_profile.get("title") or ""
        profile_dict["core_skills"] = user_profile.get("skills") or []
        # target_keywords / target_titles: prefer the user's canonical target_keywords column;
        # fall back to profile_json.target_titles from the parsed resume AI output.
        target_kws = user_profile.get("target_keywords") or pjson.get("target_titles") or []
        profile_dict["target_keywords"] = target_kws
        profile_dict["target_titles"] = target_kws
        # exclude_keywords / exclude_titles: prefer the user's exclude_keywords column;
        # fall back to profile_json.exclude_keywords from the parsed resume AI output.
        exclude_kws = user_profile.get("exclude_keywords") or pjson.get("exclude_keywords") or []
        profile_dict["exclude_keywords"] = exclude_kws
        profile_dict["exclude_titles"] = exclude_kws
        profile_dict["education"] = user_profile.get("education") or ""
        profile_dict["years_experience"] = user_profile.get("experience_years") or 0.0
        if email:
            profile_dict["email"] = email

    smtp_pass = os.environ.get("SMTP_PASS", "")
    has_smtp = bool(smtp_pass and "your-gmail" not in smtp_pass and "paste-your" not in smtp_pass)
    # Manual on-demand scan: always dispatch on-the-spot email briefing when SMTP is configured (even in One-Time Mode)
    send_email = bool(has_smtp and target_email and not is_vercel)

    cfg = cli._cfg(raise_on_error=False)
    seen_file = cfg.get("seen_file", "state/seen.json")
    web_archive = extract_seen_archive(user_profile, memory_configured=bool(email and memory.is_configured))
    st = Store(seen_file, user_email=email, token=token, seen_archive=web_archive)

    gh_token = (
        os.environ.get("GH_DISPATCH_TOKEN")
        or os.environ.get("GITHUB_DISPATCH_TOKEN")
        or os.environ.get("GH_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GITHUB_PAT")
        or ""
    ).strip()
    from ...branding import get_github_repo, user_agent

    repo_name = (get_github_repo() or "").strip()
    workflow_file = (os.environ.get("GITHUB_DAILY_WORKFLOW") or "daily.yml").strip()
    workflow_ref = (os.environ.get("GITHUB_WORKFLOW_REF") or "main").strip()

    # Dispatch a user-scoped worker run. The email comes from the verified session,
    # never from request JSON, so one user cannot select another user's profile.
    prefer_cloud = is_vercel or bool(data.get("cloud", False))
    if prefer_cloud and gh_token and not use_mock:
        if not email:
            set_user_pipeline_state(
                email,
                running=False,
                step="idle",
                message="A verified account is required for cloud pipeline dispatch.",
            )
            return jsonify(
                {
                    "status": "error",
                    "code": "USER_EMAIL_REQUIRED",
                    "message": "A verified account is required for cloud pipeline dispatch.",
                }
            ), 403
        if not repo_name:
            msg = "Cloud pipeline dispatch requires GITHUB_REPOSITORY to be configured in environment variables."
            logger.warning(msg)
            set_user_pipeline_state(email, running=False, step="error", message=msg, exit_code=1)
            return jsonify(
                {
                    "status": "error",
                    "code": "REPO_NOT_CONFIGURED",
                    "message": msg,
                }
            ), 500
        try:
            import requests

            gh_url = f"https://api.github.com/repos/{repo_name}/actions/workflows/{workflow_file}/dispatches"
            gh_headers = {
                "Authorization": f"Bearer {gh_token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": user_agent("JobHunterWebApp"),
                "X-GitHub-Api-Version": "2022-11-28",
            }
            gh_payload = {"ref": workflow_ref, "inputs": {"mode": "user", "user_email": email}}
            gh_resp = requests.post(gh_url, json=gh_payload, headers=gh_headers, timeout=8)
            if gh_resp.status_code in (200, 204):
                _GH_STATUS_CACHE.pop(repo_name, None)
                msg = "Autonomous Radar dispatched to GitHub Actions! Crawling 111 company boards in the cloud..."
                dispatched_time = time.time()
                set_user_pipeline_state(
                    email,
                    running=True,
                    step="running",
                    message=msg,
                    last_run=now_utc,
                    dispatched_at=dispatched_time,
                )
                from datetime import datetime, timezone
                import uuid as _uuid

                memory.record_pipeline_run(
                    email,
                    {
                        "run_id": f"gh_{_uuid.uuid4().hex[:12]}",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "status": "running",
                        "queue_backend": "github_actions",
                        "logs": "Cloud Radar queued in GitHub Actions.",
                    },
                    token=token,
                    use_service_key=False,
                )
                pipe_st = get_user_pipeline_state(email)
                return jsonify(
                    {
                        "status": "dispatched",
                        "mode": "github_actions",
                        "message": msg,
                        "dispatched_at": dispatched_time,
                        "pipeline": pipe_st,
                        "version": get_store_version(st),
                        "stats": st.stats(),
                    }
                ), 200
            else:
                logger.warning("GitHub workflow_dispatch returned %s: %s", gh_resp.status_code, gh_resp.text)
        except Exception as gh_err:
            logger.warning("GitHub workflow dispatch request failed: %s", gh_err)

        if is_vercel:
            message = "Cloud pipeline could not be queued. Please try again shortly."
            set_user_pipeline_state(email, running=False, step="error", message=message, exit_code=1)
            return jsonify({"status": "error", "code": "CLOUD_DISPATCH_FAILED", "message": message}), 502

    # If on Vercel without GH_TOKEN and not in mock mode, guide user to GitHub Actions
    if is_vercel and not gh_token and not use_mock:
        set_user_pipeline_state(email, running=False, step="idle", exit_code=0, message="GitHub dispatch token not configured.")
        gh_actions_url = (
            f"https://github.com/{repo_name}/actions/workflows/daily.yml" if repo_name else "https://github.com"
        )
        msg = "Cloud Radar: GitHub Actions is ready to crawl 111 live boards. Triggering workflow..."
        return jsonify(
            {
                "status": "need_github_dispatch",
                "mode": "github_actions",
                "message": msg,
                "actions_url": gh_actions_url,
                "pipeline": get_user_pipeline_state(email),
                "version": get_store_version(st),
                "stats": st.stats(),
            }
        ), 200

    # Build custom_filters from user's search preferences
    custom_filters = {}
    if user_profile:
        loc_pref = user_profile.get("location_preference")
        preferred_locs = user_profile.get("preferred_locations") or []
        job_types = user_profile.get("job_types") or []
        exp_level = user_profile.get("experience_level") or ""

        # Location filter: handle string and structured dict preferences uniformly
        loc_type = (
            loc_pref.get("type")
            if isinstance(loc_pref, dict)
            else (str(loc_pref or "").strip().lower())
        )
        raw_locs = (
            loc_pref.get("locations")
            if isinstance(loc_pref, dict) and loc_pref.get("locations")
            else (
                preferred_locs.get("locations")
                if isinstance(preferred_locs, dict)
                else (
                    preferred_locs
                    if isinstance(preferred_locs, list)
                    else ([preferred_locs] if isinstance(preferred_locs, str) and preferred_locs else [])
                )
            )
        )
        if loc_type in ("all_india", "remote_only", "global"):
            custom_filters["locations"] = [loc_type]
        elif raw_locs:
            custom_filters["locations"] = raw_locs

        # Job types filter
        if job_types:
            custom_filters["job_types"] = job_types

        # Experience level -> exclude inappropriate seniority bands without widening include_titles
        if exp_level in ("fresher", "0-1"):
            existing_exc = list(custom_filters.get("exclude_titles", []))
            existing_exc.append(r"\b(senior|staff|principal|lead|head|director|vp|manager|architect)\b")
            custom_filters["exclude_titles"] = existing_exc
        elif exp_level == "1-3":
            existing_exc = list(custom_filters.get("exclude_titles", []))
            existing_exc.append(r"\b(senior|staff|principal|lead|head|director|vp)\b")
            custom_filters["exclude_titles"] = existing_exc

    def worker():
        try:
            exit_code = cli.run_pipeline(
                profile=profile_dict,
                user_email=email,
                token=token,
                store=st,
                to_email=target_email,
                send=send_email,
                scorer="keyword" if use_mock else "llm",
                mock=use_mock,
                custom_filters=custom_filters if custom_filters else None,
            )
            if exit_code != 0 and not use_mock:
                exit_code = cli.run_pipeline(
                    profile=profile_dict,
                    user_email=email,
                    token=token,
                    store=st,
                    to_email=target_email,
                    send=send_email,
                    scorer="keyword",
                    mock=use_mock,
                    custom_filters=custom_filters if custom_filters else None,
                )
        except Exception as e:
            logger.exception("Pipeline worker error for user %s", email)
            exit_code = 1
            is_prod = os.environ.get("VERCEL") == "1" or os.environ.get("FLASK_ENV") == "production"
            err_msg = (
                "Pipeline failed. Please try again later."
                if is_prod
                else f"Pipeline failed: {str(e)}"
            )
            set_user_pipeline_state(
                email,
                running=False,
                step="error",
                message=err_msg,
                exit_code=1,
            )
            return

        if exit_code == 0:
            msg = "Pipeline completed successfully!"
            if is_vercel:
                msg += " (Fast mode on Vercel)"
            set_user_pipeline_state(
                email,
                running=False,
                step="completed",
                message=msg,
                exit_code=0,
            )
            try:
                st.export_csv(cfg.get("tracker_csv", "out/tracker.csv"))
            except Exception as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
        else:
            set_user_pipeline_state(
                email,
                running=False,
                step="error",
                message=f"Pipeline exited with code {exit_code}",
                exit_code=exit_code,
            )

    is_testing = current_app.testing or bool(data.get("sync")) or is_vercel
    if is_testing:
        worker()
        version = get_store_version(st)
        p_state = get_user_pipeline_state(email)
        if p_state.get("exit_code") == 0:
            return jsonify(
                {
                    "status": "success",
                    "message": p_state.get("message"),
                    "version": version,
                    "stats": st.stats(),
                    "pipeline": p_state,
                }
            )
        else:
            return jsonify(
                {
                    "status": "error",
                    "message": p_state.get("message"),
                    "version": version,
                    "pipeline": p_state,
                }
            ), 500
    else:
        t = threading.Thread(target=worker, daemon=True)
        t.start()
        return jsonify(
            {
                "status": "success",
                "message": "Pipeline execution started in background.",
                "version": get_store_version(st),
                "stats": st.stats(),
                "pipeline": get_user_pipeline_state(email),
            }
        ), 202


@pipeline_bp.route("/api/history")
@require_auth
def api_history():
    """Return past pipeline runs and execution memory for the authenticated user."""
    email, token = get_current_user_context()
    memory = SupabaseMemory(token=token)
    history = []
    if email and memory.is_configured:
        history = memory.get_pipeline_history(email, limit=15, token=token)

    return jsonify({"status": "success", "email": email, "history": history})


@pipeline_bp.route("/api/email/test", methods=["POST"])
@require_auth
def api_email_test():
    """Send a live test career briefing email to verify SMTP delivery."""
    enforce_rate_limit("3 per hour")
    email, token = get_current_user_context()
    cfg = cli._cfg(raise_on_error=False)
    memory = SupabaseMemory(token=token)

    user_profile = None
    if email and memory.is_configured:
        user_profile = memory.get_user_profile(email, token=token)
    if not user_profile:
        user_profile = get_user_profile(cfg, email, token)

    target_email = ""
    if user_profile:
        target_email = user_profile.get("notification_email") or email or ""
    if not target_email:
        target_email = email or os.environ.get("MAIL_TO", "")

    if not target_email:
        return jsonify({"status": "error", "message": "No destination email address found in profile."}), 400

    from ... import email_providers

    email_provider_name = email_providers.resolve_email_provider()
    smtp_pass = (os.environ.get("SMTP_PASS") or "").strip()
    smtp_ready = bool(smtp_pass and "your-gmail" not in smtp_pass and "paste-your" not in smtp_pass)
    has_delivery = (
        email_provider_name in ("resend", "brevo")
        or (email_provider_name == "smtp" and smtp_ready)
    )
    if not has_delivery:
        return jsonify(
            {
                "status": "error",
                "message": "No email delivery provider is configured. Set RESEND_API_KEY, BREVO_API_KEY, or SMTP credentials in .env.",
            }
        ), 400

    demo_job = Job(
        job_id="test:sample:101",
        ats="greenhouse",
        company="Razorpay",
        title="Software Engineer, Core Infrastructure",
        location="Bengaluru, India (Hybrid)",
        url="https://razorpay.com/jobs",
        description="Core Infrastructure and Distributed Systems engineering.",
        score=9.2,
        reason="Direct match for distributed systems, Go, and high throughput APIs.",
        draft={
            "fit_summary": "Top match for candidate background with direct alignment on distributed services.",
            "india_eligibility": "Verified India-Friendly",
            "best_project": "Distributed Systems & API Platform",
            "tailored_bullets": [
                "Engineered high-throughput backend services handling thousands of RPS.",
                "Optimized SQL query latency and automated CI/CD deployment pipelines.",
            ],
            "matching_skills": ["Python", "Go", "PostgreSQL", "Docker", "REST APIs"],
            "gaps": ["Review specific cloud architecture requirements."],
            "cover_note": "Hi Hiring Team, I am reaching out regarding the Software Engineer opening at Razorpay. My background in building high-throughput backend services aligns directly with your infrastructure requirements.",
            "cold_outreach": "Hi! Saw your Software Engineer role at Razorpay. Built scalable backend systems and distributed services. Would love to connect!",
            "questions_to_ask": ["What are the primary latency and scale milestones for this team?"],
        },
    )

    subject, html_content = digest.build(
        [demo_job],
        scanned=10,
        candidates=5,
        stats={"tracked": 1, "emailed": 1, "applied": 0},
        profile=user_profile or {},
    )

    try:
        ok, detail = email_providers.send_email(f"[Test Briefing] {subject}", html_content, to_addr=target_email)
        if not ok:
            raise RuntimeError(detail)
        return jsonify(
            {
                "status": "success",
                "message": f"Test briefing successfully sent to {target_email}!",
                "target_email": target_email,
                "provider": detail,
            }
        )
    except Exception as e:
        logger.exception("SMTP test delivery failed for %s", target_email)
        is_prod = os.environ.get("VERCEL") == "1" or os.environ.get("FLASK_ENV") == "production"
        err_msg = (
            "SMTP delivery failed. Verify SMTP settings and server logs."
            if is_prod
            else f"SMTP delivery failed: {str(e)}"
        )
        return jsonify({"status": "error", "message": err_msg}), 500
