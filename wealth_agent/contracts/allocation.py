"""Contracts for the asset-allocation Skill (AA-CFP-003)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import ALLOCATION_COMPLIANCE_NOTE


class CoreSatelliteSplit(BaseModel):
    core: float = Field(ge=0, le=1)
    satellite: float = Field(ge=0, le=1)


class AssetClassAllocation(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    asset_class: str = Field(alias="class")
    percentage_within_cockpit: float = Field(ge=0, le=1)
    role_in_portfolio: str
    link_to_goal: str


class CockpitAllocation(BaseModel):
    cockpit_name: Literal["安全舱", "成长舱", "全球舱", "传承舱"]
    purpose: str
    mapped_goals: list[str] = Field(default_factory=list)
    allocation_percentage_of_total_portfolio: float = Field(ge=0, le=1)
    internal_core_satellite_split: CoreSatelliteSplit
    asset_classes: list[AssetClassAllocation] = Field(default_factory=list)


class SimulatedCharacteristics(BaseModel):
    expected_annual_return_range: str
    estimated_max_drawdown: str
    liquidity_reserve_months: float = 0.0


class ConstraintCompliance(BaseModel):
    risk_budget_met: bool = True
    liquidity_needs_met: bool = True


class PortfolioSummary(BaseModel):
    total_allocation_check: float
    simulated_characteristics: SimulatedCharacteristics
    stress_test_summary: str
    constraint_compliance: ConstraintCompliance


class AllocationPlan(BaseModel):
    allocation_type: Literal["Allocation_Plan_V1"] = "Allocation_Plan_V1"
    solution_version: str = "V1"
    client_input_summary: dict = Field(default_factory=dict)
    market_state_used: dict = Field(default_factory=dict)
    global_cockpit_allocation: list[CockpitAllocation] = Field(default_factory=list)
    portfolio_summary: PortfolioSummary
    logic_deduction_summary: str
    compliance_note: str = ALLOCATION_COMPLIANCE_NOTE
