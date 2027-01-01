<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="100" height="100">
</p>

# Job Hunter — System Architecture & Developer Handbook

Welcome to the **Job Hunter** developer architecture and onboarding guide. This document provides a structural, end-to-end breakdown of the system architecture, design patterns, module responsibilities, data pipelines, and developer workflows.

---

## Executive Summary & Core Philosophy

**Job Hunter** is an India-First autonomous, multi-tenant career intelligence platform engineered natively for the Indian hiring ecosystem (LPA compensation norms, Indian tech metro hubs & IT corridors, notice period dynamics, GCCs, and top unicorns) with global cross-border reach. It continuously scouts public, unauthenticated Applicant Tracking System (ATS) career boards, deterministically filters irrelevant noise at $0 API cost, leverages Google Gemini 3.5 Flash for high-throughput candidate fit scoring, generates custom application kits (tailored cover letters, networking cold outreach, and matching resume bullets), and delivers findings through an interactive single-page web dashboard and daily HTML briefings.

### Core Tenets
1. **The Hunter Never Fires Without Authorization**: The agent scouts, scores, and drafts—it never auto-submits applications. Final submission is always user-authorized.
2. **Zero-Cost Deterministic Filtering Before AI**: Heavy regex and location filters run before LLM invocation, dramatically reducing LLM token spend.
3. **Resilient Multi-Tier AI Provider Strategy**: Google Gemini 3.5 Flash is the default intelligence engine with circular multi-key CSV rotation, per-key AIMD adaptive throttling (`5.0s` / `12 RPM` baseline ramping down to `0.05s` on paid tiers), and dynamic fallback cascades to `gemini-flash-latest` and `gemini-flash-lite-latest`.
4. **Responsive Fluid Layout**: The frontend uses responsive Flexbox-based styling and mobile breakpoints for compact viewports.
5. **Multi-Tenant Security by Default**: PostgreSQL Row-Level Security and authenticated route guards protect tenant data. The current database key is normalized email; immutable user-ID tenancy remains a hardening task.
6. **Resilient Session & Offline Token Architecture**: Supports local HMAC-SHA256 signature verification via `SUPABASE_JWT_SECRET` (with required `iss`/`aud` claims) plus proactive frontend token refresh (<90s expiry) and silent 401 retry.

---

## System Architecture Diagram

```mermaid
flowchart TD
    subgraph S1["1. Public ATS Scouting Engine (111 Curated Boards)"]
        A1["Greenhouse"] & A2["Lever"] & A3["Ashby"]
        A4["Workable"] & A5["SmartRecruiters"] & A6["BambooHR"]
        A7["Recruitee"] & A8["Breezy HR"] & A9["Pinpoint & Custom Boards"]
    end

    subgraph S2["2. Ingestion & Deterministic Prefiltering"]
        B1["Normalized Job Object"]
        B2["Title & Keyword Regex Filter"]
        B3["Location & Age Filter (max_age_days)"]
    end

    subgraph S3["3. AI Screening & Intelligence Layer"]
        C1["Google Gemini 3.5 Flash Engine"]
        C2["Multi-Key Circular Rotation (_GEMINI_KEY_COUNTER)"]
        C3["Per-Key 12 RPM Leaky-Bucket Throttle (5.0s interval)"]
        C4["Zero-Latency Model Alias Resolution & Cascades"]
        C5["Defensive Prompt Isolation (<untrusted_job_description>)"]
    end

    subgraph S4["4. Application Kit Drafting Engine"]
        D1["Tailored Cover Letter"]
        D2["80-word Recruiter Outreach Message"]
        D3["<60-word LinkedIn Referral Request"]
        D4["Matching Resume Bullets & Gaps"]
        D5["Smart Follow-Up Nudges (>4d elapsed)"]
    end

    subgraph S5["5. Dual Storage & State Synchronization"]
        E1["Local JSON/CSV Storage (seen.json, tracker.csv)"]
        E2["Supabase PostgreSQL with Row-Level Security (RLS)"]
        E3["Deterministic State Hashing (get_store_version)"]
    end

    subgraph S6["6. Presentation & Delivery"]
        F1["Executive Web Dashboard (Flask + SSE Streaming)"]
        F2["Interactive Job Board with Client Pagination"]
        F3["Daily HTML Email Digest (Inline CSS + Logo Guard)"]
    end

    S1 --> B1 --> B2 --> B3
    B3 -->|Filtered Shortlist| C1 --> C2 --> C3 --> C4
    C4 -->|Scores >= 7.0| D1 & D2 & D3 & D4 & D5
    D1 & D2 & D3 & D4 & D5 --> E1 & E2 --> E3
    E3 --> F1 & F2 & F3
```

