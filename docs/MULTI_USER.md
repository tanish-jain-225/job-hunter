<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="100" height="100">
</p>

# Multi-User Architecture and Operating Model

Job Hunter supports multi-user batch processing on a free-tier stack for development and monitored beta use. Capacity and cost depend on current provider limits and measured workload:

---

## System Architecture

```text
                               ┌────────────────────────────────┐
                               │  GitHub Actions / Local Cron   │
                               │  (Scheduled Daily at 01:47 PM IST)│
                               └───────────────┬────────────────┘
                                               │
                                               ▼
                              ┌──────────────────────────────────┐
                              │     Global Single-Pass Crawl     │
                              │ 9 ATS Engines -> In-Memory Pool │
                              └────────────────┬─────────────────┘
                                               │
               ┌───────────────────────────────┴───────────────────────────────┐
               ▼                               ▼                               ▼
    ┌────────────────────┐          ┌────────────────────┐          ┌────────────────────┐
    │  Candidate Alpha   │          │   Candidate Beta   │          │   Candidate Gamma  │
    ├────────────────────┤          ├────────────────────┤          ├────────────────────┤
    │  • User Filters    │          │  • User Filters    │          │  • User Filters    │
    │  • Private Store   │          │  • Private Store   │          │  • Private Store   │
    │  • Gemini Screen   │          │  • Gemini Screen   │          │  • Gemini Screen   │
    │  • Gemini Draft    │          │  • Gemini Draft    │          │  • Gemini Draft    │
    │  • Supabase Sync   │          │  • Supabase Sync   │          │  • Supabase Sync   │
    │  • HTML Digest     │          │  • HTML Digest     │          │  • HTML Digest     │
    └────────────────────┘          └────────────────────┘          └────────────────────┘
```

---

## How Single-Pass Batch Processing Works

When running in multi-user mode (`python -m jobhunt multi-run`):

1. **Shared Board Fetching (`fetch_all`)**:
   - The engine aggregates both baseline company boards (`companies.yaml`) and all custom company boards added by registered candidates via the "+ Add Board" feature.
   - It crawls all target ATS boards across Greenhouse, Lever, Ashby, Workable, SmartRecruiters, BambooHR, Recruitee, Breezy HR, and Pinpoint **exactly once**.
   - Postings are cached in a thread-safe in-memory cache with an 1800-second TTL.
   - This eliminates rate limits and redundant network I/O regardless of whether there are 5 or 500 users.

2. **Isolated Candidate Evaluation**:
   - For each active profile stored in Supabase PostgreSQL:
  - The authenticated candidate profile is the source of truth for preferences, resume context, scoring, drafting, notifications, and custom boards; a different user's local profile is never used.
     - Deterministic title/location pre-filtering narrows down candidate jobs.
     - Deduplication checks the user's private `user_tracked_jobs` table to prevent re-evaluating previously scored jobs.
     - Surviving new jobs are screened and application kits drafted.
   - **Shared Provider Configuration & Thread Safety**: Pipeline provider credentials default to deployment environment variables. When candidate-specific API keys are supplied (e.g. BYOK), they propagate thread-safely through function arguments without mutating global process environment variables (`os.environ["GEMINI_API_KEY"]`), preventing cross-tenant key leakage during concurrent worker tasks. Candidate profiles never persist or return provider API keys, so tenant profile data remains safe to expose through the authenticated application API.
     - Results are synchronized to their private Supabase partition.
     - A personalized HTML briefing is dispatched if email notifications are enabled.

---

## Zero-Cost Infrastructure Breakdown & Free Capacity

| Service | Tier Limits / Quotas | Per-User Consumption | Bottleneck & Notes | Role in Job Hunter |
| :--- | :--- | :--- | :---: | :--- |
| **Google Gemini AI** | Dynamic per-project AI Studio limits | ~1–2 calls/user/day (single batch + top-1 draft) | Scales via multi-key CSV rotation & BYOK | AIMD adaptive per-key pacing (`5.0s -> 0.05s`) + keyword fallback circuit breaker |
| **Gmail SMTP** | **500 emails / rolling 24h** (free `@gmail.com`; **2,000/day** Workspace; Bulk SES/Resend) | 1.0 email/day | **500 Free / 2,000 Workspace** | Daily briefing via persistent `SMTPSession` (`MAX_DAILY_SEND=50000` default + quota circuit breaker) |
| **Supabase PostgreSQL** | 500 MB DB, 50,000 MAU (pauses after **7 days** of zero DB activity) | ~450–600 KB (300-row unapplied cap + `seen_archive`) | ~100–300+ Users on Free 500 MB DB | Tenant-isolated paginated reads (>1,000 rows), & 30-day log pruning (`prune_pipeline_runs`) |
| **GitHub Actions** | Unlimited (Public) / 2,000 mins/mo (Private Free) | Shared crawl (~3–6 min/day base + per-user batch) | Public unlimited; cron is best-effort | Automated daily radar (`08:17 UTC`, `360m` ceiling + `JOBHUNT_ATS_DISK_CACHE`) |
| **Vercel** | Hobby (100 GB bandwidth, Fluid Compute up to `300s` `maxDuration`) | Lightweight API gateway (`45s` TTL cache, `60s` heartbeat) | High request headroom for API routes | Web Dashboard hosting and REST API |
| **9 ATS Board Crawlers** | Public JSON APIs (111 curated boards) | 0 extra per user (single shared pass) | Independent of user count | Scouts Greenhouse, Lever, Ashby, Workable, SmartRecruiters, etc. |

> **Bottom Line:** Designed to stay within `$0` free-tier limits for roughly **100–300+ active users** depending on each project's Gemini quota and Gmail's **500 emails/rolling 24h** personal limit—scaling to paid Workspace/SES email relays and Tier 1 AI billing with **0 code changes required**.

---

## Running Multi-User Batch Pipeline

### Via Command Line:
```bash
# Dry run with mock data
python -m jobhunt multi-run --mock --scorer keyword

# Live run across all active users
python -m jobhunt multi-run --send

# Targeted run for a single authenticated user
python -m jobhunt multi-run --user-email candidate@example.com --send
```

### Via GitHub Actions:
- Trigger manually from the **Actions** tab by choosing `multi` mode.
- Automated daily schedule runs every day at 08:17 UTC (01:47 PM IST).

The current Supabase schema isolates user rows by normalized email claims. The
scheduled worker uses the service-role key to enumerate eligible profiles and
therefore has administrative access; this is not a claim that administrators
are technically unable to read tenant data. Migration to immutable Supabase
user IDs is documented in `LAUNCH_READINESS.md`.

---

## Related Documentation

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — System architecture, module breakdown, and data pipelines.
- **[SETUP.md](SETUP.md)** — Beginner installation and local quickstart guide.
- **[GUIDE.md](GUIDE.md)** — Personal utility & cloud automation workflows.
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Free-tier cloud production deployment guide.
- **[DASHBOARD.md](DASHBOARD.md)** — Web dashboard and REST API reference.
- **[ENGINE.md](ENGINE.md)** — Scoring and matching engine specifications.
- **[TROUBLESHOOTING.md](TROUBLESHOOTING.md)** — Setup troubleshooting and FAQs.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — Developer instructions and test suite.
- **[README.md](../README.md)** — Project homepage.

