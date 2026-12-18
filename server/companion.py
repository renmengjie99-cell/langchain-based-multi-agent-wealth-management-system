"""Companion runtime helpers: idempotent trigger start, background task, pending lookup."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime

from langgraph.types import Command

from wealth_agent.db import Store
from wealth_agent.graph import MAX_STEPS

from .runner import pump

SKILL_NAME = "dynamic-rebalancing-and-companion"
SKILL_VERSION = "1.0.0"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def allocate_trigger_id() -> str:
    return "T-" + uuid.uuid4().hex[:10]


def _register_task(app, task: asyncio.Task) -> None:
    app.state.companion_tasks.add(task)
    task.add_done_callback(app.state.companion_tasks.discard)


def start_companion(
    app,
    session_id: str,
    trigger: dict,
    *,
    trigger_id: str | None = None,
    portfolio_snapshot: dict | None = None,
) -> tuple[bool, dict]:
    """Create a companion run (idempotent by trigger_id) and start it in the background."""
    store: Store = app.state.store
    if store.get_session(session_id) is None:
        raise KeyError(session_id)
    trigger_id = trigger_id or allocate_trigger_id()
    thread_id = f"companion-{session_id}-{trigger_id}"
    trigger_type = trigger.get("trigger_type", "event")
    if not store.create_companion_run(trigger_id, session_id, thread_id, trigger_type):
        return False, {"trigger_id": trigger_id, "session_id": session_id, "duplicate": True}
    state = {
        "session_id": session_id,
        "thread_id": thread_id,
        "workflow_type": "companion",
        "trigger_id": trigger_id,
        "trigger": trigger,
        "portfolio_snapshot": portfolio_snapshot or {},
    }
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": MAX_STEPS}
    task = asyncio.create_task(
        _run_task(app, app.state.companion_graph, state, config, session_id, trigger_id)
    )
    _register_task(app, task)
    return True, {"trigger_id": trigger_id, "thread_id": thread_id, "session_id": session_id}


def resume_companion(app, session_id: str, run: dict, payload: dict) -> dict:
    """Resume a suspended companion run (e.g. rebalance_confirm gate)."""
    trigger_id = run["trigger_id"]
    thread_id = run["thread_id"]
    app.state.store.update_companion_run_status(trigger_id, "running")
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": MAX_STEPS}
    task = asyncio.create_task(
        _run_task(
            app,
            app.state.companion_graph,
            Command(resume=payload),
            config,
            session_id,
            trigger_id,
        )
    )
    _register_task(app, task)
    return {"trigger_id": trigger_id, "thread_id": thread_id, "session_id": session_id}


async def _run_task(app, graph, graph_input, config, session_id: str, trigger_id: str) -> None:
    store: Store = app.state.store
    trace_id = config["configurable"]["thread_id"]
    status = "failed"
    try:
        await pump(
            graph,
            graph_input,
            config,
            session_id,
            app.state.bus,
            store,
            model_name=app.state.model_name,
            skill_name=SKILL_NAME,
            skill_version=SKILL_VERSION,
        )
        snapshot = await graph.aget_state(config)
        pending = any(
            getattr(task, "interrupts", None) for task in (snapshot.tasks or [])
        )
        values = snapshot.values or {}
        if pending:
            status = "waiting_approval"
        elif values.get("failed_reason"):
            status = "failed"
        elif values.get("finalized"):
            status = "completed"
        else:
            status = "idle"
    except Exception as exc:  # noqa: BLE001
        status = "failed"
        try:
            store.log(
                session_id,
                trace_id,
                "run_failed",
                {"error": str(exc), "type": exc.__class__.__name__, "agent": "companion"},
                agent="companion",
                parent_trace_id=trace_id,
            )
        except Exception:
            pass
    finally:
        try:
            store.update_companion_run_status(trigger_id, status)
        except Exception:
            pass


async def pending_companion_interrupts(app, session_id: str) -> list[tuple[dict, list]]:
    """Return [(run_row, [interrupt_payload, ...]), ...] for suspended companion runs."""
    results: list[tuple[dict, list]] = []
    for run in app.state.store.list_companion_runs(session_id):
        if run["status"] in ("completed", "failed"):
            continue
        config = {"configurable": {"thread_id": run["thread_id"]}}
        snapshot = await app.state.companion_graph.aget_state(config)
        pending = [
            getattr(intr, "value", intr)
            for task in (snapshot.tasks or [])
            for intr in (getattr(task, "interrupts", None) or ())
        ]
        if pending:
            results.append((run, pending))
    return results
