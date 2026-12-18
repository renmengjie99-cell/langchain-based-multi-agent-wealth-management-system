"""Deterministic routing rules for the graph (never delegated to the LLM)."""

from __future__ import annotations

from .state import AdvisoryState

PRODUCER_ARTIFACT = {
    "profile": "profile",
    "goals": "goal_quantification",
    "allocation": "allocation",
    "screening": "screening",
    "companion": "companion_report",
}

PRODUCER_NODE = {
    "profile": "profile_ask",
    "goals": "goals",
    "allocation": "allocation",
    "screening": "screening",
    "companion": "companion",
}

PRODUCER_ORDER = {
    "quick_goal": ["goals"],
    "full_advisory": ["profile", "goals", "allocation", "screening"],
}

MAX_COMPLIANCE_ATTEMPTS = 3


def producer_order(state: AdvisoryState) -> list[str]:
    return PRODUCER_ORDER.get(state.get("workflow_type") or "quick_goal", ["goals"])


def next_producer_after(state: AdvisoryState, producer: str) -> str | None:
    order = producer_order(state)
    if producer not in order:
        return None
    index = order.index(producer)
    return order[index + 1] if index + 1 < len(order) else None


def route_after_intake(state: AdvisoryState) -> str:
    """After intake: ask for missing fields first, otherwise ask for confirmation."""
    if state.get("missing_fields"):
        return "clarify"
    return "confirm_gate"


def needs_human_gate(producer: str, state: AdvisoryState) -> bool:
    """Whether the artifact just produced must pass a human approval gate."""
    if producer == "profile":
        return True
    if producer == "goals":
        goals = state.get("goals") or {}
        for goal in goals.get("quantified_goals", []) or []:
            risk = goal.get("risk_budget") or {}
            if risk.get("within_risk_budget") is False:
                return True
            if "刚性" in str(risk.get("time_horizon_rigidity", "")):
                return True
        return False
    if producer == "allocation":
        allocation = state.get("allocation") or {}
        counts: dict[str, int] = {}
        for cockpit in allocation.get("global_cockpit_allocation") or []:
            for goal_id in cockpit.get("mapped_goals") or []:
                counts[goal_id] = counts.get(goal_id, 0) + 1
        return any(value > 1 for value in counts.values())
    if producer == "screening":
        return True
    if producer == "companion":
        report = state.get("companion_report") or {}
        return bool(report.get("action_list"))
    return False


def gate_name(producer: str, state: AdvisoryState) -> str:
    if producer == "goals":
        return "rigid_goal_review"
    if producer == "allocation":
        return "allocation_review"
    if producer == "screening":
        return "screening_review"
    if producer == "profile":
        return "profile_review"
    if producer == "companion":
        return "rebalance_confirm"
    return f"{producer}_review"


def route_after_compliance(state: AdvisoryState) -> str:
    """Conditional edge after the compliance node."""
    result = state.get("compliance_result") or {}
    producer = state.get("last_producer") or "goals"
    attempts = (state.get("compliance_attempts") or {}).get(producer, 0)

    if result.get("ok"):
        if needs_human_gate(producer, state):
            return "review_gate"
        nxt = next_producer_after(state, producer)
        return PRODUCER_NODE.get(nxt, nxt) if nxt else "finalize"

    if attempts >= MAX_COMPLIANCE_ATTEMPTS:
        return "escalate"
    return PRODUCER_NODE.get(producer, producer)
