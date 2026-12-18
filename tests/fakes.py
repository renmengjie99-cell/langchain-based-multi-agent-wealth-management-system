"""Test doubles: a scripted chat model to exercise real create_agent loops offline."""

from __future__ import annotations

from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class ScriptedChatModel(BaseChatModel):
    """Returns preset AIMessages in order. Supports bind_tools (returns self)."""

    responses: list[Any]
    idx: int = 0
    bound_tool_names: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs: Any):
        names: list[str] = []
        for item in tools:
            if isinstance(item, dict):
                names.append(
                    item.get("function", {}).get("name") or item.get("name") or str(item)
                )
            else:
                names.append(getattr(item, "name", str(item)))
        self.bound_tool_names = names
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs: Any):
        index = min(self.idx, len(self.responses) - 1)
        message = self.responses[index]
        self.idx += 1
        return ChatResult(generations=[ChatGeneration(message=message)])


def education_tool_args() -> dict:
    return {
        "goal_id": "G001",
        "wish_name": "子女海外教育",
        "years": 6,
        "current_cost_reference": 1500000,
        "current_savings": 800000,
        "monthly_savings_capacity": 10000,
        "inflation_rate": 0.05,
        "max_drawdown_tolerance": 0.15,
        "rigidity": "rigid",
    }


def tool_call_message(name: str, args: dict, call_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": call_id, "type": "tool_call"}],
    )
