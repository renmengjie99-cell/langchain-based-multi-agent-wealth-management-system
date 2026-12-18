"""Asset-allocation producer node (AA-CFP-003)."""

from __future__ import annotations

import json
from typing import Any

from langchain.agents import create_agent

from ..callbacks import AuditCallbackHandler
from ..config import Settings, get_settings
from ..contracts import AllocationPlan
from ..db import Store
from ..llm import make_llm
from ..skill import load_skill
from ..state import AdvisoryState
from ..tools.allocation_tools import (
    core_satellite_ratio,
    map_cockpit,
    market_state_fetch,
    split_risk_budget,
    stress_test,
)
from ..tools.compliance_tools import compliance_check

SKILL_ID = "asset-allocation"


def build_allocation_prompt(
    goals: dict,
    profile: dict | None,
    market_state: dict | None,
    review_comment: str | None = None,
    validation_errors: list[str] | None = None,
) -> str:
    goal_list_for_mapping = [
        {
            "goal_id": g.get("goal_id"),
            "wish": g.get("wish"),
            "years": (g.get("target_profile") or {}).get("time_horizon_years"),
            "rigidity": (g.get("risk_budget") or {}).get("time_horizon_rigidity"),
        }
        for g in (goals or {}).get("quantified_goals", []) or []
    ]
    payload: dict[str, Any] = {
        "goals": goals or {},
        "goal_list_for_mapping": goal_list_for_mapping,
        "profile": profile or {},
        "market_state": market_state or {},
    }
    if review_comment:
        payload["review_comment"] = review_comment
    if validation_errors:
        payload["validation_errors"] = validation_errors
    return json.dumps(payload, ensure_ascii=False, indent=2)


def default_allocation_agent(settings: Settings | None = None):
    s = settings or get_settings()
    model = make_llm(s)
    _, body = load_skill(SKILL_ID)
    return create_agent(
        model=model,
        tools=[
            map_cockpit,
            split_risk_budget,
            core_satellite_ratio,
            stress_test,
            compliance_check,
        ],
        system_prompt=body,
        response_format=AllocationPlan,
        name="allocation_agent",
    )


def validate_allocation_plan(plan: AllocationPlan, goals: dict | None = None) -> list[str]:
    issues: list[str] = []
    cockpits = plan.global_cockpit_allocation
    if not cockpits:
        return ["global_cockpit_allocation 不能为空"]
    total = sum(c.allocation_percentage_of_total_portfolio for c in cockpits)
    if abs(total - 1.0) > 0.02:
        issues.append(f"各舱占总组合比例之和为 {total:.4f}，必须等于 1.0（100%）")
    for cockpit in cockpits:
        if not cockpit.asset_classes:
            issues.append(f"{cockpit.cockpit_name} 缺少 asset_classes")
            continue
        within = sum(a.percentage_within_cockpit for a in cockpit.asset_classes)
        if abs(within - 1.0) > 0.05:
            issues.append(
                f"{cockpit.cockpit_name} 内资产类别占比之和为 {within:.4f}，必须等于 1.0"
            )
    reported = plan.portfolio_summary.total_allocation_check
    if abs(reported - 1.0) > 0.02:
        issues.append(f"portfolio_summary.total_allocation_check={reported}，必须等于 1.0")
    if goals is not None:
        expected_ids = {
            g.get("goal_id")
            for g in (goals or {}).get("quantified_goals", []) or []
            if g.get("goal_id")
        }
        mapped_ids = {
            gid for c in cockpits for gid in (c.mapped_goals or [])
        }
        missing = sorted(expected_ids - mapped_ids)
        if missing:
            issues.append(f"以下目标未映射到任何舱位：{', '.join(missing)}")
    return issues


def make_allocation_node(store: Store, agent, model_name: str | None = None):
    def node(state: AdvisoryState) -> dict:
        session_id = state["session_id"]
        trace_id = state.get("thread_id") or session_id
        market_state = state.get("market_state") or market_state_fetch.invoke({})
        issues: list[str] = []
        plan: AllocationPlan | None = None
        fallback_used = False
        prompt = build_allocation_prompt(
            state.get("goals") or {},
            state.get("profile") or {},
            market_state,
            state.get("review_comment"),
            None,
        )
        for attempt in range(2):
            prompt = build_allocation_prompt(
                state.get("goals") or {},
                state.get("profile") or {},
                market_state,
                state.get("review_comment"),
                issues or None,
            )
            handler = AuditCallbackHandler(
                store, session_id, agent="allocation", trace_id=trace_id
            )
            try:
                result = agent.invoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config={"callbacks": [handler]},
                )
            except Exception as exc:  # noqa: BLE001
                if attempt == 0:
                    issues = [
                        "上一轮模型工具调用格式异常，请重新按步骤调用工具（参数保持精简）后提交："
                        f"{type(exc).__name__}: {str(exc)[:180]}"
                    ]
                    continue
                issues = [f"模型调用异常：{type(exc).__name__}: {str(exc)[:180]}"]
                break
            raw = result.get("structured_response")
            if raw is None:
                if attempt == 0:
                    issues = [
                        "上一轮没有调用 AllocationPlan 结构化输出工具。请完成必要工具调用后，"
                        "务必调用 AllocationPlan 工具提交完整配置方案。"
                    ]
                    continue
                issues = ["两轮均未返回结构化结果（structured_response 为空）"]
                break
            plan = raw if isinstance(raw, AllocationPlan) else AllocationPlan.model_validate(raw)
            issues = validate_allocation_plan(plan, state.get("goals") or {})
            if not issues:
                break
        if issues or plan is None:
            # Deterministic fallback so a flaky LLM turn cannot break the pipeline.
            from ..mock_agents import StubAllocationAgent

            fallback = StubAllocationAgent().invoke(
                {"messages": [{"role": "user", "content": prompt}]}
            )
            plan = fallback["structured_response"]
            remaining = validate_allocation_plan(plan, state.get("goals") or {})
            if remaining:
                raise RuntimeError("AllocationPlan 校验失败: " + "; ".join(remaining))
            fallback_used = True
            store.log(
                session_id,
                trace_id,
                "agent_fallback",
                {"agent": "allocation", "reason": "; ".join(issues or ["validation failed"])[:500]},
                agent="allocation",
                parent_trace_id=trace_id,
            )

        data = plan.model_dump()
        if not data.get("market_state_used"):
            data["market_state_used"] = market_state
        saved_model = f"{model_name}+stub-fallback" if fallback_used and model_name else model_name
        version = store.save_artifact(
            session_id,
            "allocation",
            data,
            status="draft",
            skill_id="AA-CFP-003",
            skill_version="1.0.0",
            model=saved_model,
            trace_id=trace_id,
        )
        store.log(
            session_id,
            trace_id,
            "artifact_saved",
            {"agent": "allocation", "name": "allocation", "version": version},
            agent="allocation",
            parent_trace_id=trace_id,
        )
        return {
            "allocation": data,
            "market_state": market_state,
            "last_producer": "allocation",
            "review_comment": None,
            "review_decision": None,
        }


    return node
