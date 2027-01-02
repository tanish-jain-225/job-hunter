# Third-Party Dependency License Audit

Versions verified directly against `uv.lock` (`v3.1.0`, Python `3.10–3.12`).

## Runtime Dependencies (Shipped in Production)

| Package | Locked Version (`uv.lock`) | License | Commercial Use | Copyleft Risk |
|---|---|---|---|---|
| `requests` | `2.34.2` | Apache-2.0 | Yes | None |
| `PyYAML` | `6.0.5` | MIT | Yes | None |
| `flask` | `3.1.3` | BSD-3-Clause | Yes | None |
| `flask-limiter` | `4.1.1` | MIT | Yes | None |
| `pypdf` | `7.4.2` | BSD-3-Clause | Yes | None |
| `PyJWT` | `2.15.1` | MIT | Yes | None |
| `anthropic` *(optional)* | `2.25.0` | Apache-2.0 | Yes | None |
| `redis` *(optional/web)* | `8.1.0` | MIT | Yes | None |

## Development / Test Dependencies (Not Shipped at Runtime)

| Package | Locked Version (`uv.lock`) | License | Commercial Use | Notes |
|---|---|---|---|---|
| `playwright` | `1.66.1` | Apache-2.0 | Yes | Browser E2E test runner only |
| `pytest` | `9.2.0` | MIT | Yes | Test suite only |
| `mypy` | `2.5.0` | MIT | Yes | Static typing only |
| `ruff` | `0.17.8` | MIT | Yes | Linter only |
| `hypothesis` | `6.109.1` | MPL-2.0 | Yes | Weak file-level copyleft; dev/test only (never bundled on Vercel) |

## Summary
- **GPL / AGPL / LGPL packages:** `0`
- **Production runtime blockers for commercial resale:** None
- **Project license:** MIT (`LICENSE`). See [COMMERCIAL_LICENSE.md](../COMMERCIAL_LICENSE.md) for acquisition notes.
