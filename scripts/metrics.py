"""Print operational metrics aggregated from wealth_agent.db (same payload as GET /api/metrics)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wealth_agent.config import get_settings  # noqa: E402
from wealth_agent.db import Store  # noqa: E402


def collect(store: Store) -> dict:
    sessions = store.list_sessions(1000)
    by_status: dict[str, int] = {}
    for item in sessions:
        by_status[item["status"]] = by_status.get(item["status"], 0) + 1
    runs = store.list_companion_runs(limit=1000)
    runs_by: dict[str, int] = {}
    for run in runs:
        runs_by[run["status"]] = runs_by.get(run["status"], 0) + 1
    event_counts: dict[str, int] = {}
    decisions: dict[str, int] = {}
    compliance = {"ok": 0, "fail": 0, "degraded": 0}
    fallbacks = 0
    for item in sessions[:200]:
        for event in store.get_audit(item["id"]):
            name = event["event"]
            event_counts[name] = event_counts.get(name, 0) + 1
            payload = event["payload"]
            if name == "approval_decision":
                action = payload.get("action") or "unknown"
                decisions[action] = decisions.get(action, 0) + 1
            elif name == "compliance_result":
                if payload.get("ok"):
                    compliance["ok"] += 1
                else:
                    compliance["fail"] += 1
                if payload.get("degraded"):
                    compliance["degraded"] += 1
            elif name == "agent_fallback":
                fallbacks += 1
    return {
        "sessions": {"total": len(sessions), "by_status": by_status},
        "companion_runs": {"total": len(runs), "by_status": runs_by},
        "audit_event_counts": event_counts,
        "approval_decisions": decisions,
        "compliance": compliance,
        "agent_fallbacks": fallbacks,
        "triggers": len(store.list_triggers()),
    }


def main() -> int:
    store = Store(get_settings().db_path)
    try:
        print(json.dumps(collect(store), ensure_ascii=False, indent=2))
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