---

## Repository Directory Map

```text
job-hunter/
├── CHANGELOG.md                 # Universal release history and notable changes
├── RELEASE_NOTES.md             # Detailed feature release notes (v2.3.0)
├── SECURITY.md                  # Vulnerability reporting, security scope, and hardening architecture
├── README.md                    # Project homepage, live badges, and architectural overview
├── assets/                          # Canonical brand identity assets & diagrams
│   ├── banner.svg                   # Vector header banner
│   ├── favicon.ico                  # Canonical brand favicon
│   ├── logo.png                     # Canonical brand logo PNG
│   └── pipeline-flow.svg            # 5-phase automated architecture infographic
├── api/
│   ├── index.py                 # Vercel Serverless WSGI entrypoint
│   └── requirements.txt         # Pinned serverless dependencies
├── docs/                        # Complete technical documentation suite
│   ├── API.md                   # REST API contracts, routes, and JSON schemas
│   ├── ARCHITECTURE.md          # System architecture and developer handbook (this file)
│   ├── CODE_OF_CONDUCT.md       # Community participation standards
│   ├── CONTRIBUTING.md          # Contribution rules, coding standards, and PR workflows
│   ├── DASHBOARD.md             # Web UI guide, state sync, and view isolation
│   ├── DEPLOYMENT.md            # Cloud deployment guide (Vercel, Supabase, GitHub Actions)
│   ├── ENGINE.md                # Prefilter, screening, and drafting pipeline details
│   ├── GUIDE.md                 # User workflows, daily automation, and CLI usage
│   ├── JOB_HUNT.md              # Search strategies and ATS ecosystem breakdown
│   ├── LAUNCH_READINESS.md      # Launch audit and production readiness checklist
│   ├── METRICS.md               # Capacity, cost, and operational metrics
│   ├── MULTI_USER.md            # Multi-tenant batch execution architecture
│   ├── PRODUCT_ANALYSIS_WALKTHROUGH.md # Technical audit, external benchmarks & infrastructure constraints
│   ├── SETUP.md                 # Step-by-step installation and configuration guide
│   └── TROUBLESHOOTING.md       # Diagnostic guide for common errors and rate limits
├── jobhunt/                     # Core Python Package (0 Mypy errors across all source files)
│   ├── __init__.py              # Package exports and version metadata (__version__ = "2.3.0")
│   ├── auth.py                  # Supabase Auth, offline HMAC token verification (SUPABASE_JWT_SECRET), and @require_auth decorator
│   ├── billing.py               # Optional plan limits, entitlements, and Razorpay/Stripe webhook verifiers
│   ├── branding.py              # Env-driven app branding, URLs, and GitHub repo auto-detection
│   ├── catalog.py               # Normalized shared job catalog, ghost-job warnings, and SSRF-safe link checks
│   ├── clean.py                 # CLI tool for safely purging test fixtures and transient stores
│   ├── cli.py                   # Command-line interface dispatcher (run, multi-run, check, applied, stats, profile, web, verify, clean, eval)
│   ├── cli_args.py              # CLI argument parser builder utilities
│   ├── digest.py                # Responsive HTML email digest builder with inline CSS and logo guard
│   ├── docx_parser.py           # Pure-stdlib DOCX resume parser with zip-bomb and XML entity guards
│   ├── email_providers.py       # Pluggable email delivery (resend -> brevo -> smtp -> console), RFC 8058 & Svix verification
│   ├── eval.py                  # Feedback dataset export and threshold evaluation CLI helpers
│   ├── fetch.py                 # Job dataclass and unified ATS scraping orchestrator
│   ├── llm.py                   # Candidate screening, kit drafting prompts, and resilient JSON parsers
│   ├── llm_utils.py             # Grounded timeline YoE, canonical skills, role synthesis & name sanitization
│   ├── mailer.py                # SMTP client with thread-safe SMTPSession reuse, env-backed MAX_DAILY_SEND=50000, and upstream quota detection
│   ├── memory.py                # Supabase REST client with tenant-isolated Row-Level Security & automated 30-day log pruning (prune_pipeline_runs)
│   ├── memory_codec.py          # Candidate profile schema encoding & validation
│   ├── mock.py                  # Offline mock ATS fixtures for zero-network testing
│   ├── multi.py                 # Single-pass multi-tenant batch crawler and dispatcher
│   ├── observability.py         # Optional JSON structured logging, Sentry, and PostHog event helpers
│   ├── parsers/                 # Dedicated modular ATS parser implementations (9 ATS engines)
│   │   ├── __init__.py          # Central parser registry & discovery
│   │   ├── ashby.py             # Ashby JSON API parser
│   │   ├── bamboohr.py          # BambooHR JSON API parser
│   │   ├── breezy.py            # Breezy HR JSON API parser
│   │   ├── detector.py          # Dynamic ATS endpoint sniffing & board auto-detection
│   │   ├── greenhouse.py        # Greenhouse JSON API parser with entity decoding
│   │   ├── lever.py             # Lever JSON API parser with epoch timestamp normalization
│   │   ├── models.py            # Parser interface contracts & data models
│   │   ├── pinpoint.py          # Pinpoint JSON API parser
│   │   ├── recruitee.py         # Recruitee JSON API parser
│   │   ├── registry.py          # Factory registration pattern
│   │   ├── smartrecruiters.py   # SmartRecruiters JSON API parser
│   │   ├── utils.py             # HTML stripping & resilient date conversion utilities
│   │   └── workable.py          # Workable JSON API parser
│   ├── prefilter.py             # Deterministic regex title, location, and date prefiltering
│   ├── preflight.py             # Diagnostic preflight self-checks (`jobhunt check`)
│   ├── providers.py             # Strategy pattern LLM clients (Gemini, Claude, Groq, Ollama)
│   ├── providers_throttle.py    # Adaptive token pacing & circular multi-key rate limiters
│   ├── runs.py                  # Idempotent async run ledger (qstash / github_actions / local) & QStash JWT verifier
│   ├── store.py                 # Local JSON state store with sliding window pruning, file locks & CSV export
│   ├── store_paths.py           # Cross-platform state store path resolvers & atomic swap helpers
│   ├── verify.py                # Live ATS endpoint auditor CLI tool
│   └── web/                     # Modular Flask Web Dashboard Backend
│       ├── __init__.py          # Application Factory (create_app), error handlers, and security headers
│       ├── state.py             # Circular SSE streaming log buffers and process state
│       └── routes/              # Modular Flask Blueprints
│           ├── account.py       # Account export/deletion, email verify, unsubscribe, webhooks, runs & admin overview
│           ├── billing.py       # Optional billing status, checkout gate & Razorpay/Stripe webhooks
│           ├── views.py         # Landing view, dashboard shell, health checks, legal pages, logo & favicon
│           ├── jobs.py          # Jobs API, feedback, link checks, catalog preview, custom boards & CSV export
│           ├── profile.py       # Profile CRUD, notification settings, Resume Studio (PDF/DOCX/TXT)
│           └── pipeline.py      # Live on-demand pipeline runner, sync heartbeat, and SSE stream
├── static/                      # Frontend Assets
│   ├── css/
│   │   └── style.css            # Responsive pure Flexbox light mode design system
│   └── js/
│       ├── app.js               # SPA client controller, sync, token refresh & job board pagination
│       └── modules/
│           └── product_v2.js    # Legal footer, feedback/export/deletion modals & admin overview modal
├── supabase/                    # Database Architecture
│   ├── schema.sql               # Atomic PostgreSQL schema: 9 tables, dual-safe RLS, triggers & indexes
│   ├── migrations/              # Ordered SQL migrations (002, 003, 004)
│   └── teardown.sql             # Atomic, cascade-safe database reset and migration teardown script
├── templates/                   # Jinja2 HTML Templates
│   ├── index.html               # Main shell template with favicon tags, font preloads & pinned Supabase SDK
│   ├── legal/                   # Privacy, Terms & Data Deletion pages
│   └── partials/                # Modular UI partials
│       ├── add_company.html     # Custom ATS board ingestion modal (+ Add Board)
│       ├── add_job.html         # Manual job opportunity entry modal
│       ├── dashboard.html       # Executive dashboard layout, sidebar, workflow guide banner, job board
│       ├── kit_inspect.html     # Application kit modal with 1-click copy buttons
│       ├── landing.html         # Public landing hero and sign-in card
│       ├── navbar.html          # Navigation header, brand mark, and user context pill
│       ├── onboarding.html      # Legacy setup stub maintained for DOM backwards compatibility (wizard removed)
│       └── profile_settings.html # 3-step settings modal: (1) Resume & automatic AI extraction, (2) Criteria review, (3) Alerts & Save
├── tests/                       # Automated Test Suite (696 passing tests: 689 unit/integration + 7 Playwright E2E, 90.58% coverage)
│   ├── conftest.py              # Pytest fixtures, mock state, and thread-safe provider reset
│   ├── test_production_readiness_hardening.py # Thread-safe API keys, prompt isolation, alias caching, mailer RFC headers
│   ├── test_coverage_90_perfection.py # Strict >=90% line coverage enforcement & edge case hardening
│   ├── test_resume_accuracy.py  # Grounded timeline YoE, fresher clamping & canonical skills
│   ├── test_browser_playwright.py # End-to-end headless Chromium browser tests
│   ├── test_api_jobs_stage.py   # Application pipeline stage transitions and email test endpoint
│   ├── test_app.py              # Web application factory, routes, static asset delivery
│   ├── test_auth.py             # View state isolation, JWT verification, and auth guards
│   ├── test_digest_mailer.py    # Email digest generation, responsive CSS, and logo guards
│   ├── test_flow_perfection.py  # End-to-end multi-provider and multi-tenant flows
│   ├── test_full_suite_perfection.py # Cross-subsystem integration validation
│   ├── test_providers.py        # LLM provider rotation, throttling, and fallback cascades
│   ├── test_schema_sql.py       # Supabase schema and teardown SQL integrity and symmetry validation
│   ├── test_deployment_manifests.py # Vercel, API, .env.example, and CI/CD workflow validation
│   └── ...                      # Comprehensive coverage across fetch, memory, store, etc.
├── app.py                       # Local Flask development server bootstrap
├── auto.py                      # Stable root automation entry point
├── companies.yaml               # Curated database of target companies and ATS platform slugs
├── config.example.yaml          # Template configuration file with full parameter documentation
├── scripts/                     # Cross-platform launchers and scheduled-task helpers
│   ├── run.bat / run.sh         # 1-click pipeline launchers
│   ├── apply.bat / apply.sh     # Application status helpers
│   └── setup_daily_task.bat     # Windows scheduled-task setup
├── pyproject.toml               # PEP 517/621 package specification, ruff, mypy, and pytest configs
├── requirements.txt             # Core pinned dependencies
└── vercel.json                  # Vercel serverless routing configuration
```

