<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="100" height="100">
</p>

# Job Hunter — REST API Reference

Job Hunter exposes a modular REST API built with Flask Blueprints.

Operational endpoints require authentication via `Authorization: Bearer <token>` header or `sb_access_token` HttpOnly cookie. Token verification is performed offline via HMAC-SHA256 signature checking when `SUPABASE_JWT_SECRET` is configured, falling back to Supabase's Auth API (`/auth/v1/user`) with thread-safe in-memory caching. Public discovery routes (`/`, `/api/health`, `/api/auth/config`, `/logo.png`) are accessible without authentication.

---

## Public & Discovery Routes

### GET /
Renders the single-page application. Unauthenticated visitors are confined to `#landing-view`; authenticated dashboards remain isolated and hidden via `.app-view-hidden` until verified.

**Auth:** Public  
**Response:** `text/html`

### GET /api/auth/config
Returns client initialization configuration including whether authentication is required and Supabase public keys.

**Auth:** Public  
**Response:**
```json
{
  "status": "success",
  "auth_required": true,
  "supabase_url": "https://your-project.supabase.co",
  "supabase_anon_key": "eyJhbGciOi..."
}
```

### GET /api/health
Service health check endpoint for monitoring, uptime verification, and Vercel serverless deployment checks. Supports optional deep database reachability probing via `?deep=1`.

**Auth:** Public  
**Query params:** `?deep=1` (optional, performs an active REST reachability probe to Supabase)  
**Response:**
```json
{
  "status": "healthy",
  "service": "job-hunter",
  "app_name": "Job Hunter",
  "version": "2.4.0",
  "environment": "vercel",
  "mode": "cloud",
  "app_base_url": "https://your-deployment.vercel.app",
  "github_repo": "owner/repo",
  "auth_required": true,
  "memory_connected": true,
  "database_status": "connected",
  "email_provider": "smtp",
  "queue_backend": "github_actions",
  "billing_enabled": false,
  "rate_limit_backend": "redis",
  "analytics": "vercel",
  "llm_default_model": "gemini-3.5-flash",
  "timestamp": 1725450000.0,
  "utc_time": "2026-09-04 13:00:00Z"
}
```

In a Vercel deployment missing `SUPABASE_URL` or `SUPABASE_ANON_KEY`, this
endpoint returns HTTP `503` with `{"status":"misconfigured"}`. Local
development reports `"environment":"local"`. The `database_status` field returns `"connected"`, `"unconfigured"`, or `"unreachable"` (during deep probing).

### GET /logo.png & GET /favicon.ico
Serves the official brand logo (`image/png`) and multi-resolution binary favicon (`image/x-icon`).

Employs an automated 4-tier directory search cascade (`static/assets/`, `assets/`, `static/`, project root) with dynamic MIME type detection (`image/png`, `image/x-icon`, `image/svg+xml`) to guarantee asset delivery across local dev and Vercel serverless deployments.

**Auth:** Public  
**Response:** `image/png` / `image/x-icon`

---

## Authentication & User Profile

### GET /api/auth/user
Returns candidate identity and metadata extracted from the validated Supabase JWT token.

**Auth:** Required  
**Response:**
```json
{
  "status": "success",
  "user": {
    "id": "usr_94a08e1a",
    "email": "candidate@example.com",
    "role": "authenticated",
    "user_metadata": {"full_name": "Jane Doe"}
  }
}
```

---

## Pipeline

### GET /api/sync
Returns current pipeline state, live job stats, and user profile summary for real-time zero-refresh synchronization.

**Auth:** Required  
**Query params:** `?dispatched_at=<timestamp>` (optional, to correlate with recent remote runs)  
**Response:**
```json
{
  "status": "success",
  "version": "a1b2c3d4e5f60718",
  "stats": {"tracked": 120, "applied": 5, "shortlisted": 18, "emailed": 12, "unapplied": 115},
  "ats_counts": {"greenhouse": 40, "lever": 22, "ashby": 30, "smartrecruiters": 15, "workable": 8, "bamboohr": 5},
  "pipeline": {"running": false, "step": "completed", "message": "Pipeline completed successfully!"},
  "user_email": "user@example.com",
  "user_profile": {...},
  "memory_connected": true,
  "timestamp": 1724645093.4
}
```

### GET /api/pipeline/stream
Stream real-time log execution events from active background crawls to the connected browser client using Server-Sent Events (SSE).

