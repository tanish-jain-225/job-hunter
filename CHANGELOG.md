# Changelog

All notable changes to **Job Hunter** are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [3.1.0] — 2027-01-02

### Auto-Activating Razorpay Monetization, Deep Security Audit & Responsive Polish
- **Security & Database (`supabase/migrations/007_*.sql`, `008_*.sql`)**: Closed Stripe Billing Portal IDOR, Razorpay `/api/billing/verify` escalation & replay (both order & subscription server-side checks + atomic replay guard), Postgres `42P10` (`UNIQUE (run_id)` constraint), RLS email pre-claim / cross-user Auth deletion (`WITH CHECK` + trigger locking `plan_tier`, `auth_user_id`, `notification_email_verified`, `email_suppressed`), and revoked direct `DELETE` on `user_pipeline_runs` from `authenticated`.
- **Hardened Billing & Limits (`jobhunt/billing.py`, `jobhunt/web/routes/billing.py`, `jobhunt/multi.py`, `jobhunt/memory.py`)**: `BILLING_ENABLED` defaults to `auto` (activates with full provider + webhook keys), auto-detects `rzp_test_*` vs `rzp_live_*`, preserves `sub_xxx` ID on `payment.captured`, adds Stripe `invoice.paid` metadata parsing + `cancel_stripe_subscription()`, cumulative daily `usage_ledger` caps, UTC-day `max_daily_runs`, effective plan expiry checks, `GET /api/billing/history`, `POST /api/billing/verify`, `POST /api/billing/cancel`, and MRR/conversion KPIs in Admin Overview.
- **Backend Core Hardening (`fetch.py`, `multi.py`, `runs.py`, `email_providers.py`, `mailer.py`, `llm.py`, `views.py`, `web/__init__.py`)**: SSRF redirect-hop guard + pagination bounds + URL-encoded Workable tokens in `fetch_board()`; `escape_patterns=True` in `multi.py` (kills ReDoS); strict QStash JWT `iss` + `body` SHA-256 verification; Resend 15-min `403` domain circuit-breaker (fails over cleanly without false `console` success); case-insensitive repeated JD delimiter stripping; XML-escaped `/sitemap.xml` & CR/LF-safe `/robots.txt`; real SHA-256 `asset_hash()`; `parsed_from` `List-Unsubscribe` + stripped `<style>` in plain-text emails; `--send` on scheduled `multi` mode in `daily.yml`.
- **Frontend UI/UX, Accessibility & SEO (`templates/`, `static/`)**: Fixed Digest 401 Shadow DOM collision & sign-out leak; added `cdn.razorpay.com`/`*.razorpay.com` to CSP; global HTTP `402` Upgrade modal; Cancel confirmation dialog + checkout loading state; `sr-only` keyboard-accessible job-type/location inputs; Tab focus traps & Escape handling; `jh:kit-opened` race fix; dynamic `aria-selected`/`aria-pressed`; `<main>` landmark & labeled notes textarea; mobile `.form-grid-2` height & tap-target fixes; `1200×630` `og-card.png`, sized favicons, `/robots.txt`, `/sitemap.xml`, `/site.webmanifest`.
- **Showcase Docs & Sync**: Trimmed `README.md` (fixed `Workday → Pinpoint`), added `docs/README.md`, synced `LICENSE_AUDIT.md`, `API.md`, `BUYER_HANDOFF.md`, `GO_TO_MARKET.md`, `SALES_LISTING_PACKET.md`, `ZERO_COST_ENV_SETUP.md`, `OPERATIONS.md`, and `supabase/README.md`.

---

## [3.0.0] — 2027-01-02

### Commercial SaaS Readiness (`$0/mo` Free Mode Preserved)
- **Real Razorpay & Stripe checkout + Stripe portal (`jobhunt/billing.py`, `jobhunt/web/routes/billing.py`)**: Pure-`requests` order/session creation (no heavy SDKs), self-serve `POST /api/billing/portal`, and `plan_tier` priority + daily screening caps in `jobhunt/multi.py` when `BILLING_ENABLED=true`.
- **Webhook idempotency migration (`supabase/migrations/006_billing_webhook_idempotency.sql`)**: Applied live on Supabase with RLS enabled and `UNIQUE (provider, event_id)`; blocks duplicate/replayed mutations.
- **Real QStash dispatch & SaaS KPIs (`jobhunt/web/routes/account.py`, `jobhunt/memory.py`, `static/js/modules/product_v2.js`)**: Verified QStash callbacks dispatch queued runs via GitHub Actions; hashed `capture_event()` hooks on run/checkout/subscription events; zero-PII active user (`7d`/`30d`) and plan counts in Admin Overview.
- **Dynamic landing pricing & uptime probe (`templates/partials/landing.html`, `static/css/style.css`, `.github/workflows/uptime.yml`, `docs/GO_TO_MARKET.md`)**: Pricing grid rendered directly from `billing.PLAN_LIMITS` (shows Free Open Beta when `BILLING_ENABLED=false`); twice-daily synthetic health + catalog probe workflow.
- **New tests (`tests/test_scale_and_billing.py`)**: Checkout, portal, webhook dedupe/replay, QStash dispatch, 20x concurrent idempotent runs, tenant isolation, and hostile JSON fuzzing across all 9 ATS parsers.

