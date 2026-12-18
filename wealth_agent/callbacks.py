"""LangChain callback handler that writes tool / LLM activity to the audit log."""

from __future__ import annotations

import json
from typing import Any, Callable

from langchain_core.callbacks import BaseCallbackHandler

from .db import Store


def _preview(value: Any, limit: int = 1000) -> str:
    if isinstance(value, str):
        text = value
    elif hasattr(value, "content"):
        content = getattr(value, "content")
        text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:
            text = str(value)
    return text[:limit]


class AuditCallbackHandler(BaseCallbackHandler):
    """Persist tool calls/results and LLM responses into the Store audit table."""

    def __init__(
        self,
        store: Store,
        session_id: str,
        agent: str = "goals",
        trace_id: str = "t_agent",
        event_writer: Callable[[dict], Any] | None = None,
    ):
        self.store = store
        self.session_id = session_id
        self.agent = agent
        self.trace_id = trace_id
        self.event_writer = event_writer
        self._run_names: dict[str, str] = {}

    def _emit(self, event: dict) -> None:
        """Push a custom stream event (LangGraph get_stream_writer) if attached."""
        if self.event_writer is None:
            return
        try:
            self.event_writer(event)
        except Exception:
            pass

    # ── tools ──
    def on_tool_start(self, serialized: dict | None, input_str: str, *, run_id: Any = None, **kwargs: Any) -> None:
        name = (serialized or {}).get("name") if isinstance(serialized, dict) else None
        if not name:
            name = kwargs.get("name")
        if run_id is not None and name:
            self._run_names[str(run_id)] = name
        self.store.log(
            self.session_id,
            self.trace_id,
            "tool_call",
            {"agent": self.agent, "name": name, "input": _preview(input_str, 2000)},
            agent=self.agent,
            parent_trace_id=self.trace_id,
        )
        self._emit({
            "kind": "tool_call", "agent": self.agent, "name": name,
            "input_preview": _preview(input_str, 300),
        })

    def on_tool_end(self, output: Any, *, run_id: Any = None, **kwargs: Any) -> None:
        name = kwargs.get("name") or self._run_names.pop(str(run_id), None)
        self.store.log(
            self.session_id,
            self.trace_id,
            "tool_result",
            {"agent": self.agent, "name": name, "output": _preview(output)},
            agent=self.agent,
            parent_trace_id=self.trace_id,
        )
        self._emit({
            "kind": "tool_result", "agent": self.agent, "name": name,
            "output_preview": _preview(output, 300),
        })

    def on_tool_error(self, error: BaseException, *, run_id: Any = None, **kwargs: Any) -> None:
        name = kwargs.get("name") or self._run_names.pop(str(run_id), None)
        self.store.log(
            self.session_id,
            self.trace_id,
            "tool_error",
            {"agent": self.agent, "name": name, "error": str(error)[:1000]},
            agent=self.agent,
            parent_trace_id=self.trace_id,
        )
        self._emit({
            "kind": "tool_error", "agent": self.agent, "name": name,
            "error": str(error)[:300],
        })

    # ── llm ──
    def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        try:
            generations = getattr(response, "generations", None) or []
            message = generations[0][0].message if generations and generations[0] else None
            tool_calls = []
            text = ""
            if message is not None:
                text = message.content if isinstance(message.content, str) else json.dumps(
                    message.content, ensure_ascii=False, default=str
                )
                tool_calls = [tc.get("name") for tc in (getattr(message, "tool_calls", None) or [])]
            self.store.log(
                self.session_id,
                self.trace_id,
                "llm_response",
                {"agent": self.agent, "text": (text or "")[:500], "tool_calls": tool_calls},
                agent=self.agent,
                parent_trace_id=self.trace_id,
            )
            self._emit({
                "kind": "llm_response", "agent": self.agent,
                "tool_calls": tool_calls, "text": (text or "")[:200],
            })
        except Exception:
            # Audit must never break the agent run.
            pass
