"""Deterministic stand-in for the goals agent (offline demo & tests).

This is NOT an LLM.  It follows the same contract as the real create_agent
sub-agent: .invoke({"messages": [...]}, config=...) -> {"structured_response": GoalOutput}.
All numbers come from the deterministic calculate_goal_impl function.
"""

from __future__ import annotations

import json
import re

from .contracts import GOAL_COMPLIANCE_NOTE, GoalInput, GoalOutput, IntakeResult
from .finance import default_inflation
from .tools.finance_tools import calculate_goal_impl


def build_goal_output(goal_input: dict) -> GoalOutput:
    """Compute a full GoalOutput from a GoalInput-shaped dict (deterministic)."""
    risk_profile = goal_input.get("customer_risk_profile") or {}
    max_drawdown = risk_profile.get("max_drawdown_tolerance", 0.15)

    goals: list[dict] = []
    sensitivity_lines: list[str] = []

    for index, wish in enumerate(goal_input.get("wishes", []) or [], start=1):
        inflation = wish.get("inflation_rate")
        if inflation is None:
            inflation = default_inflation(wish.get("cost_type", "other"))
        result = calculate_goal_impl(
            goal_id=wish.get("goal_id") or f"G{index:03d}",
            wish_name=wish.get("wish_name", "未命名目标"),
            years=wish.get("years", 1),
            current_cost_reference=wish.get("current_cost_reference", 0),
            current_savings=wish.get("current_savings", 0),
            monthly_savings_capacity=wish.get("monthly_savings_capacity", 0),
            inflation_rate=inflation,
            max_drawdown_tolerance=max_drawdown,
            rigidity=wish.get("rigidity", "rigid"),
        )
        goal = {k: v for k, v in result.items() if k != "sensitivity"}
        goals.append(goal)
        sensitivity = result.get("sensitivity", {})
        sensitivity_lines.append(
            "若通胀比假设高 1 个百分点，"
            f"{result['wish']} 的目标金额约升至 "
            f"{sensitivity.get('inflation_plus_1pct_target', 0):,.0f} 元，"
            "所需年化收益率约 "
            f"{sensitivity.get('inflation_plus_1pct_required_return', 0):.2%}；"
            "若仅实现 3% 年化，资金缺口约 "
            f"{sensitivity.get('low_return_3pct_gap', 0):,.0f} 元，"
            "需将月投入提高到约 "
            f"{sensitivity.get('alternative_monthly_pmt', 0):,.0f} 元。"
        )

    return GoalOutput.model_validate(
        {
            "quantification_type": "Goal_Quantification_V1",
            "session_id": goal_input.get("session_id", ""),
            "quantified_goals": goals,
            "sensitivity_analysis": "\n".join(sensitivity_lines),
            "compliance_note": GOAL_COMPLIANCE_NOTE,
        }
    )


class StubGoalAgent:
    """Deterministic stand-in for the goals sub-agent."""

    def __init__(self, model_name: str = "StubGoalAgent"):
        self.model_name = model_name
        self.calls = 0
        self.prompts: list[str] = []

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        self.calls += 1
        messages = payload.get("messages", []) if isinstance(payload, dict) else []
        content = messages[-1].get("content", "{}") if messages else "{}"
        self.prompts.append(content)
        try:
            data = json.loads(content)
        except (TypeError, json.JSONDecodeError):
            data = {}
        output = build_goal_output(data.get("goal_input", {}))
        return {"messages": [], "structured_response": output}


