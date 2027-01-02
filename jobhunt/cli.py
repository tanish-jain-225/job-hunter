"""Command-line interface (`jobhunt ...`).

Commands:
  run       Fetch -> prefilter -> LLM screen -> LLM draft -> digest.html
  applied   Mark a job ID as applied so it stops showing up in digests
  stats     Report total tracked jobs and application counts
  profile   Extract candidate profile from a resume (PDF/text) -> profile.json
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import yaml

from . import digest, llm, mailer
from .fetch import fetch_all
from .mock import fetch_all_mock
from .prefilter import build_profile_filters, prefilter
from .memory import SupabaseMemory
from .providers import LLMError, resolve
from .store import Store, extract_seen_archive

import logging
logger = logging.getLogger(__name__)


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent


def _resolve_relative(p: str | Path) -> Path:
    path = Path(p)
    if path.is_absolute():
        return path
    if path.is_file():
        return path
    if os.environ.get("VERCEL") == "1":
        root_path = ROOT / path
        if root_path.is_file():
            return root_path
    return path


def _load_env() -> None:
    """Minimal .env loader (no third-party dependency)."""
    env_path = _resolve_relative(Path(".env"))
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if (val.startswith('"') and val.endswith('"') and len(val) >= 2) or (
            val.startswith("'") and val.endswith("'") and len(val) >= 2
        ):
            val = val[1:-1]
        else:
            val = val.split("#", 1)[0].strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _cfg(config_path: str | Path | None = None, raise_on_error: bool = True) -> dict:
    _load_env()
    p = _resolve_relative(Path(config_path) if config_path else Path("config.yaml"))
    if not p.is_file():
        example = _resolve_relative(Path("config.example.yaml"))
        if example.is_file() and config_path is None:
            print("  ! config.yaml not found — falling back to config.example.yaml")
            p = example
        else:
            if raise_on_error:
                sys.exit(f"Error: config file {p} not found.")
            print(f"  ! config file {p} not found, returning default config.")
            return {}
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception as e:
        if raise_on_error:
            sys.exit(f"Error reading config {p}: {e}")
        print(f"  ! Error reading config {p}: {e}")
        return {}


def _load_profile(cfg: dict, raise_on_error: bool = True) -> dict:
    path = _resolve_relative(Path(cfg.get("profile_file", "profile.json")))
    if not path.is_file():
        sample = _resolve_relative(Path("profile.example.json"))
        if sample.is_file():
            print("  ! profile.json not found — falling back to profile.example.json")
            path = sample
        else:
            if raise_on_error:
                sys.exit(f"Error: {path} missing. Run `jobhunt profile --resume <pdf>` first.")
            print(f"  ! profile file {path} missing, using empty profile.")
            return {}
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as e:
        if raise_on_error:
            sys.exit(f"Error reading profile {path}: {e}")
        print(f"  ! Error reading profile {path}: {e}")
        return {}


def _fetch_jobs(args: argparse.Namespace, cfg: dict) -> tuple[list, list]:
    """Stage 1-2: Fetch raw jobs and apply prefilter + dedupe."""
    fetch_max_workers = int(cfg.get("fetch_max_workers", 16))
    filters = cfg.get("filters", {})

    print("[1/5] fetching boards")
    if args.mock:
        raw_jobs = fetch_all_mock()
    else:
        companies_file = _resolve_relative(Path(cfg.get("companies_file", "companies.yaml")))
        raw_jobs = fetch_all(companies_file, max_workers=fetch_max_workers)

    print("\n[2/5] filtering")
    candidates = prefilter(raw_jobs, filters)
    return raw_jobs, candidates


def _screen_jobs(
    jobs: list, profile: dict, args: argparse.Namespace, cfg: dict, api_key: str | None = None
) -> None:
    """Stage 3: Score jobs via LLM or keyword matcher."""
    scorer = getattr(args, "scorer", "llm")
    llm_max_workers = int(cfg.get("llm_max_workers", 1))
    llm_delay_seconds = float(cfg.get("llm_delay_seconds", 6.0))

    if scorer == "keyword":
        print("\n[3/5] screening via keyword matcher (DEV ONLY)")
        llm.keyword_screen(jobs, profile)
    else:
        try:
            provider, model = resolve("screen")
        except LLMError as e:
            print(f"\n{e}\nNo key? Run with --scorer keyword for an offline dry run.")
            raise
        print(f"\n[3/5] screening {len(jobs)} jobs via {provider.name}/{model}")
        llm.screen(
            jobs,
            profile,
            batch_size=int(cfg.get("screen_batch_size", 8)),
            jd_chars=int(cfg.get("screen_jd_chars", 1000)),
            provider=provider,
            model=model,
            delay_seconds=llm_delay_seconds,
            max_workers=llm_max_workers,
            api_key=api_key,
        )

    # Fallback to keyword screening if all LLM screening attempts failed
    if scorer == "llm" and not any(j.score is not None for j in jobs):
        print("\n! LLM screening rate-limited or failed. Falling back to keyword scorer to produce digest...")
        llm.keyword_screen(jobs, profile)


def _select_shortlist(jobs: list, cfg: dict, profile: dict | None = None) -> tuple[list, list]:
    """Select scored jobs and build the shortlist above the threshold.

    Strictly honors the user's min_score_notification setting from profile (or score_threshold
    from config). If 0 jobs meet the threshold, shortlist is strictly empty (0 shortlisted).
    """
    threshold = float(cfg.get("score_threshold", 7.0))
    if profile:
        raw_min = profile.get("min_score_notification") or (profile.get("profile_json") or {}).get("min_score_notification")
        if raw_min is not None:
            try:
                threshold = float(raw_min)
            except (ValueError, TypeError) as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    scored = [j for j in jobs if j.score is not None]
    shortlist = [j for j in scored if float(j.score) >= threshold]
    shortlist.sort(key=lambda j: j.score or 0.0, reverse=True)
    raw_max_digest = os.environ.get("MAX_PER_DIGEST")
    max_digest = int(raw_max_digest) if raw_max_digest and raw_max_digest.strip().isdigit() else int(cfg.get("max_per_digest", 7))
    return scored, shortlist[: max(1, max_digest)]


def _draft_kits(
    shortlist: list,
    profile: dict,
    scorer: str,
    cfg: dict,
    llm_delay_seconds: float = 2.5,
    api_key: str | None = None,
) -> None:
    """Stage 2: generate application kits for shortlisted jobs (LLM mode only)."""
    if shortlist and scorer == "llm":
        try:
            d_provider, d_model = resolve("draft")
            print(f"\n[4/5] drafting kits via {d_provider.name}/{d_model}")
            llm.draft(
                shortlist,
                profile,
                jd_chars=int(cfg.get("draft_jd_chars", 6000)),
                provider=d_provider,
                model=d_model,
                delay_seconds=llm_delay_seconds,
                api_key=api_key,
            )
        except LLMError as e:
            print(f"\n  ! Draft provider failed: {e}. Using standard kit drafts.")
        for j in shortlist:
            if not isinstance(getattr(j, "draft", None), dict) or not str(j.draft.get("fit_summary") or "").strip():
                j.draft = llm.build_standard_draft_kit(j, profile)


def _build_and_send_digest(
    shortlist: list,
    raw_jobs: list,
    candidates: list,
    scored_jobs: list,
    st: Store,
    send_or_args: bool | argparse.Namespace,
    cfg: dict,
    profile: dict | None = None,
    to_email: str | None = None,
) -> tuple[str, str]:
    """Stage 5: Build digest HTML, export CSV, and optionally send email."""
    print("\n[5/5] building digest")
    out_html = Path(cfg.get("digest_file", "out/digest.html"))
    tracker_csv = Path(cfg.get("tracker_csv", "out/tracker.csv"))

    send = getattr(send_or_args, "send", False) if isinstance(send_or_args, argparse.Namespace) else send_or_args

    subject, html_content = digest.build(
        shortlist,
        scanned=len(raw_jobs),
        candidates=len(candidates),
        stats=st.stats(),
        profile=profile,
    )
    digest.write(html_content, out_html)
    print(f"  wrote {out_html}")

    # Record ALL scored jobs as tracked — but NOT as emailed yet.
    # Only the shortlisted jobs that are actually dispatched via SMTP
    # will be marked emailed=True below, after confirmed delivery.
    st.record(scored_jobs, emailed=False)
    st.export_csv(tracker_csv)

    if send:
        print("\n[mailing digest]")
        try:
            from . import email_providers
            from .web.routes.account import is_email_suppressed

            dest_email = to_email or os.environ.get("MAIL_TO", "")
            if dest_email and is_email_suppressed(dest_email):
                print(f"  Skipping digest email for suppressed address: {dest_email}")
            elif dest_email:
                configured = (os.environ.get("EMAIL_PROVIDER") or "auto").strip().lower()
                if configured == "smtp":
                    try:
                        mailer.send(subject, html_content, to_email=dest_email)
                    except TypeError:
                        mailer.send(subject, html_content)
                else:
                    ok, detail = email_providers.send_email(subject, html_content, to_addr=dest_email)
                    if not ok:
                        raise RuntimeError(detail)
                # Mark ONLY the shortlisted jobs as emailed after confirmed dispatch
                if shortlist:
                    st.mark_emailed([j.job_id for j in shortlist])
            else:
                mailer.send(subject, html_content)
                if shortlist:
                    st.mark_emailed([j.job_id for j in shortlist])
        except Exception as e:
            print(f"  ! Digest email dispatch warning: {e}. Pipeline completed successfully.")

    return subject, html_content


def run_pipeline(
    args: argparse.Namespace | None = None,
    profile: dict | None = None,
    user_email: str | None = None,
    token: str | None = None,
    custom_filters: dict | None = None,
    store: Store | None = None,
    to_email: str | None = None,
    send: bool | None = None,
    scorer: str | None = None,
    mock: bool | None = None,
    config_path: str | Path | None = None,
    custom_companies: list[dict] | None = None,
) -> int:
    """Orchestrate the full pipeline dynamically with per-user context."""
    cfg = _cfg(config_path or (getattr(args, "config", None) if args else None))

    def _log(msg: str):
        print(msg)
        if user_email:
            try:
                from .web.state import publish_user_pipeline_log

                publish_user_pipeline_log(user_email, msg)
            except Exception as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

    if getattr(args, "strict_llm", False):
        os.environ["STRICT_LLM"] = "true"

    # Load dynamic or fallback profile
    if profile is None:
        profile = _load_profile(cfg, raise_on_error=False)

    # Extract candidate-specific API key if defined in profile (thread-safe, no os.environ mutation)
    candidate_api_key: str | None = None
    if profile:
        pjson = profile.get("profile_json")
        if not isinstance(pjson, dict):
            pjson = {}
        for k in ("GEMINI_API_KEY",):
            val = profile.get(k) or pjson.get(k)
            if val and str(val).strip():
                candidate_api_key = str(val).strip()

    try:
        # Apply dynamic user preferences to filters cleanly (mirroring multi.py behavior)
        filters = build_profile_filters(cfg.get("filters", {}), profile, escape_patterns=True)

        if custom_filters:
            for k, v in custom_filters.items():
                if isinstance(v, list) and k in filters and isinstance(filters[k], list):
                    filters[k] = list(filters[k]) + [x for x in v if x not in filters[k]]
                else:
                    filters[k] = v

        # Flags
        use_mock = mock if mock is not None else (getattr(args, "mock", False) if args else False)
        use_send = send if send is not None else (getattr(args, "send", False) if args else False)
        use_scorer = scorer if scorer is not None else (getattr(args, "scorer", "llm") if args else "llm")
        target_to_email = to_email or (profile.get("notification_email") if profile else None)

        # Extract custom companies from profile if not explicitly passed
        active_custom_comps = list(custom_companies or [])
        if profile and not active_custom_comps:
            pjson_comps = (profile.get("profile_json") or {}).get("custom_companies") if isinstance(profile.get("profile_json"), dict) else []
            raw_custom = profile.get("custom_companies") or pjson_comps or []
            if isinstance(raw_custom, list):
                active_custom_comps = [c for c in raw_custom if isinstance(c, dict)]

        # 1. Fetch
        fetch_max_workers = int(cfg.get("fetch_max_workers", 16))
        _log("[1/5] fetching boards")
        if use_mock:
            raw_jobs = fetch_all_mock()
        else:
            companies_file = _resolve_relative(Path(cfg.get("companies_file", "companies.yaml")))
            raw_jobs = fetch_all(
                companies_file,
                max_workers=fetch_max_workers,
                custom_companies=active_custom_comps if active_custom_comps else None,
            )

        # 2. Filter
        _log("\n[2/5] filtering")
        candidates = prefilter(raw_jobs, filters)
        _log(f"  {len(candidates)} candidates passed prefilter rules")

        # Store
        seen_file = cfg.get("seen_file", "state/seen.json")
        prof_archive = extract_seen_archive(
            profile,
            memory_configured=bool(user_email and SupabaseMemory(token=token).is_configured),
        )
        st = store or Store(seen_file, user_email=user_email, token=token, seen_archive=prof_archive)
        jobs = st.unseen(candidates)
        max_jobs_to_screen = int(os.environ.get("MAX_JOBS_TO_SCREEN") or cfg.get("max_jobs_to_screen", 30))
        if len(jobs) > max_jobs_to_screen:
            # Pass 1: Instant keyword pre-ranking across ALL unseen jobs (0.01s)
            llm.keyword_screen(jobs, profile or {})
            jobs.sort(key=lambda j: j.score or 0.0, reverse=True)
            print(
                f"  [hybrid-rank] Pre-ranked {len(jobs)} unseen jobs via keyword engine -> selecting top {max_jobs_to_screen} high-relevance roles for LLM screening."
            )
            jobs = jobs[:max_jobs_to_screen]
        print(f"  new since last run: {len(jobs)}")

        memory = SupabaseMemory(token=token)

        if not jobs:
            print("\nNo new matching jobs today.")
            subject, html_content = _build_and_send_digest(
                [], raw_jobs, candidates, [], st, use_send, cfg, profile=profile, to_email=target_to_email
            )
            if user_email and memory.is_configured:
                try:
                    digest_meta = {
                        "latest_digest_html": html_content,
                        "latest_digest_subject": subject,
                        "latest_digest_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                        "latest_digest_shortlisted": 0,
                        "latest_digest_job_ids": [],
                    }
                    memory.update_user_profile_json(user_email, digest_meta, token=token, use_service_key=not bool(token))
                except Exception as _exc:
                    logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
                try:
                    memory.record_pipeline_run(
                        user_email,
                        {
                            "scanned": len(raw_jobs),
                            "matched": len(candidates),
                            "shortlisted": 0,
                            "status": "completed",
                            "logs": f"Screened 0 new jobs, 0 shortlisted out of {len(raw_jobs)} scanned, email={'sent' if use_send else 'skipped'}",
                        },
                        token=token,
                    )
                except Exception as _exc:
                    logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
            return 0

        # 3. Screen
        eval_args = argparse.Namespace(scorer=use_scorer)
        try:
            if candidate_api_key:
                try:
                    _screen_jobs(jobs, profile, eval_args, cfg, api_key=candidate_api_key)
                except TypeError:
                    _screen_jobs(jobs, profile, eval_args, cfg)
            else:
                _screen_jobs(jobs, profile, eval_args, cfg)
        except LLMError:
            if user_email and memory.is_configured:
                try:
                    memory.record_pipeline_run(
                        user_email,
                        {
                            "scanned": len(raw_jobs),
                            "matched": len(candidates),
                            "shortlisted": 0,
                            "status": "error",
                            "logs": "LLM screening failed",
                        },
                        token=token,
                    )
                except Exception as _exc:
                    logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
            return 1

        # 4. Shortlist + draft
        scored_jobs, shortlist = _select_shortlist(jobs, cfg, profile=profile)
        if candidate_api_key:
            try:
                _draft_kits(shortlist, profile, use_scorer, cfg, api_key=candidate_api_key)
            except TypeError:
                _draft_kits(shortlist, profile, use_scorer, cfg)
        else:
            _draft_kits(shortlist, profile, use_scorer, cfg)

        # 5. Digest + mail
        subject, html_content = _build_and_send_digest(
            shortlist, raw_jobs, candidates, scored_jobs, st, use_send, cfg, profile=profile, to_email=target_to_email
        )

        if user_email and memory.is_configured:
            try:
                digest_meta = {
                    "latest_digest_html": html_content,
                    "latest_digest_subject": subject,
                    "latest_digest_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                    "latest_digest_shortlisted": len(shortlist),
                    "latest_digest_job_ids": [j.job_id for j in shortlist],
                }
                memory.update_user_profile_json(user_email, digest_meta, token=token, use_service_key=not bool(token))
            except Exception as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
            try:
                memory.record_pipeline_run(
                    user_email,
                    {
                        "scanned": len(raw_jobs),
                        "matched": len(candidates),
                        "shortlisted": len(shortlist),
                        "status": "completed",
                        "logs": f"Screened {len(jobs)} new jobs, {len(shortlist)} shortlisted out of {len(raw_jobs)} scanned, email={'sent' if use_send else 'skipped'}",
                    },
                    token=token,
                )
            except Exception as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

        return 0
    finally:
        pass


def cmd_run(args: argparse.Namespace) -> int:
    return run_pipeline(args=args)


def cmd_applied(args: argparse.Namespace) -> int:
    cfg = _cfg(getattr(args, "config", None))
    seen_file = cfg.get("seen_file", "seen.json")
    tracker_csv = Path(cfg.get("tracker_csv", "out/tracker.csv"))
    st = Store(seen_file)
    if st.mark_applied(args.job_id):
        st.export_csv(tracker_csv)
        print(f"Marked {args.job_id} as applied.")
        return 0
    else:
        print(f"Job ID {args.job_id} not found in {seen_file}.")
        return 1


def cmd_stats(args: argparse.Namespace) -> int:
    cfg = _cfg(getattr(args, "config", None))
    seen_file = cfg.get("seen_file", "seen.json")
    tracker_csv = Path(cfg.get("tracker_csv", "out/tracker.csv"))
    st = Store(seen_file)
    st.export_csv(tracker_csv)
    stats_dict = st.stats()
    print(f"Total tracked jobs: {stats_dict['tracked']}")
    print(f"Total emailed: {stats_dict['emailed']}")
    print(f"Total applied: {stats_dict['applied']}")
    return 0


def cmd_profile(args: argparse.Namespace) -> int:
    _load_env()
    resume_path = Path(args.resume)
    if not resume_path.is_file():
        sys.exit(f"Error: resume file {resume_path} not found.")

    is_pdf = resume_path.suffix.lower() == ".pdf"
    resume_bytes = resume_path.read_bytes() if is_pdf else None
    resume_text = None if is_pdf else resume_path.read_text(encoding="utf-8", errors="ignore")

    try:
        provider, model = resolve("draft")
    except LLMError as e:
        sys.exit(f"Error resolving LLM provider: {e}")

    print(f"reading {resume_path} via {provider.name}/{model} ...")
    prof = llm.build_profile(
        resume_bytes=resume_bytes, resume_text=resume_text, is_pdf=is_pdf, provider=provider, model=model
    )

    out_file = Path("profile.json")
    out_file.write_text(yaml.dump(prof) if args.yaml else json_dumps_pretty(prof), encoding="utf-8")
    print(f"wrote {out_file}\n")
    print(json_dumps_pretty(prof))
    return 0


def cmd_multi_run(args: argparse.Namespace) -> int:
    from .multi import run_multi_user_pipeline

    if getattr(args, "strict_llm", False):
        os.environ["STRICT_LLM"] = "true"
    res = run_multi_user_pipeline(
        config_path=getattr(args, "config", None),
        mock=bool(getattr(args, "mock", False)),
        scorer=getattr(args, "scorer", "llm"),
        force_send=bool(getattr(args, "send", False)),
        user_email=getattr(args, "user_email", None),
    )
    return 0 if res.get("status") == "success" else 1


def cmd_web(args: argparse.Namespace) -> int:
    from .web import create_app

    app = create_app()
    host = getattr(args, "host", "127.0.0.1")
    port = int(getattr(args, "port", 5000))
    is_debug = bool(getattr(args, "debug", False)) or os.environ.get("FLASK_DEBUG") == "1"
    print("=" * 60)
    print(" [*] Job Hunter Web Dashboard")
    print(f" Server running at: http://{host if host != '0.0.0.0' else 'localhost'}:{port}")
    print("=" * 60)
    app.run(host=host, port=port, debug=is_debug)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from .verify import audit_company_boards

    cfg = _cfg(getattr(args, "config", None), raise_on_error=False)
    companies_file = getattr(args, "companies", None) or cfg.get("companies_file", "companies.yaml")
    comp_path = _resolve_relative(Path(companies_file))
    print(f"Auditing company career boards from {comp_path}...")
    res = audit_company_boards(comp_path, max_workers=int(getattr(args, "workers", 25)))
    print("\n" + "=" * 55)
    print(f"AUDIT RESULTS: {res['valid_count']} VERIFIED LIVE (HTTP 200 OK), {res['invalid_count']} UNREACHABLE")
    print("=" * 55 + "\n")
    if res["invalid"]:
        print("Non-200 / Unreachable entries:")
        for c, status in res["invalid"]:
            print(f"  - {{ats: {c.get('ats')}, slug: {c.get('slug')}, name: {c.get('name')}}} -> {status}")
    return 0


def cmd_clean(args: argparse.Namespace) -> int:
    from .clean import clean_workspace

    dry_run = bool(getattr(args, "dry_run", False))
    print(f"{'[DRY RUN] ' if dry_run else ''}Cleaning temporary test/scratch files in {ROOT}...")
    removed, freed_bytes = clean_workspace(ROOT, dry_run=dry_run)
    if not removed:
        print("  No cleanable temporary files found. Workspace is clean!")
    else:
        for p in removed:
            print(f"  {'[would remove]' if dry_run else '[removed]'} {p.name}")
        print(f"\nCleaned {len(removed)} files ({freed_bytes / 1024:.1f} KB freed).")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    from .preflight import run_preflight_checks

    _load_env()
    print("=" * 60)
    print(" [*] Job Hunter Preflight Diagnostic Verification")
    print("=" * 60)

    cfg_arg = getattr(args, "config", None)
    comp_arg = getattr(args, "companies", None)
    res = run_preflight_checks(config_path=cfg_arg, companies_path=comp_arg)

    for c in res["checks"]:
        marker = "[OK]" if c["passed"] else ("[WARN]" if not c.get("critical", False) else "[FAIL]")
        status_symbol = "✓" if c["passed"] else ("!" if not c.get("critical", False) else "✗")
        print(f"  {status_symbol} {marker:6} {c['name']}")

    if res["remediations"]:
        print("\nRecommendations & Remediation:")
        for r in res["remediations"]:
            print(f"  * {r}")

    print("\n" + "=" * 60)
    if res["all_ok"]:
        print(" [RESULT] Core system is ready for execution.")
        print("=" * 60)
        return 0
    else:
        print(" [RESULT] Critical errors found. Please resolve the [FAIL] items above.")
        print("=" * 60)
        return 1


def cmd_eval(args: argparse.Namespace) -> int:
    import json
    from .eval import export_sample, score_labeled_csv

    if args.eval_command == "export":
        src = Path(args.input)
        raw = json.loads(src.read_text(encoding="utf-8"))
        records = raw.get("jobs", []) if isinstance(raw, dict) else list(raw)
        out = export_sample(records, args.output, kept_sample=args.kept, excluded_sample=args.excluded)
        print(f"Exported stratified sample to {out}")
        return 0
    metrics = score_labeled_csv(args.input, threshold=float(args.threshold))
    print(json_dumps_pretty(metrics))
    return 0


def cmd_bootstrap(args: argparse.Namespace) -> int:
    from .bootstrap import run_bootstrap

    run_all = bool(args.all) or not any(
        (args.rewrite_metadata, args.github_secrets, args.supabase_schema, args.vercel_env, args.verify)
    )
    summary = run_bootstrap(
        env_file=Path(args.env),
        repo=args.repo,
        vercel_target=args.target,
        rewrite_metadata=bool(args.rewrite_metadata) or run_all,
        github_secrets=bool(args.github_secrets) or run_all,
        supabase_schema=bool(args.supabase_schema) or run_all,
        vercel_env=bool(args.vercel_env) or run_all,
        verify=bool(args.verify) or run_all,
        dry_run=bool(args.dry_run),
    )
    print(json_dumps_pretty(summary))
    return 0


def json_dumps_pretty(obj: dict) -> str:
    import json

    return json.dumps(obj, indent=2, ensure_ascii=False)


from .cli_args import build_parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "run":
        sys.exit(cmd_run(args))
    elif args.command == "multi-run":
        sys.exit(cmd_multi_run(args))
    elif args.command == "applied":
        sys.exit(cmd_applied(args))
    elif args.command == "stats":
        sys.exit(cmd_stats(args))
    elif args.command == "profile":
        sys.exit(cmd_profile(args))
    elif args.command == "web":
        sys.exit(cmd_web(args))
    elif args.command == "verify":
        sys.exit(cmd_verify(args))
    elif args.command == "clean":
        sys.exit(cmd_clean(args))
    elif args.command == "check":
        sys.exit(cmd_check(args))
    elif args.command == "eval":
        sys.exit(cmd_eval(args))
    elif args.command == "bootstrap":
        sys.exit(cmd_bootstrap(args))



if __name__ == "__main__":
    main()
