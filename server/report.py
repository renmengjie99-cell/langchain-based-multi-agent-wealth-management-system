"""Standalone printable HTML report export (browser can print/save as PDF)."""

from __future__ import annotations

import html
import json
from datetime import datetime

E = lambda value: html.escape("" if value is None else str(value))  # noqa: E731


def _pct(value, digits=2):
    if value is None:
        return "—"
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return E(value)


def _money(value):
    if value is None:
        return "—"
    try:
        return f"{float(value):,.2f} 元"
    except (TypeError, ValueError):
        return E(value)


def _kv_table(pairs: list[tuple[str, object]]) -> str:
    rows = ""
    for key, value in pairs:
        if value is None or value == "":
            continue
        rows += f"<tr><th>{E(key)}</th><td>{E(value)}</td></tr>"
    return f"<table class='kv'>{rows}</table>" if rows else ""


def _list(items) -> str:
    items = [i for i in (items or []) if i]
    if not items:
        return ""
    return "<ul>" + "".join(f"<li>{E(i)}</li>" for i in items) + "</ul>"


def _section_profile(data: dict) -> str:
    basic = data.get("basic_profile") or {}
    risk = data.get("risk_profile") or {}
    constraint = data.get("constraint_profile") or {}
    goal_rows = "".join(
        f"<tr><td>{E(g.get('goal_name'))}</td><td>{E(g.get('target_amount'))}</td>"
        f"<td>{E(g.get('time_horizon'))}</td><td>{E(g.get('priority'))}</td></tr>"
        for g in (data.get("goal_profile") or [])
    )
    return f"""
    <section><h2>一、客户画像</h2>
    <div class="cols">
      <div><h3>基本信息</h3>{_kv_table([
        ("年龄", basic.get("age")), ("家庭结构", basic.get("family_structure")),
        ("总资产", _money(basic.get("total_assets")) if basic.get("total_assets") is not None else None),
        ("总负债", _money(basic.get("total_liabilities")) if basic.get("total_liabilities") is not None else None),
        ("现金流稳定性", basic.get("cash_flow_stability")),
      ])}</div>
      <div><h3>风险画像</h3>{_kv_table([
        ("风险评分", f"{risk.get('risk_tolerance_score', '—')} / 10"),
        ("最大回撤容忍", _pct(risk.get("max_drawdown_tolerance"))),
        ("投资经验", risk.get("investment_experience")),
        ("行为偏差", risk.get("behavioral_bias")),
      ])}</div>
    </div>
    {_kv_table([
        ("禁止投资品类", "、".join(constraint.get("prohibited_investments") or []) or "无"),
        ("币种需求", "、".join(constraint.get("currency_needs") or [])),
        ("流动性需求", constraint.get("liquidity_needs")),
        ("ESG 偏好", constraint.get("esg_preference")),
    ])}
    <h3>目标画像</h3>
    <table><thead><tr><th>目标</th><th>目标金额</th><th>期限（年）</th><th>优先级</th></tr></thead>
    <tbody>{goal_rows}</tbody></table>
    <p class="note">{E(data.get("compliance_note", ""))}</p></section>"""