class StubIntakeAgent:
    """Rule-based stand-in for the intake agent (offline demo & tests).

    Understands a few common Chinese phrasings such as:
    “女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%”
    """

    _CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}

    def __init__(self):
        self.calls = 0

    @classmethod
    def _num(cls, token: str) -> float | None:
        token = (token or "").strip()
        if not token:
            return None
        try:
            return float(token)
        except ValueError:
            pass
        if token == "十":
            return 10.0
        if "十" in token:
            left, _, right = token.partition("十")
            tens = cls._CN_DIGITS.get(left, 1) if left else 1
            ones = cls._CN_DIGITS.get(right, 0) if right else 0
            return float(tens * 10 + ones)
        if all(ch in cls._CN_DIGITS for ch in token):
            value = 0
            for ch in token:
                value = value * 10 + cls._CN_DIGITS[ch]
            return float(value)
        return None

    @classmethod
    def _amount(cls, text: str, keywords: str) -> float | None:
        pattern = (
            rf"(?:{keywords})[^\d零一二两三四五六七八九十]{{0,6}}"
            r"([\d零一二两三四五六七八九十]+(?:\.\d+)?)\s*(万|万元|元)?"
        )
        match = re.search(pattern, text)
        if not match:
            return None
        value = cls._num(match.group(1))
        if value is None:
            return None
        unit = match.group(2) or ""
        if unit.startswith("万"):
            value *= 10000
        return value

    @classmethod
    def extract(cls, text: str) -> IntakeResult:
        missing: list[str] = []

        year_match = re.search(
            r"([\d零一二两三四五六七八九十]+)\s*年后", text
        ) or re.search(r"([\d零一二两三四五六七八九十]+)\s*年(?:后|以后|之后)", text)
        years_val = cls._num(year_match.group(1)) if year_match else None
        years = int(years_val) if years_val and years_val > 0 else None

        cost = cls._amount(text, r"费用|总费用|需要|预算|花费|目标金额")
        savings = cls._amount(text, r"已准备|准备了|现有|已有|已备|存款")
        monthly = cls._amount(text, r"每月|每个月|月投|定投|每月能投|月投入")

        if re.search(r"教育|留学|出国|读本科|读大学|上学|学费", text):
            wish_name, cost_type = "子女教育金", "education"
        elif re.search(r"养老|退休", text):
            wish_name, cost_type = "养老规划", "living"
        elif re.search(r"医疗|看病", text):
            wish_name, cost_type = "医疗准备金", "medical"
        else:
            wish_name, cost_type = "理财目标", "other"

        drawdown_match = re.search(r"(?:回撤|亏损|浮亏)[^\d]{0,6}(\d+(?:\.\d+)?)\s*%", text)
        if drawdown_match:
            drawdown = float(drawdown_match.group(1)) / 100.0
        elif re.search(r"稳健|保守", text):
            drawdown = 0.10
        else:
            drawdown = 0.15
        drawdown = max(0.0, min(1.0, drawdown))

        rigidity = "flexible" if re.search(r"可调整|灵活|可延期", text) else "rigid"

        if years is None:
            missing.append("years")
        if cost is None:
            missing.append("current_cost_reference")

        if missing:
            question = None
            if "years" in missing:
                question = "这笔钱大概还有几年会用到？"
            elif "current_cost_reference" in missing:
                question = "按现在的价格计算，这个目标大概需要多少钱？（例如 150 万）"
            return IntakeResult(
                goal_input=None,
                missing_fields=missing,
                workflow_type="quick_goal",
                clarification_question=question,
            )

        goal_input = GoalInput.model_validate(
            {
                "input_type": "Customer_Wish_List",
                "client_name": "页面客户",
                "wishes": [
                    {
                        "goal_id": "G001",
                        "wish_name": wish_name,
                        "years": years,
                        "current_cost_reference": cost,
                        "current_savings": savings or 0.0,
                        "monthly_savings_capacity": monthly or 0.0,
                        "cost_type": cost_type,
                        "rigidity": rigidity,
                    }
                ],
                "customer_risk_profile": {
                    "max_drawdown_tolerance": drawdown,
                    "investment_experience": "未知",
                    "behavioral_bias": "未知",
                },
            }
        )
        return IntakeResult(
            goal_input=goal_input,
            missing_fields=[],
            workflow_type="quick_goal",
            clarification_question=None,
        )

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        self.calls += 1
        messages = payload.get("messages", []) if isinstance(payload, dict) else []
        content = messages[-1].get("content", "{}") if messages else "{}"
        try:
            data = json.loads(content)
            user_input = data.get("user_input", "")
        except (TypeError, json.JSONDecodeError):
            user_input = str(content)
        result = self.extract(user_input)
        return {"messages": [], "structured_response": result}


