"""Product-screening producer node (wealth-product-screening)."""

from __future__ import annotations

import json
from typing import Any

from langchain.agents import create_agent

from ..callbacks import AuditCallbackHandler
from ..config import Settings, get_settings
from ..contracts import (
    ContractKeyPoints,
    ExcludedItem,
    KeyMetrics,
    ScreenedAssetClass,
    ScreenedPortfolio,
    ShortlistItem,
)
from ..db import Store
from ..llm import make_llm
from ..skill import load_skill
from ..state import AdvisoryState
from ..tools.compliance_tools import compliance_check
from ..tools.screening_tools import (
    contract_key_points,
    contract_key_points_impl,
    contract_rag,
    hard_filter,
    hard_filter_impl,
    product_query,
    product_query_impl,
    rank_products,
    rank_products_impl,
)

SKILL_ID = "product-screening"


def build_preselected_by_role(
    allocation: dict, tolerance: float, prohibited: list[str]
) -> dict:
    """Deterministically pre-screen top candidates per role for the LLM to choose from."""
    roles: list[str] = []
    for cockpit in (allocation or {}).get("global_cockpit_allocation") or []:
        cname = cockpit.get("cockpit_name", "")
        for ac in cockpit.get("asset_classes") or []:
            role = _role_for(cname, ac.get("role_in_portfolio") or "")
            if role not in roles:
                roles.append(role)
    all_products = product_query_impl(limit=500)["candidates"]
    by_code = {p["fund_code"]: p for p in all_products}
    pools: dict[str, list[dict]] = {}
    for role in roles:
        filt = hard_filter_impl(
            all_products, role=role, max_drawdown_limit=float(tolerance), prohibited=prohibited
        )
        ranked = rank_products_impl(filt["passed"], role)["ranked"]
        if not ranked:
            filt = hard_filter_impl(
                all_products, role="", max_drawdown_limit=float(tolerance), prohibited=prohibited
            )
            ranked = rank_products_impl(filt["passed"], role)["ranked"]
        entries: list[dict] = []
        for item in ranked[:2]:
            product = by_code.get(item["fund_code"], {})
            points = contract_key_points_impl(item["fund_code"])
            entries.append(
                {
                    "fund_code": item["fund_code"],
                    "fund_name": item["fund_name"],
                    "fund_type": str(product.get("fund_type", "")),
                    "score": item["score"],
                    "annual_return_3y": product.get("annual_return_3y"),
                    "max_drawdown_3y": product.get("max_drawdown_3y"),
                    "sharpe_ratio": product.get("sharpe_ratio"),
                    "management_fee": product.get("management_fee"),
                    "is_primary_recommendation": len(entries) == 0,
                    "contract_key_points": {
                        "investment_scope": points.get("investment_scope", ""),
                        "fee_structure": points.get("fee_structure", ""),
                        "risk_clause": points.get("risk_clause", ""),
                    },
                }
            )
        pools[role] = entries
    return pools


def build_screening_prompt(
    allocation: dict,
    profile: dict | None,
    review_comment: str | None = None,
    validation_errors: list[str] | None = None,
) -> str:
    profile = profile or {}
    risk = profile.get("risk_profile") or {}
    constraint = profile.get("constraint_profile") or {}
    constraints = {
        "max_drawdown_tolerance": risk.get("max_drawdown_tolerance", 0.15),
        "prohibited_investments": constraint.get("prohibited_investments", []),
        "liquidity_needs": constraint.get("liquidity_needs", "unknown"),
        "currency_needs": constraint.get("currency_needs", []),
    }
    tolerance = float(constraints.get("max_drawdown_tolerance") or 0.15)
    prohibited = list(constraints.get("prohibited_investments") or [])
    preselected = build_preselected_by_role(allocation or {}, tolerance, prohibited)
    payload: dict[str, Any] = {
        "allocation": allocation or {},
        "constraints": constraints,
        "preselected_by_role": preselected,
    }
    if review_comment:
        payload["review_comment"] = review_comment
    if validation_errors:
        payload["validation_errors"] = validation_errors
    return json.dumps(payload, ensure_ascii=False, indent=2)


