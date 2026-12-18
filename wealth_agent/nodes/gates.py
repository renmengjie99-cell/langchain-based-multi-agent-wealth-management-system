"""Human-in-the-loop gates: clarify, confirm_gate, review_gate, escalate, finalize.

All human interaction goes through LangGraph's interrupt()/Command(resume=...).
"""

from __future__ import annotations

from pydantic import ValidationError
from langgraph.types import Command, interrupt

from ..contracts import AllocationPlan, CustomerProfile, GoalInput, GoalOutput, ScreenedPortfolio
from ..db import Store
from ..routing import PRODUCER_ARTIFACT, PRODUCER_NODE, gate_name, next_producer_after
from ..state import AdvisoryState

VALIDATION_MODELS = {
    "goals": GoalOutput,
    "profile": CustomerProfile,
    "allocation": AllocationPlan,
    "screening": ScreenedPortfolio,
}


# ── clarify / confirm ──
def clarify(state: AdvisoryState) -> dict:
    """Ask one clarifying question via interrupt and append the answer to user_input."""
    question = state.get("pending_question") or "请补充一个关键信息。"
    answer = interrupt({"kind": "question", "question": question})
    if isinstance(answer, dict):
        answer = answer.get("answer") or answer.get("text") or ""
    answer = str(answer or "").strip()
    previous = state.get("user_input") or ""
    updated = (previous + f"\n[补充] {answer}").strip() if answer else previous
    return {
        "user_input": updated,
        "pending_question": None,
        "missing_fields": [],
        "structured_input": False,
        "form_error": None,
    }


def make_confirm_gate(store: Store | None = None):
    """Parameter confirmation gate (interrupt: approve / edit / cancel)."""

    def confirm_gate(state: AdvisoryState) -> Command:
        goal_input = state.get("goal_input") or {}
        session_id = state.get("session_id", "")
        trace_id = state.get("thread_id") or session_id

        decision = interrupt(
            {
                "kind": "approval_required",
                "gate": "param_confirm",
                "artifact": "goal_input",
                "summary": goal_input,
                "error": state.get("form_error"),
                "options": ["approve", "edit", "cancel"],
            }
        )
        decision = decision if isinstance(decision, dict) else {"action": str(decision)}
        action = decision.get("action")

        if store is not None and session_id:
            store.log(
                session_id,
                trace_id,
                "approval_decision",
                {
                    "agent": "human",
                    "gate": "param_confirm",
                    "artifact": "goal_input",
                    "action": action,
                    "comment": decision.get("comment", ""),
                    "decided_by": decision.get("decided_by", "用户（页面）"),
                },
                agent="human",
                parent_trace_id=trace_id,
            )

        if action == "approve":
            first_node = (
                "profile_ask"
                if state.get("workflow_type") == "full_advisory"
                else "goals"
            )
            return Command(
                goto=first_node,
                update={"confirm_decision": decision, "form_error": None, "review_comment": None},
            )

        if action == "edit":
            edited = decision.get("edited")
            try:
                model = GoalInput.model_validate(edited)
            except (ValidationError, TypeError) as exc:
                return Command(
                    goto="confirm_gate",
                    update={"form_error": f"修改后的参数不合法：{str(exc)[:300]}"},
                )
            data = model.model_dump()
            if session_id:
                data["session_id"] = session_id
            return Command(
                goto="confirm_gate",
                update={"goal_input": data, "form_error": None},
            )

        return Command(
            goto="finalize",
            update={
                "failed_reason": decision.get("comment") or "用户取消分析",
                "confirm_decision": decision,
            },
        )

    return confirm_gate


# ── summaries for approval cards ──
def summarize_goals(goals: dict) -> dict:
    items = []
    warnings: list[str] = []
    for goal in (goals or {}).get("quantified_goals", []) or []:
        target = goal.get("target_profile") or {}
        path = goal.get("implementation_path") or {}
        risk = goal.get("risk_budget") or {}
        items.append(
            {
                "goal_id": goal.get("goal_id"),
                "wish": goal.get("wish"),
                "fv": target.get("target_amount_fv"),
                "required_return_pct": path.get("required_annual_return_pct"),
                "ceiling_pct": round(float(risk.get("risk_return_ceiling", 0.0)) * 100.0, 2),
                "within_budget": risk.get("within_risk_budget"),
            }
        )
        warnings.extend(goal.get("warnings", []) or [])
    return {"kind": "goals", "goals": items, "warnings": warnings}


def summarize_profile(profile: dict) -> dict:
    risk = (profile or {}).get("risk_profile") or {}
    constraint = (profile or {}).get("constraint_profile") or {}
    return {
        "kind": "profile",
        "risk": {
            "risk_tolerance_score": risk.get("risk_tolerance_score"),
            "max_drawdown_tolerance": risk.get("max_drawdown_tolerance"),
            "behavioral_bias": risk.get("behavioral_bias"),
            "investment_experience": risk.get("investment_experience"),
        },
        "prohibited_investments": constraint.get("prohibited_investments") or [],
        "goal_count": len((profile or {}).get("goal_profile") or []),
        "pending_questions": (profile or {}).get("pending_questions") or [],
    }


def summarize_allocation(allocation: dict) -> dict:
    summary = (allocation or {}).get("portfolio_summary") or {}
    cockpits = [
        {
            "cockpit_name": c.get("cockpit_name"),
            "ratio": c.get("allocation_percentage_of_total_portfolio"),
            "mapped_goals": c.get("mapped_goals") or [],
        }
        for c in (allocation or {}).get("global_cockpit_allocation") or []
    ]
    return {
        "kind": "allocation",
        "cockpits": cockpits,
        "total_allocation": summary.get("total_allocation_check"),
        "risk_budget_met": (summary.get("constraint_compliance") or {}).get("risk_budget_met"),
        "stress_test_summary": summary.get("stress_test_summary"),
    }


