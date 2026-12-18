"""Contracts for the customer-profile Skill (CP-KYC-001)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import PROFILE_COMPLIANCE_NOTE


class BasicProfile(BaseModel):
    age: int | None = None
    family_structure: str | None = None
    annual_income: float | None = None
    total_assets: float | None = None
    total_liabilities: float | None = None
    cash_flow_stability: str | None = None


class GoalProfileItem(BaseModel):
    goal_name: str
    target_amount: float | None = None
    time_horizon: int | None = None
    priority: Literal["高", "中", "低"] = "中"


class ProfileRisk(BaseModel):
    risk_tolerance_score: int = Field(default=5, ge=1, le=10)
    max_drawdown_tolerance: float | None = Field(default=None, ge=0, le=1)
    investment_experience: str = "unknown"
    behavioral_bias: str = "unknown"


class ConstraintProfile(BaseModel):
    liquidity_needs: str = "unknown"
    prohibited_investments: list[str] = Field(default_factory=list)
    esg_preference: str = "未提及"
    currency_needs: list[str] = Field(default_factory=list)


class CustomerProfile(BaseModel):
    profile_type: Literal["Dynamic_Customer_Profile_V1"] = "Dynamic_Customer_Profile_V1"
    session_id: str = ""
    basic_profile: BasicProfile = Field(default_factory=BasicProfile)
    goal_profile: list[GoalProfileItem] = Field(default_factory=list)
    risk_profile: ProfileRisk = Field(default_factory=ProfileRisk)
    constraint_profile: ConstraintProfile = Field(default_factory=ConstraintProfile)
    pending_questions: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    review_status: Literal["pending_review"] = "pending_review"
    compliance_note: str = PROFILE_COMPLIANCE_NOTE


class ProfileAskResult(BaseModel):
    """One turn of the profile interview: ask another question, or finalise."""

    done: bool = False
    question: str | None = None
    profile: CustomerProfile | None = None
