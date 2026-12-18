"""Graph assembly (L3: full five-step advisory chain + quick_goal slice).

quick_goal:     START -> intake -> (clarify <-> intake) -> confirm_gate -> goals
                       -> compliance_check -> review_gate/escalate -> finalize -> END
full_advisory:  confirm_gate -> profile_ask <-> profile_wait -> compliance_check
                       -> review_gate -> goals -> allocation -> screening -> finalize
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from .db import Store
from .mock_agents import (
    StubAllocationAgent,
    StubCompanionAgent,
    StubGoalAgent,
    StubProfileAgent,
    StubScreeningAgent,
)
from .nodes.allocation import make_allocation_node
from .nodes.companion import (
    make_companion_gate,
    make_companion_node,
    make_finalize_report_node,
    make_trigger_load_node,
)
from .nodes.compliance import make_compliance_node
from .nodes.gates import clarify, escalate, make_confirm_gate, make_finalize_node, make_review_gate
from .nodes.goals import make_goal_node
from .nodes.intake import make_intake_node
from .nodes.profile import make_profile_ask_node, profile_wait
from .nodes.screening import make_screening_node
from .routing import route_after_compliance, route_after_intake
from .state import AdvisoryState

MAX_STEPS = 80

ROUTE_TARGETS = {
    "profile_ask": "profile_ask",
    "goals": "goals",
    "allocation": "allocation",
    "screening": "screening",
    "review_gate": "review_gate",
    "escalate": "escalate",
    "finalize": "finalize",
}


def build_graph(
    store: Store,
    goal_agent=None,
    checkpointer=None,
    model_name: str | None = None,
    intake_agent=None,
    profile_agent=None,
    allocation_agent=None,
    screening_agent=None,
    judge_llm=None,
):
    """Build and compile the advisory graph.

    Agents follow the create_agent contract: .invoke({"messages": [...]}, config=...)
    returning {"structured_response": <contract>}.  Missing agents default to the
    deterministic stubs (useful for tests and offline demos).
    """
    goal_agent = goal_agent or StubGoalAgent()
    profile_agent = profile_agent or StubProfileAgent()
    allocation_agent = allocation_agent or StubAllocationAgent()
    screening_agent = screening_agent or StubScreeningAgent()

    builder = StateGraph(AdvisoryState)
    builder.add_node("intake", make_intake_node(intake_agent, store))
    builder.add_node("clarify", clarify)
    builder.add_node("confirm_gate", make_confirm_gate(store))
    builder.add_node("profile_ask", make_profile_ask_node(store, profile_agent, model_name=model_name))
    builder.add_node("profile_wait", profile_wait)
    builder.add_node("goals", make_goal_node(store, goal_agent, model_name=model_name))
    builder.add_node("allocation", make_allocation_node(store, allocation_agent, model_name=model_name))
    builder.add_node("screening", make_screening_node(store, screening_agent, model_name=model_name))
    builder.add_node("compliance_check", make_compliance_node(store, judge_llm=judge_llm))
    builder.add_node("review_gate", make_review_gate(store))
    builder.add_node("escalate", escalate)
    builder.add_node("finalize", make_finalize_node(store))

    builder.add_edge(START, "intake")
    builder.add_conditional_edges(
        "intake",
        route_after_intake,
        {"clarify": "clarify", "confirm_gate": "confirm_gate"},
    )
    builder.add_edge("clarify", "intake")
    # confirm_gate / review_gate / escalate return Command(goto=...).
    builder.add_conditional_edges(
        "profile_ask",
        lambda state: "compliance_check" if state.get("profile") else "profile_wait",
        {"compliance_check": "compliance_check", "profile_wait": "profile_wait"},
    )
    builder.add_edge("profile_wait", "profile_ask")
    builder.add_edge("goals", "compliance_check")
    builder.add_edge("allocation", "compliance_check")
    builder.add_edge("screening", "compliance_check")
    builder.add_conditional_edges(
        "compliance_check",
        route_after_compliance,
        ROUTE_TARGETS,
    )
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)


COMPANION_ROUTE_TARGETS = {
    "companion": "companion",
    "review_gate": "companion_gate",
    "escalate": "escalate",
    "finalize": "finalize",
}


def build_companion_graph(
    store: Store,
    companion_agent=None,
    checkpointer=None,
    model_name: str | None = None,
    judge_llm=None,
):
    """Independent graph for event / threshold / schedule triggered companion reports."""
    companion_agent = companion_agent or StubCompanionAgent()
    builder = StateGraph(AdvisoryState)
    builder.add_node("trigger_load", make_trigger_load_node(store))
    builder.add_node("companion", make_companion_node(store, companion_agent, model_name=model_name))
    builder.add_node("compliance_check", make_compliance_node(store, judge_llm=judge_llm))
    builder.add_node("companion_gate", make_companion_gate(store))
    builder.add_node("escalate", escalate)
    builder.add_node("finalize", make_finalize_report_node(store))

    builder.add_edge(START, "trigger_load")
    builder.add_edge("trigger_load", "companion")
    builder.add_edge("companion", "compliance_check")
    builder.add_conditional_edges(
        "compliance_check", route_after_compliance, COMPANION_ROUTE_TARGETS
    )
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)
