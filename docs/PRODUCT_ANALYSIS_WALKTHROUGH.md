# Job Hunter — Technical Architecture, Ground-Truth Audit & Market Positioning

> **Status:** Open-Source Public Beta (`v1.2.5`) | **Architecture:** Single-Pass Multi-Tenant ATS Intelligence Engine  
> **Codebase Snapshot:** Evaluated directly against the active repository (`jobhunt/`, `tests/`, `templates/`, `static/`, `companies.yaml`, `.github/workflows/daily.yml`)

---

## Executive Summary & Measured Codebase Metrics

An audit conducted directly against the repository files yields the following verified measurements:

* **Core Python Package (`jobhunt/`)**: **43** Python source files totaling **13,767 LOC**
* **Automated Test Suite (`tests/`)**: **39** test files totaling **15,448 LOC** — **663 tests** (**656** unit/integration + **7** Playwright headless Chromium E2E), **0 skipped**, **~92%** statement coverage (`>=90%` gate enforced via `--cov-fail-under=90`)
* **Linting & Static Typing**: **0 Ruff violations**, **0 Mypy errors** across all **43** source files in `jobhunt/`
* **Web Frontend (`templates/` & `static/`)**: **9** HTML templates (**1,081 LOC**) + **10,535 LOC** of vanilla JavaScript (`static/js/app.js`) and CSS (`static/css/style.css`)
* **Curated Seed Companies (`companies.yaml`)**: **111** target boards across 4 active seed feeds (**Ashby: 49**, **Greenhouse: 40**, **Lever: 15**, **SmartRecruiters: 7**)
* **Registered ATS Engines (`jobhunt/parsers/`)**: **9** parsers (**Greenhouse**, **Lever**, **Ashby**, **Workable**, **SmartRecruiters**, **BambooHR**, **Recruitee**, **Breezy HR**, **Pinpoint**) plus custom URL auto-detection (`detector.py`)

### Subsystem Breakdown

| Directory / Module | Purpose & Architectural Role | Measured Size |
|---|---|---|
| **`jobhunt/`** | Core CLI, 9 ATS parsers, regex prefilter, LLM screening/drafting, resume intelligence, Supabase PostgREST client, SMTP mailer, and Flask Blueprints | **43 files / 13,767 LOC** |
| **`tests/`** | Fixture-mocked unit/integration tests, schema alignment checks, security header tests, scaling tests, and Playwright E2E browser checks | **39 files / 15,448 LOC** |
| **`templates/`** | Jinja2 base entry shell and modular UI partials (`landing`, `dashboard`, `navbar`, `profile_settings`, `kit_inspect`, `add_job`, `add_company`) | **9 files / 1,081 LOC** |
| **`static/`** | Vanilla JS state sync (`60s` idle-aware heartbeat, `5s` cloud poller), client pagination, and responsive stylesheet | **10,535 LOC** |
| **`companies.yaml`** | Curated target career portals verified for public API access | **111 company boards** |
| **`supabase/`** | PostgreSQL schema (`user_profiles`, `user_tracked_jobs`, `user_pipeline_runs`), indexes, triggers, RLS policies, and teardown SQL | **2 SQL manifests** |

---

## 1. End-to-End Architecture & Data Flow

```mermaid
flowchart TD
    subgraph S1["1. Shared Sourcing (Single Crawl)"]
        ATS["111 Curated ATS Boards\n(+ per-user custom boards)"]
        PARSERS["9 Modular Parsers\n(Greenhouse, Lever, Ashby, Workable,\nSmartRecruiters, BambooHR, Recruitee, Breezy, Pinpoint)"]
        ATS --> PARSERS
    end

    subgraph S2["2. Zero-Token Deterministic Prefilter (Per User)"]
        PRE["prefilter.py\n- User profile targets & exclusions (or config.yaml fallback)\n- Preferred locations, allow_remote & job_types\n- 20-day max_age_days freshness gate"]
    end

    subgraph S3["3. LLM Fit Screening & Top-1 Kit Drafting"]
        COMPACT["Compact Profile Sanitizer\n(strips history, secrets, raw resume blobs)"]
        ROTATE["Gemini 3.5 Flash Default\n(multi-key CSV, BYOK isolation,\nAIMD 5.0s -> 0.05s, fallback cascades)"]
        SPLIT["Split Micro-Batch Retry + err_state\n(offline keyword fallback if exhausted)"]
        COMPACT --> ROTATE --> SPLIT
    end

    subgraph S4["4. Persistence & Multi-Channel Delivery"]
        PG["Supabase PostgreSQL (RLS)\n300-row unapplied cap +\n2,000-hash SHA-1 seen_archive"]
        LOCAL["Local Mode (Store)\nseen.json + tracker.csv"]
        UI["Flask / Vercel Dashboard\n+ 60s Heartbeat / 5s Poller"]
        MAIL["SMTPSession Daily Briefing\n(RFC headers + quota breaker)"]
    end

    S1 --> S2 --> S3 --> S4
```

