<p align="center">
  <a href="https://job-hunter-web-board.vercel.app">
    <img src="assets/logo.png" alt="Job Hunter Official Brand Logo" width="120" height="120" style="border-radius: 24px; box-shadow: 0 4px 20px rgba(0,0,0,0.12);">
  </a>
</p>

<h1 align="center">🎯 Job Hunter</h1>

<p align="center">
  <strong>Autonomous AI Career Intelligence Engine &amp; Real-Time Job Discovery Platform</strong><br>
  <em>Continuous multi-ATS radar scouting, deterministic $0 prefiltering, Google Gemini 3.5 Flash candidate fit scoring, tailored application kit drafting, and daily executive briefings.</em>
</p>

<p align="center">
  <a href="https://github.com/tanish-jain-225/job-hunter/releases/tag/v3.0.0"><img src="https://img.shields.io/badge/Release-v3.0.0-0ea5e9?style=for-the-badge&logo=github&logoColor=white" alt="Version 3.0.0"></a>
  <a href="https://job-hunter-web-board.vercel.app"><img src="https://img.shields.io/badge/Live%20Demo-Web%20Dashboard-4f46e5?style=for-the-badge&logo=vercel&logoColor=white" alt="Live Demo"></a>
  <a href="https://drive.google.com/drive/folders/1pjMiAC50bOwl2wK38FE2KnasYHdEzKkb?usp=sharing"><img src="https://img.shields.io/badge/Walkthrough-Product%20Video-059669?style=for-the-badge&logo=googledrive&logoColor=white" alt="Product Walkthrough"></a>
  <a href="https://github.com/tanish-jain-225/job-hunter/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/tanish-jain-225/job-hunter/ci.yml?branch=main&style=for-the-badge&label=CI&color=success" alt="CI Status"></a>
  <a href="tests/"><img src="https://img.shields.io/badge/tests-705%20passed-success?style=for-the-badge&logo=pytest&logoColor=white" alt="Tests"></a>
  <a href="tests/"><img src="https://img.shields.io/badge/coverage-90.5%25-brightgreen?style=for-the-badge&logo=pytest&logoColor=white" alt="Coverage"></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python Version"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg?style=for-the-badge" alt="License: MIT"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/badge/code%20style-ruff-black?style=for-the-badge&logo=ruff" alt="Code Style: Ruff"></a>
  <a href="https://mypy-lang.org"><img src="https://img.shields.io/badge/type%20checked-mypy-blue?style=for-the-badge" alt="Type Checked: Mypy"></a>
</p>

<p align="center">
  <a href="https://job-hunter-web-board.vercel.app"><strong>Explore Web Board &raquo;</strong></a> &bull;
  <a href="https://drive.google.com/drive/folders/1pjMiAC50bOwl2wK38FE2KnasYHdEzKkb?usp=sharing"><strong>Product Walkthrough</strong></a> &bull;
  <a href="RELEASE_NOTES.md"><strong>Release Notes (v3.0.0)</strong></a> &bull;
  <a href="docs/ZERO_COST_ENV_SETUP.md"><strong>Zero-Cost Setup</strong></a> &bull;
  <a href="CHANGELOG.md"><strong>Changelog</strong></a> &bull;
  <a href="docs/PRODUCT_ANALYSIS_WALKTHROUGH.md"><strong>Architecture &amp; Benchmarks</strong></a> &bull;
  <a href="docs/GUIDE.md">Candidate Playbook</a> &bull;
  <a href="docs/SETUP.md">Setup Guide</a> &bull;
  <a href="docs/ARCHITECTURE.md">System Architecture</a> &bull;
  <a href="docs/API.md">REST API</a> &bull;
  <a href="docs/DEPLOYMENT.md">Cloud Deployment</a> &bull;
  <a href="docs/METRICS.md">Scaling &amp; Metrics</a>
</p>

---

### 🎨 Brand Identity & Logo Concept

> **The Job Hunter Reticle (🎯)**: The official brand mark portrays an autonomous targeting reticle and precision radar scanner. Rather than passively waiting for third-party recruiters to repost jobs, the reticle symbolizes **direct, active discovery**—probing company ATS backends in parallel, cutting through aggregate noise, and scoring candidate-role fit with structured LLM evaluation.

---

## ⚡ The 5-Stage Autonomous Execution Funnel

Job Hunter replaces hours of manual searching with an automated 5-stage pipeline:

```mermaid
flowchart TD
    subgraph S1["📡 STAGE 1: AUTONOMOUS SOURCING (111 Curated Tech Boards)"]
        ATS1["🌐 Greenhouse Boards<br><i>Stripe, Figma, Databricks</i>"]
        ATS2["🌿 Lever Portals<br><i>Meesho, Netflix, Spotify</i>"]
        ATS3["⚡ Ashby Portals<br><i>OpenAI, Linear, Retool</i>"]
        ATS4["💼 Workable & SmartRecruiters<br><i>Vector, Visa, Siemens</i>"]
        ATS5["🎋 BambooHR, Recruitee, Breezy, Pinpoint<br><i>Acme, Bunq, Postman, Razorpay</i>"]
    end

    subgraph S2["⚡ STAGE 2: DETERMINISTIC $0 PREFILTER (prefilter.py)"]
        F1["🔍 Regex Title Matching<br>(Target Roles & Keywords)"]
        F2["🚫 Exclusion Filter<br>(Role & Seniority Rules)"]
        F3["📍 Location & Remote Normalizer<br>(India-Based, Remote, Global)"]
        F4["⏱️ 20-Day Freshness Gate<br>(Drops Stale Postings)"]
        DROP["🗑️ Drops Out-of-Scope Noise<br><b>$0 Token Spend</b>"]
    end

    subgraph S3["🤖 STAGE 3: AI CANDIDATE FIT SCORING (llm.py)"]
        BATCH["📦 Harmonic Batching<br>10 Postings / Request (Single-Batch)"]
        GEMINI["🔷 Google Gemini 3.5 Flash<br>Dynamic AI Studio Quota • 12 RPM (5.0s Pacing)<br>Multi-Key Circular Rotation"]
        SCORE["🎯 Structured Fit Score<br>0.0 to 10.0 Match Rating"]
    end

    subgraph S4["✍️ STAGE 4: TAILORED APPLICATION KIT (llm.py)"]
        QUAL["⭐ High-Match Filter<br>(Score >= 7.0 • Top-1 Digest Draft)"]
        KIT1["📝 Tailored Cover Note<br>(120-160 Words Direct Pitch)"]
        KIT2["💼 Recruiter Cold Outreach DM<br>(<80 Words Concise Message)"]
        KIT3["🤝 LinkedIn Referral Request<br>(<60 Words Alumni / Peer)"]
        KIT4["🎯 Matching Resume Bullets & Prep Questions<br>(Skill Gaps + Interview Questions)"]
    end

    subgraph S5["📬 STAGE 5: EXECUTIVE DELIVERY & SYNCHRONIZATION"]
        WEB["💻 Interactive Web Board<br>5-Stage Pipeline Tracking • 4-Day Follow-Up Alerts"]
        EMAIL["✉️ Daily Automated Briefing<br>09:55 UTC / 03:25 PM IST Schedule • SMTPSession (Env Cap 50k)"]
        DB[("⚡ Supabase PostgreSQL<br>Row-Level Security (RLS) Multi-Tenant Storage")]
        CSV["📊 Instant CSV Export<br>out/tracker.csv Pipeline Mirror"]
    end

    ATS1 & ATS2 & ATS3 & ATS4 & ATS5 --> S2
    F1 & F2 & F3 & F4 --> DROP
    F1 & F2 & F3 & F4 -->|"Unseen Filtered Opportunities"| BATCH
    BATCH --> GEMINI --> SCORE
    SCORE -->|"Score >= 7.0"| QUAL
    QUAL --> KIT1 & KIT2 & KIT3 & KIT4
    KIT1 & KIT2 & KIT3 & KIT4 --> S5
    SCORE -->|"All Tracked Opportunities"| S5
    S5 --> WEB & EMAIL & DB & CSV
```

