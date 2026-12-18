"""Deterministic finance tools exposed to the goals Agent."""

from __future__ import annotations

from langchain_core.tools import tool

from ..finance import (
    future_value,
    required_annual_pmt,
    required_return,
    risk_return_ceiling,
    volatility_label,
)
from . import ToolError


def calculate_goal_impl(
    goal_id: str,
    wish_name: str,
    years: int,
    current_cost_reference: float,
    current_savings: float,
    monthly_savings_capacity: float,
    inflation_rate: float,
    max_drawdown_tolerance: float,
    rigidity: str = "rigid",
) -> dict:
    """Calculate one goal end-to-end with deterministic formulas."""
    if years <= 0:
        raise ToolError("years 必须大于 0")
    if current_cost_reference <= 0:
        raise ToolError("current_cost_reference 必须大于 0")
    if current_savings < 0 or monthly_savings_capacity < 0:
        raise ToolError("current_savings 和 monthly_savings_capacity 不能为负")
    if not 0 <= inflation_rate <= 0.30:
        raise ToolError("inflation_rate 必须在 0 到 0.30 之间")
    if not 0 <= max_drawdown_tolerance <= 1:
        raise ToolError("max_drawdown_tolerance 必须在 0 到 1 之间")
    if rigidity not in {"rigid", "flexible"}:
        raise ToolError("rigidity 只能是 rigid 或 flexible")

    annual_pmt = monthly_savings_capacity * 12.0
    target_fv = current_cost_reference * (1.0 + inflation_rate) ** years
    required = required_return(current_savings, annual_pmt, target_fv, years)

    low_rate = 0.03
    low_fv = future_value(current_savings, annual_pmt, low_rate, years)
    gap = max(0.0, target_fv - low_fv)
    alternative_annual_pmt = required_annual_pmt(
        current_savings, target_fv, low_rate, years
    )
    alternative_monthly_pmt = alternative_annual_pmt / 12.0

    ceiling = risk_return_ceiling(max_drawdown_tolerance)
    within_budget = required <= ceiling + 1e-9

    high_inflation = inflation_rate + 0.01
    high_target = current_cost_reference * (1.0 + high_inflation) ** years
    high_required = required_return(
        current_savings, annual_pmt, high_target, years
    )

    warnings: list[str] = []
    if not within_budget:
        warnings.append(
            f"所需年化收益率 {required:.2%} 高于该回撤预算对应的参考上限 "
            f"{ceiling:.2%}；应优先调整投入、期限或目标，而不是推荐更高风险产品。"
        )
    if required > 0.10:
        warnings.append(
            "所需收益率较高，必须向客户说明这是数学推演，不是收益预测。"
        )
    if years <= 3:
        warnings.append(
            "期限不超过 3 年，权益类资产比例应谨慎，优先保证目标可达成。"
        )
    if gap > 1.0:
        warnings.append(
            f"按 3% 年化测算存在约 {gap:,.0f} 元缺口，需要调整投入或目标。"
        )

    if gap <= 1.0:
        gap_text = "按 3% 年化测算无缺口"
        alternative = (
            "按 3% 年化已可覆盖目标；仍建议保留安全垫，并每年复核假设。"
        )
    else:
        gap_text = f"按 3% 年化测算缺口约 {gap:,.0f} 元"
        alternative = (
            f"若仅实现 3% 年化，需将月投入提高到约 "
            f"{alternative_monthly_pmt:,.0f} 元；或延长期限、降低目标。"
        )

    rigidity_text = (
        f"刚性（{years} 年后必须使用）"
        if rigidity == "rigid"
        else "可调整（期限或目标可协商）"
    )

    return {
        "goal_id": goal_id,
        "wish": wish_name,
        "target_profile": {
            "target_amount_fv": round(target_fv, 2),
            "current_amount_pv": round(current_savings, 2),
            "time_horizon_years": years,
            "annual_savings_pmt": round(annual_pmt, 2),
        },
        "implementation_path": {
            "required_annual_return": round(required, 6),
            "required_annual_return_pct": round(required * 100.0, 4),
            "savings_gap_or_surplus": gap_text,
            "alternative_scenario": alternative,
            "low_return_gap": round(gap, 2),
            "low_return_rate": low_rate,
            "alternative_monthly_pmt": round(alternative_monthly_pmt, 2),
        },
        "risk_budget": {
            "max_drawdown_tolerance": max_drawdown_tolerance,
            "risk_return_ceiling": ceiling,
            "volatility_target": volatility_label(max_drawdown_tolerance),
            "time_horizon_rigidity": rigidity_text,
            "within_risk_budget": within_budget,
        },
        "assumptions": {
            "inflation_rate": f"{inflation_rate:.2%}",
            "compounding": "年复利",
            "contribution_timing": "每年年末投入",
            "currency": "CNY",
            "low_return_scenario": "3.00%",
            "risk_return_ceiling": f"{ceiling:.2%}",
            "risk_ceiling_note": "原型启发式，需用历史回测校准；不是收益预测",
        },
        "warnings": warnings,
        "sensitivity": {
            "inflation_plus_1pct_target": round(high_target, 2),
            "inflation_plus_1pct_required_return": round(high_required, 6),
            "low_return_3pct_gap": round(gap, 2),
            "alternative_monthly_pmt": round(alternative_monthly_pmt, 2),
        },
    }


@tool
def calculate_goal(
    goal_id: str,
    wish_name: str,
    years: int,
    current_cost_reference: float,
    current_savings: float,
    monthly_savings_capacity: float,
    inflation_rate: float,
    max_drawdown_tolerance: float,
    rigidity: str = "rigid",
) -> dict:
    """用确定性公式计算单个目标：未来目标金额(FV)、所需年化收益率、
    3%低收益情景下的缺口、替代月投入、风险预算匹配。
    涉及数字时必须调用此工具，严禁心算。"""
    try:
        return calculate_goal_impl(
            goal_id=goal_id,
            wish_name=wish_name,
            years=years,
            current_cost_reference=current_cost_reference,
            current_savings=current_savings,
            monthly_savings_capacity=monthly_savings_capacity,
            inflation_rate=inflation_rate,
            max_drawdown_tolerance=max_drawdown_tolerance,
            rigidity=rigidity,
        )
    except ToolError as exc:
        return {"error": str(exc)}