def _section_goals(data: dict) -> str:
    cards = ""
    for goal in data.get("quantified_goals") or []:
        t = goal.get("target_profile") or {}
        p = goal.get("implementation_path") or {}
        r = goal.get("risk_budget") or {}
        assumptions = "".join(
            f"<tr><th>{E(k)}</th><td>{E(v)}</td></tr>" for k, v in (goal.get("assumptions") or {}).items()
        )
        warnings = _list(goal.get("warnings"))
        cards += f"""
        <div class="card">
          <h3>[{E(goal.get('goal_id'))}] {E(goal.get('wish'))}</h3>
          <table class="metrics"><tr>
            <td><span>目标金额 FV</span><b>{_money(t.get('target_amount_fv'))}</b></td>
            <td><span>现有资金 PV</span><b>{_money(t.get('current_amount_pv'))}</b></td>
            <td><span>期限</span><b>{E(t.get('time_horizon_years'))} 年</b></td>
            <td><span>年投入</span><b>{_money(t.get('annual_savings_pmt'))}</b></td>
          </tr><tr>
            <td><span>所需年化收益率</span><b>{E(p.get('required_annual_return_pct'))}%</b></td>
            <td><span>风险预算上限</span><b>{_pct(r.get('risk_return_ceiling'))}</b></td>
            <td><span>最大回撤容忍</span><b>{_pct(r.get('max_drawdown_tolerance'))}</b></td>
            <td><span>风险预算判断</span><b>{'✓ 在预算内' if r.get('within_risk_budget') else '✗ 超出预算'}</b></td>
          </tr></table>
          <p><b>路径判断：</b>{E(p.get('savings_gap_or_surplus'))}</p>
          <p><b>替代方案：</b>{E(p.get('alternative_scenario'))}</p>
          {('<div class="warning"><b>警告：</b>' + warnings + '</div>') if warnings else ''}
          <h4>关键假设</h4><table class="kv">{assumptions}</table>
        </div>"""
    sensitivity = f"<p class='pre'>{E(data.get('sensitivity_analysis'))}</p>" if data.get("sensitivity_analysis") else ""
    return f"""
    <section><h2>二、目标量化</h2>{cards}{sensitivity}
    <p class="note">{E(data.get('compliance_note', ''))}</p></section>"""


def _section_allocation(data: dict) -> str:
    cockpit_rows = ""
    for c in data.get("global_cockpit_allocation") or []:
        split = c.get("internal_core_satellite_split") or {}
        assets = "<br>".join(
            f"{E(a.get('asset_class') or a.get('class'))}（{_pct(a.get('percentage_within_cockpit'))}）— {E(a.get('role_in_portfolio'))}"
            for a in (c.get("asset_classes") or [])
        )
        cockpit_rows += (
            f"<tr><td><b>{E(c.get('cockpit_name'))}</b><br><small>{E(c.get('purpose'))}</small></td>"
            f"<td>{_pct(c.get('allocation_percentage_of_total_portfolio'))}</td>"
            f"<td>核心 {_pct(split.get('core'))} / 卫星 {_pct(split.get('satellite'))}</td>"
            f"<td>{E('、'.join(c.get('mapped_goals') or []))}</td><td>{assets}</td></tr>"
        )
    summary = data.get("portfolio_summary") or {}
    sim = summary.get("simulated_characteristics") or {}
    cc = summary.get("constraint_compliance") or {}
    return f"""
    <section><h2>三、配置方案</h2>
    <table><thead><tr><th>舱位</th><th>占总组合</th><th>核心-卫星</th><th>关联目标</th><th>资产类别</th></tr></thead>
    <tbody>{cockpit_rows}</tbody></table>
    <h3>组合特征与约束校验</h3>
    {_kv_table([
        ("组合合计校验", _pct(summary.get("total_allocation_check"))),
        ("预期收益区间（概率性推断）", sim.get("expected_annual_return_range")),
        ("估算最大回撤", sim.get("estimated_max_drawdown")),
        ("流动性储备（月）", sim.get("liquidity_reserve_months")),
        ("压力测试", summary.get("stress_test_summary")),
        ("风险预算满足", "是" if cc.get("risk_budget_met") else "否"),
        ("流动性需求满足", "是" if cc.get("liquidity_needs_met") else "否"),
    ])}
    <h3>配置逻辑推演</h3><p class="pre">{E(data.get('logic_deduction_summary'))}</p>
    <p class="note">{E(data.get('compliance_note', ''))}</p></section>"""