---

## The Narrative: Why Job Hunter?

The modern tech job search is high-volume and fragmented across Indian product companies, Global Capability Centers (GCCs), and remote engineering teams:
* **The Employability vs. Opportunity Gap**: According to the **India Skills Report (ISR) 2026 (Wheebox, 13th Edition)**, national engineering employability is **70.15%** (**Computer Science at 80%**, **IT at 78%**; all-graduate employability at **56.35%**), yet graduating engineers face intense inbound competition on aggregator portals.
* **Heavy Inbound Volume & Triage Friction**: Popular listings on public job boards attract hundreds of applicants quickly. While independent recruiting studies show that **~92% of ATS systems do not automatically reject resumes on formatting**, human recruiters still rely on keyword search, knockout questions, and fast manual triage to cut overwhelming applicant queues.
* **The Referral & GCC Hiring Advantage**: Across Indian tech hubs, **Zinnov-NASSCOM (early 2026)** reports **2,117 GCCs operating 3,728 units** (~2.36M professionals) alongside domestic startups—most hiring through direct ATS portals like Greenhouse, Lever, and Ashby. Meanwhile, multi-year **Jobvite / Greenhouse hiring benchmarks** show employee referrals represent roughly **~7% of applicants yet ~30%–40% of hires** (~5x higher likelihood of being hired than cold submissions).
* **Notice Period Constraints**: Indian hiring pipelines routinely screen candidates by availability (**Immediate, 15, 30, 60, or 90 days**), making structured notice-period and CTC metadata critical during outreach.

**Job Hunter (`job-hunter`)** automates discovery, filtering, scoring, and preparation from first principles:

1. **Scouts Public ATS Endpoints Directly**: Discovers open positions directly from public, unauthenticated career board APIs across **111 curated companies** in [`companies.yaml`](companies.yaml) and **9 supported ATS engines** (**Greenhouse**, **Lever**, **Ashby**, **Workable**, **SmartRecruiters**, **BambooHR**, **Recruitee**, **Breezy HR**, and **Pinpoint**)—with custom board auto-detection on top—without brittle HTML scraping.
2. **Eliminates Noise at $0 Token Cost**: Filters out mismatched titles, excluded keywords, wrong regions, and stale postings (`>20` days by default) deterministically using safe regex rules before making any LLM API call.
3. **Evaluates Fit via Google Gemini (`gemini-3.5-flash`)**: Screens unseen roles in bounded batches (**10 jobs/request** by default) to compute candidate fit scores (`0.0` to `10.0`) against your parsed profile, using circular multi-key rotation, adaptive AIMD throttling (`5.0s` baseline pacing accelerating down to `0.05s` on paid tiers), and model fallback cascades (`gemini-flash-latest` &rarr; `gemini-flash-lite-latest`).
4. **Drafts Tailored Application Kits**: Produces tailored cover notes, `<80`-word recruiter DMs, `<60`-word LinkedIn referral requests, matching resume bullets, and interview prep questions for qualifying matches (`>= 7.0` default threshold / `>= 7.5` web profile default), focusing rich drafting on the top qualifying match per run to stay within free quotas.
5. **Models Indian Compensation & Global Remote Workflows**: Tracks notice periods (**Immediate, 15, 30, 60, or 90 days**) alongside **₹ LPA** compensation expectations and **India-Based** / **Remote-Friendly** / **Global** preferences.
6. **Organizes Everything on a Flask Web Dashboard**: Single-page application with 5-stage pipeline tracking (_To Apply_, _Applied_, _Interviewing_, _Offer_, _Rejected_), live search, ATS board filtering, notes, custom board addition, and 4-day follow-up nudges.
7. **Delivers HTML Briefings**: Sends responsive HTML digests via persistent `SMTPSession` connection reuse with auto-reconnect, an env-configurable `MAX_DAILY_SEND` (`50000` default so paid SMTP relays need no code change), and an upstream SMTP quota circuit breaker (saves digests in the dashboard even if personal email caps out).
8. **Runs on Free-Tier Cloud Quotas & Scales With Your Keys**: Designed for `$0` self-hosting on free tiers—**Vercel Hobby** (serverless web UI), **Supabase Free** (`500 MB` PostgreSQL + Auth + RLS, `300`-row unapplied sliding cap + `2,000`-entry FIFO `seen_archive`), **GitHub Actions** (daily `09:55 UTC` batch run; unlimited minutes on public repos / `2,000 mins/mo` on private repos), and your **Gemini / Groq / Claude** keys. Note real external platform limits: personal free `@gmail.com` SMTP caps at **500 emails/rolling 24h** (established Google Workspace allows up to **2,000/day**), and AI Studio project RPM/RPD limits depend on each Google project's active tier.

> [!IMPORTANT]
> **The Golden Rule of Job Hunter**: _The Hunter never fires without manual authorization._ **Job Hunter** never automatically submits applications. It scouts, filters, scores, and drafts—leaving final application review and submission strictly under human control.

### Comparison with Job Search Tools (2026 Verified Pricing)

| Dimension | Manual Trackers (`Teal+`, `Huntr Pro`) | Auto-Apply Extensions (`LazyApply`, `LoopCV`) | **Job Hunter (`job-hunter`)** |
| :--- | :--- | :--- | :--- |
| **Pricing** | Teal+: **$29/mo** ($79/qtr, $179/yr); Huntr Pro: **$40/mo** ($90/qtr, $160/6mo) | LazyApply: **$99–$149/yr** ($999/yr Ultimate); LoopCV: ~$19.99–$59.99/mo | **Self-hosted OSS ($0)** using free-tier quotas + your own API/SMTP keys |
| **Sourcing Method** | Manual Chrome bookmarking only | Portal scraping (LinkedIn/Indeed aggregators) | **Direct Public ATS APIs** (111 curated boards across 9 supported engines) |
| **Ghost Job Protection** | ❌ None (manual user bookmarking) | ❌ None (submits to inactive listings) | **✅ Deterministic 20-Day Gate** (drops stale postings before scoring) |
| **AI Scorer & Engine** | Proprietary prompt wrappers | Template form filling | **Multi-Provider** (`gemini-3.5-flash` default, Groq, Anthropic, Ollama, OpenAI-compat) |
| **Application Kit Output** | Cover letter / resume tailoring | Generic auto-filled forms | **Full Kit**: Cover Note, Recruiter DM, LinkedIn Referral & Bullets |
| **Account Safety** | Safe (manual) | ⚠️ High risk of LinkedIn account restrictions & ATS spam flags | **The Golden Rule**: Scout & Draft; Human Submits |
| **Daily Delivery** | Manual dashboard login | Bulk submission logs | **Automated Daily Digest** (`09:55 UTC / 03:25 PM IST` schedule) |
| **Data Privacy** | Vendor-hosted databases | Third-party automation servers | **Self-Owned**: Local JSON or your Supabase PostgreSQL with RLS |

---

## Table of Contents

