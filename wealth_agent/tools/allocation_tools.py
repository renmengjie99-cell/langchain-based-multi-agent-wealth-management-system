"""Deterministic tools for the asset-allocation Skill (AA-CFP-003)."""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime
from pathlib import Path

from langchain_core.tools import tool

from ..config import DATA_DIR

COCKPITS = ["安全舱", "成长舱", "全球舱", "传承舱"]
COCKPIT_DRAWDOWN_CAPS = {
    "安全舱": 0.05,
    "全球舱": 0.12,
    "成长舱": 0.15,
    "传承舱": 0.10,
}


# ── implementations (pure functions, unit-testable) ──
def map_cockpit_impl(goals: list[dict], profile: dict | None = None) -> dict:
    profile = profile or {}
    constraint = profile.get("constraint_profile") or {} if isinstance(profile, dict) else {}
    currency_needs = constraint.get("currency_needs") or []
    mapping: list[dict] = []
    for index, goal in enumerate(goals or [], start=1):
        goal_id = goal.get("goal_id") or f"G{index:03d}"
        wish = goal.get("wish") or goal.get("wish_name") or goal.get("goal_name") or ""
        years_raw = goal.get("years")
        if years_raw is None:
            years_raw = goal.get("time_horizon_years")
        if years_raw is None:
            years_raw = goal.get("time_horizon")
        years = int(years_raw or 0)
        rigidity_text = str(goal.get("rigidity") or goal.get("time_horizon_rigidity") or "rigid")
        rigidity = "flexible" if ("可调整" in rigidity_text or rigidity_text == "flexible") else "rigid"
        text = f"{wish} {goal.get('description', '')}"
        currency_text = str(currency_needs)
        overseas = any(k in text for k in ("海外", "留学", "出国", "跨境", "美元", "外币", "全球")) or any(
            k in currency_text for k in ("USD", "美元", "外币", "HKD", "EUR")
        )
        cockpits: list[str] = []
        reasons: list[str] = []
        if years <= 2:
            cockpits.append("安全舱")
            reasons.append(f"期限 {years} 年 ≤2 年 → 安全舱")
        if overseas:
            cockpits.append("全球舱")
            reasons.append("涉及海外/外币支付或跨境分散 → 全球舱")
        if years > 5:
            cockpits.append("成长舱")
            reasons.append(f"期限 {years} 年 >5 年且有增值需求 → 成长舱")
        if years > 10 and any(k in text for k in ("传承", "继承", "跨代", "家业", "家族")):
            cockpits.append("传承舱")
            reasons.append("期限 >10 年且涉及跨代/家业安排 → 传承舱")
        if not cockpits:
            if years > 2:
                cockpits = ["成长舱"]
                reasons.append("期限 >2 年 → 成长舱")
            else:
                cockpits = ["安全舱"]
                reasons.append("期限较短 → 安全舱")
        cockpits = list(dict.fromkeys(cockpits))
        mapping.append(
            {
                "goal_id": goal_id,
                "wish": wish,
                "years": years,
                "rigidity": rigidity,
                "cockpits": cockpits,
                "reason": "；".join(reasons),
            }
        )
    return {"mapping": mapping}


def split_risk_budget_impl(overall_max_drawdown: float, cockpit_ratios: dict[str, float]) -> dict:
    overall = max(0.0, min(1.0, float(overall_max_drawdown)))
    ratios = {k: max(0.0, float((cockpit_ratios or {}).get(k, 0.0))) for k in COCKPITS}
    total = sum(ratios.values())
    if total <= 0:
        return {
            "per_cockpit": {},
            "weighted_total": 0.0,
            "overall_budget": overall,
            "basis": "无舱位比例",
            "scaled": False,
        }
    per = {k: min(COCKPIT_DRAWDOWN_CAPS[k], overall) for k in COCKPITS}
    weighted = sum(ratios[k] * per[k] for k in COCKPITS) / total
    scaled = False
    if weighted > overall + 1e-9 and weighted > 0:
        factor = overall / weighted
        per = {k: round(v * factor, 6) for k, v in per.items()}
        weighted = sum(ratios[k] * per[k] for k in COCKPITS) / total
        scaled = True
    return {
        "per_cockpit": {k: round(per[k], 4) for k in COCKPITS},
        "weighted_total": round(weighted, 6),
        "overall_budget": overall,
        "basis": "安全舱≤5%、全球舱≤12%、成长舱≤15%、传承舱≤10%，按舱位比例加权不超过客户总体回撤预算",
        "scaled": scaled,
    }


def _to_ratio(value) -> float:
    """Accept 0.4, 40, '40%' and normalise to a 0-1 ratio."""
    if value is None:
        return 0.5
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("%"):
            try:
                return float(text[:-1]) / 100.0
            except ValueError:
                return 0.5
        try:
            value = float(text)
        except ValueError:
            return 0.5
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.5
    if number > 1.0:
        number /= 100.0
    return max(0.0, min(1.0, number))


def _to_vix(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "")
    if any(k in text for k in ("极高", "恐慌", "高")):
        return 30.0
    if "中" in text:
        return 20.0
    if "低" in text:
        return 13.0
    try:
        return float(text)
    except ValueError:
        return 18.0


