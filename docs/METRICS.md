<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="100" height="100">
</p>

# Job Hunter - Operational Metrics and Limits

This document outlines the operational capacity, resource consumption, infrastructure scaling thresholds, and cost economics of the **Job Hunter** autonomous career intelligence platform.

---

## 1. Executive Summary

Job Hunter uses a centralized multi-user batch architecture. Instead of crawling
job boards separately for every user, the worker can execute a single-pass crawl
and evaluate candidate profiles against the shared result pool.

Actual capacity and cost depend on provider plans, configured users, job volume,
AI latency, email volume, and retention. The figures in this document are
planning estimates, not guarantees.

```mermaid
flowchart LR
    A["111 ATS Boards across 4 Seed Feeds + Custom Boards (Single Crawl)"] --> B["Global Pool (~1,500–2,000+ Raw Postings)"]
    B --> C["Deterministic Filter (Per User)"]
    C --> D["Stage 1: Gemini Batch Screening"]
    D --> E["Stage 2: Gemini Top-1 Kit Drafting"]
    E --> F["HTML Briefings (UI + Email)"]
    E --> G["Supabase PostgreSQL (300-Row Sliding Window)"]
```

---

## 2. Multi-User Scale & Workload Model

| Metric | 100 Users | 250 Users | 500 Users | 750 Users | 1,500 Users |
|---|:---:|:---:|:---:|:---:|:---:|
| **Daily Discovered Jobs (Shared)** | ~1,500–2,000+ | ~1,500–2,000+ | ~1,500–2,000+ | ~1,500–2,000+ | ~1,500–2,000+ |
| **ATS Crawl Requests (Shared)** | ~111 | ~111 | ~111 | ~111 | ~111 |
| **LLM Calls / User / Day (Steady State)** | ~1–2 | ~1–2 | ~1–2 | ~1–2 | ~1–2 |
| **Emails Dispatched / Day** | 100 | 250 | 500 *(Gmail cap)* | 750 *(Needs Workspace/SES)* | 1,500 *(Needs Workspace/SES)* |
| **Permanent DB Size Plateau (Est.)** | ~45–62 MB | ~115–155 MB | ~225–310 MB | ~340–465 MB | >500 MB *(Needs Supabase Pro)* |
| **External Hosting Tier Needed** | Free Tiers | Free Tiers | Multi-key / BYOK | Multi-SMTP / Workspace | Paid DB + LLM + Email |

---

## 3. Component-by-Component Infrastructure Breakdown & Bottlenecks

### Summary Service Capacity Audit

| Service / Infrastructure | Verified Plan Limits | Consumption / User | Primary Bottleneck | Implementation Notes |
|---|---|---|:---:|---|
| **Google Gemini AI** | Dynamic per-project limits in Google AI Studio Console | ~1–2 requests/day (batch screen + top-1 draft) | Project RPM / RPD | ✅ AIMD accelerates `5.0s` &rarr; `0.05s` on consecutive `200 OK`; multi-key CSV, BYOK, & keyword fallback circuit breaker |
| **Gmail SMTP** | **500 emails / rolling 24h** (free `@gmail.com`; **2,000/day** Google Workspace) | 1.0 email/day | **500 Free / 2,000 Workspace** | ✅ `MAX_DAILY_SEND=50000` default + automatic upstream quota breaker (`550 5.4.5` / `421 4.7.0`); UI digests still save |
| **Supabase PostgreSQL** | 500 MB DB disk & 50,000 MAU (pauses after **7 days** of zero DB activity) | ~450–620 KB (`300` unapplied cap + `2,000`-hash `seen_archive` + 30d run pruning) | **500 MB DB** | ✅ Paginated `>1,000`-row reads + profile-first `/api/sync` |
| **GitHub Actions** | Unlimited (Public) / 2,000 mins/mo (Private Free) | Shared ATS crawl + concurrent per-user batching | Public unlimited; cron best-effort | ✅ `360m` ceiling + `JOBHUNT_ATS_DISK_CACHE=1`; 60d inactivity disables scheduled workflows |
| **Vercel Hobby** | 100 GB bandwidth / Fluid Compute up to `300s` `maxDuration` | Lightweight API + `60s` heartbeat / `45s` cache TTL | Serverless HTTP only | ✅ Crawls offload to GitHub Actions |
| **ATS Board Crawlers** | Public JSON endpoints (`111` curated boards, `9` engines) | 0 extra per user (single global pass) | Upstream rate limits | ✅ Completely independent of user volume in shared crawl |

