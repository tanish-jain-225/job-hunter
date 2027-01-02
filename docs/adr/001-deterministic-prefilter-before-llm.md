# ADR 001: Deterministic Eligibility Filtering Before LLM Screening

- **Status:** Accepted
- **Date:** 2026-12

## Context

Crawling 111 public ATS boards returns ~13,500–14,500 raw postings per run. Sending every posting through an LLM would exceed free-tier quotas, increase latency by an order of magnitude, and waste tokens on roles failing basic title, location, employment-type, or freshness constraints.

## Decision

Run deterministic Python rules (`jobhunt/prefilter.py`: include/exclude titles, normalized locations, remote/hybrid/job-type detection, `max_age_days` freshness gate) and deduplication (`Store` + `seen_archive`) **before** any LLM call. Pre-rank surviving unseen postings and send only a bounded batch (`max_jobs_to_screen`, default `10`) to the configured LLM.

## Consequences

- Substantially lower API token consumption and predictable daily runtime.
- Rules can cause false negatives if overly strict; ongoing recall auditing and user relevance feedback (`user_job_feedback`) address this without blocking initial usefulness.