def core_satellite_ratio_impl(
    cycle_stage: str,
    vix: float | str = 18,
    equity_pe_percentile: float | str = 0.5,
    cockpit: str = "成长舱",
) -> dict:
    if cockpit == "安全舱":
        return {"core": 1.0, "satellite": 0.0, "rule_basis": "安全舱全部为流动性核心资产，不配置卫星"}
    if cockpit == "传承舱":
        return {"core": 1.0, "satellite": 0.0, "rule_basis": "传承舱以保障型工具为核心，不配置卫星"}
    vix_value = _to_vix(vix)
    pe = _to_ratio(equity_pe_percentile)
    stage = str(cycle_stage or "")
    if ("极端危机" in stage) or vix_value >= 30:
        core, satellite, basis = 0.85, 0.15, "极端危机/VIX≥30 → 核心 85%、卫星 15%"
    elif ("滞胀" in stage) or ("衰退" in stage):
        core, satellite, basis = 0.75, 0.25, "滞胀或衰退 → 核心 75%、卫星 25%"
    elif ("温和复苏" in stage or "复苏" in stage) and pe < 0.40:
        core, satellite, basis = 0.65, 0.35, "温和复苏且权益估值分位 <40% → 核心 65%、卫星 35%"
    elif "扩张" in stage:
        core, satellite, basis = 0.70, 0.30, "扩张后期 → 核心 70%、卫星 30%"
    else:
        core, satellite, basis = 0.70, 0.30, "基准比例 → 核心 70%、卫星 30%"
    return {"core": core, "satellite": satellite, "rule_basis": basis}


_COCKPIT_BETA = {"安全舱": 0.02, "全球舱": 0.45, "成长舱": 0.60, "传承舱": 0.10}


def stress_test_impl(allocation: dict, overall_budget: float | None = None) -> dict:
    cockpits = (allocation or {}).get("global_cockpit_allocation") or []
    scenarios_def = [
        ("权益市场回调 10%", 0.10),
        ("权益市场显著下跌 20%", 0.20),
        ("极端危机：权益下跌 30%", 0.30),
    ]
    rows: list[dict] = []
    for name, shock in scenarios_def:
        drawdown = 0.0
        for cockpit in cockpits:
            ratio = float(cockpit.get("allocation_percentage_of_total_portfolio") or 0.0)
            beta = _COCKPIT_BETA.get(cockpit.get("cockpit_name"), 0.30)
            drawdown += ratio * beta * shock
        row: dict = {
            "name": name,
            "shock": -shock,
            "estimated_drawdown": round(drawdown, 4),
        }
        if overall_budget is not None:
            row["overall_budget"] = float(overall_budget)
            row["pass"] = drawdown <= float(overall_budget) + 1e-9
        rows.append(row)
    worst = max(rows, key=lambda r: r["estimated_drawdown"]) if rows else None
    return {
        "scenarios": rows,
        "worst_case": worst["estimated_drawdown"] if worst else 0.0,
        "worst_scenario": worst["name"] if worst else "",
        "overall_budget": overall_budget,
    }


def market_state_fetch_impl(path: str | Path | None = None) -> dict:
    file_path = Path(path) if path else (DATA_DIR / "market_state.json")
    local = json.loads(file_path.read_text(encoding="utf-8"))
    url = os.getenv("WEALTH_MARKET_STATE_URL", "").strip()
    if url and path is None:
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                remote = json.loads(resp.read().decode("utf-8"))
            if isinstance(remote, dict):
                remote.setdefault("source", url)
                remote.setdefault("as_of", datetime.now().astimezone().isoformat(timespec="seconds"))
                remote["degraded_to_local_sample"] = False
                return remote
        except Exception:
            local = dict(local)
            local["degraded_to_local_sample"] = True
            local["source"] = local.get("source", "data/market_state.json") + "（外部行情源不可用，已回退样例）"
    return local


# ── LangChain tool wrappers ──
@tool
def market_state_fetch() -> dict:
    """获取当期市场状态快照：经济周期阶段、VIX 水平、权益估值分位、宏观展望、来源与时间。"""
    return market_state_fetch_impl()


@tool
def map_cockpit(goals: list[dict], currency_needs: list[str] | None = None) -> dict:
    """把量化目标按期限、刚性、用途、币种确定性映射到安全舱/成长舱/全球舱/传承舱（可跨舱）。

    参数：
    - goals：直接传输入 JSON 中的 goal_list_for_mapping（每项只含 goal_id、wish、years、rigidity，不要传整个目标 JSON）。
    - currency_needs：客户币种需求列表（可省略）。
    """
    return map_cockpit_impl(
        goals, {"constraint_profile": {"currency_needs": currency_needs or []}}
    )


@tool
def split_risk_budget(overall_max_drawdown: float, cockpit_ratios: dict) -> dict:
    """把客户总体最大回撤预算按舱位比例分解到各舱，返回各舱回撤上限与加权合计。

    cockpit_ratios 形如 {"安全舱": 0.1, "成长舱": 0.7, "全球舱": 0.2}（各比例之和为 1）。"""
    return split_risk_budget_impl(overall_max_drawdown, cockpit_ratios)


@tool
def core_satellite_ratio(
    cycle_stage: str,
    vix: float | str = 18,
    equity_pe_percentile: float | str = 0.5,
    cockpit: str = "成长舱",
) -> dict:
    """根据经济周期阶段、VIX 与权益估值分位，返回某舱的核心-卫星比例及规则依据。"""
    return core_satellite_ratio_impl(cycle_stage, vix, equity_pe_percentile, cockpit)


@tool
def stress_test(cockpit_ratios: dict, overall_budget: float | None = None) -> dict:
    """对配置方案做多情景压力测试，返回各情景估算回撤以及与客户风险预算的对比。

    cockpit_ratios 形如 {"安全舱": 0.1, "成长舱": 0.7, "全球舱": 0.2}（各舱占总组合比例）。"""
    allocation = {
        "global_cockpit_allocation": [
            {
                "cockpit_name": name,
                "allocation_percentage_of_total_portfolio": ratio,
            }
            for name, ratio in (cockpit_ratios or {}).items()
        ]
    }
    return stress_test_impl(allocation, overall_budget)
