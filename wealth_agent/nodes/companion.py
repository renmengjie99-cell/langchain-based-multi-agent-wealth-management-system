"""Dynamic-companion graph nodes (L4): trigger_load, companion, gate, finalize_report."""

from __future__ import annotations

import json
from typing import Any

from langchain.agents import create_agent
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from ..callbacks import AuditCallbackHandler
from ..config import Settings, get_settings
from ..contracts import (
    REPORT_MODELS,
    CompanionReportEnvelope,
    DisciplineReminder,
    MarketVolatilityReport,
    QuarterlyReviewReport,
)
from ..db import Store
from ..llm import make_llm
from ..skill import load_skill
from ..state import AdvisoryState
from ..tools.companion_tools import (
    attribution_brinson,
    historical_analog,
    historical_analog_impl,
    portfolio_status,
    rebalance_calc,
    rebalance_calc_impl,
)
from ..tools.compliance_tools import compliance_check

SKILL_ID = "dynamic-companion"

EXPECTED_REPORT_TYPE = {
    "event": "Market_Volatility_Interpretation",
    "threshold": "Discipline_Reminder",
    "schedule": "Quarterly_Review_Report",
}


def build_companion_prompt(state: AdvisoryState, validation_errors: list[str] | None = None) -> str:
    profile = state.get("profile") or {}
    risk = profile.get("risk_profile") or {}
    constraint = profile.get("constraint_profile") or {}
    goals = state.get("goals") or {}
    goals_summary = [
        {
            "goal_id": g.get("goal_id"),
            "wish": g.get("wish"),
            "fv": (g.get("target_profile") or {}).get("target_amount_fv"),
            "years": (g.get("target_profile") or {}).get("time_horizon_years"),
            "within_budget": (g.get("risk_budget") or {}).get("within_risk_budget"),
        }
        for g in goals.get("quantified_goals") or []
    ]
    allocation = state.get("allocation") or {}
    cockpits = [
        {
            "cockpit_name": c.get("cockpit_name"),
            "ratio": c.get("allocation_percentage_of_total_portfolio"),
            "mapped_goals": c.get("mapped_goals") or [],
            "asset_classes": [
                ac.get("asset_class") or ac.get("class")
                for ac in (c.get("asset_classes") or [])
            ],
        }
        for c in allocation.get("global_cockpit_allocation") or []
    ]
    screening = state.get("screening") or {}
    funds = []
    for item in screening.get("screened_portfolio") or []:
        for entry in item.get("shortlist") or []:
            if entry.get("is_primary"):
                funds.append(
                    {
                        "cockpit": item.get("cockpit_name"),
                        "asset_class": item.get("asset_class"),
                        "fund_code": entry.get("fund_code"),
                        "fund_name": entry.get("fund_name"),
                    }
                )
    payload: dict[str, Any] = {
        "trigger": state.get("trigger") or {},
        "portfolio_snapshot": state.get("portfolio_snapshot") or {},
        "profile_summary": {
            "max_drawdown_tolerance": risk.get("max_drawdown_tolerance"),
            "behavioral_bias": risk.get("behavioral_bias"),
            "prohibited_investments": constraint.get("prohibited_investments") or [],
        },
        "goals_summary": goals_summary,
        "allocation_summary": cockpits,
        "screening_summary": funds,
    }
    if validation_errors:
        payload["validation_errors"] = validation_errors
    return json.dumps(payload, ensure_ascii=False, indent=2)


def default_companion_agent(settings: Settings | None = None):
    s = settings or get_settings()
    model = make_llm(s)
    _, body = load_skill(SKILL_ID)
    return create_agent(
        model=model,
        tools=[portfolio_status, rebalance_calc, attribution_brinson, historical_analog, compliance_check],
        system_prompt=body,
        response_format=CompanionReportEnvelope,
        name="companion_agent",
    )


def make_trigger_load_node(store: Store):
    """Load the latest upstream artifacts from the Store into the companion state."""

    def node(state: AdvisoryState) -> dict:
        update: dict = {}
        for key, name in (
            ("profile", "profile"),
            ("goals", "goal_quantification"),
            ("allocation", "allocation"),
            ("screening", "screening"),
        ):
            artifact = store.get_latest_artifact(state["session_id"], name)
            if artifact:
                update[key] = artifact["data"]
        return update

    return node


