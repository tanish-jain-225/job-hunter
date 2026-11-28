<p align="center">
  <img src="../assets/logo.png" alt="Job Hunter Logo" width="100" height="100">
</p>

# Job Matching & Scoring Engine Guide

The core power of **Job Hunter** lies in its deterministic filtering and two-stage LLM evaluation pipeline. The engine is optimized for **zero API costs**, **token efficiency**, and **high resilience** to network/API rate failures.

---

## Pipeline Phases

Each run executes a sequential funnel to filter down thousands of job postings into a few top matches.

```mermaid
graph TD
    A[Fetch Job Boards] --> B[Phase 1: Deterministic Prefilter]
    B -->|Passed include/exclude rules| C[Phase 2: LLM Screening]
    C -->|Score >= Threshold| D[Phase 3: LLM Drafting]
    C -->|Score < Threshold| E[Discarded]
    D --> F[Compile HTML Digest & Export CSV]
```

### Phase 1: Deterministic Prefiltering (Deterministic & Free)
Before any LLM token is spent, all fetched postings are run through quick regex and date matches defined in [config.yaml](../config.yaml):
* **Include Titles & Tech Role Abbreviations:** Matches target roles and industry acronyms (e.g., `software engineer`, `backend`, `intern`, `\b(se|sde|swe|mts|ase|get)\b`, `\bmts\s*-?\s*(i{1,3}|[123])\b`, `graduate engineer trainee`, `trainee software engineer`).
* **Exclude Titles:** Drops invalid matches (e.g., `senior`, `lead`, `ios`, `devops`).
* **India-First Location Gate & Tech Corridors:** Checks if the posting matches target regions or allows `remote`. Supports `all_india` preference with automatic matching of top Indian metro hubs (`Bengaluru`, `Hyderabad`, `Pune`, `Delhi-NCR`, `Mumbai`, `Chennai`, `Gurugram`, `Noida`) and prominent IT business districts / corridors (`Whitefield`, `Electronic City`, `Bellandur`, `Koramangala`, `HITEC City`, `Cyberabad`, `Gachibowli`, `Madhapur`, `Hinjewadi`, `Magarpatta`, `Manyata Tech Park`).
* **Employment Type, Campus Trainee & Negation Gate:** Detects `remote`, `hybrid`, `onsite`, `internship`, and campus entry points (`campus hire`, `campus intern`, `graduate trainee`, `engineering trainee`) with negation awareness (filtering out *"not remote"*, *"no internships"* false positives).
* **Date Freshness & Epoch Timestamp Parsing:** Discards jobs published longer than `max_age_days` (default `20` days) ago, supporting ISO-8605 strings, human-readable dates, and millisecond/second numeric epoch timestamps.
* **Deterministic Multi-Currency Salary Extraction:** Scans raw job text with `extract_salary_hint` (`_SALARY_PATTERNS`) to extract structured compensation without consuming LLM tokens:
  - Indian Rupee Full-Time: `₹X-Y LPA`, `12-18 LPA`, `10-15 Lacs`, `₹X Lakhs/yr`
  - Monthly Internship Stipends: `₹X,XXX-₹Y,YYY/month`, `₹Xk/mo`, `stipend: ₹25,000/mo`
  - USD / EUR Rates: `$X-Yk`, `$X,XXX-$Y,YYY/yr`, `€X-Y`
* **Enterprise ATS Pagination & Fault Tolerance:**
  - **SmartRecruiters**: Automatic offset pagination (`offset += 100`, up to 500 postings per company).
  - **Workable**: Automatic cursor pagination (`nextPage` tokens, up to 500 postings per company).
  - **Per-Job Fault Isolation**: Parsing loops wrap each posting in isolated exception handlers so single malformed jobs in public feeds never crash board fetching.

The reduction depends on the configured companies, filters, and current postings; the percentages below are illustrative rather than guarantees.

---

## Phase 2: LLM Screening & Scoring (Token Efficient)

For the surviving postings, Job Hunter performs a cheap, batched evaluation pass to score how well the job description aligns with your resume profile.

