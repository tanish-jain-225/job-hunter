<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="90" height="90">
</p>

# Contributing to Job Hunter

Thank you for your interest in contributing to `jobhunt`! This guide covers local development setup, test execution, code quality standards, and architectural conventions.

>  *For the technical audit & market benchmarks, see [PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md).*  
>  *For user setup instructions, see [SETUP.md](SETUP.md).*  
>  *For the personal utility usage guide, see [GUIDE.md](GUIDE.md).*  
>  *For the web dashboard and REST API, see [DASHBOARD.md](DASHBOARD.md).*  
>  *For system architecture and developer handbook, see [ARCHITECTURE.md](ARCHITECTURE.md).*  
>  *For the scoring and matching engine, see [ENGINE.md](ENGINE.md).*  
>  *For multi-user settings, see [MULTI_USER.md](MULTI_USER.md).*  
>  *For troubleshooting guidelines, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).*  
>  *For architectural design specifications, see [JOB_HUNT.md](JOB_HUNT.md).*

---

## Development Setup

1. **Clone the repository**:
   ```bash
   git clone https://github.com/tanish-jain-225/job-hunter.git
   cd job-hunter
   ```

2. **Create and activate a virtual environment**:
   ```bash
   python -m venv .venv
   
   # Windows
   .venv\Scripts\activate

   # macOS/Linux
   source .venv/bin/activate
   ```

3. **Install editable package with development dependencies**:
   ```bash
   pip install -e ".[dev]"
   ```

---

## Running Tests & Quality Checks

### 1. Test Suite (pytest)
Run the full unit, integration, and headless Playwright E2E test suite without any network requests or API keys (689 unit/integration tests + 7 Playwright E2E = 696 tests, 0 skipped, 90.58% coverage — `python run_tests.py` automatically installs Chromium if missing):
```bash
pytest
```
Run with complete coverage reporting:
```bash
pytest --cov=jobhunt --cov-report=term-missing --cov-fail-under=90
```

### 2. Linting & Code Style (Ruff)
```bash
ruff check .
```

### 3. Static Type Checking (Mypy)
```bash
mypy jobhunt
```

### 4. Dry Run Verification
Validate the pipeline offline using bundled fixtures:
```bash
jobhunt run --mock --scorer keyword
```

---

## Architecture & Layout

```text
jobhunt/
  ├── __init__.py       # Package version & public symbols
  ├── auth.py           # Supabase Auth, JWT verification & @require_auth decorator
  ├── billing.py        # Optional plan limits, entitlements & Razorpay/Stripe webhook verifiers
  ├── branding.py       # Env-driven app branding, URLs & GitHub repo auto-detection
  ├── catalog.py        # Shared normalized catalog, ghost-job warnings & SSRF-safe link checks
  ├── clean.py          # Temporary file and test store cleanup utility
  ├── cli.py            # CLI argument parsing and subcommand dispatcher
  ├── cli_args.py       # Reusable CLI argument parser builders
  ├── digest.py         # Responsive HTML email digest generator
  ├── docx_parser.py    # Pure-stdlib DOCX resume extractor with zip-bomb & XML entity guards
  ├── email_providers.py # Pluggable email delivery (resend -> brevo -> smtp -> console) & Svix verification
  ├── eval.py           # Feedback dataset export & threshold evaluation helpers
  ├── fetch.py          # Job dataclass & unified ATS scraping orchestrator
  ├── llm.py            # Screening, drafting, profile generation & forgiving JSON parser
  ├── llm_utils.py      # Shared LLM serialization and prompt formatting helpers
  ├── mailer.py         # SMTP email delivery client
  ├── memory.py         # Supabase PostgreSQL client with strict tenant isolation (RLS)
  ├── memory_codec.py   # Candidate profile schema encoding & validation
  ├── mock.py           # Native ATS fixtures for testing & offline dry runs
  ├── multi.py          # Single-pass multi-tenant batch execution engine
  ├── observability.py  # Optional JSON structured logging, Sentry & PostHog helpers
  ├── parsers/          # Modular ATS parsers (Greenhouse, Lever, Ashby, Workable, SmartRecruiters, BambooHR, Recruitee, Breezy, Pinpoint)
  ├── prefilter.py      # Pre-LLM deterministic title/location/age filtering
  ├── preflight.py      # Diagnostic self-checks (`jobhunt check`)
  ├── providers.py      # Swappable LLM clients (Gemini, Anthropic, Groq, OpenAI-compat, Ollama)
  ├── providers_throttle.py # Multi-key circular rate limiters & pacing
  ├── runs.py           # Idempotent async run ledger (qstash / github_actions / local) & QStash JWT verifier
  ├── store.py          # seen.json state management & CSV exporter
  ├── store_paths.py    # Path resolution and atomic write helpers
  ├── verify.py         # Live ATS career board auditor
  └── web/              # Modular Flask Web Dashboard & REST API
      ├── __init__.py   # Application Factory (create_app), error handlers & security headers
      ├── state.py      # Thread-safe pipeline execution state & context resolution
      └── routes/       # Modular Flask Blueprints
          ├── account.py # Account export/deletion, email verify, unsubscribe, webhooks, runs & admin overview
          ├── billing.py # Optional billing status, checkout gate & Razorpay/Stripe webhooks
          ├── views.py  # Landing UI, dashboard, health check, legal pages, logo, auth config
          ├── jobs.py   # Jobs API, feedback, link checks, catalog preview, custom job additions, CSV export
          ├── profile.py # Candidate profile, notification settings & Resume Studio PDF/DOCX/TXT parser
          └── pipeline.py # Trigger run, sync heartbeat, execution history, HTML digest
```

---

## Code Guidelines & Principles

1. **Separation of Parsing and I/O**:
   - HTTP fetching must be kept separate from ATS response parsing.
   - Parsers in `jobhunt/parsers/` accept decoded JSON data structures (`dict`/`list`) and return `list[Job]`. This allows offline testing via `mock.py`.

2. **Cost & Rate Guardrails**:
   - Never call an LLM before passing deterministic regex and location filtering in `prefilter.py`.
   - Screening batches jobs together to minimize tokens.

3. **Error Resilience**:
   - Network errors or bad responses from a single board or LLM batch must never crash the entire run.
   - Parse functions handle malformed JSON and model preamble noise forgivingly (`llm.parse_json`).

4. **Adding an ATS Adapter**:
   - Create `jobhunt/parsers/<ats_name>.py` and decorate `parse_<ats_name>(slug: str, company: str, body: Any) -> list[Job]` with `@register_ats("<ats_name>", "<url_template>")`.
   - Import the module in `jobhunt/parsers/__init__.py` (or rely on auto-discovery) and register any URL sniffing pattern in `jobhunt/parsers/detector.py`.
   - Add fixtures in `mock.py` and tests in `tests/test_parsers.py`.

---

## Documentation Links

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — System architecture, module breakdown, and data pipelines.
- **[SETUP.md](SETUP.md)** — Beginner installation guide.
- **[GUIDE.md](GUIDE.md)** — Personal utility & cloud automation guide.
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Free-tier cloud production deployment guide.
- **[DASHBOARD.md](DASHBOARD.md)** — Web dashboard and REST API.
- **[ENGINE.md](ENGINE.md)** — Scoring and matching engine details.
- **[MULTI_USER.md](MULTI_USER.md)** — Multi-user setup strategies.
- **[TROUBLESHOOTING.md](TROUBLESHOOTING.md)** — Setup troubleshooting.
- **[JOB_HUNT.md](JOB_HUNT.md)** — Original prompt & technical requirements specification.
- **[README.md](../README.md)** — Project homepage.

