#!/usr/bin/env python3
"""One-command bootstrap CLI wrapper around `jobhunt.bootstrap`.

Usage examples:
    python scripts/bootstrap.py --all --dry-run
    python scripts/bootstrap.py --rewrite-metadata --github-secrets --supabase-schema
    python scripts/bootstrap.py --vercel-env --target production --verify
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jobhunt.bootstrap import run_bootstrap


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bootstrap Job Hunter ownership & services from local .env.")
    parser.add_argument("--env", default=str(ROOT / ".env"), help="Path to local .env file.")
    parser.add_argument("--repo", default="", help="Override GitHub owner/repo slug.")
    parser.add_argument(
        "--target",
        choices=("production", "preview", "development"),
        default="production",
        help="Vercel environment target (default: production).",
    )
    parser.add_argument("--all", action="store_true", help="Run metadata, secrets, schema, vercel env, and verify.")
    parser.add_argument("--rewrite-metadata", action="store_true", help="Update CODEOWNERS/ISSUE_TEMPLATE/pyproject URLs.")
    parser.add_argument("--github-secrets", action="store_true", help="Sync .env keys to GitHub Actions Secrets.")
    parser.add_argument("--supabase-schema", action="store_true", help="Apply idempotent supabase/schema.sql.")
    parser.add_argument("--vercel-env", action="store_true", help="Sync .env keys to Vercel Environment Variables.")
    parser.add_argument("--verify", action="store_true", help="Verify live health, catalog preview, and secret names.")
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without modifying external services.")
    args = parser.parse_args(argv)

    run_all = args.all or not any(
        (args.rewrite_metadata, args.github_secrets, args.supabase_schema, args.vercel_env, args.verify)
    )
    summary = run_bootstrap(
        root=ROOT,
        env_file=Path(args.env),
        repo=args.repo,
        vercel_target=args.target,
        rewrite_metadata=args.rewrite_metadata or run_all,
        github_secrets=args.github_secrets or run_all,
        supabase_schema=args.supabase_schema or run_all,
        vercel_env=args.vercel_env or run_all,
        verify=args.verify or run_all,
        dry_run=args.dry_run,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