### A. Primary AI Engine: Google Gemini Flash (`gemini-3.5-flash`)
* **Default Model**: `gemini-3.5-flash`
* **Batch Size**: 10 jobs per screening request (`screen_batch_size: 10`, single-batch screening for Top 10 pre-ranked roles).
* **Batch Pacing**: AIMD throttling in `providers_throttle.py` starts at `5.0s` (`12 RPM` baseline) and accelerates toward `0.05s` on consecutive HTTP 200 responses, backing off on HTTP 429; optional `GEMINI_API_KEY=key1,key2,key3` rotates keys across projects.
* **Daily Free Quota**: Varies dynamically per Google Cloud / AI Studio project (check `aistudio.google.com/usage?tab=rate-limit`). Attaching paid billing removes free-tier quota ceilings and disables free-tier data use for model improvement.
* **Resilience**: Multi-key CSV rotation, per-user BYOK isolation, fallback cascade (`gemini-flash-latest` &rarr; `gemini-flash-lite-latest`), and offline keyword fallback if upstream quotas exhaust.

### B. Database & Multi-Tenant Storage (Supabase PostgreSQL)
* **Free Tier Quota**: **500 MB Database Storage**, **50,000 Monthly Active Users** (Note: free projects pause after **7 consecutive days of zero Postgres DB activity** — `daily.yml` prevents this during active use).
* **Storage Invariant**: Every user profile is capped at a rolling retention window of **300 unapplied jobs** (`jobhunt/store.py:prune_old_jobs`, override via `MAX_TRACKED_JOBS_COUNT`) plus up to `2,000` SHA-1 hashes in `seen_archive`.
* **Protected Records**: Jobs marked `Applied`, `Interviewing`, or `Offer` are **never pruned**.
* **Storage Plateau Estimate**:
  * ~`450–620 KB` per user at full 300-row cap + profile + `seen_archive`.
  * ~`45–62 MB` at 100 active users (leaving wide headroom inside 500 MB free storage).

### C. Daily Briefing Dispatch (Gmail SMTP)
* **Personal Free `@gmail.com` Limit**: **500 messages/recipients per rolling 24 hours** (100 recipients per SMTP message; requires 2SV + App Password).
* **Established Google Workspace Limit**: Up to **2,000 emails/day**.
* **Scaling Beyond Gmail**: Configure any transactional SMTP relay (`Amazon SES`, `Resend`, `Brevo`, `Postmark`) via `SMTP_HOST`/`SMTP_PORT`/`SMTP_USER`/`SMTP_PASS` — `MAX_DAILY_SEND` defaults to `50000` with zero code changes needed.

### D. Compute & Automation (GitHub Actions Cloud)
* **Runner Minutes**: Standard GitHub-hosted Linux runners are **free and unlimited for public repositories** (**2,000 mins/month** on private Free repositories).
* **Schedule**: Daily cron at **`11:23 UTC` (`04:53 PM IST`)** (`23 11 * * *`) on a best-effort shared queue (delayed under peak load; auto-disabled after 60 days without repo activity).

### E. Quality Assurance & Test Verification
* **663 automated tests** (**656 unit/integration + 7 Playwright browser E2E**) passing with **0 skipped** (`~92%` statement coverage).
* Unified 4-gate pipeline via `python run_tests.py` (Ruff, Mypy across 43 source files, Pytest, Coverage >= 90%).
* **Python Runtime Matrix**: Declared across Python 3.9, 3.10, 3.11, and 3.12 (`pyproject.toml`).

---

## 4. The Steady-State Storage Equilibrium Model

Traditional databases grow indefinitely over time ($O(N \times T)$), eventually causing disk crashes. Job Hunter uses an **$O(N)$ bounded sliding window**:

$$\text{Database Storage}(t) = N_{\text{users}} \times \left( M_{\text{active\_jobs}} \times S_{\text{job\_record}} + M_{\text{applied\_jobs}} \times S_{\text{job\_record}} + S_{\text{profile}} \right)$$

