"""Create a local user for the web login.

Usage:
    python scripts/create_user.py analyst secret123 --role advisor --name 分析员
    python scripts/create_user.py alice pw123 --role client
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.auth import create_user  # noqa: E402
from wealth_agent.config import get_settings  # noqa: E402
from wealth_agent.db import Store  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a local web user")
    parser.add_argument("username")
    parser.add_argument("password")
    parser.add_argument("--role", choices=["advisor", "client"], default="client")
    parser.add_argument("--name", default=None, help="display name")
    args = parser.parse_args()
    store = Store(get_settings().db_path)
    try:
        uid = create_user(store, args.username, args.password, args.role, args.name)
        print(f"created user id={uid} username={args.username} role={args.role}")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