---

## [2.5.0] — 2027-01-02

### Security, Privacy & Turnkey Sell-Readiness
- **PII scrubbed from public repo**: Replaced personal phone, email, city, name, and profile links in `tests/test_resume_accuracy.py`, `tests/test_resume_studio.py`, `tests/test_zero_env_ownership.py`, and `docs/OPERATIONS.md` with synthetic fixtures.
- **Hardened backend security**: Bounded streaming XML read in `jobhunt/docx_parser.py` (defeats spoofed-header zip bombs), strict `urlparse` + private/metadata IP blocking in `jobhunt/store_paths.py`, `allow_redirects=False` + 3 validated hops + neutral User-Agent in `jobhunt/verify.py`, production `FLASK_SECRET_KEY` fail-fast in `jobhunt/web/__init__.py`, and explicit `ALLOW_INSECURE_DEV_AUTH=true` gate (hard-blocked in prod) in `jobhunt/auth.py`.
- **Hardened frontend URL resolver**: Upgraded `resolveJobUrl()` in `static/js/app.js` with `new URL()`, case-insensitive `http:`/`https:`, quote/angle/control-char rejection, and `encodeURIComponent()` on fallback ATS slugs/IDs.
- **Code hygiene & startup**: Replaced all `68` silent `except: pass` blocks with explicit exception logging (`68 -> 0`), switched `jobhunt/__init__.py` to lazy `__getattr__` exports, and added `scripts/turnkey_deploy_check.py`.
- **Buyer data room & docs archive**: Added `COMMERCIAL_LICENSE.md`, `docs/LICENSE_AUDIT.md`, `docs/BUYER_HANDOFF.md`, and `docs/SALES_LISTING_PACKET.md`; archived pre-`v2.3.0` changelog/release history to `docs/archive/`.
- **Verification**: **`732` passing tests** (`90%` coverage), `0` Ruff errors, `0` Mypy errors (`57` source files), `0` silent `except: pass` blocks, `0` open Dependabot alerts.

---

## [2.4.1] — 2027-01-02

### Fixed & Added
- **Live `/api/catalog/preview` fallback (`jobhunt/memory.py`, `jobhunt/catalog.py`, `jobhunt/web/routes/jobs.py`)**: Queries active non-PII rows from Supabase `public.jobs` on serverless when local cache files are absent, returns both `jobs` and `sample`, supports `limit` up to `120`, and caches results for `60s`.
- **Dynamic fork bootstrap (`jobhunt/bootstrap.py`, `scripts/bootstrap.py`, `.github/workflows/setup-db.yml`, `jobhunt/cli.py`)**: One-command `.env` sync for static metadata (preserving existing co-owners when `CODEOWNERS_USERS` is unset), encrypted GitHub Actions Secrets, idempotent `supabase/schema.sql`, and Vercel env vars.
- **Performance & CI hardening (`.vercelignore`, `jobhunt/web/__init__.py`, `.github/workflows/codeql.yml`, `tests/test_browser_playwright.py`)**: Excluded non-runtime files from Vercel deploys, enabled `immutable` 1-year caching for hashed `/static/` assets, upgraded CodeQL Action to `@v4`, and replaced a flaky Playwright fixed sleep with `state="detached"`.
- **Ground-truth service alignment (`jobhunt/providers.py`, `jobhunt/runs.py`, `jobhunt/cli.py`, `jobhunt/multi.py`, `jobhunt/preflight.py`, `.github/workflows/daily.yml`, `.env.example`)**: Replaced deprecated Groq fallback defaults with live-verified models (`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`), wired `MAX_PER_DIGEST`, declared optional `run_id` input in `daily.yml`, recognized `GH_TOKEN`/`GITHUB_TOKEN` in `runs.resolve_queue_backend()`, removed noisy Sentry/PostHog preflight warnings and dead bootstrap keys, and reorganized `.env.example` into 5 duplicate-free tiers.
- **Docs (`SECURITY.md`, `docs/ZERO_COST_ENV_SETUP.md`, `README.md`, `RELEASE_NOTES.md`)**: Aligned version badges/notes to `v2.4.1` and documented least-privilege `GH_TOKEN` scopes and optional service caveats.

