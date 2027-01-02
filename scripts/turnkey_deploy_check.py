#!/usr/bin/env python3
"""One-command read-only turnkey deployment readiness check for operators & buyers.

Combines local preflight checks with live endpoint & secret-name verification.
Never prints any API key, token, password, or secret value.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jobhunt.bootstrap import parse_env_file, verify_deployment
from jobhunt.cli import _load_env
from jobhunt.preflight import run_preflight_checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Job Hunter deployment readiness (zero secrets printed).")
    parser.add_argument("--env", default=str(ROOT / ".env"), help="Path to local .env file.")
    parser.add_argument("--skip-remote", action="store_true", help="Run local preflight checks only.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = parser.parse_args(argv)

    _load_env()
    preflight = run_preflight_checks()
    env = parse_env_file(Path(args.env))
    remote = None if args.skip_remote else verify_deployment(env)

    report = {
        "local_preflight_ok": bool(preflight.get("all_ok")),
        "local_checks": preflight.get("checks", []),
        "remediations": preflight.get("remediations", []),
        "remote_verify": remote,
    }
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Local preflight: {'PASS' if report['local_preflight_ok'] else 'FAIL'}")
        for chk in report["local_checks"]:
            mark = "OK" if chk.get("passed") else ("FAIL" if chk.get("critical") else "WARN")
            print(f"  [{mark:4s}] {chk.get('name')}")
        if remote:
            print("Remote verification:", json.dumps(remote.get("checks", {}), indent=2))
    remote_ok = True
    if remote:
        checks = remote.get("checks", {}) or {}
        if isinstance(checks, dict):
            for key in ("health_ok", "catalog_ok"):
                if key in checks and checks[key] is False:
                    remote_ok = False
    return 0 if (report["local_preflight_ok"] and remote_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
