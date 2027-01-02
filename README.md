<p align="center">
  <img src="assets/logo.png" alt="Job Hunter Logo" width="88" height="88">
</p>

<h1 align="center">Job Hunter</h1>

<p align="center">
  <strong>Autonomous career intelligence that reads 111 public ATS boards across 9 parsers, filters by eligibility rules first, screens unseen matches with AI, and drafts application kits for human review.</strong>
</p>

<p align="center">
  <a href="https://job-hunter-web-board.vercel.app"><strong>Live App</strong></a> ·
  <a href="docs/README.md"><strong>Docs</strong></a> ·
  <a href="docs/SETUP.md"><strong>Quickstart</strong></a> ·
  <a href="COMMERCIAL_LICENSE.md"><strong>Acquisition &amp; Licensing</strong></a>
</p>

<p align="center">
  <a href="https://github.com/tanish-jain-225/job-hunter/actions/workflows/ci.yml"><img src="https://github.com/tanish-jain-225/job-hunter/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/tanish-jain-225/job-hunter/actions/workflows/codeql.yml"><img src="https://github.com/tanish-jain-225/job-hunter/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://github.com/tanish-jain-225/job-hunter/releases/latest"><img src="https://img.shields.io/github/v/release/tanish-jain-225/job-hunter" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/python-3.10%20|%203.11%20|%203.12-blue" alt="Python 3.10–3.12">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License">
</p>

---

## Architecture

```mermaid
flowchart LR
    ATS["9 Public ATS Platforms<br/>(111 seed boards)"] --> GHA["GitHub Actions Radar<br/>(daily.yml + on-demand)"]
    GHA --> PF["Deterministic Prefilter<br/>(rules, locations, YoE)"]
    PF --> LLM["LLM Rotation & Failover<br/>(Gemini + Groq)"]
    LLM --> DB[("Supabase PostgreSQL<br/>(10 RLS Tables)")]
    DB --> WEB["Flask WSGI on Vercel<br/>(Zero-build JS/CSS)"]
    GHA --> MAIL["Email Failover<br/>(Resend -> Brevo -> SMTP)"]
    WEB --> PAY["Razorpay (INR) & Stripe (USD)<br/>(Auto-activates on keys)"]
```

## Key Features

- **Public ATS Scout (`9` parsers, `111` seed boards):** Supports Greenhouse, Lever, Ashby, SmartRecruiters, Workable, BambooHR, Recruitee, Breezy, and Pinpoint directly (`companies.yaml` seeds 111 live boards across Ashby, Greenhouse, Lever, and SmartRecruiters) — no aggregator scraping.
- **Deterministic First, AI Second:** Drops ineligible locations, titles, and duplicate roles before spending a single LLM token.
- **Zero-Cost Multi-Tenant Stack:** Runs end-to-end on Vercel Hobby, Supabase Free (`10` RLS-protected tables), Upstash Redis, GitHub Actions, Gmail SMTP / Resend failover, and Gemini/Groq free tiers.
- **Auto-Activating Monetization (`v3.1.0`):** Free / Pro / Team tiers with Razorpay (`INR`, test/live auto-detected from key prefix) and Stripe (`USD`), server-side HMAC + amount validation, webhook replay/idempotency (`billing_webhook_events`), cumulative daily `usage_ledger` caps, self-serve cancel/history UI, and a Postgres trigger blocking direct `plan_tier` self-upgrades.
- **Privacy & Security Hardened:** Cookie CSRF guard, strict SSRF redirect-hop checks, bounded DOCX streaming guard, fail-fast production `FLASK_SECRET_KEY`, k-anonymity password safety check, `/privacy`, `/terms`, `/data-deletion`, JSON export, and full account erasure (with best-effort subscription cancel).
- **Turnkey Portability:** Clone, edit `.env`, and run `python scripts/bootstrap.py --all` to sync metadata, GitHub Secrets, database schema, and Vercel env vars in one step.

---

## Plans & Free-Tier Segregation

Billing runs in **`auto`** mode: the app stays 100% free open beta until payment credentials (`RAZORPAY_KEY_ID` + `RAZORPAY_KEY_SECRET`, or `STRIPE_SECRET_KEY`) are added (explicit `BILLING_ENABLED=false` forces free mode).