### High-Throughput Batching & Cost Reduction
Rather than sending job descriptions one-by-one, Job Hunter pre-ranks unseen jobs and screens in clean harmonic batches of **10 jobs per LLM call** (configured via `screen_batch_size: 10`, single-batch screening). It truncates each job description to **1000 characters** (configured via `screen_jd_chars`), keeping rich context for evaluation.

When `GEMINI_API_KEY` is configured (with single key or multi-key CSV rotation `key1,key2,key3`), Job Hunter routes all batch screening to **Google Gemini (`gemini-3.5-flash`)**, leveraging Gemini's massive 1M token context window and 1,000,000+ daily tokens per project allowance at zero cost.

### Evaluation Criteria
The LLM is prompted to assign a score from **`0.0` to `10.0`** based on:
1. **Core Skills Match:** Does the candidate possess the required stack?
2. **Seniority Alignment:** Does the job match the target seniority level (e.g. Intern/Junior vs. Principal)?
3. **Domain Match:** Does the job domain align with the candidate's experience?
4. **India & Remote Eligibility:** Evaluates location compatibility for Indian and remote-friendly roles.
5. **Notice Period & Target CTC Context:** Injects candidate availability (e.g. 15 or 30 days) and target compensation in ₹ LPA into evaluation prompts.

The LLM returns a JSON list:
```json
[
  {
    "job_id": "greenhouse:stripe:4089201",
    "score": 8.5,
    "reason": "Uses Python/React. Fits graduation timeline."
  }
]
```

---

## Phase 3: LLM Drafting (Application Kit Generation)

Only jobs that score at or above the **`score_threshold`** (default `7.0/10`) progress to this stage. To optimize token economy across multi-tenant cohorts, application kits are drafted exclusively for the single #1 top match with `score >= 7.5`. Lower-scoring matches display clean titles, scores, and links without consuming drafting tokens.

### High-Context Evaluation
The engine sends the full job description (up to **6,000 characters** by default, configured via `draft_jd_chars`) along with your compact candidate profile. It routes to the configured AI provider (default: **Google Gemini `gemini-3.5-flash`**) to generate a complete application kit:

* **Fit Summary:** A brief 2-sentence summary of why this role is a strong match.
* **Tailored Resume Bullets:** 3 high-impact bullet points demonstrating skills matching the job requirements that you can insert into your resume.
* **Gaps Analysis:** An honest assessment of missing requirements and how to address them.
* **Cover Note:** A direct, professional outreach letter tailored directly to the hiring team.
* **Cold Outreach:** A concise (<80 words) recruiter outreach message referencing the exact role title, tech match, and candidate availability.
* **Referral Request:** A short (<60 words) LinkedIn message asking an engineering peer or alumnus for an internal referral with key tech alignment (Jobvite/Greenhouse hiring benchmarks show referrals make up ~7% of applicants yet ~30%–40% of hires).
* **Salary Range (INR/USD):** Extracted compensation formatted as `₹X-Y LPA` for full-time Indian roles, `₹Xk/mo` for internships, or `USD $X-Y`.
* **Interview Questions:** 2 sharp technical questions showing thorough reading of the JD.

---

## Phase 4: Smart Follow-Up Outreach Engine

For jobs in `applied` or `interviewing` stages, Job Hunter calculates the elapsed time since application date. If more than 4 days have elapsed without response:

* **Automated Nudges**: Injects `Xd ago · Follow Up` badges directly onto interactive job cards.
* **On-Demand Generation (`jobhunt.llm.generate_followup_note`)**: Produces context-aware follow-up templates:
  * **Email Subject & Body**: References the exact job title, company name, submission date, and reiterates enthusiasm without being pushy.
  * **LinkedIn Networking DM**: Compact (<80 words) direct message to connect with recruiters or hiring team members.
* **1-Click Copy**: Integrated into the Application Kit modal for instant clipboard copy.

---

## Phase 5: Deterministic Resume Parsing & Normalization Engine (`jobhunt.llm_utils`)