def summarize_screening(screening: dict) -> dict:
    classes = []
    for item in (screening or {}).get("screened_portfolio") or []:
        classes.append(
            {
                "cockpit_name": item.get("cockpit_name"),
                "asset_class": item.get("asset_class"),
                "target_weight": item.get("target_weight"),
                "funds": [
                    {
                        "rank": s.get("rank"),
                        "fund_code": s.get("fund_code"),
                        "fund_name": s.get("fund_name"),
                        "is_primary": s.get("is_primary"),
                    }
                    for s in item.get("shortlist") or []
                ],
            }
        )
    return {
        "kind": "screening",
        "asset_classes": classes,
        "excluded_count": len((screening or {}).get("excluded_log") or []),
    }


def summarize_artifact(producer: str, state: AdvisoryState) -> dict:
    if producer == "goals":
        return summarize_goals(state.get("goals") or {})
    if producer == "profile":
        return summarize_profile(state.get("profile") or {})
    if producer == "allocation":
        return summarize_allocation(state.get("allocation") or {})
    if producer == "screening":
        return summarize_screening(state.get("screening") or {})
    return {"artifact": producer}


# ── review gate ──
def make_review_gate(store: Store | None = None):
    def review_gate(state: AdvisoryState) -> Command:
        producer = state.get("last_producer") or "goals"
        session_id = state.get("session_id", "")
        trace_id = state.get("thread_id") or session_id

        decision = interrupt(
            {
                "kind": "approval_required",
                "gate": gate_name(producer, state),
                "artifact": producer,
                "summary": summarize_artifact(producer, state),
                "options": ["approve", "reject", "edit"],
            }
        )
        decision = decision if isinstance(decision, dict) else {"action": str(decision)}
        action = decision.get("action")

        if store is not None and session_id:
            store.log(
                session_id,
                trace_id,
                "approval_decision",
                {
                    "agent": "human",
                    "gate": gate_name(producer, state),
                    "artifact": producer,
                    "action": action,
                    "comment": decision.get("comment", ""),
                    "decided_by": decision.get("decided_by", "顾问（演示）"),
                },
                agent="human",
                parent_trace_id=trace_id,
            )

        if action == "approve":
            if store is not None and session_id:
                store.set_latest_artifact_status(
                    session_id, PRODUCER_ARTIFACT.get(producer, producer), "approved"
                )
            nxt = next_producer_after(state, producer)
            goto = PRODUCER_NODE.get(nxt, nxt) if nxt else "finalize"
            return Command(
                goto=goto or "finalize",
                update={"review_decision": decision, "review_comment": None},
            )

        if action == "reject":
            if store is not None and session_id:
                store.set_latest_artifact_status(
                    session_id, PRODUCER_ARTIFACT.get(producer, producer), "rejected"
                )
            update: dict = {
                "review_comment": decision.get("comment")
                or "顾问驳回，请复核后重新提交。",
                "review_decision": decision,
            }
            if producer == "profile":
                update["profile"] = None  # force profile_ask to run again
            return Command(goto=PRODUCER_NODE.get(producer, producer), update=update)

        if action == "edit":
            edited = decision.get("edited")
            model_cls = VALIDATION_MODELS.get(producer, GoalOutput)
            try:
                output = model_cls.model_validate(edited)
            except (ValidationError, TypeError) as exc:
                return Command(
                    goto=PRODUCER_NODE.get(producer, producer),
                    update={
                        "review_comment": f"人工修改格式非法，请重新生成。校验错误: {exc}",
                        "review_decision": decision,
                    },
                )
            data = output.model_dump()
            if producer in ("goals", "profile") and not data.get("session_id"):
                data["session_id"] = session_id
            return Command(
                goto="compliance_check",
                update={
                    producer: data,
                    "review_comment": None,
                    "review_decision": decision,
                },
            )

        return Command(
            goto=PRODUCER_NODE.get(producer, producer),
            update={
                "review_comment": f"未知审批动作: {action}",
                "review_decision": decision,
            },
        )

    return review_gate


def escalate(state: AdvisoryState) -> Command:
    producer = state.get("last_producer") or "goals"
    decision = interrupt(
        {
            "kind": "approval_required",
            "gate": "escalation",
            "artifact": producer,
            "summary": {
                "compliance_result": state.get("compliance_result"),
                "compliance_attempts": state.get("compliance_attempts"),
                "review_comment": state.get("review_comment"),
            },
            "options": ["retry", "abort"],
        }
    )
    decision = decision if isinstance(decision, dict) else {"action": str(decision)}
    action = decision.get("action")
    if action == "retry":
        attempts = dict(state.get("compliance_attempts") or {})
        attempts.pop(producer, None)
        return Command(
            goto=PRODUCER_NODE.get(producer, producer),
            update={"compliance_attempts": attempts, "review_decision": decision},
        )
    return Command(
        goto="finalize",
        update={
            "failed_reason": decision.get("comment") or "人工终止：合规连续失败",
            "review_decision": decision,
        },
    )


def make_finalize_node(store: Store | None = None):
    def finalize(state: AdvisoryState) -> dict:
        session_id = state.get("session_id", "")
        trace_id = state.get("thread_id") or session_id
        failed = bool(state.get("failed_reason"))
        if store is not None and session_id:
            store.update_session_status(session_id, "failed" if failed else "completed")
            store.log(
                session_id,
                trace_id,
                "run_failed" if failed else "completed",
                {"failed_reason": state.get("failed_reason")},
                agent="graph",
                parent_trace_id=trace_id,
            )
        return {"finalized": True}

    return finalize
