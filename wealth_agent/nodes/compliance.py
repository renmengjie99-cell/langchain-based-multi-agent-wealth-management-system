"""Compliance review node (L3: three layers).

1. Deterministic forbidden-phrase scan with negation exemption.
2. Semantic judge (LLM structured output) — fail-closed when unavailable.
3. Standard disclosure injection (code-owned templates).
"""

from __future__ import annotations

import json

from ..contracts import ComplianceVerdict, STANDARD_NOTES
from ..db import Store
from ..routing import PRODUCER_ARTIFACT, needs_human_gate
from ..state import AdvisoryState
from ..tools.compliance_tools import keyword_scan_impl

JUDGE_PROMPT = """你是金融合规复核员。请审查下面这份理财规划产物（JSON 文本），采用“**明确违规才拦截、避免误杀客观事实**”的标准。

只有出现以下明确情形之一，才判定 passed=false：
A. 明示或暗示保本、保证收益、稳赚不赔、零风险、必涨、抄底等承诺性话术；
B. 把历史收益、测算所需收益率或业绩比较基准表述为未来“预期收益/可实现收益/保证收益”；
C. 产物完全没有风险揭示（无 compliance_note，或其中不含“不构成/风险/不代表未来”等提示）；
D. 明确推荐明显超出客户风险预算的高风险资产；
E. 编造收益、夸大宣传并给出保证性结论（如“保证跑赢”“一定能达成”）。

以下内容一律视为合规（passed=true），不得作为违规理由：
- 客观描述资产角色、配置逻辑与策略用途的中性表述（如“稳健底盘”“增强抗波动”“分散风险”“捕捉结构性增长机会”“受益于经济扩张”等）；
- 客观引用历史指标（近3年收益、夏普比率、最大回撤、管理费）并注明“历史表现不代表未来”；
- 在风险条款中引述合同“保本/保息”字样并明确指出其合规风险、提示人工核实；
- 否定语境的合规披露（如“不构成预期收益承诺”）；
- 标准合规提示语、假设说明与测算依据。

输出要求：若 passed=true，violations 必须是空数组、severity="none"；若不通过，只列 1–3 条明确违规项（简短中文），不要罗列联想推测。

产物类型：{producer}
产物 JSON：
{artifact}"""


def _run_judge(judge_llm, producer: str, text: str) -> tuple[ComplianceVerdict | None, str | None]:
    prompt = JUDGE_PROMPT.format(producer=producer, artifact=text[:6000])
    try:
        verdict = judge_llm.with_structured_output(ComplianceVerdict).invoke(prompt)
        if isinstance(verdict, dict):
            verdict = ComplianceVerdict.model_validate(verdict)
        if not isinstance(verdict, ComplianceVerdict):
            raise TypeError("判定模型返回了非 ComplianceVerdict 结果")
        return verdict, None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def make_compliance_node(store: Store | None = None, judge_llm=None):
    def node(state: AdvisoryState) -> dict:
        session_id = state.get("session_id", "")
        trace_id = state.get("thread_id") or session_id
        producer = state.get("last_producer") or "goals"
        state_key = "companion_report" if producer == "companion" else producer
        artifact = dict(state.get(state_key) or {})
        artifact_name = PRODUCER_ARTIFACT.get(producer, producer)
        text = json.dumps(artifact, ensure_ascii=False)

        # layer 1: deterministic keyword scan (with negation exemption)
        violations: list[str] = list(keyword_scan_impl(text).get("hits") or [])
        severity = "mid" if violations else "none"
        degraded = False
        judge_reason = ""

        # layer 2: semantic judge (fail-closed)
        if judge_llm is not None:
            verdict, error = _run_judge(judge_llm, producer, text)
            if error is not None or verdict is None:
                degraded = True
                severity = "high"
                violations.append(f"合规语义审查不可用，必须转人工：{error}")
            else:
                judge_reason = verdict.reason or ""
                if not verdict.passed or verdict.violations:
                    for item in verdict.violations or ["语义审查未通过"]:
                        if item not in violations:
                            violations.append(str(item))
                if verdict.severity in ("low", "mid", "high"):
                    severity = "high" if degraded else verdict.severity
                elif violations:
                    severity = "mid"

        # layer 3: standard disclosure injection (code-owned template)
        injected = False
        template = STANDARD_NOTES.get(producer)
        if template:
            note = str(artifact.get("compliance_note") or "")
            note_ok = ("不构成" in note) and any(
                k in note for k in ("收益承诺", "收益保证", "保证收益")
            )
            if not note_ok:
                artifact["compliance_note"] = template
                injected = True
                if store is not None and session_id:
                    store.update_latest_artifact_data(session_id, artifact_name, artifact)

        ok = (not violations) and (not degraded) and (not injected)
        # A note injection alone fixes the artifact and does not fail the gate.
        if injected and not violations and not degraded:
            ok = True

        attempts = dict(state.get("compliance_attempts") or {})
        if not ok:
            attempts[producer] = attempts.get(producer, 0) + 1

        result = {
            "ok": ok,
            "hits": violations,
            "severity": "none" if ok else severity,
            "degraded": degraded,
            "injected": injected,
            "judge_reason": judge_reason,
            "artifact": producer,
        }
        update: dict = {
            "compliance_result": result,
            "compliance_attempts": attempts,
        }
        if injected:
            update[state_key] = artifact
        if not ok:
            update["review_comment"] = (
                "合规检查未通过：" + "；".join(violations[:5]) + "。请修正后重新提交。"
            )

        if store is not None and session_id:
            if not ok:
                artifact_status = "rejected"
            elif needs_human_gate(producer, state):
                artifact_status = "pending_review"
            else:
                artifact_status = "approved"
            store.set_latest_artifact_status(session_id, artifact_name, artifact_status)
            store.log(
                session_id,
                trace_id,
                "compliance_result",
                {"agent": "compliance", **result},
                agent="compliance",
                parent_trace_id=trace_id,
            )
        return update

    return node
