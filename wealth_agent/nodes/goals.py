"""Goals (goal-quantification) producer node."""

from __future__ import annotations

import json
from typing import Any

from langchain.agents import create_agent

from ..callbacks import AuditCallbackHandler
from ..config import Settings, get_settings
from ..contracts import GoalOutput
from ..db import Store
from ..llm import make_llm
from ..skill import load_skill
from ..state import AdvisoryState
from ..tools.compliance_tools import compliance_check
from ..tools.finance_tools import calculate_goal

SKILL_ID = "goal-quantification"


def build_goal_prompt(goal_input: dict, review_comment: str | None = None) -> str:
    """Build the single user message for the goals sub-agent.

    Only the fields the Skill declares are included (least privilege).
    """
    payload: dict[str, Any] = {"goal_input": goal_input}
    if review_comment:
        payload["review_comment"] = review_comment
    return json.dumps(payload, ensure_ascii=False, indent=2)


def default_goal_agent(settings: Settings | None = None):
    """Create the real LangChain agent (create_agent) for goal quantification."""
    s = settings or get_settings()
    model = make_llm(s)
    _, body = load_skill(SKILL_ID)
    return create_agent(
        model=model,
        tools=[calculate_goal, compliance_check],
        system_prompt=body,
        response_format=GoalOutput,
        name="goals_agent",
    )


def make_goal_node(store: Store, agent, model_name: str | None = None):
    """Node function: call the goals agent, validate, and persist the artifact.

    `agent` only needs an ``invoke({"messages": [...]}, config=...)`` method that
    returns a dict with ``structured_response``.  Tests inject deterministic
    stubs through this parameter.
    """

    def node(state: AdvisoryState) -> dict:
        session_id = state["session_id"]
        trace_id = state.get("thread_id") or session_id
        prompt = build_goal_prompt(
            state.get("goal_input") or {}, state.get("review_comment")
        )
        writer = None
        try:
            from langgraph.config import get_stream_writer

            writer = get_stream_writer()
        except Exception:
            writer = None
        handler = AuditCallbackHandler(
            store, session_id, agent="goals", trace_id=trace_id,
            event_writer=writer,
        )
        result = None
        raw = None
        for attempt in range(2):
            try:
                result = agent.invoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config={"callbacks": [handler]},
                )
            except Exception:  # noqa: BLE001
                if attempt == 0:
                    continue
                raise
            raw = result.get("structured_response")
            if raw is not None:
                break
            if attempt == 1:
                raise RuntimeError("goals agent 未返回结构化结果（structured_response 为空）")
        output = raw if isinstance(raw, GoalOutput) else GoalOutput.model_validate(raw)
        data = output.model_dump()

        version = store.save_artifact(
            session_id,
            "goal_quantification",
            data,
            status="draft",
            skill_id="GQ-CFP-002",
            skill_version="1.1.0",
            model=model_name,
            trace_id=trace_id,
        )
        store.log(
            session_id,
            trace_id,
            "artifact_saved",
            {"agent": "goals", "name": "goal_quantification", "version": version},
            agent="goals",
            parent_trace_id=trace_id,
        )
        return {
            "goals": data,
            "last_producer": "goals",
            "review_comment": None,
            "review_decision": None,
        }

    return node
