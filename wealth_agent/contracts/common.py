"""Shared constants for contracts (standard compliance disclosure templates)."""

from __future__ import annotations

GOAL_COMPLIANCE_NOTE = (
    "本测算基于明示假设，仅为数学推演，不构成任何收益承诺或担保。"
    "通胀、汇率、税率及实际投资结果可能与假设存在重大差异。"
    "投资有风险，决策需谨慎，并由持牌顾问复核。"
)

PROFILE_COMPLIANCE_NOTE = (
    "本画像由 AI 对话式 KYC 生成，仅作为初步需求分析参考，不构成最终投资建议，"
    "亦不能替代专业的风险评估与人工合规审核。"
)

ALLOCATION_COMPLIANCE_NOTE = (
    "本方案为基于历史数据与模型假设的初始配置建议，不构成任何收益承诺或担保。"
    "实际市场表现可能与假设存在重大差异。投资有风险，入市需谨慎。"
)

SCREENING_COMPLIANCE_NOTE = (
    "本筛选结果基于历史数据与模型规则，不构成收益保证。基金合同条款请以法律文本为准，"
    "AI 解读仅供参考。投资前请务必阅读原版招募说明书。"
)

COMPANION_COMPLIANCE_NOTE = (
    "市场有风险，独立判断。历史表现不代表未来。本解读不构成投资建议或收益承诺。"
)

STANDARD_NOTES = {
    "profile": PROFILE_COMPLIANCE_NOTE,
    "goals": GOAL_COMPLIANCE_NOTE,
    "allocation": ALLOCATION_COMPLIANCE_NOTE,
    "screening": SCREENING_COMPLIANCE_NOTE,
    "companion": COMPANION_COMPLIANCE_NOTE,
}