def default_screening_agent(settings: Settings | None = None):
    s = settings or get_settings()
    model = make_llm(s)
    _, body = load_skill(SKILL_ID)
    return create_agent(
        model=model,
        tools=[
            product_query,
            hard_filter,
            rank_products,
            contract_rag,
            contract_key_points,
            compliance_check,
        ],
        system_prompt=body,
        response_format=ScreenedPortfolio,
        name="screening_agent",
    )


def _role_for(cockpit_name: str, role_text: str) -> str:
    if cockpit_name == "安全舱":
        return "流动性"
    if cockpit_name == "传承舱":
        return "传承"
    if cockpit_name == "全球舱":
        return "全球"
    return "弹性" if ("卫星" in role_text or "弹性" in role_text) else "稳健"


def _build_shortlist(
    cockpit_name: str,
    cockpit_ratio: float,
    asset_class: str,
    role_text: str,
    within: float,
    tolerance: float,
    prohibited: list[str],
    all_products: list[dict],
):
    role = _role_for(cockpit_name, role_text)
    filt = hard_filter_impl(
        all_products, role=role, max_drawdown_limit=float(tolerance), prohibited=prohibited
    )
    ranked = rank_products_impl(filt["passed"], role)["ranked"]
    if not ranked:
        filt = hard_filter_impl(
            all_products, role="", max_drawdown_limit=float(tolerance), prohibited=prohibited
        )
        ranked = rank_products_impl(filt["passed"], role)["ranked"]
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
                selection_logic=_neutral_selection_logic(role, product),
                is_primary=(index == 0),
            )
        )
    return shortlist, filt["excluded"], role


def _neutral_selection_logic(role: str, product: dict) -> str:
    """Factual, neutral selection rationale (no promises / no expected-return wording)."""
    sharpe = product.get("sharpe_ratio")
    mdd = product.get("max_drawdown_3y")
    fee = product.get("management_fee")
    return (
        f"符合「{role}」角色的确定性筛选条件。历史指标（非未来收益预测）："
        f"夏普比率 {sharpe}、近3年最大回撤 {float(mdd or 0):.1%}、管理费 {float(fee or 0):.2%}。"
        "历史表现不代表未来。"
    )


def _product_forbidden(product: dict, prohibited: list[str]) -> bool:
    haystack = " ".join(
        [
            str(product.get("fund_name", "")),
            str(product.get("fund_type", "")),
            " ".join(str(t) for t in (product.get("style_tags") or [])),
            " ".join(str(t) for t in (product.get("prohibited_tags") or [])),
        ]
    )
    return any(item and item in haystack for item in prohibited)


