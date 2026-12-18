"""Customer-profile nodes: multi-turn interview (profile_ask <-> profile_wait)."""

from __future__ import annotations

import json
from typing import Any

from langchain.agents import create_agent
from langgraph.types import interrupt

from ..callbacks import AuditCallbackHandler
from ..config import Settings, get_settings
from ..contracts import ProfileAskResult
from ..db import Store
from ..llm import make_llm
from ..skill import load_skill
from ..state import AdvisoryState
from ..tools.compliance_tools import compliance_check
from ..tools.safety_tools import pii_scrub, risk_score

SKILL_ID = "customer-profile"


def build_profile_prompt(
    goal_input: dict,
    transcript: list[dict] | None = None,
    review_comment: str | None = None,
) -> str:
    payload: dict[str, Any] = {
        "goal_input": goal_input or {},
        "profile_transcript": transcript or [],
    }
    if review_comment:
        payload["review_comment"] = review_comment
    return json.dumps(payload, ensure_ascii=False, indent=2)


def default_profile_agent(settings: Settings | None = None):
    s = settings or get_settings()
    model = make_llm(s)
    _, body = load_skill(SKILL_ID)
    return create_agent(
        model=model,
        tools=[risk_score, pii_scrub, compliance_check],
        system_prompt=body,
        response_format=ProfileAskResult,
        name="profile_agent",
    )


def make_profile_ask_node(store: Store, agent, model_name: str | None = None):
    def node(state: AdvisoryState) -> dict:
        session_id = state["session_id"]
        trace_id = state.get("thread_id") or session_id
        transcript = list(state.get("profile_transcript") or [])
        prompt = build_profile_prompt(
            state.get("goal_input") or {}, transcript, state.get("review_comment")
        )
        writer = None
        try:
            from langgraph.config import get_stream_writer

            writer = get_stream_writer()
        except Exception:
            writer = None
        handler = AuditCallbackHandler(
            store, session_id, agent="profile", trace_id=trace_id, event_writer=writer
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
                raise RuntimeError("profile agent 未返回结构化结果（structured_response 为空）")
        ask = raw if isinstance(raw, ProfileAskResult) else ProfileAskResult.model_validate(raw)

        if ask.done and ask.profile is not None:
            data = ask.profile.model_dump()
            data["session_id"] = session_id
            data["review_status"] = "pending_review"
            version = store.save_artifact(
                session_id,
                "profile",
                data,
                status="draft",
                skill_id="CP-KYC-001",
                skill_version="1.0.0",
                model=model_name,
                trace_id=trace_id,
            )
            store.log(
                session_id,
                trace_id,
                "artifact_saved",
                {"agent": "profile", "name": "profile", "version": version},
                agent="profile",
                parent_trace_id=trace_id,
            )
            return {
                "profile": data,
                "profile_transcript": transcript,
                "last_producer": "profile",
                "pending_question": None,
                "review_comment": None,
                "review_decision": None,
            }

        if ask.done and ask.profile is None:
            raise RuntimeError("profile agent 标记 done=true 但没有给出 profile")

        return {
            "profile": None,
            "pending_question": ask.question or "请补充更多信息。",
            "profile_transcript": transcript,
        }

    return node


def profile_wait(state: AdvisoryState) -> dict:
    """Interrupt for one profile question; append the Q/A pair to the transcript."""
    question = state.get("pending_question") or "请补充更多信息。"
    answer = interrupt({"kind": "question", "question": question})
    if isinstance(answer, dict):
        answer = answer.get("answer") or answer.get("text") or ""
    answer = str(answer or "").strip()
    transcript = list(state.get("profile_transcript") or [])
    transcript.append({"question": question, "answer": answer})
    return {"profile_transcript": transcript, "pending_question": None}
