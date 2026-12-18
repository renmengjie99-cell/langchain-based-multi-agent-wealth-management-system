"""Backup wealth_agent.db and checkpoints.db using SQLite's online backup API.

Usage:
    python scripts/backup.py
    python scripts/backup.py --out ./backups/wealth
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wealth_agent.config import get_settings  # noqa: E402


def backup_sqlite(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(src)
    dst_conn = sqlite3.connect(dst)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup SQLite databases")
    parser.add_argument("--out", default=None, help="output directory (default: backups/<timestamp>)")
    args = parser.parse_args()
    settings = get_settings()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out) if args.out else ROOT / "backups" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for src in (Path(settings.db_path), Path(settings.checkpoint_path)):
        dst = out_dir / src.name
        if backup_sqlite(src, dst):
            saved.append(dst)
    print(f"backup dir: {out_dir}")
    for path in saved:
        print(f"  saved: {path} ({path.stat().st_size} bytes)")
    if not saved:
        print("no database files found")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
