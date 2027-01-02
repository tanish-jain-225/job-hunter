"""seen.json doubles as the dedupe index AND the application tracker.

Equipped with persistent Supabase PostgreSQL memory synchronization
keyed on the user's authenticated email.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .fetch import Job
from .memory import SupabaseMemory
from .store_paths import (
    sanitize_job_url,
    get_writable_path,
    get_user_profile_path,
    _atomic_replace,
    _WRITABLE_DIR_CACHE,
)

logger = logging.getLogger(__name__)

_CSV_EXPORT_LOCK = threading.Lock()

DEFAULT_MAX_SEEN_ARCHIVE = 2000
_ARCHIVE_DIGEST_LEN = 12
_HEX_CHARS = frozenset("0123456789abcdef")


def job_id_digest(job_id: str) -> str:
    """Return a compact 12-hex-char SHA-1 fingerprint for long-term dedupe."""
    return hashlib.sha1(str(job_id).encode("utf-8")).hexdigest()[:_ARCHIVE_DIGEST_LEN]


def _max_seen_archive_count() -> int:
    raw = os.environ.get("MAX_SEEN_ARCHIVE_COUNT")
    if raw is None or not str(raw).strip():
        return DEFAULT_MAX_SEEN_ARCHIVE
    try:
        return max(0, int(str(raw).strip()))
    except ValueError:
        return DEFAULT_MAX_SEEN_ARCHIVE


def decode_seen_archive(raw: str | None) -> list[str]:
    """Parse a packed hex-digest string into ordered unique 12-char digests."""
    if not raw or not isinstance(raw, str):
        return []
    cleaned = raw.strip().lower()
    digests: list[str] = []
    seen: set[str] = set()
    limit = len(cleaned) - (len(cleaned) % _ARCHIVE_DIGEST_LEN)
    for i in range(0, limit, _ARCHIVE_DIGEST_LEN):
        chunk = cleaned[i : i + _ARCHIVE_DIGEST_LEN]
        if all(ch in _HEX_CHARS for ch in chunk) and chunk not in seen:
            seen.add(chunk)
            digests.append(chunk)
    return digests


def encode_seen_archive(digests: list[str], max_items: int) -> str:
    """Encode a FIFO digest list capped to the newest ``max_items`` entries."""
    if max_items <= 0 or not digests:
        return ""
    return "".join(digests[-max_items:])


def extract_seen_archive(profile: Any, *, memory_configured: bool = False) -> Optional[str]:
    """Extract packed seen_archive string from a profile dict or nested profile_json."""
    if not isinstance(profile, dict):
        return "" if memory_configured else None
    pjson = profile.get("profile_json")
    raw_arch = profile.get("seen_archive")
    if raw_arch is None and isinstance(pjson, dict):
        raw_arch = pjson.get("seen_archive")
    if raw_arch is not None:
        return str(raw_arch)
    return "" if memory_configured else None


_NUMERIC_STR_RE = re.compile(r"^[-+]?\d+(?:\.\d+)?$")


def _sanitize_csv_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula injection (CWE-1236) on string CSV fields."""
    if not isinstance(val, str) or not val:
        return val
    stripped = val.lstrip(" ")
    if stripped and stripped[0] in ("=", "+", "-", "@", "\t", "\r") and not _NUMERIC_STR_RE.match(stripped):
        return f"'{val}"
    if val[0] in ("\t", "\r"):
        return f"'{val}"
    return val