def _normalize_report(report, state: AdvisoryState):
    """Code-side guard: force exact field names and deterministic numbers."""
    trigger = state.get("trigger") or {}
    snapshot = state.get("portfolio_snapshot") or {}
    desc = trigger.get("event_description") or "市场异动"

    if isinstance(report, MarketVolatilityReport):
        report.trigger_event = report.trigger_event or desc
        interp = dict(report.interpretation or {})

        def pick(*keys: str) -> str:
            for key in keys:
                value = interp.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
            return ""

        what = pick("what_happened", "qualitative_cause", "cause", "summary") or (
            f"发生事件：{desc}（AI 解读，非实时行情分析）"
        )
        precedent = pick("historical_precedent")
        if not precedent:
            analog = historical_analog_impl(desc)
            parts = [
                f"{a['period']} {a['event']}：{a['summary']} 后续：{a['aftermath']}"
                for a in analog.get("analogs") or []
            ]
            precedent = "；".join(parts) if parts else "暂无历史相似情景数据"
        impact = pick("impact_on_portfolio") or (
            "按当前配置结构估算，组合短期波动在客户风险预算内；请结合持仓快照评估。"
        )
        report.interpretation = {
            "what_happened": what,
            "historical_precedent": precedent,
            "impact_on_portfolio": impact,
        }
        if not (report.advice or "").strip():
            report.advice = (
                "若在风险预算内，建议坚持原有配置纪律、避免恐慌交易；若接近预算红线，"
                "请顾问复核是否需要防御调整。市场有风险，独立判断。"
            )
    elif isinstance(report, DisciplineReminder):
        holdings = snapshot.get("holdings") or []
        target_weights = snapshot.get("target_weights") or {}
        threshold = float((trigger.get("rule") or {}).get("threshold", 0.05))
        calc = rebalance_calc_impl(holdings, target_weights, threshold)
        if not report.action_list:
            report.action_list = [
                f"{'卖出' if a['action'] == 'sell' else '买入'} {a['asset_class']}"
                f"（约 {a['amount']:,.0f}）：{a['reason']}"
                for a in calc["actions"]
            ] or ["检查持仓偏离度，暂无需执行操作"]
        details = dict(report.details or {})
        devs = calc.get("deviations") or {}
        if devs:
            top_name, top_dev = max(devs.items(), key=lambda kv: abs(kv[1]))
        else:
            top_name, top_dev = "", 0.0
        asset_name = details.get("asset_class") or top_name
        details["asset_class"] = asset_name
        details["target_weight"] = float(target_weights.get(asset_name, 0.0))
        details["current_weight"] = float(
            (calc["status"]["current_weights"] or {}).get(asset_name, 0.0)
        )
        details["deviation"] = float(devs.get(asset_name, top_dev))
        details["all_deviations"] = devs
        report.details = details
        if not report.trigger_rule:
            report.trigger_rule = "Rebalance_Threshold_Exceeded"
    return report


