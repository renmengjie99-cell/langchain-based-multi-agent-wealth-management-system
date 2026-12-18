"""Contracts for the dynamic-companion Skill (L4)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import COMPANION_COMPLIANCE_NOTE

REPORT_TYPE = Literal[
    "Market_Volatility_Interpretation",
    "Discipline_Reminder",
    "Quarterly_Review_Report",
]


class TriggerEvent(BaseModel):
    trigger_type: Literal["event", "threshold", "schedule"] = "event"
    event_description: str = ""
    market_data: dict = Field(default_factory=dict)
    rule: dict = Field(default_factory=dict)
    as_of: str | None = None


class PortfolioSnapshot(BaseModel):
    holdings: list[dict] = Field(default_factory=list)
    target_weights: dict[str, float] = Field(default_factory=dict)


class MarketVolatilityReport(BaseModel):
    report_type: Literal["Market_Volatility_Interpretation"] = "Market_Volatility_Interpretation"
    trigger_event: str = ""
    interpretation: dict = Field(default_factory=dict)  # what_happened / historical_precedent / impact_on_portfolio
    advice: str = ""
    compliance_note: str = COMPANION_COMPLIANCE_NOTE


class DisciplineReminder(BaseModel):
    report_type: Literal["Discipline_Reminder"] = "Discipline_Reminder"
    trigger_rule: str = ""
    details: dict = Field(default_factory=dict)  # asset_class / target_weight / current_weight / deviation
    action_list: list[str] = Field(default_factory=list)
    confirmation_needed: str = "本操作需考虑赎回费与市场冲击，请投顾确认后执行。"
    status: Literal["pending_confirmation"] = "pending_confirmation"
    compliance_note: str = COMPANION_COMPLIANCE_NOTE


class QuarterlyReviewReport(BaseModel):
    report_type: Literal["Quarterly_Review_Report"] = "Quarterly_Review_Report"
    goal_progress_check: list[dict] = Field(default_factory=list)
    portfolio_attribution: dict = Field(default_factory=dict)
    risk_budget_audit: dict = Field(default_factory=dict)
    next_steps: str = ""
    compliance_note: str = COMPANION_COMPLIANCE_NOTE


class CompanionReportEnvelope(BaseModel):
    """Outer wrapper so a single structured-output schema covers all three report types."""

    report_type: REPORT_TYPE
    report: dict = Field(default_factory=dict)


REPORT_MODELS = {
    "Market_Volatility_Interpretation": MarketVolatilityReport,
    "Discipline_Reminder": DisciplineReminder,
    "Quarterly_Review_Report": QuarterlyReviewReport,
}