def _section_screening(data: dict) -> str:
    blocks = ""
    for item in data.get("screened_portfolio") or []:
        rows = ""
        for s in item.get("shortlist") or []:
            k = s.get("key_metrics") or {}
            cp = s.get("contract_key_points") or {}
            rows += (
                f"<tr><td>{'★ ' if s.get('is_primary') else ''}{E(s.get('rank'))}</td>"
                f"<td>{E(s.get('fund_code'))}</td><td>{E(s.get('fund_name'))}<br><small>{E(s.get('fund_type'))}</small></td>"
                f"<td>{_pct(k.get('annual_return_3y'))}</td><td>{_pct(k.get('max_drawdown_3y'))}</td>"
                f"<td>{E(k.get('sharpe_ratio'))}</td><td>{_pct(k.get('management_fee'))}</td>"
                f"<td><small><b>投什么：</b>{E(cp.get('investment_scope'))}<br>"
                f"<b>花多少钱：</b>{E(cp.get('fee_structure'))}<br>"
                f"<b>主要风险：</b>{E(cp.get('risk_clause'))}<br>"
                f"<b>选择逻辑：</b>{E(s.get('selection_logic'))}</small></td></tr>"
            )
        blocks += f"""
        <div class="card"><h3>{E(item.get('cockpit_name'))} · {E(item.get('asset_class'))}
        {('· 目标权重 ' + _pct(item.get('target_weight'))) if item.get('target_weight') is not None else ''}</h3>
        <p><small>{E(item.get('role_in_portfolio'))}</small></p>
        <table><thead><tr><th>排名</th><th>代码</th><th>名称</th><th>近3年收益</th><th>最大回撤</th><th>夏普</th><th>管理费</th><th>合同要点与选择逻辑</th></tr></thead>
        <tbody>{rows}</tbody></table></div>"""
    excluded = data.get("excluded_log") or []
    excluded_html = ""
    if excluded:
        excluded_html = "<h3>被剔除产品</h3><table><thead><tr><th>代码</th><th>剔除原因</th></tr></thead><tbody>" + "".join(
            f"<tr><td>{E(e.get('fund_code'))}</td><td>{E(e.get('reason'))}</td></tr>" for e in excluded
        ) + "</tbody></table>"
    return f"""
    <section><h2>四、产品短名单</h2>{blocks}{excluded_html}
    <p class="note">{E(data.get('compliance_note', ''))}</p></section>"""


def _section_companion(data: dict) -> str:
    rtype = data.get("report_type", "")
    title = {
        "Market_Volatility_Interpretation": "市场异动解读",
        "Discipline_Reminder": "纪律提醒（再平衡清单）",
        "Quarterly_Review_Report": "定期复盘报告",
    }.get(rtype, "动态陪伴报告")
    body = ""
    if rtype == "Market_Volatility_Interpretation":
        interp = data.get("interpretation") or {}
        body = _kv_table([
            ("触发事件", data.get("trigger_event")),
            ("发生了什么", interp.get("what_happened")),
            ("历史对标", interp.get("historical_precedent")),
            ("对组合的影响", interp.get("impact_on_portfolio")),
            ("应对建议", data.get("advice")),
        ])
    elif rtype == "Discipline_Reminder":
        details = data.get("details") or {}
        body = _kv_table([
            ("触发规则", data.get("trigger_rule")),
            ("涉及资产", details.get("asset_class")),
            ("目标权重", _pct(details.get("target_weight"))),
            ("当前权重", _pct(details.get("current_weight"))),
            ("偏离度", _pct(details.get("deviation"))),
        ]) + "<h3>待确认操作清单</h3>" + _list(data.get("action_list")) + f"<p>{E(data.get('confirmation_needed', ''))}</p>"
    elif rtype == "Quarterly_Review_Report":
        progress_rows = "".join(
            f"<tr><td>{E(g.get('goal'))}</td><td>{E(g.get('current_progress'))}</td>"
            f"<td>{E(g.get('status'))}</td><td>{E(g.get('gap_analysis'))}</td></tr>"
            for g in (data.get("goal_progress_check") or [])
        )
        attr = data.get("portfolio_attribution") or {}
        audit = data.get("risk_budget_audit") or {}
        body = (
            "<h3>目标进度体检</h3><table><thead><tr><th>目标</th><th>当前进度</th><th>状态</th><th>缺口分析</th></tr></thead>"
            f"<tbody>{progress_rows}</tbody></table>"
            + _kv_table([(k, _pct(v) if isinstance(v, (int, float)) else v) for k, v in attr.items()])
            + _kv_table([(k, _pct(v) if isinstance(v, (int, float)) and k != "budget_limit" else v) for k, v in audit.items()])
            + f"<p><b>下期建议：</b>{E(data.get('next_steps'))}</p>"
        )
    return f'<section><h2>五、动态陪伴 · {E(title)}</h2>{body}<p class="note">{E(data.get("compliance_note", ""))}</p></section>'