def _atomic_write_text(target: Path, content: str) -> None:
    """Atomically replace ``target`` on disk using a unique per-thread temp file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.stem}.tmp.{os.getpid()}_{threading.get_ident()}")
    try:
        tmp.write_text(content, encoding="utf-8")
        _atomic_replace(tmp, target)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)


__all__ = [
    "Store",
    "DEFAULT_MAX_SEEN_ARCHIVE",
    "job_id_digest",
    "decode_seen_archive",
    "encode_seen_archive",
    "extract_seen_archive",
    "sanitize_job_url",
    "get_writable_path",
    "get_user_profile_path",
    "_atomic_replace",
    "_WRITABLE_DIR_CACHE",
    "init",
    "unseen",
    "record",
    "mark_applied",
    "unmark_applied",
    "delete_job",
    "add_job",
    "export_csv",
]


class Store:
    def __init__(
        self,
        path: str | Path = "state/seen.json",
        user_email: Optional[str] = None,
        token: Optional[str] = None,
        use_service_key: bool = False,
        seen_archive: Optional[str] = None,
    ):
        self.original_path = Path(path)
        raw_email = (user_email or "").strip().lower() if user_email else None
        self.user_email = raw_email if raw_email and raw_email != "developer@local" else None
        self.token = token
        self.use_service_key = use_service_key
        self.memory = SupabaseMemory(token=self.token)
        self.data: dict[str, dict] = {}

        if self.user_email:
            user_hash = hashlib.md5(self.user_email.encode("utf-8")).hexdigest()[:12]
            parent_dir = self.original_path.parent
            user_target = (
                parent_dir / f"seen_{user_hash}.json"
                if parent_dir != Path(".")
                else Path("state") / f"seen_{user_hash}.json"
            )
            self.path = get_writable_path(user_target)
        else:
            self.path = get_writable_path(self.original_path)

        self.archive_path = self.path.with_name(f"{self.path.stem}_archive.txt")
        self._seen_archive_digests: list[str] = self._load_initial_archive(seen_archive)
        self._seen_archive_set: set[str] = set(self._seen_archive_digests)
        self._seen_archive_dirty: bool = False

        # 1. Load from local cache / JSON file
        read_target = self.path if self.path.exists() else (self.original_path if not self.user_email else None)
        if read_target and read_target.exists():
            try:
                raw_data = json.loads(read_target.read_text(encoding="utf-8"))
                if isinstance(raw_data, list):
                    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    migrated: dict[str, dict] = {}
                    for item in raw_data:
                        if isinstance(item, str):
                            migrated[item] = {
                                "first_seen": now,
                                "company": "",
                                "title": "",
                                "location": "",
                                "url": sanitize_job_url("", job_id=item),
                                "score": None,
                                "reason": None,
                                "emailed": False,
                                "applied": False,
                                "applied_on": None,
                            }
                        elif isinstance(item, dict) and "job_id" in item:
                            jid = str(item["job_id"])
                            item["url"] = sanitize_job_url(
                                item.get("url"),
                                ats=item.get("ats", ""),
                                job_id=jid,
                                company=item.get("company", ""),
                                title=item.get("title", ""),
                            )
                            migrated[jid] = item
                    self.data = migrated
                    self.save()
                elif isinstance(raw_data, dict):
                    self.data = raw_data
            except json.JSONDecodeError:
                print(f"  ! {read_target} corrupt, starting fresh")

        # 2. If user_email provided and Supabase is configured, pull from Supabase PostgreSQL memory
        if self.user_email and self.memory.is_configured:
            load_kwargs: dict[str, Any] = {"token": self.token}
            if self.use_service_key:
                load_kwargs["use_service_key"] = True
            remote_jobs = self.memory.load_user_jobs(self.user_email, **load_kwargs)
            if remote_jobs and not self.memory.last_error:
                # Purge local jobs that are no longer present in Supabase remote store
                local_keys = set(self.data.keys())
                remote_keys = set(remote_jobs.keys())
                for k in local_keys - remote_keys:
                    del self.data[k]
                # Merge remote jobs with local store
                for jid, rjob in remote_jobs.items():
                    self.data[jid] = rjob
            elif remote_jobs and self.memory.last_error:
                # Partial page: merge without deleting local records not yet fetched
                for jid, rjob in remote_jobs.items():
                    self.data[jid] = rjob
            elif not self.memory.last_error:
                # A successful empty result is authoritative. Never resurrect
                # stale local jobs after a remote deletion or cold start.
                self.data.clear()

        # Ensure all stored jobs have valid, sanitized apply URLs (do not prune in __init__)
        for jid, row in list(self.data.items()):
            current_url = row.get("url", "")
            sanitized = sanitize_job_url(
                current_url,
                ats=row.get("ats", ""),
                job_id=jid,
                company=row.get("company", ""),
                title=row.get("title", ""),
            )
            if sanitized != current_url:
                row["url"] = sanitized

    def _load_initial_archive(self, seen_archive: Optional[str]) -> list[str]:
        max_cap = _max_seen_archive_count()
        if max_cap <= 0:
            return []
        if seen_archive is not None:
            return decode_seen_archive(seen_archive)[-max_cap:]
        read_arch = self.archive_path if self.archive_path.exists() else None
        if read_arch is None and not self.user_email:
            orig_arch = self.original_path.with_name(f"{self.original_path.stem}_archive.txt")
            if orig_arch.exists():
                read_arch = orig_arch
        if read_arch is not None:
            try:
                return decode_seen_archive(read_arch.read_text(encoding="utf-8"))[-max_cap:]
            except OSError:
                return []
        return []

    @property
    def seen_archive_count(self) -> int:
        return len(self._seen_archive_digests)

    def _archive_job_id(self, job_id: str) -> None:
        max_cap = _max_seen_archive_count()
        if max_cap <= 0 or not job_id:
            return
        digest = job_id_digest(job_id)
        if digest in self._seen_archive_set:
            try:
                self._seen_archive_digests.remove(digest)
            except ValueError as _exc:
                logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
        else:
            self._seen_archive_set.add(digest)
        self._seen_archive_digests.append(digest)
        if len(self._seen_archive_digests) > max_cap:
            self._seen_archive_digests = self._seen_archive_digests[-max_cap:]
            self._seen_archive_set = set(self._seen_archive_digests)
        self._seen_archive_dirty = True

    def _persist_seen_archive(self) -> None:
        if not self._seen_archive_dirty:
            return
        packed = encode_seen_archive(self._seen_archive_digests, _max_seen_archive_count())
        try:
            _atomic_write_text(self.archive_path, packed)
        except Exception as e:
            logger.warning("Store archive cache save warning: %s", e)

        if self.user_email and self.memory.is_configured:
            try:
                self.memory.update_user_profile_json(
                    self.user_email,
                    {"seen_archive": packed},
                    token=self.token,
                    use_service_key=self.use_service_key,
                )
            except Exception as e:
                logger.warning("Supabase seen_archive sync warning for %s: %s", self.user_email, e)
        self._seen_archive_dirty = False

    def unseen(self, jobs: list[Job]) -> list[Job]:
        return [
            j
            for j in jobs
            if j.job_id not in self.data and job_id_digest(j.job_id) not in self._seen_archive_set
        ]

    def record(self, jobs: list[Job], emailed: bool = True) -> bool:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        new_jobs = []
        inserted_ids: set[str] = set()
        for j in jobs:
            clean_url = sanitize_job_url(
                j.url,
                ats=j.ats,
                job_id=j.job_id,
                company=j.company,
                title=j.title,
            )
            job_dict = {
                "job_id": j.job_id,
                "first_seen": now,
                "company": j.company,
                "title": j.title,
                "location": j.location,
                "url": clean_url,
                "ats": j.ats or "custom",
                "score": j.score,
                "reason": j.reason,
                "emailed": emailed,
                "applied": False,
                "applied_on": None,
                "application_stage": "to_apply",
                "notes": "",
                "salary_range": j.salary or "",
                "draft": j.draft or {},
            }
            if j.job_id not in self.data:
                self.data[j.job_id] = job_dict
                inserted_ids.add(j.job_id)
                new_jobs.append(job_dict)
        if not new_jobs:
            return True
        self.save()

        # Cloud sync to Supabase PostgreSQL memory
        if self.user_email and self.memory.is_configured and new_jobs:
            persisted = self.memory.bulk_upsert_user_jobs(
                self.user_email,
                new_jobs,
                token=self.token,
                use_service_key=self.use_service_key,
            )
            if not persisted:
                for jid in inserted_ids:
                    self.data.pop(jid, None)
                self.save()
                return False
        return True

    def mark_applied(self, job_id: str) -> bool:
        if job_id not in self.data:
            return False
        previous = dict(self.data[job_id])
        self.data[job_id]["applied"] = True
        self.data[job_id]["applied_on"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.data[job_id]["application_stage"] = "applied"
        self.save()

        # Cloud sync to Supabase
        if self.user_email and self.memory.is_configured:
            persisted = self.memory.set_job_applied(
                self.user_email, job_id, applied=True, token=self.token, use_service_key=self.use_service_key
            )
            if not persisted:
                self.data[job_id] = previous
                self.save()
                return False
        return True

    def unmark_applied(self, job_id: str) -> bool:
        if job_id not in self.data:
            return False
        previous = dict(self.data[job_id])
        self.data[job_id]["applied"] = False
        self.data[job_id]["applied_on"] = None
        self.data[job_id]["application_stage"] = "to_apply"
        self.save()

        # Cloud sync to Supabase
        if self.user_email and self.memory.is_configured:
            persisted = self.memory.set_job_applied(
                self.user_email, job_id, applied=False, token=self.token, use_service_key=self.use_service_key
            )
            if not persisted:
                self.data[job_id] = previous
                self.save()
                return False
        return True

    def update_stage(self, job_id: str, stage: str) -> bool:
        if job_id not in self.data or not stage:
            return False
        previous = dict(self.data[job_id])
        clean_stage = stage.lower().strip()
        applied = clean_stage in ("applied", "interviewing", "offer", "rejected")
        self.data[job_id]["stage"] = clean_stage
        self.data[job_id]["application_stage"] = clean_stage
        self.data[job_id]["applied"] = applied
        if applied and not self.data[job_id].get("applied_on"):
            self.data[job_id]["applied_on"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        elif not applied:
            self.data[job_id]["applied_on"] = None
        self.save()

        # Cloud sync to Supabase
        if self.user_email and self.memory.is_configured:
            persisted = self.memory.set_job_stage(
                self.user_email, job_id, clean_stage, token=self.token, use_service_key=self.use_service_key
            )
            if not persisted:
                self.data[job_id] = previous
                self.save()
                return False
        return True

    def update_notes(self, job_id: str, notes: str) -> bool:
        if job_id not in self.data:
            return False
        previous = dict(self.data[job_id])
        self.data[job_id]["notes"] = str(notes or "")
        self.save(auto_export=False)

        # Cloud sync to Supabase
        if self.user_email and self.memory.is_configured:
            persisted = self.memory.set_job_notes(
                self.user_email, job_id, notes, token=self.token, use_service_key=self.use_service_key
            )
            if not persisted:
                self.data[job_id] = previous
                self.save(auto_export=False)
                return False
        return True

    def mark_emailed(self, job_ids: list[str]) -> int:
        """Mark a list of job IDs as emailed=True after confirmed SMTP dispatch.

        Only the jobs that actually appeared in the email briefing should be
        marked here. Jobs scored below the notification threshold are stored
        in the tracker but must remain emailed=False.

        Returns:
            Number of jobs actually updated (skips unknown job_ids).
        """
        updated = []
        for jid in job_ids:
            if jid in self.data and not self.data[jid].get("emailed"):
                self.data[jid]["emailed"] = True
                updated.append(self.data[jid])
        if updated:
            self.save(auto_export=False)
            # Cloud sync to Supabase for all updated jobs in one batch call
            if self.user_email and self.memory.is_configured:
                self.memory.bulk_upsert_user_jobs(
                    self.user_email,
                    updated,
                    token=self.token,
                    use_service_key=self.use_service_key,
                )
        return len(updated)

    def delete_job(self, job_id: str) -> bool:
        if job_id not in self.data:
            return False
        previous = self.data[job_id]
        del self.data[job_id]
        self.save()

        # Cloud sync to Supabase
        if self.user_email and self.memory.is_configured:
            persisted = self.memory.delete_user_job(
                self.user_email, job_id, token=self.token, use_service_key=self.use_service_key
            )
            if not persisted:
                self.data[job_id] = previous
                self.save()
                return False
        return True

    def add_job(
        self,
        title: str,
        company: str,
        location: str = "Remote/Unspecified",
        url: str = "#",
        ats: str = "custom",
        score: float = 7.5,
        reason: str = "Manually added via Dashboard",
        applied: bool = False,
        draft: dict | None = None,
        job_id: str | None = None,
        stage: str | None = None,
    ) -> str | None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if not job_id:
            safe_company = "".join(c for c in company.lower() if c.isalnum()) or "company"
            ts_str = str(int(datetime.now(timezone.utc).timestamp() * 1000))
            job_id = f"{ats}:{safe_company}:{ts_str}"

        try:
            clamped_score = max(0.0, min(10.0, float(score))) if score is not None else 7.5
        except (ValueError, TypeError):
            clamped_score = 7.5

        clean_url = sanitize_job_url(
            url,
            ats=ats,
            job_id=job_id,
            company=company,
            title=title,
        )

        if stage:
            clean_stage = stage.lower().strip()
            is_applied = clean_stage in ("applied", "interviewing", "offer", "rejected")
        else:
            is_applied = bool(applied)
            clean_stage = "applied" if is_applied else "to_apply"

        job_dict = {
            "job_id": job_id,
            "first_seen": now,
            "company": company,
            "title": title,
            "location": location or "Remote/Unspecified",
            "url": clean_url,
            "ats": ats,
            "score": clamped_score,
            "reason": reason,
            "emailed": False,
            "applied": is_applied,
            "applied_on": now if is_applied else None,
            "stage": clean_stage,
            "application_stage": clean_stage,
            "notes": "",
            "salary_range": "",
            "draft": draft or {},
        }
        self.data[job_id] = job_dict
        self.save()

        # Cloud sync to Supabase
        if self.user_email and self.memory.is_configured:
            persisted = self.memory.save_user_job(
                self.user_email, job_dict, token=self.token, use_service_key=self.use_service_key
            )
            if not persisted:
                self.data.pop(job_id, None)
                self.save()
                return None

        return job_id

    def stats(self) -> dict:
        return {
            "tracked": len(self.data),
            "emailed": sum(1 for v in self.data.values() if v.get("emailed")),
            "applied": sum(1 for v in self.data.values() if v.get("applied")),
        }

    def export_csv(self, path: str | Path = "out/tracker.csv") -> Path:

        with _CSV_EXPORT_LOCK:
            resolved_path = path
            if Path(path).as_posix() in ("out/tracker.csv", "tracker.csv") and self.user_email:
                user_hash = hashlib.md5(self.user_email.encode("utf-8")).hexdigest()[:12]
                resolved_path = f"out/tracker_{user_hash}.csv"
            target_path = get_writable_path(resolved_path)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            cols = [
                "first_seen",
                "company",
                "title",
                "location",
                "score",
                "score_100",
                "queue_category",
                "india_eligibility",
                "best_project",
                "reason",
                "applied",
                "applied_on",
                "url",
            ]
            unique_tmp_suffix = f".tmp.{os.getpid()}_{threading.get_ident()}"
            tmp_csv = target_path.with_suffix(unique_tmp_suffix)
            try:
                with tmp_csv.open("w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=["job_id"] + cols, extrasaction="ignore")
                    w.writeheader()
                    for jid, row in sorted(self.data.items(), key=lambda kv: kv[1].get("first_seen", ""), reverse=True):
                        score_val = row.get("score")
                        try:
                            score_100 = int(round(max(0.0, min(10.0, float(score_val))) * 10)) if score_val is not None else 0
                        except (ValueError, TypeError):
                            score_100 = 0
                        if score_100 >= 90:
                            cat = "Exceptional"
                        elif score_100 >= 80:
                            cat = "Strong Apply"
                        elif score_100 >= 70:
                            cat = "Apply"
                        elif score_100 >= 60:
                            cat = "Consider"
                        else:
                            cat = "Skip"

                        draft = row.get("draft") or {}
                        row_copy = {k: _sanitize_csv_cell(v) for k, v in row.items()}
                        row_copy["score_100"] = score_100
                        row_copy["queue_category"] = cat
                        row_copy["india_eligibility"] = _sanitize_csv_cell(
                            draft.get("india_eligibility") or "Verified India-Friendly"
                        )
                        row_copy["best_project"] = _sanitize_csv_cell(
                            draft.get("best_project") or "Project Match"
                        )
                        w.writerow({"job_id": _sanitize_csv_cell(jid), **row_copy})
                _atomic_replace(tmp_csv, target_path)
            finally:
                if tmp_csv.exists():
                    try:
                        tmp_csv.unlink()
                    except OSError as _exc:
                        logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)
            return target_path

    def prune_old_jobs(self) -> None:
        """Keep database footprint small by purging stale jobs under configurable limits."""
        is_prod = (
            os.environ.get("VERCEL") == "1"
            or os.environ.get("FLASK_ENV") == "production"
            or os.environ.get("CI") == "true"
        )
        has_env_limit = "MAX_TRACKED_JOBS_COUNT" in os.environ

        if not is_prod and not has_env_limit:
            return

        try:
            max_count = int(os.environ.get("MAX_TRACKED_JOBS_COUNT") or 300)
        except (TypeError, ValueError):
            max_count = 300

        if len(self.data) <= max_count:
            return

        keep_stages = {"applied", "interviewing", "offer", "rejected"}
        # Sort so oldest unapplied jobs come first for eviction
        sorted_jobs = sorted(
            self.data.items(),
            key=lambda x: (
                bool(x[1].get("applied")),
                x[1].get("application_stage", "") in keep_stages,
                x[1].get("first_seen") or x[1].get("created_at") or "",
            ),
        )

        excess_count = len(self.data) - max_count
        purged = 0
        for jid, job in sorted_jobs:
            if excess_count <= 0:
                break

            is_applied = bool(job.get("applied"))
            stage = job.get("application_stage")
            if is_applied or stage in keep_stages:
                continue

            self._archive_job_id(jid)
            del self.data[jid]
            excess_count -= 1
            purged += 1

            if self.user_email and self.memory.is_configured:
                try:
                    del_kwargs: dict[str, Any] = {"token": self.token}
                    if self.use_service_key:
                        del_kwargs["use_service_key"] = True
                    self.memory.delete_user_job(self.user_email, jid, **del_kwargs)
                except Exception as _exc:
                    logger.debug("Ignored %s: %s", type(_exc).__name__, _exc)

        if purged > 0:
            logger.info(
                "  [prune] purged %d stale jobs (archived into %d-entry FIFO dedupe window, UI capped at %d).",
                purged,
                len(self._seen_archive_digests),
                max_count,
            )

    def save(self, auto_export: bool = True) -> None:
        self.prune_old_jobs()
        self._persist_seen_archive()
        _atomic_write_text(self.path, json.dumps(self.data, indent=2, ensure_ascii=False))
        if auto_export:
            try:
                self.export_csv()
            except Exception as e:
                logger.warning("Store auto-export CSV warning: %s", e)


def init(
    path: str | Path = "seen.json",
    user_email: Optional[str] = None,
    token: Optional[str] = None,
    use_service_key: bool = False,
    seen_archive: Optional[str] = None,
) -> Store:
    return Store(
        path,
        user_email=user_email,
        token=token,
        use_service_key=use_service_key,
        seen_archive=seen_archive,
    )


def unseen(store: Store, jobs: list[Job]) -> list[Job]:
    return store.unseen(jobs)


def record(store: Store, jobs: list[Job], emailed: bool = True) -> bool:
    return store.record(jobs, emailed=emailed)


def mark_applied(store: Store, job_id: str) -> bool:
    return store.mark_applied(job_id)


def unmark_applied(store: Store, job_id: str) -> bool:
    return store.unmark_applied(job_id)


def delete_job(store: Store, job_id: str) -> bool:
    return store.delete_job(job_id)


def add_job(store: Store, **kwargs) -> str | None:
    return store.add_job(**kwargs)


def export_csv(store: Store, path: str | Path = "out/tracker.csv") -> Path:
    return store.export_csv(path)