# ── L3 stubs: profile / allocation / screening ──
from .contracts import (  # noqa: E402
    ALLOCATION_COMPLIANCE_NOTE,
    PROFILE_COMPLIANCE_NOTE,
    SCREENING_COMPLIANCE_NOTE,
    AllocationPlan,
    AssetClassAllocation,
    BasicProfile,
    CockpitAllocation,
    ConstraintCompliance,
    ConstraintProfile,
    ContractKeyPoints,
    CoreSatelliteSplit,
    CustomerProfile,
    GoalProfileItem,
    KeyMetrics,
    PortfolioSummary,
    ProfileAskResult,
    ProfileRisk,
    ScreenedAssetClass,
    ScreenedPortfolio,
    ShortlistItem,
    SimulatedCharacteristics,
)
from .tools.allocation_tools import (  # noqa: E402
    core_satellite_ratio_impl,
    map_cockpit_impl,
    market_state_fetch_impl,
    split_risk_budget_impl,
    stress_test_impl,
)
from .tools.safety_tools import risk_score_impl  # noqa: E402
from .tools.screening_tools import (  # noqa: E402
    contract_key_points_impl,
    hard_filter_impl,
    product_query_impl,
    rank_products_impl,
)


def _prompt_json(payload: dict) -> dict:
    messages = payload.get("messages", []) if isinstance(payload, dict) else []
    content = messages[-1].get("content", "{}") if messages else "{}"
    try:
        data = json.loads(content)
        return data if isinstance(data, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


class StubProfileAgent:
    """Deterministic stand-in for the multi-turn profile agent."""

    def __init__(self):
        self.calls = 0
        self.prompts: list[str] = []

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        self.calls += 1
        data = _prompt_json(payload)
        self.prompts.append(json.dumps(data, ensure_ascii=False))
        transcript = data.get("profile_transcript") or []
        goal_input = data.get("goal_input") or {}

        if not transcript:
            result = ProfileAskResult(
                done=False,
                question="如果您的投资组合在一个月内下跌 15%，您的第一反应和后续操作会是什么？（也可以补充年龄、资产情况或不想投资的品类）",
                profile=None,
            )
            return {"messages": [], "structured_response": result}

        answers_text = " ".join(str(item.get("answer", "")) for item in transcript if isinstance(item, dict))
        whole_text = json.dumps(goal_input, ensure_ascii=False) + " " + answers_text
        risk_in = goal_input.get("customer_risk_profile") or {}
        drawdown = risk_in.get("max_drawdown_tolerance", 0.15)
        score = risk_score_impl(
            {
                "risk_aversion": max(0.0, min(1.0, 1.0 - drawdown / 0.3)),
                "return_expectation": 0.5,
                "volatility_tolerance": max(0.0, min(1.0, drawdown / 0.3)),
                "equity_preference": 0.5,
            }
        )
        age_match = re.search(r"(\d{1,2})\s*岁", whole_text)
        age = int(age_match.group(1)) if age_match else None
        prohibited = [item for item in ("地产", "军工", "博彩") if item in whole_text]
        bias = "损失厌恶倾向" if re.search(r"难受|亏损|怕亏|亏了|讨厌亏", whole_text) else "未识别明显偏差"
        family = "有子女" if re.search(r"女儿|儿子|孩子|子女|大学|留学", whole_text) else None

        goals = []
        for index, wish in enumerate(goal_input.get("wishes") or [], start=1):
            goals.append(
                GoalProfileItem(
                    goal_name=wish.get("wish_name") or f"目标{index}",
                    target_amount=wish.get("current_cost_reference"),
                    time_horizon=wish.get("years"),
                    priority="高" if wish.get("rigidity", "rigid") == "rigid" else "中",
                )
            )
        profile = CustomerProfile(
            session_id=str(goal_input.get("session_id") or ""),
            basic_profile=BasicProfile(age=age, family_structure=family),
            goal_profile=goals,
            risk_profile=ProfileRisk(
                risk_tolerance_score=score["score"],
                max_drawdown_tolerance=drawdown,
                investment_experience="有限" if "不懂" in whole_text or "有限" in whole_text else "未知",
                behavioral_bias=bias,
            ),
            constraint_profile=ConstraintProfile(
                liquidity_needs="高" if "流动性" in whole_text or "随时" in whole_text else "中等",
                prohibited_investments=prohibited,
                esg_preference="未提及",
                currency_needs=["CNY", "USD"] if "海外" in whole_text or "留学" in whole_text else ["CNY"],
            ),
            pending_questions=[],
            tags=[f"#{score['label']}"] + (["#教育金刚需"] if "教育" in whole_text or "大学" in whole_text else []),
            compliance_note=PROFILE_COMPLIANCE_NOTE,
        )
        result = ProfileAskResult(done=True, question=None, profile=profile)
        return {"messages": [], "structured_response": result}


def _normalize_ratios(weights: dict[str, float]) -> dict[str, float]:
    items = list(weights.items())
    total = sum(max(0.0, v) for _, v in items)
    if total <= 0:
        return {k: 0.0 for k, _ in items}
    out: dict[str, float] = {}
    running = 0.0
    for index, (key, value) in enumerate(items):
        if index == len(items) - 1:
            out[key] = round(1.0 - running, 4)
        else:
            share = round(max(0.0, value) / total, 4)
            out[key] = share
            running += share
    return out


COCKPIT_TEMPLATES = {
    "安全舱": [
        ("货币基金/短债", 1.0, "日常流动性缓冲与目标提款备付", "流动性缓冲"),
    ],
    "成长舱": [
        ("股债平衡型基金", None, "核心稳健底盘，提供长期复利", "稳健底盘"),
        ("红利低波ETF", None, "核心权益底仓，低波动红利策略", "稳健底盘"),
        ("AI科技主题基金", None, "卫星弹性增长，博取长期超额收益", "弹性增长"),
    ],
    "全球舱": [
        ("全球债券指数基金", None, "全球固收核心，分散单一市场风险", "稳健底盘"),
        ("美元高股息ETF", None, "美元资产核心，获取股息与汇率分散", "稳健底盘"),
        ("海外权益指数基金", None, "卫星跨境权益分散", "弹性增长"),
    ],
    "传承舱": [
        ("年金保险", 0.5, "长期养老现金流", "传承保障"),
        ("终身寿险", 0.5, "跨代财富定向传承", "传承保障"),
    ],
}


class StubAllocationAgent:
    """Deterministic stand-in for the allocation agent."""

    def __init__(self):
        self.calls = 0
        self.prompts: list[str] = []

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        self.calls += 1
        data = _prompt_json(payload)
        self.prompts.append(json.dumps(data, ensure_ascii=False))
        goals_data = data.get("goals") or {}
        profile = data.get("profile") or {}
        market = data.get("market_state") or market_state_fetch_impl()
        quantified = goals_data.get("quantified_goals") or []
        goals_for_map = [
            {
                "goal_id": g.get("goal_id"),
                "wish": g.get("wish"),
                "years": (g.get("target_profile") or {}).get("time_horizon_years"),
                "rigidity": (g.get("risk_budget") or {}).get("time_horizon_rigidity"),
            }
            for g in quantified
        ]
        mapping = map_cockpit_impl(goals_for_map, profile)["mapping"]
        present: dict[str, list[str]] = {}
        order = ["安全舱", "成长舱", "全球舱", "传承舱"]
        for item in mapping:
            for cockpit in item["cockpits"]:
                present.setdefault(cockpit, []).append(item["goal_id"])
        cockpit_order = [c for c in order if c in present]
        if not cockpit_order:
            cockpit_order = ["成长舱"]
            present["成长舱"] = [g.get("goal_id") or "G001" for g in quantified] or ["G001"]
        raw_ratios = {"安全舱": 0.10, "成长舱": 0.65, "全球舱": 0.20, "传承舱": 0.05}
        ratios = _normalize_ratios({c: raw_ratios[c] for c in cockpit_order})

        risk = profile.get("risk_profile") or {}
        overall = risk.get("max_drawdown_tolerance")
        if overall is None:
            overall = 0.15
        split = split_risk_budget_impl(overall, ratios)
        cycle = market.get("economic_cycle_stage", "温和复苏")
        vix = market.get("market_vix_level", 18)
        pe = (market.get("key_valuation_metrics") or {}).get("equity_pe_percentile", 0.5)

        cockpits_out: list[CockpitAllocation] = []
        for cockpit in cockpit_order:
            cs = core_satellite_ratio_impl(cycle, vix, pe, cockpit)
            ratio = ratios[cockpit]
            goal_ids = sorted(set(present.get(cockpit, [])))
            templates = COCKPIT_TEMPLATES.get(cockpit, [])
            asset_items: list[tuple[str, float, str, str]] = []
            if cockpit in ("安全舱", "传承舱"):
                asset_items = [(name, pct, role, role_short) for name, pct, role, role_short in templates]
            else:
                core_items = [(n, r, rs) for n, _, r, rs in templates if "核心" in r or "底仓" in r or "固收" in r]
                sat_items = [(n, r, rs) for n, _, r, rs in templates if "卫星" in r or "弹性" in r]
                if core_items:
                    per_core = round(cs["core"] / len(core_items), 4)
                    for index, (name, role_text, role_short) in enumerate(core_items):
                        pct = per_core if index < len(core_items) - 1 else round(cs["core"] - per_core * (len(core_items) - 1), 4)
                        asset_items.append((name, pct, role_text, role_short))
                if sat_items and cs["satellite"] > 0:
                    per_sat = round(cs["satellite"] / len(sat_items), 4)
                    for index, (name, role_text, role_short) in enumerate(sat_items):
                        pct = per_sat if index < len(sat_items) - 1 else round(cs["satellite"] - per_sat * (len(sat_items) - 1), 4)
                        asset_items.append((name, pct, role_text, role_short))
            asset_classes = [
                AssetClassAllocation(
                    **{
                        "class": name,
                        "percentage_within_cockpit": max(0.0, min(1.0, pct)),
                        "role_in_portfolio": role,
                        "link_to_goal": "、".join(goal_ids) + f"（{role_short}）",
                    }
                )
                for name, pct, role, role_short in asset_items
            ]
            # make within-cockpit percentages sum to exactly 1.0
            if asset_classes:
                running = 0.0
                for index, ac in enumerate(asset_classes):
                    if index == len(asset_classes) - 1:
                        ac.percentage_within_cockpit = round(1.0 - running, 4)
                    else:
                        running += ac.percentage_within_cockpit
            purpose_map = {
                "安全舱": "目标短期或刚性支出备付，控制回撤",
                "成长舱": "长期增值主引擎，承担适度波动",
                "全球舱": "跨境与币种分散，服务海外支出目标",
                "传承舱": "跨代保障与财富定向传承",
            }
            cockpits_out.append(
                CockpitAllocation(
                    cockpit_name=cockpit,
                    purpose=purpose_map.get(cockpit, ""),
                    mapped_goals=goal_ids,
                    allocation_percentage_of_total_portfolio=ratio,
                    internal_core_satellite_split=CoreSatelliteSplit(core=cs["core"], satellite=cs["satellite"]),
                    asset_classes=asset_classes,
                )
            )

        alloc_for_stress = {
            "global_cockpit_allocation": [
                {
                    "cockpit_name": c.cockpit_name,
                    "allocation_percentage_of_total_portfolio": c.allocation_percentage_of_total_portfolio,
                }
                for c in cockpits_out
            ]
        }
        stress = stress_test_impl(alloc_for_stress, overall)
        scenarios = stress.get("scenarios") or []
        mid_dd = scenarios[1]["estimated_drawdown"] if len(scenarios) > 1 else stress.get("worst_case", 0.0)
        growth_ratio = ratios.get("成长舱", 0.0) + ratios.get("全球舱", 0.0)
        if growth_ratio < 0.2:
            ret_range = "2%–4%"
        elif growth_ratio < 0.5:
            ret_range = "3%–6%"
        else:
            ret_range = "4%–8%"
        stress_text = "；".join(
            f"{row['name']}估算回撤 {row['estimated_drawdown']:.1%}" for row in scenarios
        )
        plan = AllocationPlan(
            solution_version="V1",
            client_input_summary={
                "goals_count": len(quantified),
                "overall_risk_budget": f"最大回撤容忍 {float(overall):.0%}",
            },
            market_state_used=market,
            global_cockpit_allocation=cockpits_out,
            portfolio_summary=PortfolioSummary(
                total_allocation_check=round(sum(ratios.values()), 4),
                simulated_characteristics=SimulatedCharacteristics(
                    expected_annual_return_range=f"基于历史模拟的概率性推断：约 {ret_range}",
                    estimated_max_drawdown=f"约 {mid_dd:.1%}（20% 权益下跌压力情景）",
                    liquidity_reserve_months=6.0,
                ),
                stress_test_summary=stress_text or "压力测试结果见工具输出",
                constraint_compliance=ConstraintCompliance(
                    risk_budget_met=all(row.get("pass", True) for row in scenarios) if scenarios else True,
                    liquidity_needs_met=True,
                ),
            ),
            logic_deduction_summary=(
                f"按目标期限、刚性与跨境需求映射至 {'、'.join(cockpit_order)}；"
                f"结合市场状态「{cycle}」（VIX {vix}，权益估值分位 {pe}）确定核心-卫星比例；"
                f"各舱回撤预算："
                + "、".join(f"{k} {v:.1%}" for k, v in (split.get("per_cockpit") or {}).items() if ratios.get(k, 0) > 0)
                + "。"
            ),
            compliance_note=ALLOCATION_COMPLIANCE_NOTE,
        )
        return {"messages": [], "structured_response": plan}


class StubScreeningAgent:
    """Deterministic stand-in for the product-screening agent."""

    def __init__(self):
        self.calls = 0
        self.prompts: list[str] = []

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        self.calls += 1
        data = _prompt_json(payload)
        self.prompts.append(json.dumps(data, ensure_ascii=False))
        allocation = data.get("allocation") or {}
        profile = data.get("profile") or {}
        risk = profile.get("risk_profile") or {}
        constraint = profile.get("constraint_profile") or {}
        if not profile:
            constraint = data.get("constraints") or {}
        tolerance = risk.get("max_drawdown_tolerance")
        if tolerance is None:
            tolerance = constraint.get("max_drawdown_tolerance", 0.15)
        prohibited = list(constraint.get("prohibited_investments") or [])
        all_products = product_query_impl(limit=200)["candidates"]

        screened: list[ScreenedAssetClass] = []
        excluded_reasons: dict[str, list[str]] = {}
        for cockpit in allocation.get("global_cockpit_allocation") or []:
            cockpit_name = cockpit.get("cockpit_name", "")
            cockpit_ratio = float(cockpit.get("allocation_percentage_of_total_portfolio") or 0.0)
            for ac in cockpit.get("asset_classes") or []:
                class_name = ac.get("asset_class") or ac.get("class") or ""
                role_text = ac.get("role_in_portfolio") or ""
                if cockpit_name == "安全舱":
                    role = "流动性"
                elif cockpit_name == "传承舱":
                    role = "传承"
                elif cockpit_name == "全球舱":
                    role = "全球"
                else:
                    role = "弹性" if ("卫星" in role_text or "弹性" in role_text) else "稳健"
                filt = hard_filter_impl(
                    all_products,
                    role=role,
                    max_drawdown_limit=float(tolerance),
                    prohibited=prohibited,
                )
                for item in filt["excluded"]:
                    excluded_reasons.setdefault(item["fund_code"], []).append(item["reason"])
                ranked = rank_products_impl(filt["passed"], role)["ranked"]
                if not ranked:
                    fallback = hard_filter_impl(
                        all_products, role="", max_drawdown_limit=float(tolerance), prohibited=prohibited
                    )
                    ranked = rank_products_impl(fallback["passed"], role)["ranked"]
                by_code = {p["fund_code"]: p for p in all_products}
                shortlist: list[ShortlistItem] = []
                for index, item in enumerate(ranked[:2]):
                    product = by_code.get(item["fund_code"], {})
                    points = contract_key_points_impl(item["fund_code"])
                    shortlist.append(
                        ShortlistItem(
                            rank=index + 1,
                            fund_code=item["fund_code"],
                            fund_name=item["fund_name"],
                            fund_type=str(product.get("fund_type", "")),
                            key_metrics=KeyMetrics(
                                annual_return_3y=product.get("annual_return_3y"),
                                max_drawdown_3y=product.get("max_drawdown_3y"),
                                sharpe_ratio=product.get("sharpe_ratio"),
                                management_fee=product.get("management_fee"),
                            ),
                            contract_key_points=ContractKeyPoints(
                                investment_scope=points.get("investment_scope", ""),
                                fee_structure=points.get("fee_structure", ""),
                                risk_clause=points.get("risk_clause", ""),
                            ),
                            selection_logic=(
                                f"符合「{role}」角色条件（夏普 {product.get('sharpe_ratio')}、"
                                f"近3年最大回撤 {float(product.get('max_drawdown_3y', 0)):.1%} ≤ 容忍度 "
                                f"{float(tolerance):.1%}），综合评分 {item['score']}"
                            ),
                            is_primary=(index == 0),
                        )
                    )
                if not shortlist:
                    continue
                within = float(ac.get("percentage_within_cockpit") or 0.0)
                screened.append(
                    ScreenedAssetClass(
                        cockpit_name=cockpit_name,
                        asset_class=class_name,
                        role_in_portfolio=role_text,
                        target_weight=round(cockpit_ratio * within, 4),
                        shortlist=shortlist,
                    )
                )
        exclusions = [
            {"fund_code": code, "reason": "；".join(dict.fromkeys(reasons))}
            for code, reasons in excluded_reasons.items()
        ]
        portfolio = ScreenedPortfolio(
            screened_portfolio=screened,
            excluded_log=exclusions[:20],
            compliance_note=SCREENING_COMPLIANCE_NOTE,
        )
        return {"messages": [], "structured_response": portfolio}


# ── L4 stub: dynamic companion ──
from .contracts import (  # noqa: E402
    COMPANION_COMPLIANCE_NOTE,
    CompanionReportEnvelope,
    DisciplineReminder,
    MarketVolatilityReport,
    QuarterlyReviewReport,
)
from .tools.companion_tools import (  # noqa: E402
    attribution_brinson_impl,
    historical_analog_impl,
    rebalance_calc_impl,
)


class StubCompanionAgent:
    """Deterministic stand-in for the companion agent (three report types)."""

    def __init__(self):
        self.calls = 0
        self.prompts: list[str] = []

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        self.calls += 1
        data = _prompt_json(payload)
        self.prompts.append(json.dumps(data, ensure_ascii=False))
        trigger = data.get("trigger") or {}
        trigger_type = trigger.get("trigger_type", "event")
        snapshot = data.get("portfolio_snapshot") or {}
        goals_summary = data.get("goals_summary") or []

        if trigger_type == "threshold":
            holdings = snapshot.get("holdings") or []
            target_weights = snapshot.get("target_weights") or {}
            threshold = float((trigger.get("rule") or {}).get("threshold", 0.05))
            calc = rebalance_calc_impl(holdings, target_weights, threshold)
            actions = []
            for action in calc["actions"]:
                verb = "卖出" if action["action"] == "sell" else "买入"
                actions.append(
                    f"{verb} {action['asset_class']}（约 {action['amount']:,.0f}）：{action['reason']}"
                )
            deviations = calc["deviations"] or {}
            if deviations:
                top_name, top_dev = max(deviations.items(), key=lambda kv: abs(kv[1]))
            else:
                top_name, top_dev = "", 0.0
            details = {
                "asset_class": top_name,
                "target_weight": float(target_weights.get(top_name, 0.0)),
                "current_weight": float((calc["status"]["current_weights"] or {}).get(top_name, 0.0)),
                "deviation": top_dev,
                "all_deviations": deviations,
            }
            report = DisciplineReminder(
                trigger_rule="Rebalance_Threshold_Exceeded",
                details=details,
                action_list=actions or ["检查持仓偏离度，暂无需执行操作"],
                confirmation_needed="本操作需考虑赎回费与市场冲击，请投顾确认后执行。",
                compliance_note=COMPANION_COMPLIANCE_NOTE,
            )
            report_type = "Discipline_Reminder"
        elif trigger_type == "schedule":
            progress = []
            for goal in goals_summary:
                fv = float(goal.get("fv") or 0.0)
                within = goal.get("within_budget", True)
                progress.append(
                    {
                        "goal": goal.get("wish") or goal.get("goal_id") or "目标",
                        "current_progress": "按计划推进（演示数据）",
                        "status": "On Track" if within else "Off Track",
                        "gap_analysis": (
                            f"目标金额 {fv:,.0f} 元；"
                            + ("在风险预算内" if within else "超出风险预算，需调整投入或目标")
                        ),
                    }
                )
            attribution = attribution_brinson_impl(
                {"成长舱": 0.65, "债券": 0.35},
                {"成长舱": 0.60, "债券": 0.40},
                {"成长舱": 0.060, "债券": 0.025},
                {"成长舱": 0.055, "债券": 0.020},
            )
            report = QuarterlyReviewReport(
                goal_progress_check=progress
                or [{"goal": "示例目标", "current_progress": "按计划推进", "status": "On Track", "gap_analysis": "演示数据"}],
                portfolio_attribution=attribution,
                risk_budget_audit={
                    "realized_volatility": 0.08,
                    "max_drawdown_ytd": 0.06,
                    "budget_limit": 0.15,
                    "conclusion": "风险消耗在预算内",
                },
                next_steps="维持当前配置纪律，按季度复核目标进度与风险预算；本报告为演示样例。",
                compliance_note=COMPANION_COMPLIANCE_NOTE,
            )
            report_type = "Quarterly_Review_Report"
        else:
            description = trigger.get("event_description") or "市场异动"
            analog = historical_analog_impl(description)
            precedent = "；".join(
                f"{a['period']} {a['event']}：{a['summary']} 后续：{a['aftermath']}"
                for a in analog.get("analogs") or []
            ) or "暂无历史相似情景数据"
            report = MarketVolatilityReport(
                trigger_event=description,
                interpretation={
                    "what_happened": f"发生事件：{description}（演示样例，非实时行情解读）",
                    "historical_precedent": precedent,
                    "impact_on_portfolio": "按当前配置结构估算，组合短期波动在客户回撤预算内；请结合持仓快照评估。",
                },
                advice="若在风险预算内，建议坚持原有配置纪律、避免恐慌交易；若接近预算红线，请顾问复核是否需要防御调整。市场有风险，独立判断。",
                compliance_note=COMPANION_COMPLIANCE_NOTE,
            )
            report_type = "Market_Volatility_Interpretation"

        envelope = CompanionReportEnvelope(report_type=report_type, report=report.model_dump())
        return {"messages": [], "structured_response": envelope}
