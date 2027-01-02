# 🚀 Release Notes — Job Hunter

<p align="center">
  <a href="https://github.com/tanish-jain-225/job-hunter/releases/tag/v3.1.0"><img src="https://img.shields.io/badge/Release-v3.1.0-0ea5e9?style=for-the-badge&logo=github&logoColor=white" alt="Latest Release v3.1.0"></a>
  <a href="https://github.com/tanish-jain-225/job-hunter/actions"><img src="https://img.shields.io/badge/tests-passing-success?style=for-the-badge&logo=pytest&logoColor=white" alt="Tests"></a>
  <a href="https://github.com/tanish-jain-225/job-hunter"><img src="https://img.shields.io/badge/coverage-90%25%2B-brightgreen?style=for-the-badge&logo=pytest&logoColor=white" alt="Coverage"></a>
  <a href="https://python.org"><img src="https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python Version"></a>
</p>

> **Current Release**: `v3.1.0` | **Release Date**: January 2, 2027
>
> **Quick Links**: [GitHub Release v3.1.0](https://github.com/tanish-jain-225/job-hunter/releases/tag/v3.1.0) &bull; [Go-To-Market](docs/GO_TO_MARKET.md) &bull; [Buyer Handoff](docs/BUYER_HANDOFF.md) &bull; [Changelog](CHANGELOG.md) &bull; [Live Demo](https://job-hunter-web-board.vercel.app)

---

## [v3.1.0] - 2027-01-02

### Auto-Activating Razorpay Monetization, Security Hardening & Responsive Launch Polish
* **Billing & Database Security**: Closed Stripe Portal IDOR, Razorpay verify escalation/replay, Postgres `42P10` (`UNIQUE (run_id)`), and RLS `WITH CHECK`/privileged-column mutation holes (`migrations/007` & `008` applied live on Supabase with `0` table/policy lints). Added `BILLING_ENABLED=auto`, Test/Live prefix detection, `/api/billing/verify`, `/api/billing/cancel`, `/api/billing/history`, `usage_ledger` daily screening caps, and MRR/conversion Admin KPIs.
* **Backend Core Hardening**: SSRF redirect-hop guards in `fetch_board()`, `escape_patterns=True` in `multi.py` (ReDoS fix), strict QStash JWT `iss` + `body` checks, Resend 15-min `403` domain circuit-breaker (safe failover without false `console` success), hardened JD delimiter stripping, XML-escaped `/sitemap.xml`, real SHA-256 `asset_hash()`, and `--send` on scheduled `multi` mode in `daily.yml`.
* **UI/UX, Accessibility & SEO**: Fixed Digest 401 Shadow DOM collision & sign-out leak, Razorpay CSP (`cdn.razorpay.com`/`*.razorpay.com`), global HTTP `402` Upgrade modal, Cancel confirmation + checkout loading states, `sr-only` keyboard-accessible inputs, `aria-selected`/`aria-pressed`, mobile `.form-grid-2` & tap-target fixes, `1200×630` OG card, sized favicons, `/robots.txt`, `/sitemap.xml`, and `/site.webmanifest`.

---

## [v3.0.0] - 2027-01-02

### Commercial SaaS Edition (`$0/mo` Free Mode Default)
* **Monetization & Idempotency**: Live Razorpay Order (INR) and Stripe Checkout/Portal (USD) REST integrations, migration `006_billing_webhook_idempotency.sql` applied live on Supabase, webhook replay/duplicate protection, and plan priority/quotas in `multi.py`.
* **Ops, Analytics & UX**: Real QStash dispatch, hashed funnel events (`capture_event`), zero-PII SaaS KPIs in Admin Overview, dynamic landing pricing driven by `PLAN_LIMITS`, twice-daily free `.github/workflows/uptime.yml` probe, and `docs/GO_TO_MARKET.md`.
* **Verification**: Full unit, E2E, concurrency, replay, and 9-parser fuzz test suite passing.

---

## [v2.5.0] - 2027-01-02

### Security Hardening, Zero Silent Exceptions & Buyer-Ready Data Room
* **Security & Privacy**: Scrubbed all personal PII from public tests/docs; added bounded streaming DOCX zip-bomb protection, strict `urlparse` + private/metadata IP sanitizer in both backend (`store_paths.py`) and frontend (`static/js/app.js`), redirect-hop SSRF guards in `verify.py`, production `FLASK_SECRET_KEY` fail-fast, and gated dev JWT fallback (`ALLOW_INSECURE_DEV_AUTH=true`, blocked in prod).
* **Reliability & Performance**: Eliminated all `68` silent `except: pass` blocks (`68 -> 0`), added lazy `__getattr__` exports in `jobhunt/__init__.py`, and shipped `scripts/turnkey_deploy_check.py`.
* **Data Room & Docs Archive**: Added `COMMERCIAL_LICENSE.md`, `docs/LICENSE_AUDIT.md`, `docs/BUYER_HANDOFF.md`, and `docs/SALES_LISTING_PACKET.md`; archived pre-`v2.3.0` history into `docs/archive/`.
* **Verification**: **732 passed tests** (`90%` coverage), `0` Ruff errors, `0` Mypy errors (`57` files), `0` open Dependabot alerts.

---

## [v2.4.1] - 2027-01-02

### Live Catalog Reliability, Dynamic Bootstrap, Caching & Ground-Truth Alignment
* **Live Catalog & Caching**: Backed `/api/catalog/preview` with Supabase `public.jobs` (non-PII active columns, `jobs` + `sample` response parity, clamped `limit` up to `120`) and a bounded 60-second in-process TTL cache; added `.vercelignore` and immutable 1-year `Cache-Control` for content-hashed `/static/` assets.
* **Dynamic `.env` Bootstrap**: Added `jobhunt/bootstrap.py`, `scripts/bootstrap.py`, `jobhunt bootstrap` CLI command, and conditional `.github/workflows/setup-db.yml` so forks can automate metadata, encrypted GitHub Secrets, idempotent Supabase schema setup, and Vercel env vars without committing `.env` (preserving co-owners when `CODEOWNERS_USERS` is unset).
* **Ground-Truth Fixes**: Upgraded CodeQL Action to `@v4`, replaced fixed sleep in Playwright delete test with `state="detached"`, updated Groq fallback defaults to live-verified models (`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-120b`), wired `MAX_PER_DIGEST` env override, added optional `run_id` input to `daily.yml`, recognized `GH_TOKEN`/`GITHUB_TOKEN` in `runs.resolve_queue_backend()`, removed dead keys/checks from `bootstrap.py` & `preflight.py`, and reorganized `.env.example` into 5 duplicate-free tiers.
* **Documentation**: Updated `SECURITY.md` with least-privilege `GH_TOKEN` guidance and clarified optional service caveats in `docs/ZERO_COST_ENV_SETUP.md`.

---

## [v2.4.0] - 2027-01-02

### Complete Product UX, Persistent Runs & Company-Grade Repository Standards
* **Live v2 UI Features**: Visible **Link Health & Relevance Feedback** bar inside `#kit-modal` (`Check Link Live` + `Relevant` / `Not a Fit` / `Ghost / Stale`), public **Browse Live Public Roles** modal backed by `/api/catalog/preview`, and `$0/mo` client-side **HaveIBeenPwned k-anonymity password check** + strength meter on signup.
* **Persistent Serverless Runs & Billing Hooks**: Migration `005_runs_idempotency_key.sql` applied live on Supabase, `/api/runs` backed by `public.user_pipeline_runs` with local fallback, and `billing.check_entitlement()` wired into `/api/companies/add` & `/api/run` when `BILLING_ENABLED=true`.
* **Company-Grade Repo Hygiene**: Added `.dockerignore`, `.pre-commit-config.yaml`, root `CONTRIBUTING.md` & `CODE_OF_CONDUCT.md`, `.github/ISSUE_TEMPLATE/config.yml`, **CodeQL SAST** (`codeql.yml`), tag-triggered **Release build workflow** (`release.yml`), `supabase/README.md`, `docs/OPERATIONS.md`, 3 ADRs in `docs/adr/`, root test-artifact cleanup, merged `@media (max-width: 480px)` CSS, deduplicated `RELEASE_NOTES.md`, and factual GitHub repo description.
* **Verification**: **705 tests** (`698` unit/integration + `7` Playwright E2E), `>=90%` coverage (`90.52%`), `0` Ruff errors, `0` Mypy errors (`54` source files), `0` open Dependabot alerts.

---

## [v2.3.0] - 2027-01-02

### Zero Open Dependabot Advisories & Python 3.10–3.12 Baseline
* **Dropped EOL Python 3.9**: Updated `requires-python = ">=3.10"`, `[tool.ruff] target-version = "py310"`, and CI matrix to Python `3.10`, `3.11`, `3.12`.
* **Minimal, Fully Patched Lockfile (`uv.lock`)**: Dropped from `114` → `73` resolved packages, removing every legacy Python 3.9 pin (`anyio 4.12.1`, `pypdf 6.21.4`, `pytest 8.4.2`, `requests 2.32.5`, `urllib3 2.6.3`).
* **Dead-Code & Test Cleanup**: Removed unused constants (`WEBSITE_URL`, `LOGO_URL`, `_FENCE_OPEN`, `_FENCE_CLOSE`) and reset shared mock dicts per test in `tests/test_e2e_live_comprehensive.py`.

---

Older release notes (pre-v2.3.0) are archived in [docs/archive/RELEASE_NOTES_PRE_V2_3.md](docs/archive/RELEASE_NOTES_PRE_V2_3.md).