- [Brand Identity & Logo Concept](#-brand-identity--logo-concept)
- [The 5-Stage Autonomous Execution Funnel](#-the-5-stage-autonomous-execution-funnel)
- [The Narrative: Why Job Hunter?](#the-narrative-why-job-hunter)
- [Comparison with Job Search Tools](#comparison-with-job-search-tools-2026-verified-pricing)
- [Key Capabilities](#-key-capabilities)
- [System Architecture](#-system-architecture)
- [Quickstart (30-Second Offline Smoke Test)](#quickstart-30-second-offline-smoke-test)
- [Installation &amp; Packaging](#installation--packaging)
- [Step-by-Step Setup Guide](#step-by-step-setup-guide)
  - [1. Target Companies (`companies.yaml`)](#1-target-companies-companiesyaml)
  - [2. Deterministic Filters (`config.yaml`)](#2-deterministic-filters-configyaml)
  - [Harmonic Balance Configuration Matrix](#-the-harmonic-balance-configuration-matrix-multiples-of-5--10)
  - [3. Candidate Profile (`jobhunt profile`)](#3-candidate-profile-jobhunt-profile)
  - [4. Environment Variables (`.env`)](#4-environment-variables-env)
- [AI Engine: Google Gemini 3.5 Flash (Default &amp; Recommended)](#ai-engine-google-gemini-35-flash-default--recommended)
- [Interactive Web Dashboard &amp; UI](#interactive-web-dashboard--ui)
- [Complete CLI Command Reference](#complete-cli-command-reference)
- [Cloud Production Deployment (Vercel + Supabase)](#cloud-production-deployment-vercel--supabase)
- [Automated Scheduled Execution (GitHub Actions)](#automated-scheduled-execution-github-actions)
- [Free-Tier Operational Economics ($0.00 / Month)](#-free-tier-operational-economics-000--month)
- [Architecture &amp; Codebase Layout](#architecture--codebase-layout)
- [ATS Quirks &amp; Edge Case Handling](#ats-quirks--edge-case-handling)
- [Security, Privacy &amp; Compliance](#security-privacy--compliance)
- [Automated Test Suite &amp; Quality Verification](#automated-test-suite--quality-verification)
- [Architecture &amp; Benchmarks](docs/PRODUCT_ANALYSIS_WALKTHROUGH.md)
- [Documentation Index](#documentation-index)
- [Contributing &amp; License](#contributing--license)

---

## 💎 Key Capabilities

| Pillar                    | Feature                         | Technical Specification                                                                                                                  |
| ------------------------- | ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| 🌐 **Sourcing**           | **9 Native ATS Engines**        | Native JSON parsers for Greenhouse, Lever, Ashby, Workable, SmartRecruiters, BambooHR, Recruitee, Breezy HR, and Pinpoint.               |
| ➕ **Ingestion**          | **Dynamic + Add Board**         | URL auto-detection identifies ATS engine and company slug from any public careers link with instant HTTP reachability verification.      |
| ⚡ **Prefilter**          | **$0 Deterministic Regex Gate** | Sub-millisecond deterministic regex filtering for titles, locations, job types, and 20-day listing freshness prior to LLM calls.         |
| 🔷 **AI Intelligence**    | **Google Gemini 3.5 Flash**     | Default intelligence engine (`gemini-3.5-flash`) with AI Studio free-tier quotas, multi-key CSV rotation, and dynamic fallback cascades. |
| 📄 **Resume Studio**      | **Multimodal Parsing**          | In-memory PDF, TXT, and Markdown parsing via Gemini/Claude document blocks with fallback to `pypdf` and heuristic extraction.            |
| 💻 **Interactive Board**  | **Responsive Fluid View**       | High-density card/table list with client-side pagination (10/25/50 per page), instant keyword search, and ATS filter chips.              |
| 🗂️ **Lifecycle**          | **5 Pipeline Stages**           | Manage opportunities across `to_apply`, `applied`, `interviewing`, `offer`, and `rejected` with automatic stage transition tracking.     |
| ⏳ **Follow-Ups**         | **Outreach Generator**          | Generates context-aware follow-up emails and LinkedIn networking DMs with 1-click clipboard copy and 4-day nudge badges.                 |
| ☁️ **Multi-Tenant Cloud** | **Supabase + RLS**              | PostgreSQL Row-Level Security ensures strict candidate tenant isolation; public routes remain separated from protected state.            |
| 🔒 **Offline Local Mode** | **Air-Gapped Operation**        | Operates entirely locally with local JSON (`seen.json`), automatic CSV export (`out/tracker.csv`), and offline keyword scoring.          |

---

## 🏛️ System Architecture

```text
[Public ATS Career Boards] (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, BambooHR, Recruitee, Breezy, Pinpoint)
           │
           ▼
[1. Fetch Engine] ────────── Concurrent HTTP requests with connection pooling & retry backoff (fetch.py)
           │
           ▼
[2. Regex Prefilter] ─────── Deterministic title, location, employment type & 20-day freshness gate (prefilter.py)
           │                 └─ Drops ~98% of noise at $0 token cost
           ▼
[3. LLM Screening] ───────── Batched candidate fit evaluation (0.0 to 10.0) via Google Gemini 3.5 Flash (llm.py)
           │                 └─ Multi-key rotation, 12 RPM leaky-bucket pacing (5.0s interval) & fallback cascades
           ▼
[4. Kit Drafting] ────────── Tailored cover notes, recruiter DMs, referral requests & prep for >= 7.0 (llm.py)
           │                 └─ Top-1 qualifying match focus for optimal token efficiency
           ▼
[5. Persistence] ─────────── Local JSON (seen.json) / Supabase PostgreSQL with Row-Level Security (store.py / memory.py)
           │                 └─ Automated two-way sync, 30-day log pruning & out/tracker.csv export
           ▼
[6. Delivery & UI] ───────── Interactive Web Dashboard (Flask/Vercel) & Daily HTML Email Briefing (digest.py / mailer.py)
                             └─ Persistent SMTPSession with auto-reconnect & upstream SMTP quota circuit breaker
```

---

## Quickstart (30-Second Offline Smoke Test)

You can run and verify the entire **Job Hunter** pipeline locally without any external API keys using bundled ATS fixtures and the offline keyword scorer:

### Windows (PowerShell):

```powershell
# 1. Clone repository
git clone https://github.com/tanish-jain-225/job-hunter.git
cd job-hunter

# 2. Set up virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install in editable development mode
pip install -e ".[dev]"

# 4. Run offline smoke test
jobhunt run --mock --scorer keyword

# 5. Launch web dashboard
python app.py
```

### macOS / Linux (Bash):

```bash
# 1. Clone repository
git clone https://github.com/tanish-jain-225/job-hunter.git
cd job-hunter

# 2. Set up virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install in editable development mode
pip install -e ".[dev]"

# 4. Run offline smoke test
jobhunt run --mock --scorer keyword

# 5. Launch web dashboard
python app.py
```

Open `http://localhost:5000` in your browser. The mock run will populate `out/digest.html` and local store files.

---

## Installation & Packaging

**Job Hunter** strictly complies with **PEP 621** packaging standards via [`pyproject.toml`](pyproject.toml). Installing it exposes the global `jobhunt` CLI command:

```bash
# Standard installation
pip install -e .

# Full development installation (includes pytest, ruff, mypy, hypothesis, coverage)
pip install -e ".[dev]"

# With optional Anthropic Claude native document support
pip install -e ".[dev,anthropic]"
```

Verify the installation:

```bash
jobhunt --version
# Output: jobhunt 3.0.0
```

---

## Step-by-Step Setup Guide

### 1. Target Companies (`companies.yaml`)

Define target company career boards in [`companies.yaml`](companies.yaml). The `slug` corresponds to the company identifier in the public careers URL:

| ATS Platform           | Board URL Pattern                 |       `ats`       |   `slug`   | Example Companies                             |
| ---------------------- | --------------------------------- | :---------------: | :--------: | --------------------------------------------- |
| 🌐 **Greenhouse**      | `boards.greenhouse.io/<slug>`     |   `greenhouse`    |  `stripe`  | Stripe, Figma, Databricks, Airbnb, Cloudflare |
| 🌿 **Lever**           | `jobs.lever.co/<slug>`            |      `lever`      |  `meesho`  | Meesho, Netflix, Spotify, Atlassian, Twitch   |
| ⚡ **Ashby**           | `jobs.ashbyhq.com/<slug>`         |      `ashby`      |  `openai`  | OpenAI, Linear, Retool, Ramp, Notion          |
| 💼 **Workable**        | `apply.workable.com/<slug>`       |    `workable`     |  `vector`  | Vector, Sephora, BeReal, InVision             |
| 🤝 **SmartRecruiters** | `jobs.smartrecruiters.com/<slug>` | `smartrecruiters` |   `visa`   | Visa, Siemens, Bosch, LinkedIn, Ubisoft       |
| 🎋 **BambooHR**        | `<slug>.bamboohr.com/careers`     |    `bamboohr`     |   `acme`   | Acme, Postlight, SoundHound, Change.org       |
| 🏢 **Recruitee**       | `<slug>.recruitee.com`            |    `recruitee`    |   `bunq`   | Bunq, Hotjar, Transcom, Usabilla              |
| 🍃 **Breezy HR**       | `<slug>.breezy.hr`                |     `breezy`      | `postman`  | Postman, Turo, Appwrite, Buffer               |
| 📍 **Pinpoint**        | `<slug>.pinpoint.work`            |    `pinpoint`     | `razorpay` | Razorpay, Epidemic Sound, Ticketmaster        |

```yaml
companies:
  - { ats: greenhouse, slug: stripe, name: Stripe }
  - { ats: ashby, slug: openai, name: OpenAI }
  - { ats: lever, slug: meesho, name: Meesho }
  - { ats: workable, slug: vector, name: Vector }
  - { ats: smartrecruiters, slug: visa, name: Visa }
  - { ats: bamboohr, slug: acme, name: Acme }
  - { ats: recruitee, slug: bunq, name: Bunq }
  - { ats: breezy, slug: postman, name: Postman }
  - { ats: pinpoint, slug: razorpay, name: Razorpay }
```

> [!TIP]
> **Live Board Verification**: Audit all configured boards for HTTP reachability at any time:
>
> ```bash
> jobhunt verify --companies companies.yaml --workers 20
> ```

---

### 2. Deterministic Filters (`config.yaml`)

[`config.yaml`](config.yaml) manages the $0 regex prefilter executed **before** candidate jobs reach the LLM:

```yaml
filters:
  # Included job title patterns (case-insensitive regex)
  include_titles:
    - "software engineer"
    - "software development engineer"
    - "site reliability engineer"
    - '\b(backend|platform|api|systems|ai|ml)\b.*\bengineer\b'

  # Excluded titles (automatically rejected before AI evaluation)
  exclude_titles:
    - '\b(director|vice president|head of|chief|vp)\b'
    - '\b(manager|management|lead|principal)\b'

  # Locations: empty list accepts all regions; allow_remote keeps remote roles
  locations: []
  allow_remote: true

  # Employment types (fulltime, internship, remote, hybrid, onsite)
  job_types: []
  max_age_days: 20

# Harmonic Operational Parameters (Multiples of 5 & 10)
screen_batch_size: 10 # Postings batched per screening request (single-batch screening)
screen_jd_chars: 1000 # Description character limit for fit evaluation
draft_jd_chars: 6000 # Full context for tailored kit drafting
score_threshold: 7.0 # Minimum score (0.0 to 10.0) for application kit generation
max_per_digest: 5 # Maximum job kits included in daily briefing
max_jobs_to_screen: 10 # Top roles screened per candidate batch
fetch_max_workers: 20 # Concurrency for ATS network requests
llm_delay_seconds: 0.0 # Leaky-bucket pacing enforced at 5.0s (12 RPM) via provider throttle
```

#### 🎯 The Harmonic Balance Configuration Matrix (Multiples of 5 & 10)

| Parameter                    | File                    | New Value | Multiple | Purpose & Operational Margin                                                                             |
| ---------------------------- | ----------------------- | :-------: | :------: | -------------------------------------------------------------------------------------------------------- |
| **`screen_batch_size`**      | `config.yaml`           |  **10**   |  **10**  | 10 jobs per call is the ideal payload size for single-batch Gemini evaluation.                           |
| **`max_jobs_to_screen`**     | `config.yaml`           |  **10**   |  **10**  | Matches batch size exactly; eliminates partial residual API calls and prevents token spillover.          |
| **`screen_jd_chars`**        | `config.yaml`           | **1000**  |  **10**  | Clean, high-density character limit capturing core responsibilities while preventing token bloat.        |
| **`draft_jd_chars`**         | `config.yaml`           | **6000**  |  **10**  | Uncapped deep technical context window for top-1 candidate application kits.                             |
| **`max_per_digest`**         | `config.yaml`           |   **5**   |  **5**   | Curated daily briefing density ensuring maximum candidate engagement without inbox fatigue.              |
| **`max_age_days`**           | `config.yaml`           |  **20**   |  **10**  | Strict 20-day crawler window dropping stale listings and saving Supabase storage.                        |
| **`fetch_max_workers`**      | `config.yaml`           |  **20**   |  **10**  | Concurrent HTTP thread pool crawling all 111 curated ATS endpoints in parallel. |
| **`pacing_interval`**        | `providers_throttle.py` | **5.0s→0.05s** | **AIMD** | Starts at safe 12 RPM (`5.0s`) on free keys and automatically accelerates to `0.05s` (1,200 RPM) on paid keys with zero HTTP 429 retries. |
| **`MAX_DAILY_SEND`**         | `mailer.py`             | **50000** | **Env**  | Default ceiling on persistent `SMTPSession` (env-overridable) with automatic upstream quota breaker (`550 5.4.5` / `421 4.7.0`), scaling Gmail &rarr; Workspace &rarr; SES/Resend codelessly. |
| **`keep_days` (DB Pruning)** | `memory.py`             |  **30**   |  **10**  | Automated daily cleanup purging execution logs older than 30 days, keeping DB < 30 MB indefinitely.      |
| **`timeout-minutes`**        | `daily.yml`             |  **360**  | **Max**  | Full 6-hour GitHub Actions ceiling ensuring even 1,000+ DAU batches never time out prematurely.          |

---

### 3. Candidate Profile (`jobhunt profile`)

Generate your profile from an existing resume (`.pdf`, `.txt`, or `.md`):

```bash
jobhunt profile --resume path/to/your/resume.pdf
```

This extracts your core skills, current title, experience level, and target keywords into [`profile.json`](profile.example.json).

In the web dashboard, candidates manage their preferences through a privacy-first **3-step Profile & Search Settings** modal (new accounts start with only their verified email populated, and an icon-only reset control in the top-left restores that email-only state after confirmation):

- **Step 1 (Resume Upload & Extraction)**: Drag-and-drop `.pdf` or `.txt` resume upload with 100% in-memory parsing that automatically triggers server-side extraction and advances structured criteria into Step 2.
- **Step 2 (Candidate Profile & Search Criteria)**: Review and manually refine extracted candidate fields—target roles, skills, experience, notice period, CTC, excluded keywords, job types, and locations—backed by a **2-tier extraction fallback engine** (AI provider cascade $\rightarrow$ deterministic local regex parser with grounded timeline interval math, internship exclusion, student/fresher YoE clamping to 0.0, canonical skill normalization, and headline role synthesis).
- **Step 3 (Alert Settings & Delivery Modes)**: Minimum AI match score threshold (default: 7.5), email briefing frequency (_Daily Automated Briefing_ vs. _On-Demand Only_), notification email, and the single **Save** action.

---

### 4. Environment Variables (`.env`)

Copy `.env.example` to `.env` and fill in your credentials:

```ini
# Google Gemini API Key (Default Engine — dynamic project quota in Google AI Studio)
# Supports comma-separated keys for instant circular rotation: key1,key2,key3
GEMINI_API_KEY=AIzaSy_your_gemini_api_key_here

# Outbound SMTP Email Configuration (Gmail App Password)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your-email@gmail.com
SMTP_PASS=your-16-character-gmail-app-password

# Supabase Multi-Tenant Cloud Database & Auth (Optional for Local Mode)
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=your-supabase-anon-key
SUPABASE_SERVICE_ROLE_KEY=your-supabase-service-role-key
AUTH_REQUIRED=true          # Mandatory registration (set to false for local dev without Supabase)

# Storage & Database Sliding Window Limits (default: 300 unapplied jobs; applied jobs preserved forever)
MAX_TRACKED_JOBS_COUNT=300

# Flask Web Server Configuration
FLASK_SECRET_KEY=jobhunter-secure-random-key-32-chars

# GitHub Actions On-Demand Cloud Radar Dispatch
GH_TOKEN=github_pat_your_personal_access_token
GITHUB_REPOSITORY=your-username/job-hunter
```

---

## AI Engine: Google Gemini 3.5 Flash (Default & Recommended)

Job Hunter defaults to **Google Gemini 3.5 Flash (`gemini-3.5-flash`)** as its primary intelligence engine:

- **AI Studio Free Tier & Billing Scale**: Works with free Google AI Studio project keys (exact RPM/TPM/RPD limits are shown per project in Google AI Studio) and scales up cleanly when billing is enabled.
- **Multimodal Document Understanding**: Natively analyzes Base64 PDF resumes without requiring third-party OCR tools.
- **Circular Multi-Key Rotation**: Supports comma-separated keys (`GEMINI_API_KEY=key1,key2,key3`) with independent per-key AIMD leaky-bucket pacing (starting at `5.0s` / `12 RPM`).
- **Dynamic Failover Cascades**: Automatically cascades rate-limited requests (`HTTP 429`) to Google production Flash endpoints (`gemini-flash-latest` &rarr; `gemini-flash-lite-latest`) with temporary cooldown tracking.

### Supported AI Providers

| Provider                 | Default Model                | Environment Key       | Native PDF | Best For                                                                                      |
| ------------------------ | ---------------------------- | --------------------- | :--------: | --------------------------------------------------------------------------------------------- |
| 🔷 **Google Gemini**     | `gemini-3.5-flash`           | `GEMINI_API_KEY`      |    Yes     | **Primary Default Engine** (AI Studio free tier, multi-key rotation, AIMD 5.0s→0.05s pacing) |
| 🧠 **Anthropic Claude**  | `claude-3-7-sonnet-20250219` / `claude-3-5-haiku-20241022` | `ANTHROPIC_API_KEY` | Yes | High-precision reasoning (`LLM_PROVIDER=anthropic`) |
| ⚡ **Groq**              | `openai/gpt-oss-120b`        | `GROQ_API_KEY`      |     No     | Fast fallback / inference (`LLM_PROVIDER=groq`) |
| 🦙 **Ollama**            | `llama3.1`                   | _(Local instance)_  |     No     | 100% offline air-gapped evaluation (`LLM_PROVIDER=ollama`) |
| 🌐 **OpenAI-Compatible** | `gpt-4o-mini` / `gpt-4o`     | `GROQ_API_KEY` + `LLM_BASE_URL` | No | Any `/chat/completions` endpoint (`LLM_PROVIDER=openai-compatible`, override `SCREEN_MODEL`/`DRAFT_MODEL`) |

> [!TIP]
> Override stages independently: `SCREEN_PROVIDER=gemini`, `DRAFT_PROVIDER=anthropic`, `SCREEN_MODEL=gemini-3.5-flash`, `DRAFT_MODEL=claude-3-7-sonnet-20250219`.

---

## Interactive Web Dashboard & UI

The web dashboard is an interactive single-page application built with modern vanilla CSS and Flask Blueprints:

- **Executive High-Density Card & Table View**: View opportunities with responsive client-side pagination (10, 25, or 50 items per page), dynamic page indicator ellipses, and 1-click stage filtering (`All`, `Shortlisted`, `To Apply`, `Applied`, `Interviewing`, `Offers`).
- **5-Stage Pipeline Selector**: Organize opportunities directly inside each job card across:
  - 📥 **To Apply** (`to_apply`): Newly discovered high-relevance role.
  - 📨 **Applied** (`applied`): Application submitted; activates the 4-day follow-up nudge timer.
  - 🎙️ **Interviewing** (`interviewing`): Screening or technical interviews in progress.
  - 🎉 **Offer** (`offer`): Job offer received.
  - 📁 **Rejected / Archived** (`rejected`): Role archived or closed.
- **Resume Studio**: Drag-and-drop resume upload with automated in-memory PDF/TXT text extraction, structured skill classification, candidate profile setup, and a 2-tier extraction fallback engine (`8.5s` Vercel / `35.0s` standard timeout with deterministic local regex fallback).
- **Smart Follow-Up Nudges**: Injects `⏳ Xd ago · Follow Up` badges on applied listings and generates context-aware follow-up notes with 1-click clipboard copy.
- **Live SSE Pipeline Stream**: Streams real-time crawling and screening logs line-by-line via Server-Sent Events (`/api/pipeline/stream`).
- **Real-Time Zero-Refresh Sync**: Synchronizes state cross-tab and cross-device via an adaptive 60-second idle-aware heartbeat (`HEARTBEAT_INTERVAL_MS = 60000`) and version hashing (`/api/sync`), backed by proactive session token refresh and silent 401 retries.
- **CSV Export**: Instant 1-click download of your complete job pipeline (`out/tracker.csv`).

---

## Complete CLI Command Reference

| Command             | Arguments / Flags                                                                                                      | Description                                                                                                                                 |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `jobhunt run`       | `-c, --config <path>`<br>`--mock`<br>`--send`<br>`--strict-llm`<br>`--scorer {llm, keyword}`                           | Run single-user search, filter, score, and draft pipeline.                                                                                  |
| `jobhunt multi-run` | `-c, --config <path>`<br>`--mock`<br>`--send`<br>`--strict-llm`<br>`--user-email <email>`<br>`--scorer {llm, keyword}` | **Single-Pass Multi-Tenant Engine**: Crawls all ATS boards once, screens per-candidate profiles, and dispatches individual email briefings. |
| `jobhunt check`     | `-c, --config <path>`<br>`--companies <path>`                                                                          | Run preflight diagnostic self-checks on environment, configs, directories, and dependencies.                                                |
| `jobhunt verify`    | `--companies <path>`<br>`--workers <count>`                                                                            | Audit target company career boards live against public ATS APIs.                                                                            |
| `jobhunt profile`   | `--resume <path>`<br>`--yaml`                                                                                          | Extract candidate profile from PDF, TXT, or MD resume into `profile.json`.                                                                  |
| `jobhunt applied`   | `<job_id>`                                                                                                             | Mark a job ID (`ats:slug:id`) as applied in `seen.json` and Supabase.                                                                       |
| `jobhunt stats`     | `-c, --config <path>`                                                                                                  | Print total tracked, emailed, and applied job metrics.                                                                                      |
| `jobhunt clean`     | `--dry-run`                                                                                                            | Safely purge temporary test stores (`seen_*.json`) and transient artifacts.                                                                 |
| `jobhunt web`       | `--host <host>`<br>`--port <port>`                                                                                     | Launch the local Flask Web Dashboard.                                                                                                       |
| `python auto.py`    | _(none)_                                                                                                               | **Master Automation Script**: Verifies profile, crawls boards, screens, drafts, exports CSV, and opens digest in browser.                   |
| `python app.py`     | _(none)_                                                                                                               | **Start Local Web Server**: Launches dashboard at `http://localhost:5000`.                                                                  |

---

## Cloud Production Deployment (Vercel + Supabase)

For multi-tenant cloud hosting, **Job Hunter** is designed for free-tier compatibility (subject to provider quotas) using:

- **Vercel**: Hosts the Flask WSGI web application (`api/index.py`) and static dashboard assets.
- **Supabase**: Manages user authentication and PostgreSQL storage with Row-Level Security.
- **GitHub Actions**: Runs the scheduled daily batch crawler daily at 03:25 PM IST (09:55 UTC).

```mermaid
flowchart TD
    subgraph Client["Candidate Web Browser"]
        UI["Interactive Dashboard (SPA)"]
    end

    subgraph Vercel["Vercel Serverless (WSGI)"]
        API["Flask Blueprints (/api/*)"]
    end

    subgraph Supabase["Supabase Cloud"]
        AUTH["Supabase Auth (JWT)"]
        DB[("PostgreSQL (RLS Policies)")]
    end

    subgraph GHA["GitHub Actions (Scheduled Worker)"]
        CRON["daily.yml (03:25 PM IST)"]
        MULTI["jobhunt multi-run"]
    end

    subgraph AI["Google AI Studio"]
        GEMINI["Gemini 3.5 Flash"]
    end

    UI -->|"JWT Bearer Auth"| API
    UI -->|"Auth Sign-In"| AUTH
    API -->|"Scoped User Queries"| DB
    CRON -->|"Single-Pass Crawl"| MULTI
    MULTI -->|"Bypass RLS (Service Role)"| DB
    MULTI -->|"Screen & Draft"| GEMINI
```

### Deployment Sequence:

1. **Initialize Database**: Execute [`supabase/schema.sql`](supabase/schema.sql) in your Supabase SQL Editor.
2. **Configure Supabase Auth**: Set your allowed redirect URLs to your Vercel deployment domain.
3. **Configure Vercel Environment Variables**:
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY`
   - `SUPABASE_JWT_SECRET` (Supabase Legacy JWT secret for instant offline token verification and preventing 429 rate limits on serverless)
   - `GEMINI_API_KEY`
   - `FLASK_SECRET_KEY`
   - `AUTH_REQUIRED=true`
   - `GH_TOKEN` & `GITHUB_REPOSITORY` (for cloud radar dispatch from the UI)
4. **Configure GitHub Actions Secrets**:
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_ROLE_KEY` (required for batch multi-user processing across tenant boundaries)
   - `GEMINI_API_KEY`
   - `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` (for email delivery)
5. **Deploy**: Push your repository to GitHub; Vercel automatically deploys the application.

> For complete step-by-step instructions, see the **[Deployment Guide](docs/DEPLOYMENT.md)**.

### Own & Deploy Your Own Copy (Dynamic `.env` Bootstrap)

Never commit `.env` to GitHub. Any fork can take full ownership using one local command that updates static metadata (`CODEOWNERS`, `ISSUE_TEMPLATE`, `pyproject.toml`), syncs encrypted GitHub Actions Secrets, applies the idempotent `supabase/schema.sql`, and pushes Vercel environment variables:

```bash
cp .env.example .env              # fill in your own keys & GITHUB_REPOSITORY
python scripts/bootstrap.py --dry-run   # preview safely (never prints secrets)
python scripts/bootstrap.py --all       # apply metadata, secrets, schema, Vercel env & verify
```

Or click **Deploy with Vercel** after forking:

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Ftanish-jain-225%2Fjob-hunter&env=SUPABASE_URL,SUPABASE_ANON_KEY,SUPABASE_SERVICE_ROLE_KEY,SUPABASE_JWT_SECRET,GEMINI_API_KEY,FLASK_SECRET_KEY,AUTH_REQUIRED,ADMIN_EMAILS,SMTP_HOST,SMTP_PORT,SMTP_USER,SMTP_PASS)

If you add `SUPABASE_ACCESS_TOKEN` (or `SUPABASE_DB_URL`) to GitHub Secrets, [`.github/workflows/setup-db.yml`](.github/workflows/setup-db.yml) also auto-applies `supabase/schema.sql` whenever schema changes are pushed to `main`.

---

## Automated Scheduled Execution (GitHub Actions)

The scheduled workflow [`.github/workflows/daily.yml`](.github/workflows/daily.yml) executes daily at **03:25 PM IST (09:55 UTC)**:

- Uses least-privilege `contents: read` permissions.
- Centralized multi-user batch pipeline crawls all company boards **once** into a shared pool.
- Evaluates candidate profiles individually with strict isolation.
- Updates Supabase PostgreSQL records and dispatches personalized HTML email digests to users with notifications enabled.

---

## 💰 Free-Tier Operational Footprint

For a **100-user reference deployment** (~1 digest/user/day), Job Hunter fits comfortably inside free-tier limits across core services (actual ceiling depends on each project's Gemini rate limit, and personal free `@gmail.com` SMTP caps at **500 emails/rolling 24h**):

| Infrastructure Service     | Free Tier Allowance                  | Estimated Consumption (100 Users) | Key Bottleneck / Notes | Total Cost |
| -------------------------- | ------------------------------------ | --------------------------------- | ---------------------- | :--------: |
| 🔷 **Google Gemini API**   | Dynamic per-project AI Studio limits | ~100–200 requests/day             | Scales via multi-key CSV rotation, candidate BYOK, or Tier 1 billing | **$0.00**  |
| ⚡ **Supabase PostgreSQL** | 500 MB Database Storage              | ~48–62 MB (100 users × 300-row cap + `seen_archive`) | Free tier pauses after **7 days** of zero DB activity (`daily.yml` runs daily) | **$0.00**  |
| 🔐 **Supabase Auth**       | 50,000 Monthly Active Users          | 100 Active Candidates             | High MAU headroom on free tier | **$0.00**  |
| ▲ **Vercel Serverless**    | Hobby (100 GB Bandwidth, Fluid Compute up to `300s` `maxDuration`) | Cached `/api/sync` (`45s` TTL, `60s` heartbeat) | Static UI + API gateway only; batch runs offload to GitHub Actions | **$0.00**  |
| 🐙 **GitHub Actions**      | Unlimited (Public) / 2,000 mins/mo (Private Free) | Single shared crawl/day (~3–6 min/day) | Cron schedules are best-effort; public repos inactive for 60 days auto-disable | **$0.00**  |
| ✉️ **Gmail SMTP Relay**    | **500 emails / rolling 24h** (free `@gmail.com`; **2,000/day** Google Workspace) | ~100 Digest Emails/Day | UI digests continue saving even if personal SMTP caps out | **$0.00**  |

---

## Architecture & Codebase Layout

```text
job-hunter/
├── assets/                   # Canonical brand identity assets, logo, favicon & diagrams
│   ├── banner.svg            # Vector header banner
│   ├── favicon.ico           # Canonical brand favicon
│   ├── logo.png              # Canonical brand logo PNG
│   └── pipeline-flow.svg     # 5-stage automated architecture vector diagram
├── jobhunt/                  # Core Python Package (53 source files, 0 Mypy errors)
│   ├── __init__.py           # Package version (3.0.0) & lazy exports
│   ├── auth.py               # Supabase Auth, JWT verification, session caching & @require_auth
│   ├── billing.py            # Optional zero-fixed-cost plan entitlements & Razorpay/Stripe webhooks
│   ├── branding.py           # Env-driven instance ownership & Vercel auto-detection
│   ├── catalog.py            # Shared normalized job catalog, ghost-job age & SSRF-safe link checks
│   ├── clean.py              # Temporary file and test store cleanup utility
│   ├── cli.py                # Argparse CLI subcommands (run, multi-run, profile, verify, eval, clean, etc.)
│   ├── cli_args.py           # Reusable CLI argument parser builders
│   ├── digest.py             # Responsive HTML email digest generator with XSS escaping
│   ├── docx_parser.py        # Safe pure-stdlib DOCX resume parser with zip-bomb/XML guards
│   ├── email_providers.py    # Pluggable Resend/Brevo/SMTP/console adapter & RFC 8058 tokens
│   ├── eval.py               # Precision/recall & false-exclusion evaluation harness
│   ├── fetch.py              # Job dataclass & unified ATS scraping orchestrator
│   ├── llm.py                # Screening, drafting, profile extraction & tolerant JSON parser
│   ├── llm_utils.py          # Grounded timeline YoE, canonical skills, role synthesis & name sanitization
│   ├── mailer.py             # SMTP email dispatcher
│   ├── memory.py             # Supabase PostgreSQL client with Row-Level Security (RLS)
│   ├── memory_codec.py       # Candidate profile schema encoding & validation
│   ├── mock.py               # Native ATS JSON fixtures for offline testing
│   ├── multi.py              # Single-pass multi-tenant batch execution engine
│   ├── observability.py      # Optional JSON logs, Sentry SDK init & PostHog HTTP capture
│   ├── parsers/              # Dedicated modular ATS parser implementations (9 platforms)
│   │   ├── __init__.py       # Central parser registry & auto-discovery
│   │   ├── ashby.py          # Ashby JSON API parser
│   │   ├── bamboohr.py       # BambooHR JSON API parser
│   │   ├── breezy.py         # Breezy HR JSON API parser
│   │   ├── detector.py       # Dynamic ATS endpoint sniffing & board auto-detection
│   │   ├── greenhouse.py     # Greenhouse JSON API parser with entity decoding
│   │   ├── lever.py          # Lever JSON API parser with epoch timestamp normalization
│   │   ├── models.py         # Parser interface contracts & data models
│   │   ├── pinpoint.py       # Pinpoint JSON API parser
│   │   ├── recruitee.py      # Recruitee JSON API parser
│   │   ├── registry.py       # Factory registration pattern
│   │   ├── smartrecruiters.py# SmartRecruiters JSON API parser
│   │   ├── utils.py          # HTML stripping & resilient date conversion utilities
│   │   └── workable.py       # Workable JSON API parser
│   ├── prefilter.py          # Safe regex title, location, employment type, and freshness filtering
│   ├── preflight.py          # Diagnostic preflight self-checks (`jobhunt check`)
│   ├── providers.py          # Multi-provider AI clients (Gemini, Claude, Groq, Ollama, OpenAI)
│   ├── providers_throttle.py # Adaptive token pacing & circular multi-key rate limiters
│   ├── runs.py               # Idempotent run queue (QStash / GitHub Actions / local)
│   ├── store.py              # seen.json persistence, deduplication, atomic writes & CSV export
│   ├── store_paths.py        # Cross-platform state store path resolvers & atomic swap helpers
│   ├── verify.py             # Live ATS career board auditor
│   └── web/                  # Modular Flask Web Dashboard & REST API
│       ├── __init__.py       # Application Factory (create_app), error handlers & security headers
│       ├── state.py          # Thread-safe pipeline execution state & SSE circular log buffers
│       └── routes/           # Domain-specific Flask Blueprints
│           ├── account.py    # Export, delete, verify email, unsubscribe, webhooks & runs
│           ├── billing.py    # Plan status, optional checkout & Razorpay/Stripe webhooks
│           ├── jobs.py       # Job tracking, stage transitions, feedback, link check & CSV export
│           ├── pipeline.py   # Radar dispatch, SSE log streaming, sync heartbeat, digest API
│           ├── profile.py    # Candidate profile CRUD, Resume Studio (PDF/DOCX/TXT) & alerts
│           └── views.py      # Landing page, dashboard, legal pages, health check & auth config
├── docs/                     # 16 technical architectural manuals and setup guides
├── templates/
│   ├── index.html            # Web dashboard single-page HTML layout
│   ├── legal/                # Public Privacy, Terms & Data Deletion pages
│   └── partials/             # Modular UI components (dashboard, landing, modals, profile settings)
├── static/
│   ├── css/style.css         # Modern design system, responsive breakpoints down to 300px width
│   └── js/
│       ├── app.js            # Client-side state, pagination, stage transitions, auth & live sync
│       └── modules/
│           └── product_v2.js # Legal footer, feedback, link health, plan badge & account actions
├── supabase/
│   ├── schema.sql            # Atomic PostgreSQL schema (all 9 tables) with cascading FKs & RLS
│   ├── teardown.sql          # Atomic, cascade-safe reset and migration teardown script
│   ├── README.md             # Migration order & schema setup guide
│   └── migrations/
│       ├── 002_product_v2.sql # Idempotent v1 -> v2 upgrade migration
│       ├── 003_revoke_rls_auto_enable_public_exec.sql
│       ├── 004_admin_sync_and_auth_uuid_backfill.sql
│       └── 005_runs_idempotency_key.sql
├── scripts/                  # Cross-platform helper launchers (run, apply, test, setup_daily_task)
├── tests/                    # 42 test files (705 tests: 698 unit/integration + 7 Playwright), 90.5%+ coverage
│   ├── conftest.py           # Shared Pytest fixtures & mock configuration
│   ├── test_app.py           # Web dashboard routes & error handling tests
│   ├── test_auth.py          # Supabase auth token verification & protected endpoint tests
│   ├── test_resume_accuracy.py # Grounded timeline YoE, fresher clamping & canonical skills
│   ├── test_browser_playwright.py # End-to-end headless Chromium browser tests
│   ├── test_product_v2.py    # v2 adapters, routes, webhooks, DOCX, eval & persistence tests
│   ├── test_zero_env_ownership.py # Zero-.env boot & env-only ownership transfer tests
│   ├── test_parsers_hypothesis.py # Property-based testing for all 9 ATS parsers
│   └── ...                   # Unit, resilience, security, and scaling tests across all modules
├── api/
│   ├── index.py              # Vercel Serverless Function entrypoint (WSGI adapter)
│   └── requirements.txt      # Pinned serverless dependencies
├── .github/
│   ├── CODEOWNERS            # Owner review requirement (equal code owners)
│   ├── ISSUE_TEMPLATE/       # Bug report, feature request & config.yml
│   ├── PULL_REQUEST_TEMPLATE.md # PR checklist template
│   └── workflows/
│       ├── ci.yml            # CI test matrix (Python 3.10-3.12), linting, typing & coverage gates
│       ├── codeql.yml        # GitHub CodeQL SAST (Python + JavaScript)
│       ├── daily.yml         # Scheduled daily batch crawler & email briefing (09:55 UTC / 03:25 PM IST)
│       └── release.yml       # Tag-triggered sdist/wheel build & SHA256 release attachment
├── .dockerignore             # Worker Docker build exclusions
├── .editorconfig             # Cross-editor LF/UTF-8/indentation conventions
├── .pre-commit-config.yaml   # Pre-commit Ruff & hygiene hooks
├── CODE_OF_CONDUCT.md        # Root Community Standards entry (links to docs/CODE_OF_CONDUCT.md)
├── CONTRIBUTING.md           # Root contributor quickstart (links to docs/CONTRIBUTING.md)
├── config.example.yaml       # Example filter rules & LLM batch thresholds
├── companies.yaml            # 111 curated company boards across 4 active seed ATS feeds
├── profile.example.json      # Sample candidate profile schema
├── Dockerfile.worker         # Optional containerized batch worker image
├── Makefile                  # Developer shortcut commands (install, dev, check, test, lint, type, mock)
├── app.py                    # Local WSGI development server
├── auto.py                   # Master cross-platform pipeline launcher script
└── run_tests.py              # Unified 4-gate quality, type, test & coverage runner
```

---

## ATS Quirks & Edge Case Handling

- **Greenhouse**: The `content` HTML field is double HTML-entity-escaped. `strip_html()` unescapes content before and after tag stripping to prevent leaking raw entities (like `&amp;`) into LLM prompts.
- **Lever**: Uses epoch milliseconds for timestamps (`createdAt`). Converted to UTC datetime objects. Description fields span `descriptionPlain`, `lists[].text`, `lists[].content`, and `additionalPlain` — all concatenated to prevent missing job requirements.
- **Ashby**: Draft postings marked with `isListed: false` are filtered out automatically.
- **Workable, SmartRecruiters, BambooHR, Recruitee, Breezy HR, Pinpoint**: Resilient field lookups accommodate varying JSON shapes, nested department/location objects, and alternative date fields (`releasedDate`, `published`, `datePosted`, `published_at`).
- **Python 3.11+ Possessive Quantifiers**: Titles with special characters like `"C++"` are safely escaped with `re.escape()` to avoid possessive quantifier interpretation (`++`) that causes false positive matches on unrelated titles.

---

## Security, Privacy & Compliance

- **Tenant Isolation**: In cloud mode, all user data (profiles, tracked jobs, pipeline status) is protected by Supabase Row-Level Security policies.
- **Secret Separation**: The administrative `SUPABASE_SERVICE_ROLE_KEY` is reserved exclusively for the scheduled GitHub Actions worker and is never returned by API routes or included in frontend assets.
- **Memory-Only Processing**: Uploaded resumes are parsed in-memory; raw binary files are not persisted to disk. Extracted text context is stored within the candidate's account.
- **Automatic Credential Scrubbing**: Profile updates automatically purge sensitive credentials (`api_key`, `token`, `secret`, `password`) to prevent storage in profiles.
- **Header-Only Credential Transport**: Google Gemini requests send the API key strictly via the `x-goog-api-key` header (no URL query parameter), and Anthropic/Groq/OpenAI-compatible clients transmit credentials strictly via HTTP headers.
- **Defensive Prompt Injection Mitigation**: Job descriptions are isolated within `<untrusted_job_description>` XML tags in screening and drafting pipelines, paired with strict system prompt defenses that instruct models to treat job text strictly as data and ignore embedded prompt overrides.
- **Thread-Safe Key Propagation**: In multi-user setups, candidate-specific API keys are passed directly through function parameters rather than mutating process-level `os.environ["GEMINI_API_KEY"]`, guaranteeing thread safety and eliminating cross-tenant key leakage.
- **RFC-Compliant Email Deliverability**: Digest emails include standard `Message-ID`, `Date`, `Auto-Submitted: auto-generated`, and `Precedence: bulk` headers alongside clean plain-text alternatives to prevent spam classification.
- **Deterministic Reactive Store Versioning**: `get_store_version()` generates deterministic SHA-256 change-detection tokens for multi-tab reactivity and state cache validation.
- **Production Exception Masking**: Generic error messages are served to API clients in production (`VERCEL=1` / `FLASK_ENV=production`), suppressing stack traces.
- **No Automated Submissions**: The engine drafts materials and generates direct links, leaving actual job application submission in the hands of the candidate.

---

## Automated Test Suite & Quality Verification

Run the **all-in-one unified verification pipeline** locally (**705 automated tests: 698 unit/integration + 7 Playwright**, `90.5%+` coverage) in **one single command**:

```bash
# Unified Pipeline: Runs Ruff Linting + Mypy Static Typing + Full Pytest Suite + Code Coverage in one command:
python run_tests.py

# Or via cross-platform helper scripts:
scripts/test.bat        # Windows
./scripts/test.sh       # Linux / macOS
```

### Targeted Execution & Pipeline Options

```bash
# Run with strict 90%+ coverage gate
python run_tests.py --cov-fail-under=90

# Run only Pytest suite + Coverage (skip Ruff and Mypy)
python run_tests.py --tests-only

# Run only Ruff linter and Mypy static type checker
python run_tests.py --lint-only

# Run only Mypy static type checker (analyzes all 53 source files)
python run_tests.py --mypy-only

# Run tests without coverage overhead (fast turnaround)
python run_tests.py --no-cov

# Target specific test files or expressions
python run_tests.py tests/test_resume_accuracy.py
python run_tests.py -k "resume"
```

### Verification Matrix

| Verification Gate                | Command                               | Expected Result                                          |  Status  |
| -------------------------------- | ------------------------------------- | -------------------------------------------------------- | :------: |
| **1. Unified Verification**      | `python run_tests.py`                 | **All 4 gates pass** (Ruff, Mypy, Pytest, Coverage)      | Verified |
| **2. Static Type Checker**       | `python run_tests.py --mypy-only`     | Zero type errors across all 57 source files              | Verified |
| **3. Code Style & Linter**       | `python run_tests.py --ruff-only`     | All checks passed (0 errors)                             | Verified |
| **4. Full Automated Test Suite** | `python run_tests.py --tests-only`    | **732 passed tests** with 0 skipped, 90%+ coverage       | Verified |
| **5. Offline Smoke Test**        | `jobhunt run --mock --scorer keyword` | Scans 11 mock jobs, writes `out/digest.html`             | Verified |
| **6. Live ATS Board Auditor**    | `jobhunt verify --workers 10`         | Verifies live HTTP connectivity across `companies.yaml`  | Verified |
| **7. Live Gemini Screening**     | `jobhunt run --strict-llm`            | Screens top live postings with Google Gemini 3.5 Flash   | Verified |
| **8. Web Server & API**          | `python app.py` (visit `/api/health`) | Returns `{"status": "healthy", "service": "job-hunter"}` | Verified |

---

## Documentation Index

The repository includes a comprehensive 20-document technical documentation suite (4 root guides + 16 architectural manuals in `docs/`):

- **[Architecture & Benchmarks](docs/PRODUCT_ANALYSIS_WALKTHROUGH.md)**: System architecture, external market benchmarks, and real infrastructure constraints.
- **[Zero-Cost Setup Guide](docs/ZERO_COST_ENV_SETUP.md)**: Tiered `$0/month` onboarding from zero-`.env` local mode to full Vercel/Supabase/Resend/Upstash stack.
- **[Setup Guide](docs/SETUP.md)**: Detailed step-by-step local installation and cloud setup instructions.
- **[Deployment Guide](docs/DEPLOYMENT.md)**: Free-tier cloud deployment on Vercel and Supabase.
- **[User Guide](docs/GUIDE.md)**: Personal utility workflows, daily routines, and configuration recipes.
- **[REST API Reference](docs/API.md)**: Complete endpoint specifications, request formats, and response codes.
- **[Architecture Overview](docs/ARCHITECTURE.md)**: Component diagrams, state machines, and lifecycle workflows.
- **[Engine Documentation](docs/ENGINE.md)**: Prefilter logic, ATS parsers, and LLM resolution cascade.
- **[Dashboard Guide](docs/DASHBOARD.md)**: Features and usage of the executive web dashboard.
- **[Multi-User Operations](docs/MULTI_USER.md)**: Multi-tenant single-pass architecture and batch runner details.
- **[Security Policy](SECURITY.md)**: Threat model, authentication flows, and data protections.
- **[Go-To-Market & Launch Guide](docs/GO_TO_MARKET.md)**: Custom domain/Resend DNS, Razorpay/Stripe switch-on checklist, upgrade triggers, and SaaS KPIs.
- **[Troubleshooting & FAQ](docs/TROUBLESHOOTING.md)**: Solutions for common setup and operational issues.
- **[Metrics & Limits](docs/METRICS.md)**: System capacity, provider rate limits, and cost projections.
- **[Contributing Guidelines](docs/CONTRIBUTING.md)**: Guidelines for developer contributions and code standards.
- **[Changelog](CHANGELOG.md)**: Version history, release notes, and migration details.
- **[Launch Readiness](docs/LAUNCH_READINESS.md)**: Production launch readiness checklist and audit scores.
- **[System Specification](docs/JOB_HUNT.md)**: Master architecture specification and initial design prompt.
- **[Code of Conduct](docs/CODE_OF_CONDUCT.md)**: Community participation guidelines and standards.

---

## Contributing, License & Commercial Acquisition

Contributions are welcome! Please refer to **[CONTRIBUTING.md](CONTRIBUTING.md)** for developer instructions and code standards.

Distributed under the **[MIT License](LICENSE)** (`0` GPL/AGPL runtime dependencies — see **[License Audit](docs/LICENSE_AUDIT.md)**).

Interested in acquiring the hosted product, domain/deployment, database, or turnkey private ownership? See **[COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)**, **[Buyer Handoff Runbook](docs/BUYER_HANDOFF.md)**, and **[Technical Listing Packet](docs/SALES_LISTING_PACKET.md)**.
