# Contributing to Job Hunter

Thank you for contributing to **Job Hunter**. The full contributor guide — local setup, architecture layout, coding conventions, PR expectations, and testing commands — lives in [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md).

## Quick Checklist Before Opening a PR

1. Target Python **`3.10–3.12`** and keep runtime code free of hardcoded personal URLs, emails, or repo names (`jobhunt/branding.py` reads `.env`).
2. Run the verification suite locally:
   ```bash
   python run_tests.py --cov-fail-under=90
   ```
   This checks Ruff (`0` errors), Mypy (`0` errors across `jobhunt` + `api`), Pytest + Playwright E2E, and statement coverage (`>=90%`).
3. Keep pull requests focused, add regression tests for behavior changes, and update relevant docs when routes, env vars, or SQL schemas change.
4. For security vulnerabilities, do **not** open a public issue — follow [SECURITY.md](SECURITY.md).
5. By participating in this repository, you agree to abide by the [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
