<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="100" height="100">
</p>

# Troubleshooting & FAQ Guide

This guide covers solutions to common errors, configurations, and questions encountered when setting up or running **Job Hunter**.

---

## Email & SMTP Authentication Issues

### Error: `SMTPAuthenticationError` or "Gmail Authentication Failed"
* **Why it happens:** Standard Gmail accounts block direct SMTP logins with your primary account password for security, especially when 2-Step Verification is enabled.
* **The Solution:** You must create an **App Password**:
  1. Go to your [Google Account Security settings](https://myaccount.google.com/apppasswords).
  2. Select **App Passwords** (if you don't see it, search for "App Passwords" in the search bar at the top).
  3. Enter a custom name like `Job Hunter` and click **Create**.
  4. Copy the generated **16-character password** (e.g., `abcd efgh ijkl mnop`).
  5. Paste this 16-character password without spaces as your `SMTP_PASS` value in your `.env` or GitHub Secrets.

### Error: Emails are sent but land in Spam/Junk folder
* **Why it happens:** Custom automated emails sent via raw SMTP are sometimes marked suspicious by receiving mail servers.
* **The Solution:** 
  * Add your sender email address (`SMTP_USER`) to the contacts list of your recipient email address (`MAIL_TO`).
  * Open the first email in your email client and click **"Not Spam"** or **"Move to Inbox"**.

---

## Authentication & Session Management Issues

### Error: Dashboard Session Expiring Frequently or Prompting "Your secure session has expired"
* **Why it happens:**
  1. **Missing `SUPABASE_JWT_SECRET` on Serverless Backend**: When `SUPABASE_JWT_SECRET` is not set in Vercel or `.env`, the serverless backend must verify every user request via an outbound HTTP call to Supabase (`GET /auth/v1/user`). Under frequent background polling or serverless container cold starts, Supabase Auth enforces rate limits (`HTTP 429 Too Many Requests`) or outbound calls exceed the 5-second timeout, causing the backend to reject tokens as invalid (`401 UNAUTHORIZED`).
  2. **Browser Background Timer Throttling**: When leaving the Job Hunter tab in the background or putting your laptop to sleep, the browser suspends JavaScript timers, causing the access token to expire without auto-refreshing.
* **The Solution:**
  1. **Configure `SUPABASE_JWT_SECRET`**:
     * Open your Supabase Dashboard $\rightarrow$ **Project Settings** $\rightarrow$ **API** $\rightarrow$ **JWT Settings**.
     * Copy the **Legacy JWT Secret** (used to verify HMAC-SHA256 tokens).
     * Add `SUPABASE_JWT_SECRET=<your-secret>` to your local `.env` (copied from [`.env.example`](../.env.example)) and in **Vercel Dashboard $\rightarrow$ Settings $\rightarrow$ Environment Variables**.
     * *Result*: Verification becomes a local HMAC-SHA256 signature check without outbound Supabase Auth roundtrips on cache misses (subject to issuer/audience checks).
  2. **Proactive Refresh & Silent 401 Retries**:
     * Job Hunter's frontend ([`static/js/app.js`](../static/js/app.js)) automatically inspects token expiration (`expires_at`) before every API call, refreshing nearing tokens proactively.
     * If a `401` is ever returned, the client silently invokes `supabaseClient.auth.refreshSession()` and retries the request once before declaring a session expired.

---

## GitHub Actions Issues

### Warning: `Node.js 20 is deprecated... being forced to run on Node.js 24`
* **Why it happens:** Legacy versions of standard workflows target Node.js 20, which is deprecated.
* **The Solution:** Ensure you are using the Node 24-compatible major action versions in your workflow files (`.github/workflows/daily.yml` and `ci.yml`):
  * `actions/checkout@v7`
  * `actions/cache@v6`
  * `actions/setup-python@v7`
  * `actions/upload-artifact@v7`

### Warning: A scheduled multi-user run processes zero users
* **Why it happens:** Multi-user enumeration requires `SUPABASE_SERVICE_ROLE_KEY`; the anon key is intentionally subject to RLS and cannot list every profile.
* **The solution:** Add `SUPABASE_SERVICE_ROLE_KEY` as a GitHub Actions secret and rerun the workflow. Local/single-user runs use the local `profile.json`; cloud users use their Supabase profiles. `PROFILE_JSON` is not consumed by the current workflow.

### Issue: The daily cron workflow is delayed or runs late
* **Why it happens:** GitHub Actions runs scheduled `cron` jobs on a shared queue. Under peak load, scheduled runs can be delayed by 15 minutes to several hours (and inactive public repos can have scheduled workflows auto-disabled after 60 days without commits/UI reactivation).
* **The Solution:** This is expected platform behavior. Trigger an immediate run manually anytime:
  * Click the **Actions** tab $\rightarrow$ select **Daily Career Intelligence Digest** $\rightarrow$ click **Run workflow**.

---

## API Quotas & Rate Limiting

### Error: `429 Too Many Requests` or Gemini Quota Limit Exceeded
* **Why it happens:** Your Google AI Studio project hit its current RPM/TPM/RPD limit (check exact per-project quotas in the AI Studio Rate Limit Console at `aistudio.google.com/usage?tab=rate-limit`).
* **The Solution:** 
  * **Multi-Key Acceleration (Recommended):** Pass multiple free Gemini keys as CSV in `GEMINI_API_KEY` (`AIzaSy1,AIzaSy2,AIzaSy3`). Generate each key in a **distinct Google Cloud project** so each key has its own quota bucket. Job Hunter automatically rotates requests round-robin and uses per-key AIMD pacing (`5.0s` baseline accelerating down to `0.05s` on consecutive successes).
  * **Automatic Resilience Cascading & Zero-Latency Alias Caching:** If your `gemini-3.5-flash` primary model encounters rate limits or high demand, Job Hunter's built-in cascade layer automatically routes active requests through Google's production Flash endpoints (`gemini-flash-latest` → `gemini-flash-lite-latest`). Furthermore, any 404 or unsupported alias is mapped to a working production endpoint on its first call and cached in-memory (`_MODEL_ALIAS_MAP`), avoiding repeated 404 hops.
  * **Paid Billing (Tier 1+):** Attaching billing in Google Cloud / AI Studio significantly raises project RPM/RPD limits (check current Flash token pricing and Tier 1/2/3 limits directly in Google AI Studio) and turns off free-tier data usage for model improvement.
  * In `config.yaml`, set `llm_max_workers: 1` for free-tier keys and keep `screen_batch_size: 10` for harmonic single-batch throughput.

### Notice: Gmail SMTP Connection Reconnects & Quota Protection (`MAX_DAILY_SEND = 50000` Default)
* **How it works:** To prevent Google bot blocks (`421 4.7.0`) caused by rapid sequential TLS handshakes, Job Hunter uses a persistent, thread-safe `SMTPSession` context manager that maintains a single authenticated connection with automatic reconnect on socket drop.
* **Codeless Scaling & Quota Circuit Breaker:** `MAX_DAILY_SEND` defaults to `50000` (env-overridable) so upgrading from free Gmail (`500/day`) to Google Workspace (`2,000/day`) or a bulk relay (Amazon SES / Resend / Brevo) requires **zero code or config changes**, while upstream SMTP daily quota errors (`550 5.4.5` / `421 4.7.0`) cleanly pause remaining emails without halting dashboard digest updates.

### Notice: Gemini HTTP 503 (High Demand), Timeouts, or Resume Upload Latency
* **Why it happens:** Google AI Studio models periodically experience sudden traffic spikes, returning `HTTP 503 Service Unavailable`, or take >25s to generate long JSON application kits.
* **The Solution:**
  * Job Hunter includes built-in exponential backoff retries, a 60-second read timeout window (`TIMEOUT = 60`), and automatic key cooldown tracking.
  * If an endpoint remains unresponsive or in high demand across all keys, Job Hunter seamlessly cascades through available Flash endpoints (`gemini-flash-latest` → `gemini-flash-lite-latest`).
  * In Profile & Search Settings, even if upstream AI servers experience high demand or fail completely, Job Hunter's **2-tier extraction fallback engine** keeps extraction reliable:
    1. **Tier 1 (Multi-Provider AI Cascade)**: Automatically cascades across Gemini $\rightarrow$ Groq $\rightarrow$ Claude $\rightarrow$ OpenAI-compatible endpoints with circular key rotation and an adaptive timeout ceiling (`8.5s` on Vercel serverless for UI responsiveness; `35.0s` on standard servers).
    2. **Tier 2 (Smart Local Regex Parser)**: If upstream AI providers fail or exceed the adaptive timeout ceiling, a built-in deterministic parser extracts candidate name, title, education, and 100+ skills locally without external API dependencies.
    3. Furthermore, **Step 2 lets you review and manually edit** every extracted field directly before proceeding to Step 3 and saving.

---

## Data & Caching Questions

### Issue: How do I backup or export my job tracker?
* **Answer:** All job tracking data is saved in a simple text-based format in your project root:
  * `seen.json` contains raw statuses, scores, cover letters, and timestamps.
  * `out/tracker.csv` is updated on every run and can be double-clicked to open in **Microsoft Excel**, **Google Sheets**, or **LibreOffice Calc**.
  * Keep backups outside version control in encrypted storage. `seen.json` may contain private job-search history and generated application data.

### Question: Why did the same job show up again in my feed?
* **Answer:** Some recruiters delete and re-post the same listing on Greenhouse or Lever. When they do, the ATS assigns it a **new unique job ID**. Because the ID changed, Job Hunter treats it as a fresh posting. You can filter duplicates out manually on your web dashboard by clicking **Mark Applied** or ignoring it.

## Filtering & Regular Expressions

### Issue: Filter keywords like `"C++"` match unexpected job titles (like `"Frontend React Developer"`) on Python 3.11+
* **Why it happens:** Python 3.11+ introduced native support for possessive quantifiers (e.g., `++`, `*+`, `?+`, `}+`). If a keyword like `"C++"` is compiled directly as a regular expression, Python 3.11 compiles it successfully as a possessive quantifier of `"C"` (matching `C` one or more times possessively). Because of this, it matches any job title containing a case-insensitive `c` (like `"React"`).
* **The Solution:** The prefilter compiler in [`jobhunt/prefilter.py`](../jobhunt/prefilter.py) automatically detects and escapes possessive quantifier sequences (`++`, `*+`, `?+`, `}+`) before compiling them, ensuring they are treated as literal strings. Update to `v2.2.0` if you encounter this on an older checkout.

---

## Documentation Links

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — System architecture, module breakdown, and data pipelines.
- **[SETUP.md](SETUP.md)** — Complete step-by-step setup guide.
- **[GUIDE.md](GUIDE.md)** — Personal utility & cloud automation guide.
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Free-tier cloud production deployment guide.
- **[DASHBOARD.md](DASHBOARD.md)** — Web dashboard and REST API reference.
- **[ENGINE.md](ENGINE.md)** — Job-matching engine details.
- **[MULTI_USER.md](MULTI_USER.md)** — Setting up multiple users.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — Developer instructions and test suite.
- **[JOB_HUNT.md](JOB_HUNT.md)** — Original prompt & technical requirements specification.
- **[README.md](../README.md)** — Project homepage.


