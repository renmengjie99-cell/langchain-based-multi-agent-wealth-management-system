"""Deterministic tools for the dynamic-companion Skill (L4)."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.tools import tool

from ..config import DATA_DIR


def _normalise_holdings(holdings: list[dict] | None) -> dict[str, float]:
    """Return {asset_name: weight} from holdings with market_value or weight fields."""
    items = holdings or []
    values: dict[str, float] = {}
    by_value = any(
        isinstance(item, dict)
        and item.get("market_value") is not None
        for item in items
    )
    for item in items:
        if not isinstance(item, dict):
            continue
        name = (
            item.get("asset_class")
            or item.get("cockpit_name")
            or item.get("name")
            or item.get("asset")
            or ""
        )
        if not name:
            continue
        if by_value:
            values[name] = values.get(name, 0.0) + float(item.get("market_value") or 0.0)
        else:
            values[name] = values.get(name, 0.0) + float(item.get("weight") or 0.0)
    if by_value:
        total = sum(values.values())
        if total <= 0:
            return {}
        return {name: value / total for name, value in values.items()}
    return values


def portfolio_status_impl(
    holdings: list[dict] | None, target_weights: dict[str, float] | None
) -> dict:
    current = _normalise_holdings(holdings or [])
    targets = {str(k): float(v) for k, v in (target_weights or {}).items()}
    names = list(dict.fromkeys(list(targets.keys()) + list(current.keys())))
    deviations = {
        name: round(current.get(name, 0.0) - targets.get(name, 0.0), 6) for name in names
    }
    max_dev = max((abs(v) for v in deviations.values()), default=0.0)
    total_value = sum(float(item.get("market_value") or 0.0) for item in (holdings or []) if isinstance(item, dict))
    return {
        "current_weights": {k: round(v, 6) for k, v in current.items()},
        "target_weights": targets,
        "deviations": deviations,
        "max_abs_deviation": round(max_dev, 6),
        "total_market_value": round(total_value, 2),
    }


def rebalance_calc_impl(
    holdings: list[dict] | None,
    target_weights: dict[str, float] | None,
    threshold: float = 0.05,
) -> dict:
    status = portfolio_status_impl(holdings, target_weights)
    deviations = status["deviations"]
    triggered = status["max_abs_deviation"] >= float(threshold) - 1e-9
    total_value = status.get("total_market_value") or 0.0
    actions: list[dict] = []
    if triggered:
        for name, deviation in deviations.items():
            if abs(deviation) < float(threshold) - 1e-9:
                continue
            if total_value > 0:
                amount = round(abs(deviation) * total_value, 2)
            else:
                amount = round(abs(deviation) * 100.0, 2)  # percentage points when no market value given
            if deviation > 0:
                actions.append(
                    {
                        "asset_class": name,
                        "action": "sell",
                        "amount": amount,
                        "reason": f"超配 {deviation:+.2%}，偏离阈值 ±{float(threshold):.0%}",
                    }
                )
            else:
                actions.append(
                    {
                        "asset_class": name,
                        "action": "buy",
                        "amount": amount,
                        "reason": f"低配 {deviation:+.2%}，偏离阈值 ±{float(threshold):.0%}",
                    }
                )
    return {
        "triggered": triggered,
        "threshold": float(threshold),
        "deviations": deviations,
        "actions": actions,
        "fee_note": "操作前请核对赎回费、税费与市场冲击成本；所有操作清单均需投顾确认后执行。",
        "status": status,
    }


def attribution_brinson_impl(
    weights_portfolio: dict[str, float],
    weights_benchmark: dict[str, float],
    returns_portfolio: dict[str, float],
    returns_benchmark: dict[str, float],
) -> dict:
    names = list(dict.fromkeys(list(weights_portfolio.keys()) + list(weights_benchmark.keys())))
    wp = {n: float((weights_portfolio or {}).get(n, 0.0)) for n in names}
    wb = {n: float((weights_benchmark or {}).get(n, 0.0)) for n in names}
    rp = {n: float((returns_portfolio or {}).get(n, 0.0)) for n in names}
    rb = {n: float((returns_benchmark or {}).get(n, 0.0)) for n in names}
    total_return = sum(wp[n] * rp[n] for n in names)
    benchmark_return = sum(wb[n] * rb[n] for n in names)
    allocation = sum((wp[n] - wb[n]) * rb[n] for n in names)
    selection = sum(wb[n] * (rp[n] - rb[n]) for n in names)
    interaction = sum((wp[n] - wb[n]) * (rp[n] - rb[n]) for n in names)
    return {
        "total_return": round(total_return, 6),
        "benchmark_return": round(benchmark_return, 6),
        "allocation_contribution": round(allocation, 6),
        "selection_contribution": round(selection, 6),
        "interaction_contribution": round(interaction, 6),
        "excess_return": round(total_return - benchmark_return, 6),
    }


def historical_analog_impl(event_description: str, path: str | Path | None = None) -> dict:
    file_path = Path(path) if path else (DATA_DIR / "historical_events.json")
    if not file_path.exists():
        return {"analogs": [], "found": False}
    events = json.loads(file_path.read_text(encoding="utf-8"))
    text = str(event_description or "")
    scored = []
    for item in events:
        keywords = item.get("keywords") or []
        score = sum(1 for kw in keywords if kw and kw in text)
        scored.append((score, item))
    matched = [item for score, item in sorted(scored, key=lambda x: -x[0]) if score > 0]
    if not matched:
        matched = [item for _, item in scored[:2]]
    analogs = [
        {
            "period": item.get("period"),
            "event": item.get("event"),
            "summary": item.get("summary"),
            "aftermath": item.get("aftermath"),
        }
        for item in matched[:2]
    ]
    return {"analogs": analogs, "found": bool(analogs)}


# ── LangChain tool wrappers ──
@tool
def portfolio_status(holdings: list[dict], target_weights: dict) -> dict:
    """计算当前持仓权重、目标权重与偏离度（holdings 每项含 asset_class/cockpit_name 与 market_value 或 weight）。"""
    return portfolio_status_impl(holdings, target_weights)


@tool
def rebalance_calc(holdings: list[dict], target_weights: dict, threshold: float = 0.05) -> dict:
    """当资产权重偏离目标达到阈值时，生成卖出超配、买入低配的操作清单及费用提示。"""
    return rebalance_calc_impl(holdings, target_weights, threshold)


@tool
def attribution_brinson(
    weights_portfolio: dict,
    weights_benchmark: dict,
    returns_portfolio: dict,
    returns_benchmark: dict,
) -> dict:
    """简化 Brinson 归因：返回总收益、基准收益、资产配置贡献、选基贡献、交互贡献与超额收益。"""
    return attribution_brinson_impl(
        weights_portfolio, weights_benchmark, returns_portfolio, returns_benchmark
    )


@tool
def historical_analog(event_description: str) -> dict:
    """根据事件描述检索历史类似情景（期间、摘要、后续演变）。"""
    return historical_analog_impl(event_description)
