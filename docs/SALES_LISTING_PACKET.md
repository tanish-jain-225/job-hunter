# Technical Overview & Listing Packet

Factual summary suitable for technical buyers or marketplaces (Acquire.com / Microns / Flippa). Verify live metrics immediately before publishing any listing.

## One-Line Summary
**Job Hunter** is a Python/Flask + Supabase + vanilla JS job discovery and application-prep SaaS that crawls 111 public ATS boards across 9 parsers, excludes ineligible postings with deterministic rules before any LLM call, scores unseen matches, drafts tailored application kits, and keeps every application decision human-controlled.

## Verified Architecture Highlights
- **Zero-build frontend:** Vanilla HTML/CSS/JS (`45.7 KB` gzipped JS, `16.7 KB` gzipped CSS, immutable 1-year caching on content-hashed URLs), pinned `@supabase/supabase-js@2.49.1` with SRI, sandboxed digest preview iframe, client-side HaveIBeenPwned k-anonymity password check.
- **Hardened Python backend (`3.10–3.12`):** Flask blueprints, lazy top-level package exports, production `FLASK_SECRET_KEY` fail-fast, cookie-auth CSRF origin guard, bounded streaming DOCX zip-bomb guard, strict `urlparse` + private/metadata IP sanitizer, redirect-hop SSRF verification, zero silent `except: pass` blocks.
- **Multi-tenant cloud stack:** Vercel serverless WSGI + Supabase PostgreSQL (`9` RLS tables) + Upstash Redis rate limiting + GitHub Actions daily cron (`09:55 UTC`) + Gmail/Resend/Brevo email failover + Gemini/Groq LLM failover.
- **Automated quality & supply chain:** `732` automated tests (including Playwright E2E and adversarial security tests), `90%` line coverage, Ruff, Mypy, GitHub Actions CI matrix (`3.10–3.12`), CodeQL v4 (`python` + `javascript-typescript`), and `0` open Dependabot alerts.
- **Clean commercial IP:** Zero GPL/AGPL/LGPL runtime dependencies (see [LICENSE_AUDIT.md](LICENSE_AUDIT.md)).
- **Turnkey ownership transfer:** Entire branding, admin list, and service activation driven by `.env`, with `scripts/bootstrap.py` and `scripts/turnkey_deploy_check.py`.

## Known Scope / Honest Disclosures
- Currently `$0/mo` pre-revenue open-source product (MIT license for existing public commits; exclusive acquisition covers live deployment, brand, database, and future private repo).
- Billing checkout endpoint is currently metadata-only (`BILLING_ENABLED=false`); QStash webhook updates status only.
- Prefilter exclusion (`98.06%` on `14,075` records for one focused profile, `91.7%` wider) is measured; human-labeled recall evaluation is not yet published.
