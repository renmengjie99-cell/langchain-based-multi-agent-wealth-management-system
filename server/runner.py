"""Run the LangGraph in the background and translate its stream into SSE events."""

from __future__ import annotations

import asyncio
from datetime import datetime

from langgraph.types import Command

from wealth_agent.db import Store

from .bus import Bus

NODE_TITLES = {
    "intake": "需求提取",
    "clarify": "追问补全",
    "confirm_gate": "参数确认",
    "profile_ask": "客户画像",
    "profile_wait": "画像提问",
    "goals": "目标量化",
    "allocation": "配置方案",
    "screening": "产品筛选",
    "compliance_check": "合规检查",
    "review_gate": "人工复核",
    "escalate": "人工处理",
    "finalize": "汇总归档",
    "trigger_load": "读取上游产物",
    "companion": "动态陪伴",
    "companion_gate": "再平衡确认",
}

# Only token-stream chat-facing nodes; internal nodes stay quiet.
CLIENT_VISIBLE_MSG_NODES = {"intake", "profile_ask"}

# node name -> (state key, artifact name)
ARTIFACT_KEYS = {
    "profile_ask": ("profile", "profile"),
    "goals": ("goals", "goal_quantification"),
    "allocation": ("allocation", "allocation"),
    "screening": ("screening", "screening"),
    "companion": ("companion_report", "companion_report"),
}
ARTIFACT_KEY_TO_NAME = {
    "profile": "profile",
    "goals": "goal_quantification",
    "allocation": "allocation",
    "screening": "screening",
    "companion_report": "companion_report",
}


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def translate(mode: str, chunk) -> list[dict]:
    """Translate a LangGraph stream chunk into our unified event dicts."""
    events: list[dict] = []

    if mode == "tasks":
        if not isinstance(chunk, dict):
            return events
        name = chunk.get("name")
        if not name or str(name).startswith("__"):
            return events
        title = NODE_TITLES.get(name, name)
        if "result" not in chunk and "error" not in chunk:
            events.append({"kind": "node_start", "node": name, "title": title})
        else:
            interrupts = chunk.get("interrupts") or []
            if interrupts:
                # Node is suspended waiting for a human; not finished yet.
                return events
            err = chunk.get("error")
            ev = {"kind": "node_end", "node": name, "title": title, "ok": err is None}
            if err:
                ev["error"] = str(err)[:500]
            events.append(ev)
        return events

    if mode == "updates":
        if not isinstance(chunk, dict):
            return events
        if "__interrupt__" in chunk:
            for item in chunk.get("__interrupt__") or ():
                value = getattr(item, "value", item)
                if not isinstance(value, dict):
                    value = {"kind": "approval_required", "summary": value}
                kind = "question" if value.get("kind") == "question" else "approval_required"
                events.append({**value, "kind": kind})
            return events
        for node, update in chunk.items():
            if not isinstance(update, dict):
                continue
            if node in ARTIFACT_KEYS:
                key, name = ARTIFACT_KEYS[node]
                if update.get(key):
                    events.append(
                        {
                            "kind": "artifact",
                            "name": name,
                            "artifact": key,
                            "data": update[key],
                        }
                    )
            if node in ("review_gate", "compliance_check"):
                for key, name in ARTIFACT_KEY_TO_NAME.items():
                    if update.get(key):
                        events.append(
                            {"kind": "artifact", "name": name, "artifact": key, "data": update[key]}
                        )
            if node == "compliance_check" and "compliance_result" in update:
                cr = update.get("compliance_result") or {}
                events.append(
                    {
                        "kind": "compliance_result",
                        "artifact": cr.get("artifact", "goals"),
                        "ok": cr.get("ok"),
                        "hits": cr.get("hits", []),
                        "severity": cr.get("severity"),
                        "degraded": cr.get("degraded", False),
                        "injected": cr.get("injected", False),
                    }
                )
            if node == "review_gate" and "review_decision" in update:
                decision = update.get("review_decision") or {}
                events.append(
                    {
                        "kind": "review_decision",
                        "action": decision.get("action"),
                        "comment": decision.get("comment", ""),
                    }
                )
        return events

    if mode == "custom":
        if isinstance(chunk, dict) and "kind" in chunk:
            events.append(dict(chunk))
        return events

    if mode == "messages":
        try:
            message_chunk, metadata = chunk
        except (TypeError, ValueError):
            return events
        metadata = metadata or {}
        node = str(metadata.get("langgraph_node", ""))
        namespace = str(metadata.get("langgraph_checkpoint_ns", ""))
        visible = node in CLIENT_VISIBLE_MSG_NODES or any(
            namespace.startswith(prefix) for prefix in CLIENT_VISIBLE_MSG_NODES
        )
        if not visible:
            return events
        content = getattr(message_chunk, "content", "")
        text = ""
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            parts: list[str] = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text":
                    parts.append(str(part.get("text", "")))
                elif isinstance(part, str):
                    parts.append(part)
            text = "".join(parts)
        if text:
            events.append({"kind": "token", "node": node or "intake", "text": text})
        return events

    return events