**Auth:** Required  
**Content-Type:** `text/event-stream`  
**Payload Shape:**
```json
data: {"type": "log", "log": "Step 1/5: Scanning Ashby boards...", "step": "running", "running": true}
data: {"type": "done", "pipeline": {"running": false, "step": "completed", "message": "Pipeline completed successfully!"}}
```

### POST /api/run
Triggers the full job intelligence radar pipeline for the authenticated user.

**Auth:** Required  
**Rate limit:** 5 per hour per IP  
**Body (JSON):**
```json
{"mock": false, "send": false, "scorer": "llm"}
```
Cloud Vercel dispatch returns HTTP `200` with `status: "dispatched"` and
`mode: "github_actions"`. Local asynchronous execution returns HTTP `202`
with `status: "success"`. A failed cloud dispatch returns `CLOUD_DISPATCH_FAILED`;
a missing dispatch credential returns `need_github_dispatch`.

### GET /api/digest
Returns the latest digest as an HTML document.

**Auth:** Required  
**Query params:** `?force`, `?live`, or `?rebuild` to force a live rebuild; `?t=<timestamp>` for cache busting  
**Response:** `text/html`

### POST /api/email/test
Dispatches a live test career briefing email to verify SMTP delivery credentials.

**Auth:** Required  
**Rate limit:** 3 per hour per IP (when flask-limiter is installed)  
**Response:** `{"status": "success", "message": "Test briefing successfully sent to user@example.com!", "target_email": "user@example.com"}`

### GET /api/history
Returns recent pipeline execution runs and logs for the authenticated candidate.

**Auth:** Required  
**Response:** `{"status": "success", "history": [...]}`

---

## Jobs

### GET /api/jobs
Returns all tracked jobs with filtering and sorting.

**Auth:** Required  
**Query params:**
| Param | Values | Default |
|-------|--------|---------|
| `status` | `all` / `shortlisted` / `applied` / `unapplied` / `to_apply` / `interviewing` / `offer` / `rejected` | `all` |
| `ats` | `greenhouse` / `lever` / `ashby` / `workable` / `smartrecruiters` / `bamboohr` / `recruitee` / `breezy` / `pinpoint` / `all` | `all` |
| `search` | free text | — |
| `min_score` | float | — |
| `sort` | `date` / `score` / `company` | `date` |

**Response:** `{"status": "success", "count": 18, "jobs": [...]}`  
Each job object includes standard metadata (`job_id`, `title`, `company`, `location`, `url`, `score`, `application_stage`, `notes`, `date_discovered`) and an optional AI-drafted Application Kit (`draft`):
```json
{
  "fit_summary": "Strong technical alignment with backend microservices...",
  "india_eligibility": "India-Based Role",
  "job_type": "fulltime",
  "salary_range_inr": "₹16-24 LPA",
  "best_project": "AI Career Intelligence Platform",
  "tailored_bullets": ["Dynamic resume alignment bullet 1", "..."],
  "matching_skills": ["Python", "FastAPI", "PostgreSQL", "Docker"],
  "gaps": ["No Kubernetes in production"],
  "cover_note": "Direct, 120-160 word professional cover note...",
  "cold_outreach": "Concise recruiter outreach message under 80 words...",
  "referral_request": "Short LinkedIn referral request under 60 words for peer/alumni outreach...",
  "questions_to_ask": ["Deep technical question 1", "Question 2"]
}
```

### POST /api/jobs/stage
Update the application pipeline stage for a job.

**Auth:** Required  
**Body:** `{"job_id": "greenhouse:stripe:4089201", "stage": "interviewing"}`  
**Stages:** `to_apply` | `applied` | `interviewing` | `offer` | `rejected`  
**Response:** `{"status": "success", "message": "...", "job_id": "...", "stage": "interviewing", "version": "a1b2c3d4e5f60718", "stats": {...}}`

### POST /api/jobs/notes
Update private candidate notes for a tracked job.

**Auth:** Required  
**Body:** `{"job_id": "lever:company:abc", "notes": "Great culture fit, ask about remote"}`  
**Response:** `{"status": "success", "message": "Notes saved.", "job_id": "...", "notes": "...", "version": "a1b2c3d4e5f60718", "stats": {...}}`

### POST /api/applied
Mark or unmark a job as applied.

**Auth:** Required  
**Body:** `{"job_id": "...", "action": "mark"}` — action: `mark` | `unmark`  
**Response:** `{"status": "success", "applied": true, "version": "a1b2c3d4e5f60718", "stats": {...}}`