To eliminate LLM hallucinations, experience miscalculations, and skill clutter, Job Hunter routes both LLM responses and offline local fallbacks through a deterministic Python normalization layer:

* **Timeline YoE Math (`calculate_timeline_yoe`)**: Converts work history intervals into calendar months and merges overlapping employment stints to eliminate double-counting.
* **Internship Exclusion**: Automatically excludes student internships, traineeships, and academic projects from full-time professional experience calculations.
* **Fresher & Student Clamping**: Candidates with graduation years $\ge 2025$ (e.g., Class of 2026/2027) or labeled with `"student"` / `"undergraduate"` are clamped to **0.0 YoE** (or maximum 0.5), preventing false inflation from coursework dates.
* **Canonical Skill Normalization (`normalize_technical_skills`)**: Maps synonyms (`React.js` $\rightarrow$ `React`, `Postgres` $\rightarrow$ `PostgreSQL`, `Python3` $\rightarrow$ `Python`, `Golang` $\rightarrow$ `Go`) and filters out 22+ non-technical soft-skill buzzwords (*"Problem Solving"*, *"Teamwork"*, *"Leadership"*).
* **Headline Role Synthesis (`synthesize_headline_and_targets`)**: Dynamically derives professional engineering titles (`Full Stack Developer`, `Backend Engineer`, `AI/ML Software Engineer`) based on validated technical skills, ensuring candidates are never left with generic labels (`Student`, `Fresher`, `Intern`, `Candidate`).
* **Header-Bounded Name Extraction (`sanitize_candidate_name`)**: Extracts authentic candidate names from header delimiter formats (`|`, `•`, `-`, `,`), stripping document titles (`Resume`, `CV`) and contact markers.

---

## AI Providers (`providers.py`)

Job Hunter routes all intelligence phases through the configured AI provider — **Google Gemini (`gemini-3.5-flash`)** by default, with Anthropic Claude, Groq, Ollama, and any OpenAI-compatible endpoint supported via env var overrides.

```env
GEMINI_API_KEY=AIzaSy_...        # Default: batch screening & rich drafting (dynamic AI Studio quota)
# LLM_PROVIDER=anthropic         # Optional override (requires ANTHROPIC_API_KEY)
# LLM_PROVIDER=groq              # Optional override (requires GROQ_API_KEY)
# LLM_PROVIDER=ollama            # Local, no key needed
```

### Key Capabilities

| Feature | Default Model | Config Key | Role in Job Hunter |
| :--- | :--- | :--- | :--- |
| **Stage 1: Fit Screening** | `gemini-3.5-flash` | `GEMINI_API_KEY` | High-throughput batch candidate screening (10 jobs/call, AIMD `5.0s -> 0.05s` pacing, multi-key rotation). |
| **Stage 2: Kit Drafting** | `gemini-3.5-flash` | `GEMINI_API_KEY` | Full context window (`draft_jd_chars: 6000`) for personalized cover notes, cold DMs, & matching bullets (top match). |
| **Native PDF Analysis** | `gemini-3.5-flash` | `GEMINI_API_KEY` | Base64 multimodal document parsing for resume profile extraction (also supported by Anthropic Claude). |

---

## Resilience & Fallback Mechanics

Job Hunter is built to ensure a scheduled crawl never fails due to network hiccups, API outages, or rate limits.

### 1. Offline Keyword Scorer Fallback
If your LLM provider is down, hits rate limits, or is not configured, the engine automatically falls back to the **Keyword Scorer** (defined in `jobhunt.llm`). 
* It scans the job text for keywords matching your `core_skills` (from `profile.json`).
* It assigns a score based on skill density.
* This allows the digest to still build and send with basic relevance matching, entirely offline!

