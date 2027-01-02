"""Shared test fixtures and helpers for the jobhunt test suite."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from jobhunt.providers import reset_provider_state


@pytest.fixture(autouse=True)
def isolate_env_and_local_state(monkeypatch: pytest.MonkeyPatch):
    """Prevent local .env leakage and reset in-memory state around every test."""
    from jobhunt import auth, cli, runs
    from jobhunt.memory import clear_memory_cache
    from jobhunt.web.routes.account import reset_account_local_state
    from jobhunt.web.routes.jobs import reset_feedback_local_state

    env_snapshot = dict(os.environ)
    orig_load_env = cli._load_env

    def _safe_load_env(path=None, *args, **kwargs):
        # Block only the real workspace .env; allow temp/explicit .env files in unit tests.
        repo_root = Path(__file__).resolve().parent.parent
        if path is not None:
            return orig_load_env(path, *args, **kwargs)
        candidate = cli._resolve_relative(".env")
        try:
            if candidate.resolve() == (repo_root / ".env").resolve():
                return None
        except OSError:
            pass
        return orig_load_env(*args, **kwargs)

    monkeypatch.setattr(cli, "_load_env", _safe_load_env)
    auth._ENV_LOADED = True

    clear_memory_cache()
    reset_provider_state()
    reset_account_local_state()
    reset_feedback_local_state()
    runs.reset_local_runs()
    auth.clear_token_cache()
    yield
    clear_memory_cache()
    reset_provider_state()
    reset_account_local_state()
    reset_feedback_local_state()
    runs.reset_local_runs()
    auth.clear_token_cache()

    os.environ.clear()
    os.environ.update(env_snapshot)


@pytest.fixture(scope="session", autouse=True)
def cleanup_new_test_profile_files():
    """Remove only profile_<hash>.json files newly created during the pytest session."""
    root = Path(".")
    before = {p.name for p in root.glob("profile_*.json")}
    yield
    for p in root.glob("profile_*.json"):
        if p.name not in before:
            p.unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def isolate_profile_file():
    """Ensure profile.json on disk is preserved and restored across test cases."""
    p = Path("profile.json")
    original = p.read_text(encoding="utf-8") if p.is_file() else None
    yield
    if original is not None:
        p.write_text(original, encoding="utf-8")
    elif p.is_file():
        p.unlink(missing_ok=True)


class DummyResponse:
    """Stub HTTP response for testing HTTP client code."""

    def __init__(self, status_code: int, json_data: dict | list | None = None, text: str = ""):
        self.status_code = status_code
        self._json_data = json_data or {}
        self.text = text or str(json_data)

    def json(self):
        return self._json_data

    @property
    def content(self) -> bytes:
        return self.text.encode("utf-8")


class DummySession:
    """Stub HTTP session that returns a canned response or raises."""

    def __init__(self, response: DummyResponse | None = None, raise_exc: Exception | None = None):
        self.response = response
        self.raise_exc = raise_exc

    def get(self, url, headers=None, timeout=None, **kwargs):
        if self.raise_exc:
            raise self.raise_exc
        return self.response

    def post(self, url, **kwargs):
        if self.raise_exc:
            raise self.raise_exc
        return self.response