### POST /api/jobs/add (alias: POST /api/add)
Manually add a custom job entry with optional AI scoring and initial pipeline stage.

**Auth:** Required  
**Body:**
```json
{
  "title": "Software Engineer",
  "company": "Acme Corp",
  "location": "Bangalore, India",
  "url": "https://acme.com/jobs/123",
  "stage": "applied",
  "score": 8.0,
  "description": "Full JD text...",
  "run_ai": true
}
```

### POST /api/delete (and DELETE /api/delete)
Delete a job from the tracking store.

**Auth:** Required  
**Body:** `{"job_id": "..."}`  
**Response:** `{"status": "success", "job_id": "...", "version": "a1b2c3d4e5f60718", "stats": {...}}`

### POST /api/jobs/followup
Generate tailored follow-up outreach templates for an applied opportunity.

**Auth:** Required  
**Body:** `{"title": "Software Engineer", "company": "Acme Corp", "applied_on": "2026-09-01", "stage": "applied"}`
**Response:** `{"status": "success", "followup": {...}}`

### GET /api/export/csv
Download tracked jobs as a CSV file attachment.

**Auth:** Required  
**Response:** `text/csv` attachment

### GET /api/stats
Returns a summary of job tracking stats.

**Auth:** Required  
**Response:** `{"tracked": 120, "applied": 5, "shortlisted": 18, "emailed": 12, "unapplied": 115, "stages": {"to_apply": 115, "applied": 5, "interviewing": 2, "offer": 1, "rejected": 0}, "user_threshold": 7.5, "version": "a1b2c3d4e5f60718"}`

### GET /api/config
Returns active configuration summary (company count, filters, score threshold).

**Auth:** Required

### GET /api/companies
Returns the parsed default company list with filtering by name or ATS type.

**Auth:** Required  
**Query params:** `?search=stripe&ats=greenhouse`

### GET /api/companies/custom
Returns the list of custom added target company boards configured by the candidate.

**Auth:** Required  
**Response:** `{"status": "success", "count": 2, "companies": [{"ats": "lever", "slug": "meesho", "name": "Meesho"}]}`

### POST /api/companies/add
Auto-detects ATS platform from an arbitrary career URL, validates live HTTP accessibility, and registers the company board under the candidate's profile.

**Auth:** Required  
**Body:** `{"url": "https://jobs.lever.co/meesho", "name": "Meesho"}` or `{"ats": "lever", "slug": "meesho"}`  
**Response:** `{"status": "success", "message": "Successfully registered and verified Meesho (lever)!", "company": {...}}`

### DELETE /api/companies/custom
Removes a custom ATS target board from the candidate's radar.

**Auth:** Required  
**Body:** `{"ats": "lever", "slug": "meesho"}`  
**Response:** `{"status": "success", "message": "Removed lever:meesho from custom companies"}`

---

## Profile

### GET /api/profile
Returns the authenticated user's candidate profile.

**Auth:** Required  
**Data isolation:** The response is resolved for the authenticated user from Supabase, with only that user's isolated local cache as a fallback.

### POST /api/profile
Update candidate profile and search preferences.

**Auth:** Required  
**Body:** Partial or full profile JSON (merged with existing profile in Supabase). Supports `notice_period`, `current_ctc_lpa`, `expected_ctc_lpa`, `location_preference`, `preferred_locations`, `skills`, `target_keywords`, `exclude_keywords`, and `mail_mode` (`"daily"` for scheduled daily briefings, `"onetime"` / `"ondemand"` for manual on-demand alerts, or `"none"` for dashboard-only mode).  
**Data isolation:** The submitted profile is stored against the authenticated user's identity.

### POST /api/profile/reset
Flush out the candidate profile, resume text, and notification preferences, resetting to default baseline (`notice_period: "30_days"`, `current_ctc_lpa: 0`, `expected_ctc_lpa: 0`).

**Auth:** Required

### POST /api/resume/upload
Upload and extract structured candidate profile data from a resume document (PDF or plain text). In production, uploaded files named `.pdf` must contain a valid `%PDF-` file signature; request bodies are limited to 16 MB.