def enrich_screened_portfolio(
    portfolio: ScreenedPortfolio,
    allocation: dict,
    tolerance: float,
    prohibited: list[str],
) -> ScreenedPortfolio:
    """Deterministically fill/repair shortlists from the product DB.

    The LLM decides the narrative; this guard guarantees that every asset class
    has a valid shortlist (known fund codes, drawdown within tolerance).
    """
    all_products = product_query_impl(limit=500)["candidates"]
    known = {p["fund_code"] for p in all_products}
    by_code = {p["fund_code"]: p for p in all_products}
    existing = {
        (item.cockpit_name, item.asset_class): item
        for item in portfolio.screened_portfolio
    }
    excluded_acc: dict[str, list[str]] = {}
    for e in portfolio.excluded_log:
        excluded_acc.setdefault(e.fund_code, []).append(e.reason)

    result_list: list[ScreenedAssetClass] = []
    for cockpit in (allocation or {}).get("global_cockpit_allocation") or []:
        cname = cockpit.get("cockpit_name", "")
        cratio = float(cockpit.get("allocation_percentage_of_total_portfolio") or 0.0)
        for ac in cockpit.get("asset_classes") or []:
            class_name = ac.get("asset_class") or ac.get("class") or ""
            role_text = ac.get("role_in_portfolio") or ""
            within = float(ac.get("percentage_within_cockpit") or 0.0)
            item = existing.get((cname, class_name))

            def _entry_valid(entry: ShortlistItem) -> bool:
                product = by_code.get(entry.fund_code)
                if product is None:
                    return False
                if _product_forbidden(product, prohibited):
                    return False
                actual_mdd = float(product.get("max_drawdown_3y") or 0.0)
                return actual_mdd <= float(tolerance) + 1e-9

            good = (
                item is not None
                and bool(item.shortlist)
                and len(item.shortlist) <= 3
                and all(_entry_valid(s) for s in item.shortlist)
            )
            # Always record deterministic exclusions for this role (for the excluded_log).
            role_key = _role_for(cname, role_text)
            excl = hard_filter_impl(
                all_products, role=role_key, max_drawdown_limit=float(tolerance), prohibited=prohibited
            )["excluded"]
            for e in excl:
                excluded_acc.setdefault(e["fund_code"], []).append(e["reason"])
            if good:
                # Sanitise every field from the product DB so the model cannot fabricate metrics,
                # contract clauses or promotional wording.
                clean_entries: list[ShortlistItem] = []
                for index, entry in enumerate(item.shortlist):
                    product = by_code[entry.fund_code]
                    points = contract_key_points_impl(entry.fund_code)
                    clean_entries.append(
                        ShortlistItem(
                            rank=index + 1,
                            fund_code=entry.fund_code,
                            fund_name=str(product.get("fund_name", entry.fund_name)),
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
                            selection_logic=_neutral_selection_logic(role_key, product),
                            is_primary=(index == 0),
                        )
                    )
                result_list.append(
                    ScreenedAssetClass(
                        cockpit_name=cname,
                        asset_class=class_name,
                        role_in_portfolio=role_text or role_key,
                        target_weight=round(cratio * within, 4),
                        shortlist=clean_entries,
                    )
                )
                continue
            shortlist, excluded, role = _build_shortlist(
                cname, cratio, class_name, role_text, within, tolerance, prohibited, all_products
            )
            for e in excluded:
                excluded_acc.setdefault(e["fund_code"], []).append(e["reason"])
            if shortlist:
                result_list.append(
                    ScreenedAssetClass(
                        cockpit_name=cname,
                        asset_class=class_name,
                        role_in_portfolio=role_text or role,
                        target_weight=round(cratio * within, 4),
                        shortlist=shortlist,
                    )
                )
    excluded_log = [
        ExcludedItem(fund_code=code, reason="；".join(dict.fromkeys(reasons)))
        for code, reasons in excluded_acc.items()
    ][:20]
    return ScreenedPortfolio(
        solution_version=portfolio.solution_version,
        screened_portfolio=result_list,
        excluded_log=excluded_log,
        compliance_note=portfolio.compliance_note,
    )


def validate_screened_portfolio(
    portfolio: ScreenedPortfolio, max_drawdown_tolerance: float | None
) -> list[str]:
    issues: list[str] = []
    if not portfolio.screened_portfolio:
        return ["screened_portfolio 不能为空"]
    known_codes = {p.get("fund_code") for p in product_query_impl(limit=500)["candidates"]}
    for item in portfolio.screened_portfolio:
        if not item.shortlist:
            issues.append(f"{item.cockpit_name}/{item.asset_class} 没有入选产品")
            continue
        if len(item.shortlist) > 3:
            issues.append(f"{item.cockpit_name}/{item.asset_class} 短名单超过 3 只")
        for entry in item.shortlist:
            if known_codes and entry.fund_code not in known_codes:
                issues.append(f"基金代码 {entry.fund_code} 不在产品库中，不得编造产品")
            mdd = entry.key_metrics.max_drawdown_3y
            if (
                mdd is not None
                and max_drawdown_tolerance is not None
                and mdd > max_drawdown_tolerance + 1e-9
            ):
                issues.append(
                    f"{entry.fund_code} 近3年最大回撤 {mdd:.2%} 超过客户容忍度 "
                    f"{max_drawdown_tolerance:.2%}"
                )
    return issues