---

## [2.4.0] — 2027-01-02

### Added (Company-Grade Repository & Complete Product UX)
- **Live Product v2 UI (`static/js/modules/product_v2.js`, `templates/partials/landing.html`, `static/css/style.css`)**:
  - Injected **Link Health & Relevance Feedback** bar inside `#kit-modal` (`Check Link Live` via `/api/jobs/verify-link` and `Relevant` / `Not a Fit` / `Ghost / Stale` via `/api/jobs/feedback`).
  - Added public **Browse Live Public Roles** modal on the landing page backed by `GET /api/catalog/preview` with search, ATS filter, and `45d+` ghost-job badge.
  - Added `$0/mo` client-side **HaveIBeenPwned k-anonymity password check** & strength meter on `#form-signup` (only first 5 SHA-1 hex chars leave the browser; added `https://api.pwnedpasswords.com` to CSP `connect-src`).
- **Persistent Serverless Runs & Billing Hooks (`supabase/migrations/005_runs_idempotency_key.sql`, `jobhunt/memory.py`, `jobhunt/runs.py`, `jobhunt/web/routes/jobs.py`, `jobhunt/web/routes/pipeline.py`)**:
  - Applied migration `005` adding `idempotency_key` + partial unique index on `public.user_pipeline_runs`, backed `/api/runs` with Supabase (local fallback intact), and wired `billing.check_entitlement()` into `/api/companies/add` and `/api/run` when `BILLING_ENABLED=true`.
- **Company-Grade Repository Standards**:
  - Added `.dockerignore`, `.pre-commit-config.yaml`, root `CONTRIBUTING.md` & `CODE_OF_CONDUCT.md`, `.github/ISSUE_TEMPLATE/config.yml`, **CodeQL SAST** (`.github/workflows/codeql.yml` for Python + JS), tag-triggered **Release build workflow** (`.github/workflows/release.yml` with sdist/wheel + `SHA256SUMS.txt`), `supabase/README.md`, `docs/OPERATIONS.md`, and 3 Architecture Decision Records under `docs/adr/`.
  - Cleaned stray test files from repo root and added session-scoped cleanup in `tests/conftest.py`; merged duplicate `@media (max-width: 480px)` CSS blocks; deduplicated `RELEASE_NOTES.md`; updated GitHub repo description to factual copy.
- **Verification**: **`705` tests** (`698` unit/integration + `7` Playwright E2E), `>=90%` coverage (`90.52%`), `0` Ruff errors, `0` Mypy errors (`54` source files).

---

## [2.3.0] — 2027-01-02

### Changed & Security
- **Dropped EOL Python 3.9 (`pyproject.toml`, `.github/workflows/ci.yml`, `uv.lock`)**: Updated `requires-python = ">=3.10"`, `[tool.ruff] target-version = "py310"`, and CI matrix to Python `3.10`, `3.11`, `3.12`. Regenerated `uv.lock` (`114` → `73` resolved packages), eliminating all remaining Python 3.9-only legacy pins (`anyio 4.12.1`, `pypdf 6.21.4`, `pytest 8.4.2`, `requests 2.32.5`, `urllib3 2.6.3`) and clearing the final 10 open Dependabot alerts (`53` → `0`).
- **Cleanup & Test Isolation**: Removed unused constants (`WEBSITE_URL`, `LOGO_URL` in `jobhunt/digest.py`; `_FENCE_OPEN`, `_FENCE_CLOSE` in `jobhunt/llm.py`), cleared class-level mock stores per test in `tests/test_e2e_live_comprehensive.py`, and synced all version badges/docs to `v2.3.0`.

---

Older releases (v1.0.0–v2.2.0) are archived in [docs/archive/CHANGELOG_PRE_V2_3.md](docs/archive/CHANGELOG_PRE_V2_3.md).

[3.0.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v3.0.0
[2.5.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.5.0
[2.4.1]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.4.1
[2.4.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.4.0
[2.3.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.3.0
[2.2.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.2.0
[2.1.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.1.0
[2.0.2]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.0.2
[2.0.1]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.0.1
[2.0.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v2.0.0
[1.2.5]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.2.5
[1.2.4]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.2.4
[1.2.3]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.2.3
[1.2.2]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.2.2
[1.2.1]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.2.1
[1.2.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.2.0
[1.1.8]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.1.8
[1.1.7]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.1.7
[1.0.7]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.0.7
[1.0.6]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.0.6
[1.0.5]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.0.5
[1.0.4]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.0.4
[1.0.3]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.0.3
[1.0.0]: https://github.com/tanish-jain-225/job-hunter/releases/tag/v1.0.0