Where:
* $M_{\text{active\_jobs}} \le 300$ unapplied jobs by default (enforced by FIFO pruning; override via `MAX_TRACKED_JOBS_COUNT`; applied/interviewing jobs retained forever)
* $M_{\text{seen\_archive}} \le 2000$ compact 12-char `job_id` SHA-1 digests (`<= 24 \text{ KB}$ inside `user_profiles.profile_json`, configurable via `MAX_SEEN_ARCHIVE_COUNT`), providing **2,300 jobs (~7.5 months)** of anti-repeat dedup memory
* $S_{\text{job\_record}} \approx 1.5 \text{ KB}$
* $S_{\text{profile}} \approx 2.0 \text{ KB}$

**Result**: After ~30 days of initial scan accumulation, UI storage stops growing at an equilibrium plateau while `seen_archive` prevents pruned or undated jobs from re-appearing across months.

---

## 5. Scaling Thresholds & Friction Milestones

```mermaid
timeline
    title Scaling Thresholds & Action Triggers
    0 to 300 Users : 100% Free
                   : Zero-maintenance baseline configuration (1 Gemini Key + 1 Gmail)
    300 to 500 Users : Add second GEMINI_API_KEY (CSV format) for +1,000,000 daily tokens
                     : Instant zero-downtime key rotation
    500 to 1,000 Users : Gmail 500 Email Cap Hit
                       : Add free Brevo (300/day) or Resend (3,000/mo) SMTP provider
    330 to 500 Users : Supabase 500 MB Comfortable Headroom (300 unapplied cap = ~450 KB/user)
                     : Upgrade to Supabase Pro ($25/mo) or adjust MAX_TRACKED_JOBS_COUNT seamlessly without code changes
```

---

## 6. Real-World Risk & Mitigation Playbook

| Risk Factor | Impact | Mitigation Strategy |
|---|---|---|
| **AI Provider Free Tier Changes / Rate Limits (TPM/429)** | Provider reduces limits or hits 429 quota spikes | Multi-key CSV key rotation (`GEMINI_API_KEY=key1,key2`) + 4.0s–6.0s leaky bucket throttle + automatic fallback to deterministic keyword scorer. |
| **ATS Anti-Scraping Policies** | ATS adds bot challenge on public endpoints | All 9 supported ATS engines use standard public JSON career APIs that have remained open for over a decade. Proxy rotation can be enabled if needed. |
| **Email Deliverability (Spam Filter)** | High-volume emails from `@gmail.com` land in spam | Outbound briefings inject RFC 8058 one-click unsubscribe headers (`List-Unsubscribe`, `List-Unsubscribe-Post: List-Unsubscribe=One-Click`) and `Auto-Submitted`/`Precedence` tags to maximize inbox placement. For >300 users, connect a custom domain with verified SPF, DKIM, and DMARC DNS records via Amazon SES or Resend. |
| **GitHub Access Token Expiration** | Workflow dispatch fails to trigger | Set GitHub Personal Access Tokens (`GH_TOKEN`) with "No Expiration" or rotate annually. |

---

## 7. Commercial Competitor Benchmarking & Pricing Analysis

Commercial job search platforms charge substantial recurring subscription fees while relying on manual user bookmarking or risky automated bots that trigger recruiter spam filters.

### Head-to-Head Competitor Comparison

| Platform | Model / Category | User Pricing | Annual Cost / User | Sourcing Method | Application Safety | AI Intelligence |
|---|---|:---:|:---:|---|---|---|
| **Job Hunter** | **Autonomous Career Intelligence** | **$0 (Self-Hosted Free Tiers)** | **$0.00 + Own APIs** | **Direct Public ATS APIs** (111 curated boards, 9 engines) | **The Golden Rule** (Scout & Draft; Human Submits) | **Multi-Provider** (`gemini-3.5-flash` default, rotation, fallback) |
| **Teal (`tealhq.com`)** | Manual Tracker & Resume Builder | Free tier / Teal+ **$29/mo** ($79/qtr, $179/yr) | $179 – $348 (if paid) | ❌ None (Manual bookmarking/search) | Human Submits | AI resume & cover letter builder |
| **Huntr (`huntr.co`)** | Kanban Board & AI Tailor | Free (100 jobs) / Pro **$40/mo** ($90/qtr, $160/6mo) | $320 – $480 (if paid) | ❌ None (Manual Chrome extension bookmarking) | Human Submits | AI resume tailoring & match tools |
| **LoopCV (`loopcv.pro`)** | Auto-Apply Bot | ~€10 – €40 / mo | ~$130 – $500 | ⚠️ Aggregator scraping (LinkedIn, Indeed) | ⚠️ Automated apply bot (ATS/account risks) | Template matching |
| **LazyApply (`lazyapply.com`)** | Chrome Auto-Apply Bot | **$99/yr** Basic, **$149/yr** Premium, **$999/yr** Ultimate | $99 – $999 / yr | ⚠️ Aggregator scraping (LinkedIn, Indeed) | ⚠️ Bot auto-submit (platform ban risk) | Automated form filler |
| **Jobscan (`jobscan.co`)** | ATS Keyword Scanner | ~$49.95 / mo ($89.95/qtr) | ~$360 – $600 | ❌ None (Manual copy-paste JD) | Manual only | Keyword comparison & AI tools |

---

## 8. The Scaling Spectrum (Free Baseline $\rightarrow$ Commercial Scale)

| Tier / Range | Active Users | Monthly Infra Cost | Infrastructure Blueprint | Primary Bottleneck & Action Required | Code Changes |
|---|:---:|:---:|---|---|:---:|
| **Tier 1: Free Baseline** | **~1 – 100+** | **$0.00** | • Gemini free key(s)<br>• 1 Free Gmail Account<br>• Supabase Free (500 MB)<br>• GitHub Actions Free + Vercel Hobby | **AI Studio Project Rate Limits** (vary per project)<br>Optional BYOK / keyword fallback. | **0 Lines** |
| **Tier 2: Multi-Key Free** | **Up to ~500** | **$0.00** | • **Multiple Gemini Keys across distinct GCP projects (CSV)** or BYOK<br>• 1 Free Gmail Account<br>• Supabase Free (500 MB)<br>• GitHub Actions Public Repo | **Gmail 500 Emails / Rolling 24h Cap**<br>UI digests continue saving even if personal SMTP caps. | **0 Lines** |
| **Tier 3: Free DB + Email Relay** | **~500 – 800** | **$0.00 – Low** | • Multi-key / paid Gemini + BYOK<br>• Google Workspace (**2,000/day**) or free-tier SMTP relay<br>• Supabase Free (`500 MB` DB, `300` unapplied cap) | **Supabase 500 MB Storage Plateau**<br>~450–620 KB/user at full 300-row retention. | **0 Lines** |
| **Tier 4: Pro Scale** | **800 – 5,000** | **~$35 – $60+ / mo** | • Gemini Pay-As-You-Go<br>• Supabase Pro ($25/mo base, 8 GB disk)<br>• Amazon SES / Resend bulk relay<br>• GitHub Actions matrix workers | **Daily Job Runtime**<br>Split GitHub Actions worker into parallel matrix jobs via workflow YAML. | **0 Lines** |
| **Tier 5: Enterprise Fleet** | **5,000+** | **Custom** | • Dedicated Postgres + PgBouncer<br>• Tier 1/2/3 Gemini Enterprise API<br>• Dedicated Queue Workers<br>• Dedicated Transactional IP | **Queue & Connection Limits**<br>Offload from cron to dedicated worker fleet. | **Infra Config** |

---

## 9. Unit Economics Blueprint (If Commercialized)

If operated as a commercial SaaS product instead of self-hosted open source:

### A. Cost Amortization Characteristics
* Single-pass ATS crawl amortizes fetching **111 boards** once across all candidates.
* Deterministic regex & freshness gates prune non-matching roles at `$0` LLM cost before batch screening.
* Paid Flash-tier LLM calls and Amazon SES (~$0.10 per 1,000 emails) keep marginal per-user compute/email cost low while Supabase Pro ($25/mo base) anchors fixed database overhead.

### B. Illustrative Commercial Tiers

| Plan Tier | Target Audience | Illustrative Pricing | Features |
|---|---|:---:|---|
| **Community (Free)** | Students, junior devs, open-source | **$0.00** | Scheduled briefing, 111 curated ATS boards, 5-stage tracking |
| **Pro Accelerator** | Active job seekers, career switchers | **$9 – $15 / mo** | Instant on-demand radar, custom company boards, paid LLM SLA, custom SMTP domain |
| **University / Bootcamp** | Career services, placement cohorts | **$199 – $499 / mo** | Multi-cohort administration, placement reporting |

### C. Commercial Hardening Gates (Before Paid Launch)
1. **Billing Gateway**: Integrate Stripe Checkout / LemonSqueezy for subscription management and recurring webhooks.
2. **Immutable User ID Tenancy**: Migrate Supabase RLS from email claims to `auth.users.id` UUIDs.
3. **Dedicated Transactional Email**: Provision a custom domain on Amazon SES or Postmark with authenticated SPF, DKIM, and DMARC.
4. **Async Task Queue**: Deploy Celery/Redis or AWS SQS + Lambda for sub-second on-demand scan dispatches without GitHub queue delays.

---

## Related Documentation

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — System architecture, module breakdown, and data pipelines.
- **[SETUP.md](SETUP.md)** — Beginner installation and local quickstart guide.
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Free-tier cloud production deployment guide.
- **[ENGINE.md](ENGINE.md)** — Scoring and matching engine specifications.
- **[MULTI_USER.md](MULTI_USER.md)** — Multi-tenant batch execution and RLS data governance.
- **[LAUNCH_READINESS.md](LAUNCH_READINESS.md)** — Launch audit and production readiness checklist.
- **[README.md](../README.md)** — Project homepage.

