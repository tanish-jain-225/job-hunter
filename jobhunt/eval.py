"""Precision/recall & false-exclusion evaluation harness for Job Hunter filtering."""

from __future__ import annotations

import csv
import random
from pathlib import Path
from typing import Any

CSV_COLUMNS = (
    "job_id",
    "company",
    "title",
    "location",
    "url",
    "prefilter_kept",
    "llm_score",
    "human_label",
    "link_open",
    "notes",
)


def _to_bool(value: Any) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "y", "kept", "relevant", "open")


def _to_opt_bool(value: Any) -> bool | None:
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if raw in ("1", "true", "yes", "y", "relevant", "good", "open"):
        return True
    if raw in ("0", "false", "no", "n", "irrelevant", "bad", "closed"):
        return False
    return None


def _to_opt_float(value: Any) -> float | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def export_sample(
    records: list[dict[str, Any]],
    output_path: str | Path,
    *,
    kept_sample: int = 50,
    excluded_sample: int = 50,
    seed: int = 42,
) -> Path:
    """Export a stratified CSV sample of kept and excluded postings for human labeling."""
    rng = random.Random(seed)
    kept = [r for r in records if _to_bool(r.get("prefilter_kept", True))]
    excluded = [r for r in records if not _to_bool(r.get("prefilter_kept", True))]

    rng.shuffle(kept)
    rng.shuffle(excluded)
    selected = kept[:kept_sample] + excluded[:excluded_sample]

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(CSV_COLUMNS))
        writer.writeheader()
        for item in selected:
            writer.writerow(
                {
                    "job_id": item.get("job_id") or item.get("id") or "",
                    "company": item.get("company") or "",
                    "title": item.get("title") or "",
                    "location": item.get("location") or "",
                    "url": item.get("url") or "",
                    "prefilter_kept": "1" if _to_bool(item.get("prefilter_kept", True)) else "0",
                    "llm_score": item.get("llm_score", item.get("score", "")),
                    "human_label": item.get("human_label", ""),
                    "link_open": item.get("link_open", ""),
                    "notes": item.get("notes", ""),
                }
            )
    return out


def score_labeled_csv(csv_path: str | Path, *, threshold: float = 7.0) -> dict[str, Any]:
    """Compute prefilter precision, recall, false-exclusion rate, link health, and threshold sweep."""
    path = Path(csv_path)
    rows: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    tp = fp = fn = tn = 0
    labeled_count = 0
    link_checked = 0
    link_open = 0
    scored_rows: list[tuple[float, bool]] = []

    for row in rows:
        label = _to_opt_bool(row.get("human_label"))
        kept = _to_bool(row.get("prefilter_kept"))
        is_open = _to_opt_bool(row.get("link_open"))
        score = _to_opt_float(row.get("llm_score"))

        if is_open is not None:
            link_checked += 1
            if is_open:
                link_open += 1

        if label is None:
            continue
        labeled_count += 1
        if kept and label:
            tp += 1
        elif kept and not label:
            fp += 1
        elif not kept and label:
            fn += 1
        else:
            tn += 1

        if score is not None:
            scored_rows.append((score, label))

    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else 0.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) > 0 else 0.0
    false_exclusion_rate = round(fn / (fn + tn), 4) if (fn + tn) > 0 else 0.0
    open_link_rate = round(link_open / link_checked, 4) if link_checked > 0 else None

    sweep: list[dict[str, Any]] = []
    for t_step in (5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.5):
        s_tp = sum(1 for s, lbl in scored_rows if s >= t_step and lbl)
        s_fp = sum(1 for s, lbl in scored_rows if s >= t_step and not lbl)
        s_fn = sum(1 for s, lbl in scored_rows if s < t_step and lbl)
        s_prec = round(s_tp / (s_tp + s_fp), 4) if (s_tp + s_fp) > 0 else 0.0
        s_rec = round(s_tp / (s_tp + s_fn), 4) if (s_tp + s_fn) > 0 else 0.0
        sweep.append(
            {
                "threshold": t_step,
                "precision": s_prec,
                "recall": s_rec,
                "selected": s_tp + s_fp,
            }
        )

    return {
        "total_rows": len(rows),
        "labeled_rows": labeled_count,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": precision,
        "recall": recall,
        "false_exclusion_rate": false_exclusion_rate,
        "open_link_rate": open_link_rate,
        "default_threshold": threshold,
        "threshold_sweep": sweep,
    }


__all__ = ["CSV_COLUMNS", "export_sample", "score_labeled_csv"]