**Auth:** Required  
**Content-Type:** `multipart/form-data` (file field: `file`) OR `application/json` (`{"resume_text": "...", "filename": "resume.pdf"}`)  
**Timeout & Resilience:** Adaptive backend execution ceiling (`8.5s` on Vercel serverless to keep interactive resume uploads snappy alongside Vercel's `maxDuration`, `35.0s` on standard/local servers) backed by a 2-tier fallback engine: Tier 1 multi-provider AI cascade (Gemini $\rightarrow$ Groq $\rightarrow$ Claude $\rightarrow$ OpenAI-compatible with circular key rotation) $\rightarrow$ Tier 2 smart local regex parser. Both tiers run through an automated deterministic accuracy pipeline:
- **Timeline YoE Math (`calculate_timeline_yoe`)**: Merges overlapping intervals without double-counting; strictly excludes internships/traineeships from full-time tenure; clamps college students/freshers (graduation $\ge 2025$) to 0.0 YoE.
- **Canonical Skill Normalization (`normalize_technical_skills`)**: Maps synonyms (`React.js` $\rightarrow$ `React`, `Postgres` $\rightarrow$ `PostgreSQL`, `Python3` $\rightarrow$ `Python`, `Golang` $\rightarrow$ `Go`) and strips 22+ soft-skill buzzwords.
- **Headline Role Synthesis (`synthesize_headline_and_targets`)**: Dynamically derives stack-based engineering titles (e.g., `Full Stack Developer`, `Backend Engineer`), replacing non-professional labels (`Student`, `Fresher`, `Intern`, `Candidate`).
- **Header-Bounded Name Extraction (`sanitize_candidate_name`)**: Strips document labels (`Resume`, `CV`) and extracts clean candidate names.
- **Notice Period & Compensation**: Defaults freshers to `immediate` notice and parses compensation in `₹ LPA`.

**Response:**
```json
{
  "status": "success",
  "message": "Resume text successfully extracted. You can review and alter your text context before saving.",
  "resume_text": "...",
  "profile": {
    "name": "Alex Doe",
    "title": "Full Stack Developer",
    "education": "B.S. in Computer Science",
    "experience_years": 0.0,
    "skills": ["Python", "JavaScript", "React", "Node.js", "Express.js", "Next.js", "MongoDB"],
    "target_keywords": ["Full Stack Developer", "Software Engineer"],
    "notice_period": "immediate",
    "current_ctc_lpa": 0,
    "expected_ctc_lpa": 0,
    "resume_text": "..."
  },
  "parsed_profile": {...}
}
```

### GET /api/profile/preferences
Returns search preference settings (locations, job types, salary floor, notice period, and Indian CTC expectations).

**Auth:** Required  
**Response:**
```json
{
  "status": "success",
  "preferences": {
    "preferred_locations": ["Bengaluru", "Hyderabad", "Pune", "Delhi-NCR", "Remote"],
    "location_preference": "all_india",
    "job_types": ["fulltime", "remote"],
    "experience_level": "1-3",
    "notice_period": "30_days",
    "current_ctc_lpa": 14,
    "expected_ctc_lpa": 22,
    "min_salary_lpa": 18,
    "mail_mode": "daily",
    "preferred_sectors": []
  }
}
```

### POST /api/profile/preferences
Update search preference settings.

**Auth:** Required  
**Body (JSON):**
```json
{
  "location_preference": "all_india",
  "preferred_locations": ["Bengaluru", "Pune", "Remote"],
  "job_types": ["fulltime"],
  "notice_period": "15_days",
  "current_ctc_lpa": 12,
  "expected_ctc_lpa": 20,
  "mail_mode": "daily"
}
```
**Response:** `{"status": "success", "message": "Search preferences updated successfully.", "preferences": {...}}`

---

## Error Responses

All errors follow this shape:
```json
{"status": "error", "message": "Human-readable description"}
```

| HTTP Code | Meaning |
|-----------|---------|
| 400 | Bad request (missing required field) |
| 401 | Unauthenticated (missing or invalid token) |
| 404 | Resource not found (job_id does not exist) |
| 429 | Rate limit exceeded |
| 503 | Required cloud persistence or production configuration is unavailable |
| 500 | Internal server error |

---

## Product v2 & Legal Endpoints

| Method | Endpoint | Auth | Purpose |
|---|---|---|---|
| `GET` | `/privacy` | Public | Privacy Policy page (`templates/legal/privacy.html`) |
| `GET` | `/terms` | Public | Terms of Service page (`templates/legal/terms.html`) |
| `GET` | `/data-deletion` | Public | Data export & deletion page (`templates/legal/data_deletion.html`) |
| `GET` | `/api/index.py` | Public | Vercel health/router compatibility alias |
| `GET` | `/api/catalog/preview` | Public | Preview shared normalized job catalog (paginated) |
| `POST` | `/api/jobs/feedback` | Auth | Upsert relevance feedback (`up`, `down`, `irrelevant`, `stale_link`, `applied_good`, `ghost`) |
| `POST` | `/api/jobs/verify-link` | Auth | SSRF-safe live reachability check for a job URL |
| `GET` | `/api/account/export` | Auth | Download JSON archive of profile, tracked jobs, feedback, and runs |
| `DELETE` | `/api/account` | Auth | Permanently delete profile, cascaded rows, suppressions, Auth record (when service role set), and local caches (`{"confirm": "DELETE"}`) |
| `POST` | `/api/email/verify/request` | Auth | Send signed 48-hour email verification link |
| `GET` | `/api/email/verify` | Signed token | Confirm verification link and mark email verified |
| `GET`, `POST` | `/api/unsubscribe` | Signed token | RFC 8058 one-click unsubscribe |
| `POST` | `/api/webhooks/email` | Svix / HMAC | Bounce/complaint webhook (`Svix-Id` / `Svix-Timestamp` / `Svix-Signature` or `X-Webhook-Signature`) |
| `POST` | `/api/runs` | Auth | Enqueue idempotent async run (`Idempotency-Key` header) |
| `GET` | `/api/runs` | Auth | List recent in-process pipeline runs for authenticated user |
| `GET` | `/api/runs/<run_id>` | Auth | Fetch single pipeline run status (owner-scoped) |
| `POST` | `/api/webhooks/qstash` | QStash JWT / HMAC | Verify `Upstash-Signature` JWT (or HMAC fallback) and advance run status |
| `GET` | `/api/admin/overview` | Admin (`ADMIN_EMAILS`) | Aggregate operational stats and active backend summary |
| `GET` | `/api/billing/status` | Auth | Current plan tier, capability limits, and billing enablement state |
| `POST` | `/api/billing/checkout` | Auth | Returns `503` when `BILLING_ENABLED=false`, otherwise checkout metadata |
| `POST` | `/api/webhooks/razorpay` | Razorpay HMAC | Verify `X-Razorpay-Signature` with explicit event allowlists |
| `POST` | `/api/webhooks/stripe` | Stripe HMAC | Verify `Stripe-Signature` with replay window and explicit event allowlists |

*(Note: `POST /api/resume/upload` accepts `.pdf`, `.docx`, and `.txt` files parsed in memory.)*

---

## Related Documentation

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — System architecture, module breakdown, and data pipelines.
- **[DASHBOARD.md](DASHBOARD.md)** — Web dashboard features and interactive UI guide.
- **[SETUP.md](SETUP.md)** — Local development and cloud configuration guide.
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Free-tier cloud production deployment on Vercel and Supabase.
- **[SECURITY.md](../SECURITY.md)** — Security architecture, authentication, and compliance.
- **[README.md](../README.md)** — Project homepage.



---

## Billing, Checkout & Public SEO Routes (`v3.1.0`)

- **`GET /api/billing/status`** *(auth)* — Returns `{billing_enabled, provider, mode ("test"|"live"), razorpay_checkout_kind, current_plan, subscription_status, current_period_end, limits, plans}`.
- **`GET /api/billing/history`** *(auth)* — Returns caller's current subscription row, effective plan, and last 25 sanitized billing audit events.
- **`POST /api/billing/checkout`** *(auth, rate-limited)* — Creates a Razorpay Order (`INR`, 30-day pass) or Subscription (if `RAZORPAY_PLAN_*` set), or a Stripe Checkout Session (`USD`).
- **`POST /api/billing/verify`** *(auth, rate-limited)* — Verifies Razorpay Checkout HMAC signature + server-side payment/subscription status, order binding, amount/currency, caller email, and replay key before activating.
- **`POST /api/billing/cancel`** *(auth, rate-limited)* — Cancels caller's active Razorpay or Stripe subscription and reverts to `free`.
- **`POST /api/billing/portal`** *(auth, rate-limited)* — Creates a Stripe Billing Portal session strictly for the caller's own stored `cus_*` customer ID (never trusts client-supplied `customer_id`).
- **`GET /robots.txt`**, **`GET /sitemap.xml`**, **`GET /site.webmanifest`** *(public)* — SEO crawl directives, XML-escaped public sitemap, and lightweight PWA manifest.