### Core Engineering Design Choices

1. **Human-in-the-Loop Policy ("The Golden Rule")**: Job Hunter scouts, filters, scores, and drafts application kits, then links candidates directly to official ATS pages. It never submits forms autonomously, avoiding platform automation bans and unverified submissions.
2. **Single-Pass Shared Fetch (`jobhunt/multi.py`, `jobhunt/fetch.py`)**: All **111** curated ATS boards are crawled once per batch run with base-pool caching (`custom_companies` prioritized cleanly under Vercel's 10-board preview cap), rather than re-scraping per user.
3. **Deterministic Prefilter Before Any LLM Call (`jobhunt/prefilter.py`)**: Title include/exclude rules, location normalization, employment-type filters, and `max_age_days: 20` run in microseconds at `$0` token cost before batching Top 10 roles (`screen_batch_size: 10`, `max_jobs_to_screen: 10`).
4. **Universal Multi-Domain Resume Intelligence (`jobhunt/llm_utils.py`)**: Combines LLM extraction (`8.5s` responsive upload cap on Vercel / `35.0s` standard in `/api/resume/upload`) with a deterministic local fallback supporting:
   - Timeline interval math (`calculate_timeline_yoe`) merging overlapping roles dynamically against the current year and excluding student internships;
   - Canonical skill normalization (`normalize_technical_skills`) across engineering, product, design, data, marketing, sales, finance, HR, operations, and legal domains;
   - International & Indian phone parsing, `₹ LPA` compensation regexes, notice-period detection, and Indian corridor mapping.
5. **Bounded Database Footprint (`jobhunt/store.py`, `jobhunt/memory.py`)**: Caps unapplied tracked rows at `300` per user (`MAX_TRACKED_JOBS_COUNT`), keeps `applied` / `interviewing` / `offer` / `rejected` records intact, compacts evicted `job_id`s into a `2,000`-entry FIFO `seen_archive` inside `profile_json`, paginates PostgREST beyond `1,000` rows, and prunes run logs older than `30` days.

---

## 2. Market Context & External Benchmarks (Research-Backed)

All external statistics below cite published third-party industry reports rather than internal projections:

### A. Indian Engineering Talent & Corporate Hiring Footprint
* **Employability Baseline — India Skills Report (ISR) 2026 (Wheebox, 13th Edition)**: Reports **70.15%** engineering employability (**Computer Science: 80%**, **Information Technology: 78%**), compared with **56.35%** across overall Indian graduates.
* **GCC Ecosystem — Zinnov-NASSCOM GCC Report (Early 2026)**: Tracks **2,117 Global Capability Centers** operating **3,728 units** across India (~2.36M workforce). Many product engineering centers and global startups hire directly via Greenhouse, Lever, Ashby, and SmartRecruiters portals integrated into Job Hunter.

### B. ATS Filtering vs. Employee Referrals
* **ATS Misconceptions vs. Queue Triage**: Independent HR and recruiting studies show **~92% of ATS platforms do not auto-reject resumes due to formatting alone**; automated rejections typically occur only on explicit recruiter-configured knockout questions. However, large inbound applicant pools on generic job boards create severe manual triage bottlenecks where timely, well-aligned applications stand out.
* **Referral Conversion — Jobvite & Greenhouse Hiring Benchmarks**: Multi-year recruiting datasets indicate that employee referrals typically represent roughly **~7% of total applicants** yet account for **~30%–40% of hires** (~5x higher hiring likelihood than general inbound applicants). Job Hunter's `<60`-word LinkedIn referral draft directly targets this channel.

---

## 3. Comparison with Existing Job Search Products (2026 Pricing)

| Feature / Dimension | Teal (`tealhq.com`) | Huntr (`huntr.co`) | LazyApply (`lazyapply.com`) | Jobscan (`jobscan.co`) | **Job Hunter (`job-hunter`)** |
|---|---|---|---|---|---|
| **Deployment Model** | Hosted SaaS | Hosted SaaS | Hosted Chrome Extension | Hosted SaaS | **Self-Hosted Open Source (OSS)** |
| **Verified Pricing** | Free tier; Teal+: **$29/mo** ($79/qtr, $179/yr) | Free (up to 100 jobs); Pro: **$40/mo** ($90/qtr, $160/6mo) | **$99/yr** Basic, **$149/yr** Premium, **$999/yr** Ultimate | ~$49.95/mo ($89.95/qtr) | **$0 software cost** (user brings free/paid API & SMTP keys) |
| **Discovery Source** | Chrome bookmarking + job search tools | Chrome extension job saving | Aggregator form automation | Manual JD copy-paste | **Direct Public ATS APIs** (111 seeded boards across 9 parsers) |
| **Application Submission** | Human submits | Human submits | Automated bot apply (platform ban risk) | Human submits | **Human submits** ("The Golden Rule") |
| **Tenant Privacy** | Vendor-hosted cloud | Vendor-hosted cloud | Third-party automation service | Vendor-hosted cloud | **Self-owned**: Local JSON/CSV or private Supabase PostgreSQL (RLS) |

---

## 4. Real Infrastructure Constraints & Honest Bottlenecks

Operating on free tiers requires understanding exact upstream platform constraints rather than assuming unlimited free capacity:

| Component | Real Platform Limits | How Job Hunter Handles It | Remaining Hard Constraint |
|---|---|---|---|
| **Google Gemini API** | AI Studio free RPM/TPM/RPD limits vary dynamically by project (`aistudio.google.com/usage?tab=rate-limit`). Free tier data may be used by Google unless billing is active. | Multi-key CSV rotation (`GEMINI_API_KEY=k1,k2`), per-user BYOK isolation, AIMD `5.0s -> 0.05s` pacing, fallback model cascade, and keyword fallback | Single free project key throttles under heavy concurrent multi-user load; add distinct GCP project keys, BYOK, or Tier 1 billing. |
| **Gmail SMTP** | Free `@gmail.com` accounts cap at **500 messages/recipients per rolling 24 hours** (100/message); established Google Workspace scales to **2,000/day**. | Persistent `SMTPSession` connection reuse + upstream quota breaker (`550 5.4.5` / `421 4.7.0`); dashboard digests always save cleanly | Personal Gmail cannot sustain >500 daily recipients; switch env vars (`SMTP_*`) to Workspace, Amazon SES, or Resend when scaling. |
| **Supabase Free** | **500 MB** Postgres database; projects **pause after 7 consecutive days of zero DB activity**; PostgREST caps responses at `1,000` rows by default. | Daily `.github/workflows/daily.yml` DB activity prevents 7-day pauses; `memory.py` paginates `limit=1000` + `300`-row unapplied sliding window + `seen_archive` | Free 500 MB DB comfortably holds hundreds of users (~450–620 KB/user), after which Supabase Pro (`$25/mo`) is required. |
| **GitHub Actions** | Standard Linux runners are **unlimited on public repos** (**2,000 mins/mo** on free private repos). Scheduled `cron` runs are best-effort; inactive public repos disable scheduled workflows after 60 days. | Runs at off-peak `:23` (`11:23 UTC` / `04:53 PM IST`, inside the low-congestion `11:00–14:00 UTC` valley past Midnight PT resets), caches `pip`, polls `per_page=10`, tracks active cloud runs up to `900s` | Exact-minute cron SLAs require an external scheduler or dedicated worker queue. |
| **Vercel Serverless** | Hobby plan allows Fluid Compute `maxDuration` up to **`300s`** (Pro: `800s`). Ephemeral filesystem across requests. | Flask gateway offloads heavy crawls to GitHub Actions; `/api/resume/upload` uses `8.5s` timeout on Vercel (`35.0s` standard) for crisp UI responsiveness | Long-running multi-user scrapes should never run inside serverless HTTP requests. |

---

## 5. Known Hardening & Commercial Roadmap

As documented in [LAUNCH_READINESS.md](LAUNCH_READINESS.md) and [SECURITY.md](../SECURITY.md), Job Hunter is currently scoped as a **public beta / self-hosted system**. Before operating as a high-trust multi-tenant commercial SaaS, four explicit engineering milestones remain:

1. **Immutable User ID Tenancy**: Migrate Supabase RLS keys and cache paths from normalized email strings to immutable `auth.users.id` UUIDs.
2. **External Transactional Email**: Replace personal Gmail SMTP credentials with domain-authenticated Amazon SES / Resend / Postmark (`SPF`, `DKIM`, `DMARC`).
3. **Billing & Entitlements**: Add Stripe / Razorpay / LemonSqueezy webhook integration to manage paid LLM/digest tiers.
4. **Dedicated Worker Queue**: Replace GitHub Actions on-demand `workflow_dispatch` with a dedicated Celery/Redis or SQS worker queue when sub-10-second on-demand SLA is needed.

---

## 6. Verification Command (Single Unified Gate)

Every quality, type, functional, coverage, and headless browser E2E check runs together in one command:

```bash
python run_tests.py --cov-fail-under=90
```

This single command executes:
1. **Ruff** (`ruff check .`) — 0 violations
2. **Mypy** (`mypy jobhunt`) — 0 errors across 43 source files
3. **Pytest + Playwright Chromium E2E** — 663 tests (656 unit/integration + 7 browser E2E), 0 skipped
4. **Statement Coverage** — enforced `>= 90%` (`~92%` achieved across `jobhunt/`)