---

## Architectural Design Patterns

### 1. Application Factory Pattern (`jobhunt.web.create_app`)
The web backend avoids global application instances by utilizing Flask's Application Factory pattern:
- Enables isolated testing with custom in-memory configurations.
- Attaches modular Blueprints (`views_bp`, `jobs_bp`, `profile_bp`, `pipeline_bp`).
- Configures security headers (`Content-Security-Policy`, `Permissions-Policy`, `X-Content-Type-Options`) and rate limiters (`flask-limiter`).

### 2. Strategy Pattern for AI Intelligence (`jobhunt.providers`)
The `Provider` abstract base class decouples pipeline logic from specific model SDKs:
- **`GeminiProvider`**: Primary production engine with circular multi-key alternation (`_GEMINI_KEY_COUNTER`), per-key AIMD adaptive throttling (`5.0s` / `12 RPM` baseline), and dynamic fallback cascades (`gemini-3.5-flash` $\rightarrow$ `gemini-flash-latest` $\rightarrow$ `gemini-flash-lite-latest`).
- **`AnthropicProvider`**: Optional Anthropic Claude integration supporting native PDF document blocks (`LLM_PROVIDER=anthropic`).
- **`GroqProvider`**: Fast inference via Groq (`LLM_PROVIDER=groq`, subclasses `OpenAICompatProvider`).
- **`OllamaProvider`**: 100% offline, local inference (`LLM_PROVIDER=ollama`).
- **`OpenAICompatProvider`**: Standard `/chat/completions` endpoint integration (`LLM_PROVIDER=openai-compatible`, uses `LLM_BASE_URL` + `GROQ_API_KEY`).

