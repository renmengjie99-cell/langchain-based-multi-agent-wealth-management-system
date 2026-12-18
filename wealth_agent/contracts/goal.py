"""Pydantic contracts for the goal-quantification Skill.

These models are the boundary between the LLM, the deterministic tools, the
database, and any future UI/API.  Keep them stable: a prompt change should not
silently change the shape of stored data.

Conventions:
- Rates / percentages are decimals in [0, 1] (0.15 means 15%).
- Amounts are in CNY yuan.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Wish(BaseModel):
    goal_id: str | None = None
    wish_name: str
    description: str = ""
    years: int = Field(gt=0, le=60)
    current_cost_reference: float = Field(gt=0)
    current_savings: float = Field(default=0, ge=0)
    monthly_savings_capacity: float = Field(default=0, ge=0)
    inflation_rate: float | None = Field(default=None, ge=0, le=0.30)
    cost_type: Literal["education", "medical", "living", "other"] = "other"
    rigidity: Literal["rigid", "flexible"] = "rigid"


class RiskProfile(BaseModel):
    max_drawdown_tolerance: float = Field(default=0.15, ge=0, le=1)
    investment_experience: str = "unknown"
    behavioral_bias: str = "unknown"


class GoalInput(BaseModel):
    input_type: Literal["Customer_Wish_List"] = "Customer_Wish_List"
    session_id: str = ""
    client_name: str = "客户"
    wishes: list[Wish] = Field(min_length=1)
    customer_risk_profile: RiskProfile = Field(default_factory=RiskProfile)


class TargetProfile(BaseModel):
    target_amount_fv: float
    current_amount_pv: float
    time_horizon_years: int
    annual_savings_pmt: float


class ImplementationPath(BaseModel):
    required_annual_return: float
    required_annual_return_pct: float
    savings_gap_or_surplus: str
    alternative_scenario: str
    low_return_gap: float
    low_return_rate: float
    alternative_monthly_pmt: float
    # L0 optional extension: path optimisation options (raise PMT / extend N / lower FV)
    path_options: list[dict[str, str | float]] = Field(default_factory=list)


class RiskBudget(BaseModel):
    max_drawdown_tolerance: float
    risk_return_ceiling: float
    volatility_target: str
    time_horizon_rigidity: str
    within_risk_budget: bool


class QuantifiedGoal(BaseModel):
    goal_id: str
    wish: str
    target_profile: TargetProfile
    implementation_path: ImplementationPath
    risk_budget: RiskBudget
    assumptions: dict[str, str | float]
    warnings: list[str] = Field(default_factory=list)
    # L0 optional extension: goal priority (高/中/低)
    priority: str | None = None


class GoalOutput(BaseModel):
    quantification_type: Literal["Goal_Quantification_V1"] = (
        "Goal_Quantification_V1"
    )
    session_id: str
    quantified_goals: list[QuantifiedGoal]
    sensitivity_analysis: str
    compliance_note: str
