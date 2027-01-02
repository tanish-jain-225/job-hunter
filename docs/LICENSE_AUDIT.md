# Third-Party Dependency License Audit

Generated directly from installed package metadata (`importlib.metadata`) on Python `3.10–3.12` (`uv.lock` baseline).

## Runtime Dependencies (Shipped in Production)

| Package | Version Audited | License | Commercial Use | Copyleft Risk |
|---|---|---|---|---|
| `requests` | `2.31.0` | Apache-2.0 | Yes | None |
| `PyYAML` | `6.0.2` | MIT | Yes | None |
| `flask` | `3.1.1` | BSD-3-Clause | Yes | None |
| `flask-limiter` | `3.10.1` | MIT | Yes | None |
| `pypdf` | `6.4.0` | BSD-3-Clause | Yes | None |
| `PyJWT` | `2.10.1` | MIT | Yes | None |
| `anthropic` *(optional)* | `2.14.0` | Apache-2.0 | Yes | None |
| `redis` *(optional/web)* | `5.0.8` | MIT | Yes | None |

## Development / Test Dependencies (Not Shipped at Runtime)

| Package | Version Audited | License | Commercial Use | Notes |
|---|---|---|---|---|
| `playwright` | `1.62.0` | Apache-2.0 | Yes | Browser E2E test runner only |
| `pytest` | `8.3.3` | MIT | Yes | Test suite only |
| `mypy` | `2.4.1` | MIT | Yes | Static typing only |
| `ruff` | `0.16.5` | MIT | Yes | Linter only |
| `hypothesis` | `6.114.1` | MPL-2.0 | Yes | Weak file-level copyleft; dev/test only (never bundled on Vercel) |

## Summary
- **GPL / AGPL / LGPL packages:** `0`
- **Production runtime blockers for commercial resale:** None
- **Project license:** MIT (`LICENSE`). See `COMMERCIAL_LICENSE.md` for acquisition notes.