### 3. Dual Storage Abstraction (`Store` vs `SupabaseMemory`)
The storage layer adapts transparently based on environment configuration:
- **Local Mode (`Store` — `seen.json` + `tracker.csv`)**: Database-free JSON store with atomic swap writes for personal desktop workflows.
- **Cloud Mode (`SupabaseMemory`)**: PostgreSQL backend utilizing client JWT tokens for Row-Level Security (RLS), enabling multi-user deployments where each candidate's data is isolated.

### 4. Extensible ATS Crawler Registry (`@register_ats`)
Adding support for a new ATS requires decorating a parser in `jobhunt/parsers/` with `@register_ats(name, url_template)`:
```python
@register_ats("greenhouse", "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")
def parse_greenhouse(slug: str, company: str, body: Any) -> list[Job]:
    ...
```
The registry prevents unintended duplicate registrations with warnings, handles URL auto-detection via `detect_ats_from_url()`, and supports paginated fetching for enterprise platforms (SmartRecruiters offset pagination, Workable cursor pagination) alongside multi-currency salary extraction (`extract_salary_hint`).

---

## Application Stage State Machine

Opportunities follow a strict 5-stage lifecycle managed through `POST /api/jobs/stage`:

```text
[to_apply] ──► [applied] ──► [interviewing] ──► [offer]
      │             │               │              │
      ▼             ▼               ▼              ▼
  [rejected]   [rejected]      [rejected]     [rejected]
```