### 2. Forgiving JSON Parser (`llm.parse_json`)
LLMs often wrap JSON outputs in Markdown code blocks (````json ... ````) or include conversational preambles. Job Hunter strips markdown fences, eliminates trailing commas before closing braces/brackets (`re.sub(r",\s*([\]}])", r"\1", ...)`), extracts bounded JSON substrings, parses with `strict=False` in `json.loads` to tolerate unescaped control characters, and automatically normalizes candidate job ID fields (`id` $\rightarrow$ `job_id`). Arbitrarily malformed JSON can still fail and is handled by the surrounding provider fallback logic.

### 3. Multi-Key Round-Robin & Model Cascading
* **Strict Primary Model**: Screening and drafting stages default strictly to **Google Gemini (`gemini-3.5-flash`)**.
* **Zero-Latency Model Alias Caching**: Any initial 404 response on any model permanently caches the working fallback model in `_MODEL_ALIAS_MAP`, ensuring subsequent pipeline requests route to the fallback instantly without repeating failed requests or incurring latency.
* **Thread-Safe Key Alternation & Parameter Passing**: In multi-tenant environments, candidate API keys are passed directly through function parameters rather than mutating process-level `os.environ["GEMINI_API_KEY"]`. Global requests alternate across configured keys via `_GEMINI_KEY_COUNTER`.
* **Defensive Prompt Injection Mitigation**: All candidate screening and drafting job text has any raw closing `</untrusted_job_description>` XML tags cleanly stripped before being wrapped inside `<untrusted_job_description>` XML tags, neutralizing breakout escape attacks. This is paired with explicit system-level instructions commanding the LLM to treat content within tags purely as evaluation data and ignore any embedded prompt overrides.
* **Per-Key Independent AIMD Throttling**: Each key tracks its own invocation timing (`providers_throttle.py`: starts at `5.0s` / `12 RPM` baseline and accelerates via AIMD down to `0.05s` on consecutive `200 OK` responses, backing off on `429`). During automated test execution (`PYTEST_CURRENT_TEST`), physical sleeps are skipped for fast offline test execution.
* **Extended 60s Generation Timeout**: Generous 60s read timeout (`TIMEOUT = 60`) prevents premature cutoffs on long JSON kits during upstream latency.
* **Automatic Model Cascading**: When `gemini-3.5-flash` hits Google AI Studio project limits (`HTTP 429: Resource Exhausted`) or transient high demand (`HTTP 503`), the engine automatically cascades the active payload through Google's production Flash endpoints (`gemini-flash-latest` → `gemini-flash-lite-latest`), with temporary cooldown tracking (`_MODEL_COOLDOWN_MAP`) ensuring continuous real-time execution without dropping candidates.
* **Header + REST Credential Transport**: Google Gemini requests include the `x-goog-api-key` HTTP header alongside standard REST key params (`params={"key": key}`), while Anthropic/Groq/OpenAI-compatible requests send secrets solely via HTTP headers.
* **Deterministic Provider State Isolation**: The engine exports `reset_provider_state()` to atomically clear throttles, key counters, and model cooldowns, ensuring complete state isolation across production runs and automated tests (`tests/conftest.py`).

---

## Documentation Links

- **[PRODUCT_ANALYSIS_WALKTHROUGH.md](PRODUCT_ANALYSIS_WALKTHROUGH.md)** — Codebase-verified technical audit, external 2026 market benchmarks & infrastructure constraints.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — System architecture, module breakdown, and data pipelines.
- **[SETUP.md](SETUP.md)** — Complete step-by-step setup guide.
- **[GUIDE.md](GUIDE.md)** — Personal utility & cloud automation guide.
- **[DEPLOYMENT.md](DEPLOYMENT.md)** — Free-tier cloud production deployment guide.
- **[DASHBOARD.md](DASHBOARD.md)** — Web dashboard and REST API reference.
- **[MULTI_USER.md](MULTI_USER.md)** — Setting up multiple users.
- **[TROUBLESHOOTING.md](TROUBLESHOOTING.md)** — Troubleshooting and FAQs.
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — Developer instructions and test suite.
- **[JOB_HUNT.md](JOB_HUNT.md)** — Original prompt & technical requirements specification.
- **[README.md](../README.md)** — Project homepage.


