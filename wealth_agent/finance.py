"""Deterministic financial calculations.

The LLM is never allowed to do these calculations in its head.  It calls tools,
and the tools use this module.  Every formula here assumes annual compounding
and end-of-year contributions unless stated otherwise.
"""

from __future__ import annotations

DEFAULT_INFLATION = {
    "education": 0.05,
    "medical": 0.06,
    "living": 0.025,
    "other": 0.03,
}

# Prototype heuristic only.  It is a planning guardrail, not a return forecast.
# Calibrate it with the firm's capital-market assumptions before production use.
RISK_RETURN_CEILING = [
    (0.05, 0.04),
    (0.10, 0.06),
    (0.15, 0.08),
    (0.20, 0.10),
    (1.00, 0.12),
]


def future_value(pv: float, pmt: float, rate: float, years: int) -> float:
    """FV of a lump sum plus an annual end-of-year contribution."""
    if years < 0:
        raise ValueError("years must be non-negative")
    if abs(rate) < 1e-12:
        return pv + pmt * years
    growth = (1.0 + rate) ** years
    return pv * growth + pmt * (growth - 1.0) / rate


def required_return(pv: float, pmt: float, target: float, years: int) -> float:
    """Solve for the annual rate that turns (pv, pmt, years) into target.

    Returns a decimal (0.0645), not a percentage.  Bisection is used because the
    equation has no convenient closed form when a periodic contribution is
    included.
    """
    if years <= 0:
        raise ValueError("years must be positive")
    if target <= 0:
        raise ValueError("target must be positive")

    lo, hi = -0.99, 1.0
    if future_value(pv, pmt, lo, years) > target:
        return lo

    while future_value(pv, pmt, hi, years) < target:
        hi *= 2.0
        if hi > 10.0:
            raise ValueError("target is not reachable within a sane return range")

    for _ in range(200):
        mid = (lo + hi) / 2.0
        if future_value(pv, pmt, mid, years) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def required_annual_pmt(pv: float, target: float, rate: float, years: int) -> float:
    """Annual contribution needed to reach target at a given rate."""
    if years <= 0:
        raise ValueError("years must be positive")
    if abs(rate) < 1e-12:
        return max(0.0, (target - pv) / years)
    growth = (1.0 + rate) ** years
    annuity_factor = (growth - 1.0) / rate
    if annuity_factor <= 0:
        raise ValueError("invalid rate")
    return max(0.0, (target - pv * growth) / annuity_factor)


def default_inflation(cost_type: str) -> float:
    return DEFAULT_INFLATION.get(cost_type, DEFAULT_INFLATION["other"])


def risk_return_ceiling(max_drawdown: float) -> float:
    """Return the prototype's planning ceiling for a given drawdown budget."""
    for threshold, ceiling in RISK_RETURN_CEILING:
        if max_drawdown <= threshold:
            return ceiling
    return RISK_RETURN_CEILING[-1][1]


def volatility_label(max_drawdown: float) -> str:
    if max_drawdown <= 0.05:
        return "极低"
    if max_drawdown <= 0.10:
        return "低"
    if max_drawdown <= 0.15:
        return "中"
    if max_drawdown <= 0.20:
        return "中高"
    return "高"