- **`to_apply`**: Discovered high-fit posting; application kit generated and awaiting user review.
- **`applied`**: Application submitted by user. Automatically activates the 4-day follow-up nudge timer.
- **`interviewing`**: Screening or technical interview in progress.
- **`offer`**: Job offer received.
- **`rejected`**: Position closed or candidate archived.

---

## Developer Quick-Start (< 2 Minutes)

### 1. Environment Setup
```bash
# Clone repository
git clone https://github.com/tanish-jain-225/job-hunter.git
cd job-hunter

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -e ".[dev,web]"
```

### 2. Configure Environment
```bash
cp .env.example .env
# Edit .env and insert your Google Gemini API key:
# GEMINI_API_KEY=AIzaSy...
```

### 3. Run Development Server
```bash
python app.py
# Server starts at http://localhost:5000 with live UI and REST API
```

### 4. Run Test Suite & Quality Checks
```bash
# Run the complete automated test suite
pytest -q

# Run static type checker
mypy jobhunt

# Run linter
ruff check .
```

---

## Security & Tenant Isolation Model

1. **Row-Level Security (RLS)**: Enforced at the PostgreSQL level using normalized email claims in the current schema. Immutable `auth.users.id` tenancy is planned hardening, not the current database contract.
2. **Service Role Isolation**: Administrative batch execution (`jobhunt multi-run`) uses the Supabase service role key strictly during cron runs; web requests strictly pass user JWT tokens.
3. **No PDF Persistence**: Resumes uploaded to Resume Studio are parsed in-memory and discarded. Raw PDFs are never stored on disk or cloud buckets.
4. **Token Security**: Query-string tokens are blocked. Requests use Bearer headers or supported Supabase cookies; the browser client currently persists its Supabase session in browser storage.

---

## Related Documentation

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[README.md](../README.md)** — Project homepage, architecture diagrams & live links.
- **[GUIDE.md](GUIDE.md)** — Personal utility & cloud automation workflows.
- **[SETUP.md](SETUP.md)** — Step-by-step local and production setup.
- **[API.md](API.md)** — Complete REST API reference.
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Production deployment on Vercel & Supabase.
- **[METRICS.md](METRICS.md)** — Operational capacity, storage equilibrium, and cost economics.
- **[LAUNCH_READINESS.md](LAUNCH_READINESS.md)** — Launch audit and production readiness checklist.