def render_report_html(session: dict, artifacts: dict[str, dict]) -> str:
    """Build a standalone printable HTML report from latest session artifacts."""
    client = E(session.get("client_name", "客户"))
    sid = E(session.get("id", ""))
    generated = E(datetime.now().astimezone().isoformat(timespec="seconds"))
    parts = ""
    if artifacts.get("profile"):
        parts += _section_profile(artifacts["profile"]["data"])
    if artifacts.get("goal_quantification"):
        parts += _section_goals(artifacts["goal_quantification"]["data"])
    if artifacts.get("allocation"):
        parts += _section_allocation(artifacts["allocation"]["data"])
    if artifacts.get("screening"):
        parts += _section_screening(artifacts["screening"]["data"])
    if artifacts.get("companion_report"):
        parts += _section_companion(artifacts["companion_report"]["data"])
    if not parts:
        parts = "<section><p>该会话暂无已生成的规划产物。</p></section>"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>财富规划报告 · {client}</title>
<style>
  body {{ font-family: "Microsoft YaHei","PingFang SC","Segoe UI",sans-serif; color:#0f172a; margin: 0; background:#f1f5f9; }}
  .page {{ max-width: 960px; margin: 24px auto; background:#fff; padding: 32px 40px; box-shadow: 0 2px 16px rgba(15,23,42,.08); }}
  h1 {{ font-size: 24px; margin: 0 0 4px; }} h2 {{ font-size: 18px; border-left: 4px solid #2563eb; padding-left: 8px; margin-top: 28px; }}
  h3 {{ font-size: 14px; margin: 14px 0 6px; }} h4 {{ font-size: 13px; margin: 10px 0 4px; color:#475569; }}
  .meta {{ color:#64748b; font-size: 12px; margin-bottom: 8px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin: 6px 0 10px; }}
  th, td {{ border: 1px solid #e2e8f0; padding: 5px 7px; text-align: left; vertical-align: top; }}
  thead th, table.kv th {{ background: #f8fafc; font-weight: 600; }}
  table.kv th {{ width: 26%; color:#475569; }}
  table.metrics td {{ width: 25%; }} table.metrics span {{ display:block; font-size: 11px; color:#64748b; }} table.metrics b {{ font-size: 15px; }}
  .cols {{ display: flex; gap: 16px; }} .cols > div {{ flex: 1; }}
  .card {{ border: 1px solid #e2e8f0; border-radius: 8px; padding: 10px 12px; margin: 10px 0; }}
  .warning {{ background:#fef3c7; border:1px solid #fde68a; border-radius:6px; padding:6px 8px; margin:6px 0; font-size:12px; }}
  .note {{ color:#64748b; font-size: 11px; border-top: 1px solid #e2e8f0; padding-top: 6px; margin-top: 8px; }}
  .pre {{ white-space: pre-line; font-size: 12px; }}
  footer {{ margin-top: 28px; padding-top: 10px; border-top: 2px solid #0f172a; font-size: 11px; color:#475569; }}
  @media print {{ body {{ background:#fff; }} .page {{ box-shadow:none; margin:0; padding: 12mm; max-width:none; }} .no-print {{ display:none; }} }}
</style></head>
<body><div class="page">
  <div class="no-print" style="text-align:right;margin-bottom:8px;"><button onclick="window.print()">打印 / 保存为 PDF</button></div>
  <h1>财富规划报告</h1>
  <div class="meta">客户：{client} · 会话：{sid} · 生成时间：{generated}</div>
  {parts}
  <footer>本报告由 AI 辅助生成，其中测算与筛选基于明示假设与历史演示数据，仅为数学推演与信息整理，不构成任何收益承诺或担保；投资有风险，决策需谨慎，并须由持牌顾问复核。</footer>
</div></body></html>"""