async def _pending_interrupts(graph, config) -> list:
    snapshot = await graph.aget_state(config)
    pending: list = []
    for task in snapshot.tasks or []:
        for intr in getattr(task, "interrupts", None) or ():
            pending.append(getattr(intr, "value", intr))
    return pending


async def pump(
    graph,
    graph_input,
    config: dict,
    sid: str,
    bus: Bus,
    store: Store,
    *,
    model_name: str = "",
    skill_name: str = "goal-quantification-engine",
    skill_version: str = "1.1.0",
) -> None:
    """Consume graph.astream and publish unified events to the bus + audit."""
    trace_id = config["configurable"]["thread_id"]

    async def emit(event: dict) -> None:
        payload = {"ts": now_iso(), **event}
        full = bus.publish(sid, payload)
        try:
            store.log(
                sid, trace_id, payload["kind"], full, agent=payload.get("agent")
            )
        except Exception:
            pass

    try:
        if not isinstance(graph_input, Command):
            await emit(
                {
                    "kind": "run_start",
                    "session_id": sid,
                    "model": model_name,
                    "skill": skill_name,
                    "skill_version": skill_version,
                }
            )
        await emit({"kind": "session_status", "status": "running"})

        # NOTE: "messages" streaming is intentionally NOT requested here.
        # Asking LangGraph for token streaming forces streaming=True on every model call,
        # and DashScope/Qwen streaming with parallel tool calls intermittently produces
        # malformed function.arguments (400 InvalidParameter).  Structured-output calls
        # carry no plain text tokens anyway.  translate("messages", ...) is kept for
        # future chat-facing token streaming if/when a model/provider supports it safely.
        async for mode, chunk in graph.astream(
            graph_input,
            config,
            stream_mode=["tasks", "updates", "custom"],
        ):
            for ev in translate(mode, chunk):
                if ev["kind"] == "artifact":
                    try:
                        arts = [
                            a for a in store.get_artifacts(sid) if a["name"] == ev["name"]
                        ]
                        if arts:
                            ev = {**ev, "version": arts[0]["version"]}
                    except Exception:
                        pass
                await emit(ev)

        snapshot = await graph.aget_state(config)
        pending: list = []
        for task in snapshot.tasks or []:
            for intr in getattr(task, "interrupts", None) or ():
                pending.append(getattr(intr, "value", intr))
        values = snapshot.values or {}

        if pending:
            kinds = {p.get("kind") for p in pending if isinstance(p, dict)}
            await emit(
                {
                    "kind": "session_status",
                    "status": "waiting_user" if "question" in kinds else "waiting_approval",
                }
            )
        elif values.get("failed_reason"):
            await emit({"kind": "failed", "error": values.get("failed_reason")})
        elif values.get("finalized"):
            await emit({"kind": "completed", "session_id": sid})
        else:
            await emit({"kind": "session_status", "status": "idle"})
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        try:
            store.update_session_status(sid, "failed")
            store.log(
                sid,
                trace_id,
                "run_failed",
                {"error": str(exc), "type": exc.__class__.__name__, "agent": "runner"},
                agent="runner",
            )
        except Exception:
            pass
        await emit({"kind": "failed", "error": f"{type(exc).__name__}: {exc}"})
