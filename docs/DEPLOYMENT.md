<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="100" height="100">
</p>

# Production Deployment Guide

Deploy **Job Hunter** as a monitored public-beta cloud application. Capacity, pricing, quotas, and availability depend on Vercel, Supabase, GitHub, AI-provider, ATS, and SMTP limits.

---

## Free-Tier Cloud Architecture

```text
┌────────────────────────────────┐       ┌─────────────────────────────────┐
│        Frontend & API          │       │       Database & Security       │
│    Vercel Serverless (Free)    │ ────► │     Supabase PostgreSQL (Free)  │
│  - Python Flask REST API       │       │  - Row-Level Security (RLS)     │
│  - Static Responsive Dashboard │       │  - Candidate Profiles & Kits    │
│  - Candidate Profile Studio    │       │  - 50,000 Monthly Active Users  │
└────────────────────────────────┘       └─────────────────────────────────┘
                │                                         │
                ▼                                         ▼
┌────────────────────────────────┐       ┌─────────────────────────────────┐
│ │   Zero-Cost AI Intelligence    │       │       Daily Cron Engine         │
│ │ Google Gemini Flash (Free)     │       │     GitHub Actions (Free)       │
│ │  - Dynamic Project Quotas      │       │  - Scheduled 08:17 UTC Cron     │
│ │  - Gemini Rich Kit Drafting    │       │  - Single-Pass 9-ATS Crawl      │
│ │  - Automatic Keyword Fallback  │       │  - Daily Automated Email Digest │
└────────────────────────────────┘       └─────────────────────────────────┘
```

---

## External Limits

The following limits are provider-plan examples, not guarantees. Verify current
limits and pricing with each provider before launch.

| Service | Free Tier Limits | What Job Hunter Uses | Operational Notes | Cost |
| :--- | :--- | :--- | :---: | :--- |
| **Google Gemini API** | Dynamic per-project RPM/TPM/RPD limits in Google AI Studio | Candidate batch fit screening (10 jobs/batch, AIMD `5.0s -> 0.05s`) & top-1 kit drafting | Scales via multi-key CSV rotation, candidate BYOK, or Tier 1 billing | **$0 / mo** |
| **Gmail SMTP / Resend** | **500 emails/rolling 24h** (free `@gmail.com`) / **2,000/day** (Workspace) / Bulk (SES/Resend) | Personalized daily briefings via persistent `SMTPSession` (`MAX_DAILY_SEND=50000` default + upstream quota circuit breaker) | **500/day personal Gmail cap**; UI digests still save cleanly | **$0 / mo** |
| **Supabase** | 500 MB Database, 50k MAU (pauses after **7 days** of zero DB activity) | User profiles, auth sessions, paginated >1,000-row sync, 300 unapplied cap (+ all applied jobs), & 30-day log pruning | ~100–300+ users on free 500 MB DB depending on retention | **$0 / mo** |
| **GitHub Actions** | Unlimited mins (Public) / 2,000 mins/mo (Private Free) | Pip-cached daily (`08:17 UTC`) & on-demand workflow (`360m` ceiling, `JOBHUNT_ATS_DISK_CACHE`) | Cron runs are best-effort on shared queues; 60-day inactivity disables scheduled triggers | **$0 / mo** |
| **Vercel** | Hobby: 100 GB Bandwidth, Fluid Compute up to `300s` `maxDuration` | Web Dashboard & REST API Hosting | Lightweight static/API host; heavy crawls offload to Actions | **$0 / mo** |

---

## Step 1: Set Up Supabase Database (2 Minutes)