| Tier | Price | Custom ATS Boards | Daily AI Screenings | Daily Cloud Scans | Priority Queue |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Free** (`free`) | `₹0` / `$0` | `5` | `10` | `2` | Standard |
| **Pro** (`pro`) | `₹199` / `$5` mo | `50` | `50` | `10` | Priority |
| **Team** (`team`) | `₹999` / `$19` mo | `250` | `200` | `50` | Priority |

---

## 3-Step Quickstart

```bash
git clone https://github.com/tanish-jain-225/job-hunter.git
cd job-hunter
python -m pip install -e ".[web]"
python -m jobhunt run --mock --scorer keyword   # Works locally with zero .env
```

For full cloud deployment (Vercel + Supabase + GitHub Actions + optional Razorpay/Stripe/Resend):

```bash
cp .env.example .env
# Fill required cloud keys (Core section in .env.example)
python scripts/bootstrap.py --dry-run
python scripts/bootstrap.py --all
python scripts/turnkey_deploy_check.py
```

[![Deploy with Vercel](https://vercel.com/button)](https://vercel.com/new/clone?repository-url=https%3A%2F%2Fgithub.com%2Ftanish-jain-225%2Fjob-hunter)

---

## Actual `$0/mo` Infrastructure

| Layer | Service | Free Tier Limit | Built-In Mitigation |
| :--- | :--- | :--- | :--- |
| Hosting & Analytics | Vercel Hobby | Non-commercial TOS; hobby bandwidth | Immutable 1-yr static caching; lightweight WSGI |
| Database & Auth | Supabase Free | `500 MB` DB, `50k` MAU, 7d idle pause | Sliding-window job pruning; `daily.yml` keep-alive ping |
| Rate Limiting | Upstash Redis | `500k` commands/mo | Minimal keys; automatic memory fallback |
| Automation & CI | GitHub Actions | Unlimited minutes (public repo) | `daily.yml`, `ci.yml`, `codeql.yml`, `release.yml`, `setup-db.yml`, `uptime.yml` |
| Email Delivery | `auto` (`Resend → Brevo → SMTP`) | Gmail SMTP `~500`/day; Resend `3k`/mo | 15-min `403` domain circuit-breaker promotes Resend automatically once verified |
| AI Screening | Gemini + Groq | Free-tier RPM/RPD quotas | Prefilter + multi-key rotation + `usage_ledger` daily caps |

> **Commercial note:** Free beta & Razorpay Test Mode (`rzp_test_*`) run at `$0/mo`. Before taking live paid revenue (`rzp_live_*`), upgrade Vercel Hobby → Pro (`$20/mo` for commercial TOS) and Supabase Free → Pro (`$25/mo` for backups & leaked-password protection).

---

## Documentation Index

- **[docs/README.md](docs/README.md)** — Full documentation hub
- **[docs/SETUP.md](docs/SETUP.md)** & **[docs/ZERO_COST_ENV_SETUP.md](docs/ZERO_COST_ENV_SETUP.md)** — Local & cloud setup
- **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** & **[docs/API.md](docs/API.md)** — Architecture & HTTP API reference
- **[docs/GO_TO_MARKET.md](docs/GO_TO_MARKET.md)** — Launching paid Razorpay / Stripe plans & Resend domain
- **[docs/BUYER_HANDOFF.md](docs/BUYER_HANDOFF.md)** & **[docs/SALES_LISTING_PACKET.md](docs/SALES_LISTING_PACKET.md)** — Ownership transfer & acquisition data room
- **[SECURITY.md](SECURITY.md)** — Security posture & private vulnerability reporting
- **[CHANGELOG.md](CHANGELOG.md)** & **[RELEASE_NOTES.md](RELEASE_NOTES.md)** — Recent release history (`docs/archive/` holds older logs)

---

## License & Commercial Acquisition

Public source code is released under the **[MIT License](LICENSE)**. Interested in acquiring the live hosted product, brand, Supabase database, runbooks, and future private development? See **[COMMERCIAL_LICENSE.md](COMMERCIAL_LICENSE.md)**.
