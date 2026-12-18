"""Intake node: extract a GoalInput draft from the user's natural language."""

from __future__ import annotations

import json

from langchain.agents import create_agent

from ..config import Settings, get_settings
from ..contracts import IntakeResult
from ..db import Store
from ..llm import make_llm
from ..state import AdvisoryState

INTAKE_SYSTEM_PROMPT = """你是财富管理助手的“需求接收员”。从用户自然语言描述中抽取理财目标参数，输出 IntakeResult。

规则：
1. 只抽取用户明确给出的信息，绝不编造数字；无法确定的字段留空 / 为 null，并列入 missing_fields。
2. 必需字段：wish_name（目标名称）、years（距离使用的年数）、current_cost_reference（按当前价格计算的总费用，单位：元）。
3. 可选字段：current_savings（已准备资金，元，默认 0）、monthly_savings_capacity（每月可投入，元，默认 0）、
   cost_type（education / medical / living / other，默认 other）、rigidity（rigid / flexible，默认 rigid）、
   customer_risk_profile.max_drawdown_tolerance（小数 0–1，例如“15%”写作 0.15，默认 0.15）。
4. 金额单位统一为人民币元：用户说“150 万”要换算为 1500000；“每月 1 万”换算为 10000。
5. 如果缺少必需字段：一次只问一个最重要的问题，写入 clarification_question，并把缺失字段名（如 "years"）
   列入 missing_fields；goal_input 置为 null。信息齐全时：goal_input 给出完整对象，missing_fields 为空数组，
   clarification_question 为 null。
6. 用户的消息里可能带有“[补充] ...”段落，那是用户在回答追问，请把它与原始描述合并后重新抽取。
7. workflow_type 默认 quick_goal；只有用户明确要求完整投顾流程（画像、配置方案、产品筛选）时才填 full_advisory。
8. 只输出结构化结果，不要输出普通文本。"""


def build_intake_prompt(user_input: str) -> str:
    return json.dumps({"user_input": user_input or ""}, ensure_ascii=False, indent=2)


def default_intake_agent(settings: Settings | None = None):
    s = settings or get_settings()
    model = make_llm(s)
    return create_agent(
        model=model,
        tools=[],
        system_prompt=INTAKE_SYSTEM_PROMPT,
        response_format=IntakeResult,
        name="intake_agent",
    )


def make_intake_node(agent, store: Store | None = None):
    """Node: structured form input passes through; text input calls the intake agent."""

    def node(state: AdvisoryState) -> dict:
        # Structured input (form / API caller) already provides GoalInput: skip the LLM.
        if state.get("structured_input") and state.get("goal_input"):
            return {"missing_fields": [], "pending_question": None, "form_error": None}

        prompt = build_intake_prompt(state.get("user_input") or "")
        result = None
        raw = None
        for attempt in range(2):
            try:
                result = agent.invoke({"messages": [{"role": "user", "content": prompt}]})
            except Exception:  # noqa: BLE001
                if attempt == 0:
                    continue
                raise
            raw = result.get("structured_response")
            if raw is not None:
                break
            if attempt == 1:
                raise RuntimeError("intake agent 未返回结构化结果（structured_response 为空）")
        intake = raw if isinstance(raw, IntakeResult) else IntakeResult.model_validate(raw)

        session_id = state.get("session_id", "")
        trace_id = state.get("thread_id") or session_id
        workflow_type = state.get("workflow_type") or intake.workflow_type
        if intake.goal_input is not None and not intake.missing_fields:
            data = intake.goal_input.model_dump()
            data["session_id"] = session_id
            update = {
                "goal_input": data,
                "missing_fields": [],
                "pending_question": None,
                "workflow_type": workflow_type,
                "form_error": None,
            }
        else:
            missing = intake.missing_fields or ["goal_input"]
            question = intake.clarification_question or (
                "请补充以下信息：" + "、".join(missing)
            )
            update = {
                "goal_input": None,
                "missing_fields": missing,
                "pending_question": question,
                "workflow_type": workflow_type,
                "form_error": None,
            }
        if store is not None and session_id:
            store.log(
                session_id,
                trace_id,
                "intake_result",
                {
                    "agent": "intake",
                    "missing_fields": update["missing_fields"],
                    "workflow_type": update["workflow_type"],
                    "ready": update["goal_input"] is not None,
                    "question": update.get("pending_question"),
                },
                agent="intake",
                parent_trace_id=trace_id,
            )
        return update

    return node