1. Create a free account at [supabase.com](https://supabase.com) and create a new project (e.g. `job-hunter-prod`).
2. Go to **SQL Editor** in your Supabase dashboard.
3. Paste the contents of [`supabase/schema.sql`](../supabase/schema.sql) and click **Run**. *(To cleanly reset or tear down your tables at any point, use [`supabase/teardown.sql`](../supabase/teardown.sql))*.
4. Go to **Project Settings > API Keys**:
   * Copy the **Project URL** (`https://xyzcompany.supabase.co`) -> `SUPABASE_URL`
   * Copy the **Public Anon Key** (`anon` `public`) -> `SUPABASE_ANON_KEY`
   * Copy the **Service Role Secret** (`service_role` `secret`) -> `SUPABASE_SERVICE_ROLE_KEY`
   * Under **JWT Settings**, copy the **Legacy JWT Secret** -> `SUPABASE_JWT_SECRET` *(prevents 429 rate limits on Vercel by enabling offline token verification)*
5. Go to **Authentication > URL Configuration**:
   * Add your production Vercel domain (e.g. `https://job-hunter-web-board.vercel.app`) to **Site URL** and **Redirect URLs**.

Keep `SUPABASE_SERVICE_ROLE_KEY` only in GitHub Actions secrets for the
multi-user worker. Do not add it to Vercel unless a separately reviewed
server-side operation requires it, and never expose it to browser code.

---

## Step 2: Get Free AI API Keys (2 Minutes)

1. **Google Gemini Flash (Primary AI Engine)**: Visit [aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey) $\rightarrow$ Create API Key $\rightarrow$ `GEMINI_API_KEY`.
   *(Supports comma-separated keys for instant multi-key rotation: `key1,key2,key3`)*

---

## Step 3: Configure SMTP Email Delivery (Optional, 2 Minutes)

To send automated daily briefings and on-demand alerts:

### Option A: Gmail SMTP (Recommended)
1. Go to your Google Account > **Security** > **2-Step Verification**.
2. Scroll to the bottom and create an **App Password** (Named e.g. `JobHunter`).
3. Note the generated 16-character password:
   * `SMTP_HOST`: `smtp.gmail.com`
   * `SMTP_PORT`: `587`
   * `SMTP_USER`: `your-email@gmail.com`
   * `SMTP_PASS`: `your-16-char-app-password`

---

## ▲ Step 4: Deploy Web Dashboard to Vercel (3 Minutes)

1. Push your repository to GitHub.
2. Log into [vercel.com](https://vercel.com) and click **Add New > Project**.
3. Import your `job-hunter` repository.
4. In **Environment Variables**, add:

```ini
GEMINI_API_KEY=your-gemini-api-key

SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_ANON_KEY=your-supabase-anon-key
SUPABASE_JWT_SECRET=your-supabase-legacy-jwt-secret
AUTH_REQUIRED=true

SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your-email@gmail.com
SMTP_PASS=your-16-char-app-password

# Required for 1-click cloud on-demand radar from the web UI. Use a narrowly scoped
# server-side token with workflow dispatch permission; never expose it to the browser.
GH_TOKEN=github_pat_...
GITHUB_REPOSITORY=your-username/job-hunter

# Optional: Static Flask secret key for serverless session stability
FLASK_SECRET_KEY=jobhunter-secure-prod-flask-key-2025

# Optional: Storage & Database Sliding Window Limits (default: 300 unapplied jobs; applied jobs preserved)
MAX_TRACKED_JOBS_COUNT=300
```

5. Click **Deploy**. Vercel will build and deploy your live dashboard at `https://your-project.vercel.app`!

---

## Step 5: Configure Automated Daily 1:47 PM IST Cron (GitHub Actions)

Job Hunter executes a centralized single-pass crawl across eligible users every day at `08:17 UTC` (`01:47 PM IST`) via GitHub Actions.

1. Go to your GitHub repository > **Settings > Secrets and variables > Actions**.
2. Add the following **Repository Secrets**:
   * `GEMINI_API_KEY`: Your Google Gemini API Key (aistudio.google.com)
   * `SUPABASE_URL`: Your Supabase Project URL
   * `SUPABASE_ANON_KEY`: Your Supabase Anon Key
   * `SUPABASE_SERVICE_ROLE_KEY`: Your Supabase Service Role Key
   * `SMTP_HOST`: `smtp.gmail.com`
   * `SMTP_PORT`: `587`
   * `SMTP_USER`: Your Gmail address
   * `SMTP_PASS`: Your 16-character Gmail App Password
   * `MAIL_TO`: *(Optional)* Fallback digest recipient email (defaults to `SMTP_USER` if not set)
   * `GROQ_API_KEY`: *(Optional)* Groq API key for ultra-fast Llama-3 inference
   * `ANTHROPIC_API_KEY`: *(Optional)* Anthropic Claude API key
   * `LLM_PROVIDER`: *(Optional)* Alternative provider override (`gemini`, `groq`, `anthropic`, `openai-compatible`, `ollama`)
   * `SCREEN_MODEL`: *(Optional)* Custom model override for screening
   * `DRAFT_MODEL`: *(Optional)* Custom model override for kit drafting
3. Go to the **Actions** tab in your repo:
   * Enable workflows if prompted.
   * Click **Daily Career Intelligence Digest** > **Run workflow** to test it immediately.

---

## Multi-User Candidate Experience

1. Any candidate visits `https://your-project.vercel.app`.
2. Signs in with email/password or Magic Link.
3. The candidate configures their profile and radar criteria via the 3-step **Profile & Search Settings**:
   - *Step 1 (Resume Upload)*: Upload `.pdf`/`.txt` resume with 100% in-memory extraction; AI auto-extraction runs automatically with 2-tier fallback protection (AI cascade $\rightarrow$ smart local regex parser).
   - *Step 2 (Profile & Search Criteria)*: Review and refine extracted target roles, skills, experience, notice period, CTC (LPA), excluded keywords, job types, and locations.
   - *Step 3 (Delivery & Alert Settings)*: Match score threshold and notification preference (*Daily Automated Briefing* vs. *On-Demand Only*), notice period, current & expected CTC in LPA, and location preferences.
4. The system screens target boards, ranks opportunities, drafts custom cover notes and cold messages, and organizes everything onto their private interactive job tracker!

---

## Security & Tenant Isolation Guarantee

* **Row-Level Security (RLS)**: PostgreSQL enforces that users can only view and update their own tracked jobs, application kits, and profiles.
* **No File Persistence**: Uploaded resumes are decoded in-memory for one-time text extraction; no candidate PDFs or binary documents are stored on disk or cloud buckets.
* **Service Role Access**: Automated GitHub Actions cron uses the Service Role key exclusively to query active profiles and deliver candidate-tailored briefings.
* **Defensive Prompt Injection Mitigation**: External job descriptions are defensively encapsulated in `<untrusted_job_description>` XML boundaries with explicit system isolation instructions, preventing adversarial prompt injections from altering scoring or drafting instructions.
* **Thread-Safe Candidate Key Isolation**: Candidate-provided API keys propagate cleanly through function parameters without mutating process-level environment variables (`os.environ["GEMINI_API_KEY"]`), guaranteeing complete concurrency safety.
* **RFC-Compliant Email Deliverability**: Outbound career digests include standard RFC headers (`Message-ID`, `Date`, `Auto-Submitted: auto-generated`, `Precedence: bulk`, `X-Auto-Response-Suppress: All`) and automatic multipart plain-text fallbacks to prevent spam false-positives.

---

## Related Documentation

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — System architecture, module breakdown, and data pipelines.
- **[SETUP.md](SETUP.md)** — Beginner installation and local quickstart guide.
- **[GUIDE.md](GUIDE.md)** — Personal utility & cloud automation workflows.
- **[DASHBOARD.md](DASHBOARD.md)** — Web dashboard and REST API reference.
- **[ENGINE.md](ENGINE.md)** — Scoring and matching engine specifications.
- **[MULTI_USER.md](MULTI_USER.md)** — Multi-user scaling architecture.
- **[TROUBLESHOOTING.md](TROUBLESHOOTING.md)** — Setup troubleshooting and FAQs.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — Developer instructions and test suite.
- **[README.md](../README.md)** — Project homepage.

