"""Contracts for the product-screening Skill (wealth-product-screening)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import SCREENING_COMPLIANCE_NOTE


class KeyMetrics(BaseModel):
    annual_return_3y: float | None = None
    max_drawdown_3y: float | None = None
    sharpe_ratio: float | None = None
    management_fee: float | None = None


class ContractKeyPoints(BaseModel):
    investment_scope: str = ""
    fee_structure: str = ""
    risk_clause: str = ""


class ShortlistItem(BaseModel):
    rank: int = Field(ge=1)
    fund_code: str
    fund_name: str
    fund_type: str = ""
    key_metrics: KeyMetrics = Field(default_factory=KeyMetrics)
    contract_key_points: ContractKeyPoints = Field(default_factory=ContractKeyPoints)
    selection_logic: str = ""
    is_primary: bool = False


class ScreenedAssetClass(BaseModel):
    cockpit_name: str
    asset_class: str
    role_in_portfolio: str = ""
    target_weight: float | None = Field(default=None, ge=0, le=1)
    shortlist: list[ShortlistItem] = Field(default_factory=list)


class ExcludedItem(BaseModel):
    fund_code: str
    reason: str


class ScreenedPortfolio(BaseModel):
    screening_type: Literal["Screened_Portfolio_V1"] = "Screened_Portfolio_V1"
    solution_version: str = "V1_Product_Screening"
    screened_portfolio: list[ScreenedAssetClass] = Field(default_factory=list)
    excluded_log: list[ExcludedItem] = Field(default_factory=list)
    compliance_note: str = SCREENING_COMPLIANCE_NOTE