def make_companion_node(store: Store, agent, model_name: str | None = None):
    def node(state: AdvisoryState) -> dict:
        session_id = state["session_id"]
        trace_id = state.get("thread_id") or session_id
        trigger = state.get("trigger") or {}
        trigger_type = trigger.get("trigger_type", "event")
        expected_type = EXPECTED_REPORT_TYPE.get(trigger_type, "Market_Volatility_Interpretation")
        issues: list[str] = []
        report_data: dict | None = None
        fallback_used = False

        for attempt in range(2):
            prompt = build_companion_prompt(state, issues or None)
            handler = AuditCallbackHandler(
                store, session_id, agent="companion", trace_id=trace_id
            )
            try:
                result = agent.invoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config={"callbacks": [handler]},
                )
            except Exception as exc:  # noqa: BLE001
                if attempt == 0:
                    issues = [
                        f"模型调用异常，请重新调用工具并提交：{type(exc).__name__}: {str(exc)[:180]}"
                    ]
                    continue
                issues = [f"模型调用异常：{type(exc).__name__}: {str(exc)[:180]}"]
                break
            raw = result.get("structured_response")
            if raw is None:
                if attempt == 0:
                    issues = [
                        "上一轮没有调用 CompanionReportEnvelope 结构化输出工具，请务必调用该工具提交报告。"
                    ]
                    continue
                issues = ["两轮均未返回结构化结果（structured_response 为空）"]
                break
            try:
                envelope = (
                    raw
                    if isinstance(raw, CompanionReportEnvelope)
                    else CompanionReportEnvelope.model_validate(raw)
                )
                if envelope.report_type != expected_type:
                    raise ValueError(
                        f"report_type 应为 {expected_type}，实际为 {envelope.report_type}"
                    )
                model_cls = REPORT_MODELS[envelope.report_type]
                report = model_cls.model_validate(
                    {**envelope.report, "report_type": envelope.report_type}
                )
                report = _normalize_report(report, state)
                report_data = report.model_dump()
                issues = []
                break
            except (ValidationError, ValueError, KeyError) as exc:
                if attempt == 0:
                    issues = [f"报告字段校验失败，请按契约字段重新提交：{str(exc)[:300]}"]
                    continue
                issues = [f"报告字段校验失败：{str(exc)[:300]}"]
                break

        if report_data is None:
            from ..mock_agents import StubCompanionAgent

            fallback = StubCompanionAgent().invoke(
                {"messages": [{"role": "user", "content": build_companion_prompt(state)}]}
            )
            envelope = fallback["structured_response"]
            model_cls = REPORT_MODELS[envelope.report_type]
            report_data = model_cls.model_validate(
                {**envelope.report, "report_type": envelope.report_type}
            ).model_dump()
            fallback_used = True
            store.log(
                session_id,
                trace_id,
                "agent_fallback",
                {"agent": "companion", "reason": "; ".join(issues or ["validation failed"])[:500]},
                agent="companion",
                parent_trace_id=trace_id,
            )

        saved_model = f"{model_name}+stub-fallback" if fallback_used and model_name else model_name
        version = store.save_artifact(
            session_id,
            "companion_report",
            report_data,
            status="draft",
            skill_id="dynamic-rebalancing-and-companion",
            skill_version="1.0.0",
            model=saved_model,
            trace_id=trace_id,
        )
        store.log(
            session_id,
            trace_id,
            "artifact_saved",
            {"agent": "companion", "name": "companion_report", "version": version},
            agent="companion",
            parent_trace_id=trace_id,
        )
        return {
            "companion_report": report_data,
            "last_producer": "companion",
            "review_comment": None,
            "review_decision": None,
        }

    return node


def make_companion_gate(store: Store | None = None):
    """Confirmation gate for action lists (rebalance_confirm)."""

    def companion_gate(state: AdvisoryState) -> Command:
        report = state.get("companion_report") or {}
        session_id = state.get("session_id", "")
        trace_id = state.get("thread_id") or session_id
        decision = interrupt(
            {
                "kind": "approval_required",
                "gate": "rebalance_confirm",
                "artifact": "companion",
                "summary": {
                    "kind": "companion",
                    "report_type": report.get("report_type"),
                    "trigger_rule": report.get("trigger_rule"),
                    "details": report.get("details") or {},
                    "action_list": report.get("action_list") or [],
                    "confirmation_needed": report.get("confirmation_needed", ""),
                },
                "options": ["approve", "reject"],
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
                    "gate": "rebalance_confirm",
                    "artifact": "companion",
                    "action": action,
                    "comment": decision.get("comment", ""),
                    "decided_by": decision.get("decided_by", "顾问（演示）"),
                },
                agent="human",
                parent_trace_id=trace_id,
            )
            store.set_latest_artifact_status(
                session_id,
                "companion_report",
                "approved" if action == "approve" else "rejected",
            )
        return Command(goto="finalize", update={"review_decision": decision})

    return companion_gate


def make_finalize_report_node(store: Store | None = None):
    """Finalize the companion run without touching the parent session status."""

    def finalize(state: AdvisoryState) -> dict:
        session_id = state.get("session_id", "")
        trace_id = state.get("thread_id") or session_id
        report = state.get("companion_report") or {}
        if store is not None and session_id:
            store.log(
                session_id,
                trace_id,
                "companion_completed",
                {
                    "agent": "companion",
                    "trigger_id": state.get("trigger_id"),
                    "report_type": report.get("report_type"),
                },
                agent="companion",
                parent_trace_id=trace_id,
            )
        return {"finalized": True}

    return finalize