def make_screening_node(store: Store, agent, model_name: str | None = None):
    def node(state: AdvisoryState) -> dict:
        session_id = state["session_id"]
        trace_id = state.get("thread_id") or session_id
        profile = state.get("profile") or {}
        risk = profile.get("risk_profile") or {}
        tolerance = risk.get("max_drawdown_tolerance")
        if tolerance is None:
            goal_input = state.get("goal_input") or {}
            tolerance = (goal_input.get("customer_risk_profile") or {}).get(
                "max_drawdown_tolerance", 0.15
            )
        issues: list[str] = []
        portfolio: ScreenedPortfolio | None = None
        fallback_used = False
        constraint = profile.get("constraint_profile") or {}
        prohibited = list(constraint.get("prohibited_investments") or [])
        prompt = build_screening_prompt(
            state.get("allocation") or {},
            profile,
            state.get("review_comment"),
            None,
        )
        for attempt in range(2):
            prompt = build_screening_prompt(
                state.get("allocation") or {},
                profile,
                state.get("review_comment"),
                issues or None,
            )
            handler = AuditCallbackHandler(
                store, session_id, agent="screening", trace_id=trace_id
            )
            try:
                result = agent.invoke(
                    {"messages": [{"role": "user", "content": prompt}]},
                    config={"callbacks": [handler]},
                )
            except Exception as exc:  # noqa: BLE001
                if attempt == 0:
                    issues = [
                        "上一轮模型工具调用格式异常，请重新按步骤调用工具（参数保持精简）并提交："
                        f"{type(exc).__name__}: {str(exc)[:180]}"
                    ]
                    continue
                issues = [f"模型调用异常：{type(exc).__name__}: {str(exc)[:180]}"]
                break
            raw = result.get("structured_response")
            if raw is None:
                if attempt == 0:
                    issues = [
                        "上一轮没有调用 ScreenedPortfolio 结构化输出工具。请按输入中的 preselected_by_role "
                        "为每个资产类别选取 1–2 只产品后，务必调用 ScreenedPortfolio 工具提交完整短名单。"
                    ]
                    continue
                issues = ["两轮均未返回结构化结果（structured_response 为空）"]
                break
            portfolio = raw if isinstance(raw, ScreenedPortfolio) else ScreenedPortfolio.model_validate(raw)
            portfolio = enrich_screened_portfolio(
                portfolio, state.get("allocation") or {}, float(tolerance), prohibited
            )
            issues = validate_screened_portfolio(portfolio, tolerance)
            if not issues:
                break
        if issues or portfolio is None:
            # Deterministic fallback so a flaky LLM turn cannot break the pipeline.
            from ..mock_agents import StubScreeningAgent

            fallback = StubScreeningAgent().invoke(
                {"messages": [{"role": "user", "content": prompt}]}
            )
            portfolio = fallback["structured_response"]
            portfolio = enrich_screened_portfolio(
                portfolio, state.get("allocation") or {}, float(tolerance), prohibited
            )
            remaining = validate_screened_portfolio(portfolio, tolerance)
            if remaining:
                raise RuntimeError("ScreenedPortfolio 校验失败: " + "; ".join(remaining))
            fallback_used = True
            store.log(
                session_id,
                trace_id,
                "agent_fallback",
                {"agent": "screening", "reason": "; ".join(issues or ["validation failed"])[:500]},
                agent="screening",
                parent_trace_id=trace_id,
            )

        data = portfolio.model_dump()
        saved_model = f"{model_name}+stub-fallback" if fallback_used and model_name else model_name
        version = store.save_artifact(
            session_id,
            "screening",
            data,
            status="draft",
            skill_id="wealth-product-screening",
            skill_version="1.0.0",
            model=saved_model,
            trace_id=trace_id,
        )
        store.log(
            session_id,
            trace_id,
            "artifact_saved",
            {"agent": "screening", "name": "screening", "version": version},
            agent="screening",
            parent_trace_id=trace_id,
        )
        return {
            "screening": data,
            "last_producer": "screening",
            "review_comment": None,
            "review_decision": None,
        }

    return node
