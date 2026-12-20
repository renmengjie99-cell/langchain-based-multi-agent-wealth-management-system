/* LangChain 多智能体财富管理系统 · 前端（原生 JS，无构建步骤） */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const clear = (node) => { while (node && node.firstChild) node.removeChild(node.firstChild); };
  const BUSY_STATES = ["running", "waiting_approval", "waiting_user"];

  const STEPS_BY_WORKFLOW = {
    quick_goal: ["intake", "confirm_gate", "goals", "compliance_check", "review_gate", "finalize"],
    full_advisory: ["intake", "confirm_gate", "profile", "goals", "allocation", "screening", "compliance_check", "review_gate", "finalize"],
  };
  const STEP_TITLES = {
    intake: "需求提取",
    confirm_gate: "参数确认",
    profile: "客户画像",
    goals: "目标量化",
    allocation: "配置方案",
    screening: "产品筛选",
    compliance_check: "合规检查",
    review_gate: "人工复核",
    finalize: "汇总归档",
  };
  const NODE_TO_STEP = { profile_ask: "profile", profile_wait: "profile" };
  const ARTIFACT_FOR_PRODUCER = {
    goals: "goal_quantification",
    profile: "profile",
    allocation: "allocation",
    screening: "screening",
  };
  const ARTIFACT_ORDER = ["profile", "goal_quantification", "allocation", "screening", "companion_report"];
  const STATUS_LABELS = {
    idle: "未开始",
    running: "运行中",
    waiting_approval: "待确认/审批",
    waiting_user: "待回答",
    completed: "已完成",
    failed: "失败",
  };
  const GATE_LABELS = {
    param_confirm: "参数确认",
    profile_review: "客户画像复核",
    rigid_goal_review: "刚性目标复核",
    allocation_review: "配置方案复核",
    screening_review: "产品短名单复核",
    escalation: "人工处理",
    rebalance_confirm: "再平衡确认",
  };
  const ASSUMPTION_LABELS = {
    inflation_rate: "通胀率假设",
    compounding: "复利方式",
    contribution_timing: "投入时点",
    currency: "币种",
    low_return_scenario: "低收益情景",
    risk_return_ceiling: "风险收益参考上限",
    risk_ceiling_note: "上限说明",
    exchange_rate_assumption: "汇率假设",
    tax_assumption: "税务假设",
  };
  const COST_TYPE_OPTIONS = [
    ["education", "教育（默认通胀 5%）"],
    ["medical", "医疗养老（6%）"],
    ["living", "生活消费（2.5%）"],
    ["other", "其他（3%）"],
  ];

  const state = {
    sid: null,
    es: null,
    status: "idle",
    charts: [],
    stepStatus: {},
    workflowType: "quick_goal",
    artifactsData: {},
    artifactMeta: {},
    lastSeq: 0,
    streamBubble: null,
    authRequired: false,
    user: null,
  };

  function isAdvisorView() {
    if (!state.authRequired) return true;
    return !!(state.user && state.user.role === "advisor");
  }

  // ── DOM helpers ──
  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = String(value);
      else if (key === "dataset") Object.assign(node.dataset, value);
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), value);
      } else {
        node.setAttribute(key, value === true ? "" : String(value));
      }
    }
    const list = Array.isArray(children) ? children : [children];
    for (const child of list) {
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(
        typeof child === "string" || typeof child === "number"
          ? document.createTextNode(String(child))
          : child
      );
    }
    return node;
  }

  // ── formatters ──
  function fmtMoney(value) {
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    return `${value.toLocaleString("zh-CN", { maximumFractionDigits: 2 })} 元`;
  }
  function fmtPctFromDecimal(value) {
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    return `${(value * 100).toFixed(2)}%`;
  }
  function fmtPctNumber(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return `${Number(value).toFixed(2)}%`;
  }
  function fmtRatio(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return `${(Number(value) * 100).toFixed(2)}%`;
  }

  // ── chat ──
  function addChat(role, text) {
    const log = $("chatLog");
    const empty = $("chatEmpty");
    if (empty) empty.remove();
    const bubble = el("div", { class: `msg msg-${role}`, text });
    log.appendChild(bubble);
    log.scrollTop = log.scrollHeight;
    return bubble;
  }
  function addAssistant(text) {
    state.streamBubble = null;
    return addChat("assistant", text);
  }
  function appendToken(text) {
    const log = $("chatLog");
    const empty = $("chatEmpty");
    if (empty) empty.remove();
    if (!state.streamBubble) state.streamBubble = addChat("assistant", "");
    state.streamBubble.textContent += text;
    log.scrollTop = log.scrollHeight;
  }
  function resetStreamBubble() { state.streamBubble = null; }
  function clearChat() {
    const log = $("chatLog");
    clear(log);
    log.appendChild(
      el("div", {
        class: "chat-empty",
        id: "chatEmpty",
        text: "例如：女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%。",
      })
    );
    state.streamBubble = null;
  }

  // ── status / badge / stepper ──
  function setStatus(status) {
    state.status = status || "idle";
    const badge = $("statusBadge");
    badge.textContent = STATUS_LABELS[state.status] || state.status;
    badge.className = `status-pill status-${state.status}`;
    const busy = BUSY_STATES.includes(state.status);
    const submit = $("submitBtn");
    submit.disabled = busy;
    submit.textContent = busy ? "分析中…" : "开始分析";
    const send = $("chatSend");
    if (send) send.disabled = busy;
    const wf = $("workflowSelect");
    if (wf) wf.disabled = busy;
    for (const id of ["companionEventBtn", "companionDriftBtn", "companionReviewBtn"]) {
      const btn = $(id);
      if (btn) btn.disabled = busy;
    }
  }

  function setModelBadge(model, version) {
    const text = `模型：${model || "—"}${version ? ` · Skill v${version}` : ""}`;
    $("modelBadge").textContent = text;
  }

  function initStepper() {
    const ol = $("stepper");
    clear(ol);
    state.stepStatus = {};
    const steps = STEPS_BY_WORKFLOW[state.workflowType] || STEPS_BY_WORKFLOW.quick_goal;
    ol.className = `stepper stepper-${steps.length > 6 ? "full" : "quick"}`;
    for (const step of steps) {
      state.stepStatus[step] = "pending";
      ol.appendChild(
        el("li", { class: "step", id: `step-${step}`, dataset: { node: step } }, [
          el("span", { class: "step-dot" }),
          el("span", { class: "step-label", text: STEP_TITLES[step] || step }),
        ])
      );
    }
  }

  function setStep(node, status) {
    const step = NODE_TO_STEP[node] || node;
    if (!(step in state.stepStatus)) return;
    state.stepStatus[step] = status;
    const li = document.getElementById(`step-${step}`);
    if (li) li.className = `step step-${status}`;
  }

  function finalizeSteps() {
    for (const step of Object.keys(state.stepStatus)) {
      if (state.stepStatus[step] === "pending") setStep(step, "skipped");
      else if (state.stepStatus[step] === "running") setStep(step, "done");
    }
  }

  // ── timeline ──
  function addTimeline(kind, text, detail) {
    const list = $("timeline");
    const empty = list.querySelector(".tl-empty");
    if (empty) empty.remove();
    const body = [el("div", { class: "tl-text", text })];
    if (detail) {
      const textDetail = typeof detail === "string" ? detail : JSON.stringify(detail, null, 2);
      if (textDetail && textDetail !== "null") {
        body.push(
          el("details", { class: "tl-detail" }, [
            el("summary", { text: "查看详情" }),
            el("pre", { text: textDetail }),
          ])
        );
      }
    }
    list.appendChild(
      el("div", { class: `tl-item tl-${kind}` }, [
        el("span", { class: "tl-dot" }),
        el("div", { class: "tl-body" }, body),
      ])
    );
    list.scrollTop = list.scrollHeight;
  }

  function resetTimeline() {
    const list = $("timeline");
    clear(list);
    list.appendChild(el("div", { class: "tl-empty", text: "暂无事件，提交后实时显示。" }));
  }

  // ── result rendering ──
  function disposeCharts() {
    for (const chart of state.charts) {
      try { chart.dispose(); } catch (_) { /* ignore */ }
    }
    state.charts = [];
  }

  function metricCard(label, value, sub, cls = "") {
    return el("div", { class: `metric ${cls}` }, [
      el("div", { class: "metric-label", text: label }),
      el("div", { class: "metric-value", text: String(value) }),
      sub ? el("div", { class: "metric-sub", text: sub }) : null,
    ]);
  }

  function warningsBlock(warnings) {
    if (!warnings || !warnings.length) return null;
    return el("div", { class: "warnings" }, [
      el("h5", { text: "⚠ 警告（来自确定性计算，原样展示）" }),
      el("ul", {}, warnings.map((w) => el("li", { text: w }))),
    ]);
  }

  function assumptionsBlock(assumptions) {
    const rows = Object.entries(assumptions || {}).map(([key, value]) =>
      el("tr", {}, [
        el("td", { text: ASSUMPTION_LABELS[key] || key }),
        el("td", { text: typeof value === "object" ? JSON.stringify(value) : String(value) }),
      ])
    );
    if (!rows.length) return null;
    return el("div", { class: "assumptions" }, [
      el("h5", { text: "关键假设" }),
      el("table", {}, el("tbody", {}, rows)),
    ]);
  }

  function complianceBlock(note) {
    if (!note) return null;
    return el("section", { class: "result-section compliance-block" }, [
      el("h4", { text: "合规提示" }),
      el("p", { text: note }),
    ]);
  }

  function rawJsonBlock(data) {
    if (!isAdvisorView()) return null;
    return el("details", { class: "raw-json" }, [
      el("summary", { text: "查看原始 JSON" }),
      el("pre", { text: JSON.stringify(data, null, 2) }),
    ]);
  }

  function resultHeader(title, chip) {
    return el("div", { class: "result-head" }, [
      el("h3", { text: title }),
      chip ? el("span", { class: "chip", text: chip }) : null,
    ]);
  }

  function renderCompareChart(divId, reqPct, ceilingPct, within) {
    const node = document.getElementById(divId);
    if (!node) return;
    if (!window.echarts || typeof window.echarts.init !== "function") {
      node.textContent = `所需年化 ${reqPct.toFixed(2)}% vs 风险预算上限 ${ceilingPct.toFixed(2)}%`;
      return;
    }
    const chart = window.echarts.init(node, null, { renderer: "svg" });
    const maxVal = Math.max(reqPct, ceilingPct, 1);
    chart.setOption({
      animation: false,
      grid: { left: 104, right: 62, top: 8, bottom: 24 },
      xAxis: {
        type: "value",
        max: Math.ceil(maxVal * 1.35),
        axisLabel: { formatter: "{value}%", color: "#64748b" },
        splitLine: { lineStyle: { color: "#e2e8f0" } },
      },
      yAxis: {
        type: "category",
        data: ["风险预算上限", "所需年化收益率"],
        axisLabel: { color: "#334155" },
        axisTick: { show: false },
      },
      series: [
        {
          type: "bar",
          barWidth: 18,
          data: [
            { value: ceilingPct, itemStyle: { color: "#10b981", borderRadius: [0, 4, 4, 0] } },
            { value: reqPct, itemStyle: { color: within ? "#2563eb" : "#dc2626", borderRadius: [0, 4, 4, 0] } },
          ],
          label: {
            show: true,
            position: "right",
            formatter: (p) => `${Number(p.value).toFixed(2)}%`,
            color: "#334155",
          },
        },
      ],
    });
    state.charts.push(chart);
  }

  function renderGoalsInto(area, data) {
    if (!data || !Array.isArray(data.quantified_goals)) return;
    area.appendChild(resultHeader("目标量化结果", data.quantification_type || "Goal_Quantification_V1"));
    data.quantified_goals.forEach((goal, idx) => {
      const t = goal.target_profile || {};
      const p = goal.implementation_path || {};
      const r = goal.risk_budget || {};
      const within = r.within_risk_budget === true;
      const reqPct = Number(p.required_annual_return_pct ?? 0);
      const ceilingPct = Number(r.risk_return_ceiling ?? 0) * 100;
      const annualPmt = Number(t.annual_savings_pmt ?? 0);
      const card = el("article", { class: "goal-card" }, [
        el("h4", { class: "goal-title" }, [
          el("span", { class: "goal-id", text: goal.goal_id || "" }),
          el("span", { text: goal.wish || "" }),
        ]),
        el("div", { class: "metrics" }, [
          metricCard("目标金额 FV", fmtMoney(t.target_amount_fv), `现值 ${fmtMoney(t.current_amount_pv)} · 期限 ${t.time_horizon_years ?? "—"} 年`),
          metricCard("所需年化收益率", fmtPctNumber(reqPct), `年投入 ${fmtMoney(annualPmt)} · 约 ${fmtMoney(annualPmt / 12)}/月`),
          metricCard("风险预算上限", fmtPctNumber(ceilingPct), `最大回撤容忍 ${fmtPctFromDecimal(r.max_drawdown_tolerance)} · 波动目标 ${r.volatility_target || "—"}`),
          metricCard("风险预算判断", within ? "✓ 在预算内" : "✗ 超出预算", r.time_horizon_rigidity || "", within ? "m-ok" : "m-bad"),
        ]),
        el("div", { class: "chart-box", id: `chart-goal-${idx}`, role: "img", "aria-label": "所需年化收益率与风险预算上限对比图" }),
        el("div", { class: "path-lines" }, [
          el("p", {}, [el("strong", { text: "路径判断：" }), p.savings_gap_or_surplus || "—"]),
          el("p", {}, [el("strong", { text: "替代方案：" }), p.alternative_scenario || "—"]),
        ]),
        warningsBlock(goal.warnings || []),
        assumptionsBlock(goal.assumptions || {}),
      ]);
      area.appendChild(card);
      requestAnimationFrame(() => renderCompareChart(`chart-goal-${idx}`, reqPct, ceilingPct, within));
    });
    if (data.sensitivity_analysis) {
      area.appendChild(
        el("section", { class: "result-section" }, [
          el("h4", { text: "敏感性分析" }),
          el("p", { class: "pre-line", text: data.sensitivity_analysis }),
        ])
      );
    }
    area.appendChild(complianceBlock(data.compliance_note));
    area.appendChild(rawJsonBlock(data));
  }

  function renderProfileInto(area, data) {
    const basic = data.basic_profile || {};
    const risk = data.risk_profile || {};
    const constraint = data.constraint_profile || {};
    const kv = (pairs) =>
      el("table", { class: "kv-table" }, el("tbody", {}, pairs.filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) =>
        el("tr", {}, [el("td", { text: k }), el("td", { text: String(v) })])
      )));
    const section = el("section", { class: "result-section artifact-block" }, [
      resultHeader("客户画像", data.profile_type || "Dynamic_Customer_Profile_V1"),
      el("div", { class: "profile-grid" }, [
        el("div", { class: "profile-box" }, [
          el("h5", { text: "基本信息" }),
          kv([
            ["年龄", basic.age !== null && basic.age !== undefined ? `${basic.age} 岁` : "—"],
            ["家庭结构", basic.family_structure || "—"],
            ["年收入", basic.annual_income != null ? fmtMoney(basic.annual_income) : "—"],
            ["总资产", basic.total_assets != null ? fmtMoney(basic.total_assets) : "—"],
            ["总负债", basic.total_liabilities != null ? fmtMoney(basic.total_liabilities) : "—"],
            ["现金流稳定性", basic.cash_flow_stability || "—"],
          ]),
        ]),
        el("div", { class: "profile-box" }, [
          el("h5", { text: "风险画像" }),
          kv([
            ["风险评分", `${risk.risk_tolerance_score ?? "—"} / 10`],
            ["最大回撤容忍", fmtPctFromDecimal(risk.max_drawdown_tolerance)],
            ["投资经验", risk.investment_experience || "—"],
            ["行为偏差", risk.behavioral_bias || "—"],
          ]),
        ]),
      ]),
      el("div", { class: "chips-line" }, [
        el("span", { class: "chips-label", text: "禁止投资品类：" }),
        ...((constraint.prohibited_investments || []).length
          ? constraint.prohibited_investments.map((x) => el("span", { class: "chip chip-warn", text: x }))
          : [el("span", { class: "muted", text: "无" })]),
        el("span", { class: "chips-label", text: "币种需求：" }),
        ...((constraint.currency_needs || []).length
          ? constraint.currency_needs.map((x) => el("span", { class: "chip", text: x }))
          : [el("span", { class: "muted", text: "—" })]),
      ]),
      el("div", { class: "chips-line" }, [
        el("span", { class: "chips-label", text: "流动性需求：" }),
        el("span", { text: constraint.liquidity_needs || "—" }),
        el("span", { class: "chips-label", text: "ESG 偏好：" }),
        el("span", { text: constraint.esg_preference || "—" }),
        ...((data.tags || []).map((tag) => el("span", { class: "chip", text: tag }))),
      ]),
      el("div", { class: "assumptions" }, [
        el("h5", { text: "目标画像" }),
        el("table", { class: "summary-table" }, [
          el("thead", {}, el("tr", {}, ["目标", "金额", "期限", "优先级"].map((x) => el("th", { text: x })))),
          el("tbody", {}, (data.goal_profile || []).map((g) => el("tr", {}, [
            el("td", { text: g.goal_name || "" }),
            el("td", { text: g.target_amount != null ? fmtMoney(g.target_amount) : "—" }),
            el("td", { text: g.time_horizon != null ? `${g.time_horizon} 年` : "—" }),
            el("td", { text: g.priority || "—" }),
          ]))),
        ]),
      ]),
      (data.pending_questions || []).length
        ? el("div", { class: "warnings small" }, [
            el("h5", { text: "待确认问题" }),
            el("ul", {}, data.pending_questions.map((q) => el("li", { text: q }))),
          ])
        : null,
      complianceBlock(data.compliance_note),
      rawJsonBlock(data),
    ]);
    area.appendChild(section);
  }

  function renderAllocationChart(divId, cockpits) {
    const node = document.getElementById(divId);
    if (!node) return;
    if (!window.echarts || typeof window.echarts.init !== "function") {
      node.textContent = cockpits.map((c) => `${c.cockpit_name} ${fmtRatio(c.allocation_percentage_of_total_portfolio)}`).join(" · ");
      return;
    }
    const chart = window.echarts.init(node, null, { renderer: "svg" });
    chart.setOption({
      animation: false,
      tooltip: { trigger: "item", formatter: "{b}: {d}%" },
      legend: { bottom: 0, textStyle: { fontSize: 11 } },
      series: [
        {
          type: "pie",
          radius: ["42%", "66%"],
          center: ["50%", "44%"],
          itemStyle: { borderColor: "#fff", borderWidth: 2 },
          label: { formatter: "{b}\n{d}%", fontSize: 11 },
          data: cockpits.map((c) => ({
            name: c.cockpit_name,
            value: Number(((c.allocation_percentage_of_total_portfolio || 0) * 100).toFixed(2)),
          })),
        },
      ],
    });
    state.charts.push(chart);
  }

  function renderAllocationInto(area, data) {
    const cockpits = data.global_cockpit_allocation || [];
    const summary = data.portfolio_summary || {};
    const sim = summary.simulated_characteristics || {};
    const cc = summary.constraint_compliance || {};
    const section = el("section", { class: "result-section artifact-block" }, [
      resultHeader("配置方案", data.allocation_type || "Allocation_Plan_V1"),
      el("div", { class: "chart-box tall", id: "chart-allocation", role: "img", "aria-label": "全球分舱配置比例图" }),
      el("div", { class: "metrics" }, [
        metricCard("组合合计校验", fmtRatio(summary.total_allocation_check), summary.total_allocation_check === 1 || Math.abs((summary.total_allocation_check || 0) - 1) < 0.02 ? "✓ 合计 100%" : "⚠ 合计异常", Math.abs((summary.total_allocation_check || 0) - 1) < 0.02 ? "m-ok" : "m-bad"),
        metricCard("预期收益区间", sim.expected_annual_return_range || "—", "概率性推断，不是收益预测"),
        metricCard("估算最大回撤", sim.estimated_max_drawdown || "—", `流动性储备约 ${sim.liquidity_reserve_months ?? "—"} 个月`),
        metricCard("约束校验", cc.risk_budget_met ? "✓ 风险预算满足" : "✗ 风险预算未满足", cc.liquidity_needs_met ? "✓ 流动性需求满足" : "✗ 流动性需求未满足", cc.risk_budget_met ? "m-ok" : "m-bad"),
      ]),
      ...cockpits.map((c) => {
        const split = c.internal_core_satellite_split || {};
        return el("div", { class: "cockpit-block" }, [
          el("div", { class: "cockpit-head" }, [
            el("strong", { text: c.cockpit_name }),
            el("span", { class: "chip", text: `占总组合 ${fmtRatio(c.allocation_percentage_of_total_portfolio)}` }),
            el("span", { class: "muted small", text: `核心 ${fmtRatio(split.core)} / 卫星 ${fmtRatio(split.satellite)}` }),
          ]),
          el("p", { class: "muted small", text: `${c.purpose || ""}${(c.mapped_goals || []).length ? ` · 关联目标：${c.mapped_goals.join("、")}` : ""}` }),
          el("table", { class: "summary-table" }, [
            el("thead", {}, el("tr", {}, ["资产类别", "舱内占比", "角色说明", "关联目标"].map((x) => el("th", { text: x })))),
            el("tbody", {}, (c.asset_classes || []).map((ac) => el("tr", {}, [
              el("td", { text: ac.asset_class || ac.class || "" }),
              el("td", { text: fmtRatio(ac.percentage_within_cockpit) }),
              el("td", { text: ac.role_in_portfolio || "" }),
              el("td", { text: ac.link_to_goal || "" }),
            ]))),
          ]),
        ]);
      }),
      el("div", { class: "result-section" }, [
        el("h4", { text: "压力测试" }),
        el("p", { class: "pre-line", text: summary.stress_test_summary || "—" }),
      ]),
      el("div", { class: "result-section" }, [
        el("h4", { text: "配置逻辑推演" }),
        el("p", { class: "pre-line", text: data.logic_deduction_summary || "—" }),
      ]),
      complianceBlock(data.compliance_note),
      rawJsonBlock(data),
    ]);
    area.appendChild(section);
    requestAnimationFrame(() => renderAllocationChart("chart-allocation", cockpits));
  }

  function renderScreeningInto(area, data) {
    const blocks = (data.screened_portfolio || []).map((item) => {
      const rows = (item.shortlist || []).map((entry) => {
        const k = entry.key_metrics || {};
        return el("tr", {}, [
          el("td", { text: entry.is_primary ? `★ ${entry.rank}` : String(entry.rank) }),
          el("td", { text: entry.fund_code || "" }),
          el("td", { text: entry.fund_name || "" }),
          el("td", { text: entry.fund_type || "" }),
          el("td", { text: fmtRatio(k.annual_return_3y) }),
          el("td", { text: fmtRatio(k.max_drawdown_3y) }),
          el("td", { text: k.sharpe_ratio != null ? Number(k.sharpe_ratio).toFixed(2) : "—" }),
          el("td", { text: fmtRatio(k.management_fee) }),
        ]);
      });
      const details = (item.shortlist || []).map((entry) => {
        const cp = entry.contract_key_points || {};
        return el("details", { class: "contract-details" }, [
          el("summary", { text: `${entry.fund_name || entry.fund_code} · 合同要点与选择逻辑${entry.is_primary ? "（核心推荐）" : "（备选）"}` }),
          el("p", {}, [el("strong", { text: "投什么：" }), cp.investment_scope || "—"]),
          el("p", {}, [el("strong", { text: "花多少钱：" }), cp.fee_structure || "—"]),
          el("p", {}, [el("strong", { text: "主要风险：" }), cp.risk_clause || "—"]),
          el("p", {}, [el("strong", { text: "选择逻辑：" }), entry.selection_logic || "—"]),
        ]);
      });
      return el("div", { class: "cockpit-block" }, [
        el("div", { class: "cockpit-head" }, [
          el("strong", { text: `${item.cockpit_name} · ${item.asset_class}` }),
          item.target_weight != null ? el("span", { class: "chip", text: `目标权重 ${fmtRatio(item.target_weight)}` }) : null,
          el("span", { class: "muted small", text: item.role_in_portfolio || "" }),
        ]),
        el("table", { class: "summary-table" }, [
          el("thead", {}, el("tr", {}, ["排名", "代码", "名称", "类型", "近3年收益", "近3年最大回撤", "夏普", "管理费"].map((x) => el("th", { text: x })))),
          el("tbody", {}, rows),
        ]),
        ...details,
      ]);
    });
    const excluded = data.excluded_log || [];
    const excludedBlock = excluded.length
      ? el("details", { class: "edit-json" }, [
          el("summary", { text: `被剔除产品（${excluded.length}）` }),
          el("table", { class: "summary-table" }, [
            el("thead", {}, el("tr", {}, [el("th", { text: "代码" }), el("th", { text: "剔除原因" })])),
            el("tbody", {}, excluded.map((e) => el("tr", {}, [el("td", { text: e.fund_code }), el("td", { text: e.reason })]))),
          ]),
        ])
      : null;
    const section = el("section", { class: "result-section artifact-block" }, [
      resultHeader("产品短名单", data.screening_type || "Screened_Portfolio_V1"),
      ...blocks,
      excludedBlock,
      complianceBlock(data.compliance_note),
      rawJsonBlock(data),
    ]);
    area.appendChild(section);
  }

  function renderCompanionInto(area, data, status) {
    if (!data) return;
    const reportType = data.report_type || "";
    const titleMap = {
      Market_Volatility_Interpretation: "市场异动解读报告",
      Discipline_Reminder: "纪律提醒 · 再平衡清单",
      Quarterly_Review_Report: "定期复盘报告（季度/年度）",
    };
    const statusLabel = { approved: "已确认", pending_review: "待确认", rejected: "已驳回" };
    const head = resultHeader(titleMap[reportType] || "动态陪伴报告", reportType || "Companion_Report");
    if (status && statusLabel[status]) {
      head.appendChild(el("span", { class: `chip status-chip-${status}`, text: statusLabel[status] }));
    }
    const body = [];
    if (reportType === "Market_Volatility_Interpretation") {
      const interp = data.interpretation || {};
      body.push(el("p", {}, [el("strong", { text: "触发事件：" }), data.trigger_event || "—"]));
      body.push(el("div", { class: "report-block" }, [
        el("h5", { text: "发生了什么" }), el("p", { text: interp.what_happened || "—" }),
        el("h5", { text: "历史对标" }), el("p", { text: interp.historical_precedent || "—" }),
        el("h5", { text: "对当前组合的影响" }), el("p", { text: interp.impact_on_portfolio || "—" }),
      ]));
      body.push(el("div", { class: "report-block" }, [el("h5", { text: "应对建议" }), el("p", { text: data.advice || "—" })]));
    } else if (reportType === "Discipline_Reminder") {
      const details = data.details || {};
      body.push(el("p", {}, [el("strong", { text: "触发规则：" }), data.trigger_rule || "—"]));
      body.push(el("table", { class: "summary-table" }, [
        el("thead", {}, el("tr", {}, ["资产类别", "目标权重", "当前权重", "偏离度"].map((x) => el("th", { text: x })))),
        el("tbody", {}, el("tr", {}, [
          el("td", { text: details.asset_class || "—" }),
          el("td", { text: fmtRatio(details.target_weight) }),
          el("td", { text: fmtRatio(details.current_weight) }),
          el("td", { text: fmtPercentDeviation(details.deviation) }),
        ])),
      ]));
      body.push(el("div", { class: "report-block" }, [
        el("h5", { text: "待确认操作清单" }),
        el("ul", {}, (data.action_list || []).map((a) => el("li", { text: a }))),
        el("p", { class: "muted small", text: data.confirmation_needed || "" }),
      ]));
    } else if (reportType === "Quarterly_Review_Report") {
      body.push(el("div", { class: "report-block" }, [
        el("h5", { text: "目标进度体检" }),
        el("table", { class: "summary-table" }, [
          el("thead", {}, el("tr", {}, ["目标", "当前进度", "状态", "缺口分析"].map((x) => el("th", { text: x })))),
          el("tbody", {}, (data.goal_progress_check || []).map((g) => el("tr", {}, [
            el("td", { text: g.goal || "" }),
            el("td", { text: g.current_progress || "" }),
            el("td", { text: g.status || "" }),
            el("td", { text: g.gap_analysis || "" }),
          ]))),
        ]),
      ]));
      const attr = data.portfolio_attribution || {};
      body.push(el("div", { class: "report-block" }, [
        el("h5", { text: "组合归因（简化 Brinson）" }),
        el("table", { class: "kv-table" }, el("tbody", {}, [
          ["本期总收益", attr.total_return],
          ["基准收益", attr.benchmark_return],
          ["资产配置贡献", attr.allocation_contribution],
          ["选基贡献", attr.selection_contribution],
          ["交互贡献", attr.interaction_contribution],
        ].filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => el("tr", {}, [
          el("td", { text: k }), el("td", { text: fmtRatio(Number(v)) }),
        ])))),
      ]));
      const audit = data.risk_budget_audit || {};
      body.push(el("div", { class: "report-block" }, [
        el("h5", { text: "风险预算审计" }),
        el("p", { class: "muted small", text: `实际波动率 ${fmtRatio(audit.realized_volatility)} · 年内最大回撤 ${fmtRatio(audit.max_drawdown_ytd)} · 预算上限 ${fmtRatio(audit.budget_limit)} · ${audit.conclusion || ""}` }),
      ]));
      body.push(el("div", { class: "report-block" }, [el("h5", { text: "下期展望与建议" }), el("p", { text: data.next_steps || "—" })]));
    }
    const section = el("section", { class: "result-section artifact-block" }, [
      head,
      ...body,
      complianceBlock(data.compliance_note),
      rawJsonBlock(data),
    ]);
    area.appendChild(section);
  }

  function fmtPercentDeviation(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    const num = Number(value);
    return `${num >= 0 ? "+" : ""}${(num * 100).toFixed(2)}%`;
  }

  function renderAllResults() {
    const area = $("resultArea");
    clear(area);
    disposeCharts();
    const bar = $("companionBar");
    if (bar) bar.hidden = !(state.sid && state.artifactsData.allocation && isAdvisorView());
    const names = ARTIFACT_ORDER.filter((name) => state.artifactsData[name]);
    if (!names.length) {
      area.appendChild(
        el("p", {
          class: "muted",
          text: "提交后这里会显示分析结果：客户画像、目标量化、配置方案与产品短名单。",
        })
      );
      return;
    }
    for (const name of names) {
      const data = state.artifactsData[name];
      if (name === "profile") renderProfileInto(area, data);
      else if (name === "goal_quantification") renderGoalsInto(area, data);
      else if (name === "allocation") renderAllocationInto(area, data);
      else if (name === "screening") renderScreeningInto(area, data);
      else if (name === "companion_report") {
        const meta = state.artifactMeta.companion_report || {};
        renderCompanionInto(area, data, meta.status);
      }
    }
  }

  // ── action cards ──
  function clearCard() { clear($("cardArea")); }

  function normalizeGoalInput(gi) {
    const wishes = (gi.wishes || []).map((w, i) => ({
      goal_id: w.goal_id || `G${String(i + 1).padStart(3, "0")}`,
      wish_name: w.wish_name || "未命名目标",
      description: w.description || "",
      years: Math.round(Number(w.years)),
      current_cost_reference: Number(w.current_cost_reference),
      current_savings: Number(w.current_savings ?? 0),
      monthly_savings_capacity: Number(w.monthly_savings_capacity ?? 0),
      cost_type: w.cost_type || "other",
      rigidity: w.rigidity || "rigid",
    }));
    const risk = gi.customer_risk_profile || {};
    return {
      input_type: gi.input_type || "Customer_Wish_List",
      session_id: gi.session_id || "",
      client_name: gi.client_name || "页面客户",
      wishes,
      customer_risk_profile: {
        max_drawdown_tolerance: Number(risk.max_drawdown_tolerance ?? 0.15),
        investment_experience: risk.investment_experience || "未知",
        behavioral_bias: risk.behavioral_bias || "未知",
      },
    };
  }

  function showConfirmCard(d) {
    clearCard();
    const gi = normalizeGoalInput(d.summary || {});
    const card = el("div", { class: "action-card" });
    card.appendChild(el("div", { class: "card-title", text: "参数确认 · 请核对从描述中提取的信息" }));
    if (d.error) card.appendChild(el("p", { class: "form-error", text: d.error }));
    gi.wishes.forEach((w, idx) => {
      const input = (cls, type, value, step) =>
        el("input", { class: `cf-${cls}`, "data-idx": String(idx), type, value: String(value ?? ""), step: step || null });
      const select = (cls, options, value) => {
        const s = el("select", { class: `cf-${cls}`, "data-idx": String(idx) });
        for (const [v, label] of options) s.appendChild(el("option", { value: v, text: label }));
        s.value = value;
        return s;
      };
      const field = (label, control) => el("label", { class: "field" }, [el("span", { text: label }), control]);
      card.appendChild(
        el("div", { class: "confirm-wish" }, [
          el("h5", { text: `目标 ${idx + 1}` }),
          el("div", { class: "confirm-grid" }, [
            field("目标名称", input("wish_name", "text", w.wish_name)),
            field("距离使用（年）", input("years", "number", w.years, "1")),
            field("当前总费用（元）", input("current_cost_reference", "number", w.current_cost_reference, "1000")),
            field("已准备资金（元）", input("current_savings", "number", w.current_savings, "1000")),
            field("每月投入（元）", input("monthly_savings_capacity", "number", w.monthly_savings_capacity, "500")),
            field("目标类型", select("cost_type", COST_TYPE_OPTIONS, w.cost_type)),
            field("目标刚性", select("rigidity", [["rigid", "刚性（到期必须使用）"], ["flexible", "可调整"]], w.rigidity)),
          ]),
        ])
      );
    });
    card.appendChild(
      el("div", { class: "confirm-grid" }, [
        el("label", { class: "field" }, [
          el("span", { text: "可接受最大回撤（%）" }),
          el("input", {
            class: "cf-drawdown", type: "number", min: "0", max: "100", step: "1",
            value: String(Math.round(gi.customer_risk_profile.max_drawdown_tolerance * 100)),
          }),
        ]),
      ])
    );
    const readEdited = () => {
      const wishes = gi.wishes.map((w, idx) => {
        const get = (cls) => card.querySelector(`.cf-${cls}[data-idx="${idx}"]`);
        return {
          goal_id: w.goal_id,
          wish_name: get("wish_name").value.trim() || "未命名目标",
          description: w.description || "",
          years: Math.round(Number(get("years").value)),
          current_cost_reference: Number(get("current_cost_reference").value),
          current_savings: Number(get("current_savings").value),
          monthly_savings_capacity: Number(get("monthly_savings_capacity").value),
          cost_type: get("cost_type").value,
          rigidity: get("rigidity").value,
        };
      });
      return {
        input_type: gi.input_type,
        session_id: gi.session_id,
        client_name: gi.client_name,
        wishes,
        customer_risk_profile: {
          max_drawdown_tolerance: Number(card.querySelector(".cf-drawdown").value) / 100,
          investment_experience: gi.customer_risk_profile.investment_experience,
          behavioral_bias: gi.customer_risk_profile.behavioral_bias,
        },
      };
    };
    card.appendChild(
      el("div", { class: "card-actions" }, [
        el("button", {
          class: "btn primary", type: "button", text: "确认并开始分析",
          onClick: () => {
            const edited = readEdited();
            const original = normalizeGoalInput(d.summary || {});
            clearCard();
            setStatus("running");
            if (JSON.stringify(edited) === JSON.stringify(original)) {
              sendResume({ action: "approve" });
            } else {
              addAssistant("已修改参数，请再次确认。");
              sendResume({ action: "edit", edited });
            }
          },
        }),
        el("button", {
          class: "btn danger", type: "button", text: "取消",
          onClick: () => {
            clearCard(); setStatus("running");
            addAssistant("已取消本次分析。");
            sendResume({ action: "cancel" });
          },
        }),
      ])
    );
    $("cardArea").appendChild(card);
  }

  function approvalSummaryNode(summary) {
    if (Array.isArray(summary.goals)) {
      const header = summary.goals.length && summary.goals[0].fv !== undefined
        ? ["目标", "FV", "所需年化", "风险上限", "预算"] : null;
      const rows = summary.goals.map((g) =>
        el("tr", {}, [
          el("td", { text: `${g.goal_id || ""} ${g.wish || ""}` }),
          el("td", { text: fmtMoney(g.fv) }),
          el("td", { text: fmtPctNumber(g.required_return_pct) }),
          el("td", { text: fmtPctNumber(g.ceiling_pct) }),
          el("td", { text: g.within_budget ? "✓ 预算内" : "✗ 超出预算" }),
        ])
      );
      return el("table", { class: "summary-table" }, [
        el("thead", {}, el("tr", {}, (header || ["目标", "FV", "所需年化", "风险上限", "预算"]).map((x) => el("th", { text: x })))),
        el("tbody", {}, rows),
      ]);
    }
    if (summary.kind === "companion") {
      return el("div", {}, [
        el("p", { class: "muted small", text: `报告类型：${summary.report_type || "—"} · 触发规则：${summary.trigger_rule || "—"}` }),
        el("ul", {}, (summary.action_list || []).map((a) => el("li", { text: a }))),
        el("p", { class: "muted small", text: summary.confirmation_needed || "" }),
      ]);
    }
    if (summary.kind === "profile") {
      const risk = summary.risk || {};
      return el("table", { class: "summary-table" }, el("tbody", {}, [
        el("tr", {}, [el("td", { text: "风险评分" }), el("td", { text: `${risk.risk_tolerance_score ?? "—"} / 10` })]),
        el("tr", {}, [el("td", { text: "最大回撤容忍" }), el("td", { text: fmtPctFromDecimal(risk.max_drawdown_tolerance) })]),
        el("tr", {}, [el("td", { text: "行为偏差" }), el("td", { text: risk.behavioral_bias || "—" })]),
        el("tr", {}, [el("td", { text: "禁止投资品类" }), el("td", { text: (summary.prohibited_investments || []).join("、") || "无" })]),
        el("tr", {}, [el("td", { text: "目标数量" }), el("td", { text: String(summary.goal_count ?? 0) })]),
      ]));
    }
    if (summary.kind === "allocation") {
      return el("div", {}, [
        el("table", { class: "summary-table" }, [
          el("thead", {}, el("tr", {}, ["舱位", "占比", "关联目标"].map((x) => el("th", { text: x })))),
          el("tbody", {}, (summary.cockpits || []).map((c) => el("tr", {}, [
            el("td", { text: c.cockpit_name }),
            el("td", { text: fmtRatio(c.ratio) }),
            el("td", { text: (c.mapped_goals || []).join("、") }),
          ]))),
        ]),
        el("p", { class: "muted small", text: `风险预算满足：${summary.risk_budget_met ? "是" : "否"} · ${summary.stress_test_summary || ""}` }),
      ]);
    }
    if (summary.kind === "screening") {
      return el("div", {}, [
        el("table", { class: "summary-table" }, [
          el("thead", {}, el("tr", {}, ["舱位/资产类别", "短名单"].map((x) => el("th", { text: x })))),
          el("tbody", {}, (summary.asset_classes || []).map((a) => el("tr", {}, [
            el("td", { text: `${a.cockpit_name} · ${a.asset_class}` }),
            el("td", { text: (a.funds || []).map((f) => `${f.is_primary ? "★" : ""}${f.fund_name}(${f.fund_code})`).join("；") }),
          ]))),
        ]),
        el("p", { class: "muted small", text: `被剔除产品：${summary.excluded_count ?? 0} 只` }),
      ]);
    }
    return el("pre", { class: "card-pre", text: JSON.stringify(summary, null, 2) });
  }

  function showApprovalCard(d) {
    clearCard();
    const canApprove = isAdvisorView();
    const summary = d.summary || {};
    const children = [
      el("div", { class: "card-title", text: `待审批 · ${GATE_LABELS[d.gate] || d.gate || "人工复核"}` }),
    ];
    try {
      if (!Array.isArray(summary.goals) || summary.goals.length === 0 || summary.goals[0].fv !== undefined) {
        children.push(approvalSummaryNode(summary));
      } else {
        children.push(el("pre", { class: "card-pre", text: JSON.stringify(summary, null, 2) }));
      }
    } catch (_) {
      children.push(el("pre", { class: "card-pre", text: JSON.stringify(summary, null, 2) }));
    }
    if (Array.isArray(summary.warnings) && summary.warnings.length) {
      children.push(
        el("div", { class: "warnings small" }, el("ul", {}, summary.warnings.map((w) => el("li", { text: w }))))
      );
    }
    const artifactName = ARTIFACT_FOR_PRODUCER[d.artifact] || d.artifact;
    const artifactData = artifactName ? state.artifactsData[artifactName] : null;
    if (artifactData && canApprove) {
      const ta = el("textarea", { class: "edit-json-ta" });
      ta.value = JSON.stringify(artifactData, null, 2);
      const errLine = el("p", { class: "form-error" });
      const submitEdit = el("button", {
        class: "btn secondary", type: "button", text: "提交修改",
        onClick: () => {
          let parsed;
          try {
            parsed = JSON.parse(ta.value);
          } catch (e) {
            errLine.textContent = `JSON 语法错误：${e.message}`;
            return;
          }
          clearCard(); setStatus("running");
          addAssistant("已提交人工修订的 JSON，正在重新合规校验…");
          sendResume({ action: "edit", edited: parsed });
        },
      });
      children.push(
        el("details", { class: "edit-json" }, [
          el("summary", { text: "修改 JSON（人工修订）" }),
          ta, errLine,
          el("div", { class: "card-actions" }, [submitEdit]),
        ])
      );
    }
    if (canApprove) {
      const comment = el("input", { type: "text", class: "comment-input", placeholder: "驳回意见（可选）" });
      children.push(
        comment,
        el("div", { class: "card-actions" }, [
          el("button", {
            class: "btn primary", type: "button", text: "同意并继续",
            onClick: () => {
              clearCard(); setStatus("running");
              addAssistant("已同意，继续执行下一步。");
              sendResume({ action: "approve" });
            },
          }),
          el("button", {
            class: "btn danger", type: "button", text: "驳回重做",
            onClick: () => {
              const text = comment.value.trim() || "顾问驳回，请复核后重新提交";
              clearCard(); setStatus("running");
              addAssistant(`已驳回，意见：${text}`);
              sendResume({ action: "reject", comment: text });
            },
          }),
        ])
      );
    } else {
      children.push(el("p", { class: "muted small", text: "该步骤为审批门，需持牌顾问（advisor）登录后处理。" }));
    }
    $("cardArea").appendChild(el("div", { class: "action-card" }, children));
  }

  function showQuestionCard() {
    clearCard();
    const input = el("textarea", { class: "question-input", rows: 2, placeholder: "请输入回答…（Enter 提交，Shift+Enter 换行）" });
    const submit = () => {
      const answer = input.value.trim();
      if (!answer) return;
      clearCard(); setStatus("running");
      addChat("user", answer);
      sendResume({ answer });
    };
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submit();
      }
    });
    $("cardArea").appendChild(
      el("div", { class: "action-card" }, [
        el("div", { class: "card-title", text: "需要您补充信息" }),
        input,
        el("div", { class: "card-actions" }, [
          el("button", { class: "btn primary", type: "button", text: "提交回答", onClick: submit }),
        ]),
      ])
    );
  }

  // ── API / SSE ──
  async function sendResume(payload) {
    if (!state.sid) return;
    try {
      const res = await fetch(`/api/sessions/${state.sid}/resume`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: "resume", payload }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        const message = (data.error && data.error.message) || res.status;
        addAssistant(`恢复失败：${message}`);
        addTimeline("error", `恢复失败：${message}`);
      }
    } catch (err) {
      addAssistant(`恢复请求失败：${err}`);
      addTimeline("error", `恢复请求失败：${err}`);
    }
  }

  function closeSSE() {
    if (state.es) {
      try { state.es.close(); } catch (_) { /* ignore */ }
      state.es = null;
    }
  }

  function handleInterrupt(d) {
    if (d.kind === "question") {
      setStatus("waiting_user");
      addAssistant(d.question || "请补充一个关键信息。");
      showQuestionCard();
    } else if (d.gate === "param_confirm") {
      setStatus("waiting_approval");
      addAssistant("已从您的描述中提取以下参数，请确认（可直接修改）：");
      showConfirmCard(d);
    } else {
      setStatus("waiting_approval");
      addAssistant(`「${GATE_LABELS[d.gate] || d.gate || "人工复核"}」需要您的复核，详情见中间卡片与右侧结果：`);
      showApprovalCard(d);
    }
  }

  function openSSE(sid, afterSeq = 0) {
    closeSSE();
    const url = afterSeq > 0
      ? `/api/sessions/${sid}/events?after=${afterSeq}`
      : `/api/sessions/${sid}/events`;
    const es = new EventSource(url);
    state.es = es;
    const on = (kind, fn) => es.addEventListener(kind, (e) => {
      let data = {};
      try { data = JSON.parse(e.data); } catch (_) { data = {}; }
      if (data && typeof data.seq === "number") state.lastSeq = Math.max(state.lastSeq, data.seq);
      fn(data);
    });

    on("run_start", (d) => {
      resetStreamBubble();
      setModelBadge(d.model, d.skill_version);
      addTimeline("run", `启动分析 · 模型 ${d.model || "—"} · Skill v${d.skill_version || "?"}`);
    });
    on("session_status", (d) => setStatus(d.status));
    on("token", (d) => { if (d.text) appendToken(d.text); });
    on("node_start", (d) => {
      setStep(d.node, "running");
      addTimeline("node", `开始：${d.title || d.node}`);
    });
    on("node_end", (d) => {
      const failed = d.ok === false;
      setStep(d.node, failed ? "error" : "done");
      addTimeline(failed ? "error" : "node", `${failed ? "失败" : "完成"}：${d.title || d.node}`);
    });
    on("tool_call", (d) => addTimeline("tool", `→ 工具调用 ${d.name || ""}`, d.input_preview));
    on("tool_result", (d) => addTimeline("tool", `← 工具返回 ${d.name || ""}`, d.output_preview));
    on("tool_error", (d) => addTimeline("error", `工具出错 ${d.name || ""}：${d.error || ""}`));
    on("llm_response", (d) => {
      if (Array.isArray(d.tool_calls) && d.tool_calls.length) {
        addTimeline("llm", `模型决定调用：${d.tool_calls.join("、")}`);
      }
    });
    on("compliance_result", (d) => {
      const hits = Array.isArray(d.hits) ? d.hits.join("、") : "";
      const suffix = d.degraded ? "（语义审查降级，转人工）" : (d.injected ? "（已注入标准揭示）" : "");
      addTimeline(d.ok ? "ok" : "error", d.ok ? `合规检查：通过${suffix}` : `合规检查：未通过（${hits}）${suffix}`);
    });
    on("artifact", (d) => {
      if (d.name && d.data) {
        state.artifactsData[d.name] = d.data;
        if (d.version) state.artifactMeta[d.name] = { ...(state.artifactMeta[d.name] || {}), version: d.version };
        renderAllResults();
        addTimeline("artifact", `产出：${artifactTitle(d.name)}${d.version ? ` v${d.version}` : ""}`);
      }
    });
    on("approval_required", (d) => {
      addTimeline("approval", `等待确认/审批：${GATE_LABELS[d.gate] || d.gate || "人工复核"}`);
      handleInterrupt(d);
    });
    on("question", (d) => {
      addTimeline("approval", "等待补充信息");
      handleInterrupt(d);
    });
    on("review_decision", (d) => {
      addTimeline("node", `确认/审批决定：${d.action || ""}${d.comment ? `（${d.comment}）` : ""}`);
    });
    on("completed", () => {
      setStatus("completed");
      clearCard();
      finalizeSteps();
      addAssistant("分析完成，分析结果见右侧结果栏。");
      addTimeline("done", "分析完成");
      closeSSE();
      refreshState();
    });
    on("failed", (d) => {
      setStatus("failed");
      clearCard();
      addAssistant(`分析未完成：${d.error || "未知错误"}`);
      addTimeline("error", `运行失败：${d.error || "未知错误"}`);
      setStep("finalize", "error");
    });
  }

  function artifactTitle(name) {
    return ({
      profile: "客户画像",
      goal_quantification: "目标量化",
      allocation: "配置方案",
      screening: "产品筛选",
      companion_report: "动态陪伴报告",
    })[name] || name;
  }

  function updateExportLink() {
    const link = $("exportBtn");
    if (!link) return;
    if (state.sid) {
      link.href = `/api/sessions/${encodeURIComponent(state.sid)}/report`;
      link.hidden = false;
    } else {
      link.hidden = true;
    }
  }

  function updateAuthUI() {
    const badge = $("userBadge");
    const loginBtn = $("loginBtn");
    const logoutBtn = $("logoutBtn");
    const overlay = $("loginOverlay");
    if (state.authRequired) {
      if (state.user) {
        const roleLabel = state.user.role === "advisor" ? "顾问" : "客户";
        badge.textContent = `${state.user.display_name || state.user.username} · ${roleLabel}`;
        badge.hidden = false;
        loginBtn.hidden = true;
        logoutBtn.hidden = false;
        overlay.hidden = true;
      } else {
        badge.hidden = true;
        loginBtn.hidden = false;
        logoutBtn.hidden = true;
        overlay.hidden = false;
      }
    } else {
      badge.hidden = true;
      loginBtn.hidden = true;
      logoutBtn.hidden = true;
      overlay.hidden = true;
    }
  }

  async function loadAuth() {
    try {
      const res = await fetch("/api/auth/me");
      if (res.ok) {
        const data = await res.json();
        state.authRequired = !!data.auth_required;
        state.user = data.user || null;
      }
    } catch (_) { /* ignore */ }
    updateAuthUI();
  }

  async function onLogin(ev) {
    ev.preventDefault();
    const username = $("loginUsername").value.trim();
    const password = $("loginPassword").value;
    $("loginError").textContent = "";
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        $("loginError").textContent = (data.error && data.error.message) || "登录失败";
        return;
      }
      location.reload();
    } catch (err) {
      $("loginError").textContent = `登录请求失败：${err}`;
    }
  }

  async function onLogout() {
    try { await fetch("/api/auth/logout", { method: "POST" }); } catch (_) { /* ignore */ }
    location.reload();
  }

  async function refreshState() {
    if (!state.sid) return;
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(state.sid)}/state`);
      if (!res.ok) return;
      const snapshot = await res.json();
      state.lastSeq = Math.max(state.lastSeq || 0, snapshot.last_seq || 0);
      for (const [name, artifact] of Object.entries(snapshot.artifacts || {})) {
        if (artifact && artifact.data) {
          state.artifactsData[name] = artifact.data;
          state.artifactMeta[name] = { status: artifact.status, version: artifact.version };
        }
      }
      renderAllResults();
    } catch (_) { /* ignore */ }
  }

  function reopenCompanionStream() {
    closeSSE();
    setStatus("running");
    openSSE(state.sid, state.lastSeq);
  }

  async function postJson(url, body) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    return { res, data };
  }

  async function onCompanionEvent() {
    if (!state.sid || !isAdvisorView()) return;
    const { res, data } = await postJson("/api/events/market", {
      session_id: state.sid,
      event_description: "VIX 飙升突破 30（模拟市场异动）",
    });
    if (!res.ok) {
      addAssistant(`触发失败：${(data.error && data.error.message) || res.status}`);
      return;
    }
    addAssistant("已触发市场异动解读（模拟）…");
    addTimeline("run", "模拟市场异动 → 启动动态陪伴");
    reopenCompanionStream();
  }

  async function onCompanionDrift() {
    if (!state.sid || !isAdvisorView()) return;
    const allocation = state.artifactsData.allocation;
    const cockpits = (allocation && allocation.global_cockpit_allocation) || [];
    if (!cockpits.length) {
      addAssistant("需要先有配置方案才能模拟持仓偏离。");
      return;
    }
    const holdings = cockpits.map((c, i) => {
      const shift = i === 0 ? 0.08 : (i === 1 ? -0.08 : 0);
      const ratio = Number(c.allocation_percentage_of_total_portfolio) || 0;
      return { cockpit_name: c.cockpit_name, market_value: Math.max(0.01, ratio + shift) * 1000000 };
    });
    const { res, data } = await postJson(
      `/api/sessions/${encodeURIComponent(state.sid)}/portfolio`,
      { holdings, threshold: 0.05 }
    );
    if (!res.ok) {
      addAssistant(`触发失败：${(data.error && data.error.message) || res.status}`);
      return;
    }
    if (!data.triggered) {
      addAssistant("持仓偏离未超过 ±5% 阈值，暂不需要再平衡。");
      return;
    }
    addAssistant("持仓偏离超过 ±5% 阈值，已触发生成再平衡清单（待确认）…");
    addTimeline("run", "模拟持仓偏离 → 启动动态陪伴");
    reopenCompanionStream();
  }

  async function onCompanionReview() {
    if (!state.sid || !isAdvisorView()) return;
    const created = await postJson("/api/triggers", { session_id: state.sid, frequency: "quarterly" });
    if (!created.res.ok) {
      addAssistant(`创建触发器失败：${(created.data.error && created.data.error.message) || created.res.status}`);
      return;
    }
    const triggerId = created.data.trigger.id;
    const fired = await postJson(`/api/triggers/${triggerId}/fire`, {});
    if (!fired.res.ok) {
      addAssistant(`触发失败：${(fired.data.error && fired.data.error.message) || fired.res.status}`);
      return;
    }
    addAssistant("已触发定期复盘（季度复盘，模拟）…");
    addTimeline("run", "模拟季度复盘 → 启动动态陪伴");
    reopenCompanionStream();
  }

  // ── form / flow ──
  function showFormError(message) {
    $("formError").textContent = message || "";
  }

  function readForm() {
    const num = (id) => Number($(id).value);
    const years = num("years");
    const cost = num("current_cost_reference");
    if (!Number.isFinite(years) || years <= 0 || !Number.isInteger(Math.round(years))) {
      throw new Error("期限（年）必须是大于 0 的整数");
    }
    if (!Number.isFinite(cost) || cost <= 0) throw new Error("当前总费用必须大于 0");
    const savings = num("current_savings");
    const monthly = num("monthly_savings_capacity");
    if (!Number.isFinite(savings) || savings < 0) throw new Error("已准备资金不能为负");
    if (!Number.isFinite(monthly) || monthly < 0) throw new Error("每月投入不能为负");
    const drawdown = num("max_drawdown_pct") / 100;
    return {
      input_type: "Customer_Wish_List",
      client_name: "页面客户",
      wishes: [
        {
          goal_id: "G001",
          wish_name: $("wish_name").value.trim() || "未命名目标",
          years: Math.round(years),
          current_cost_reference: cost,
          current_savings: savings,
          monthly_savings_capacity: monthly,
          cost_type: $("cost_type").value,
          rigidity: $("rigidity").value,
        },
      ],
      customer_risk_profile: {
        max_drawdown_tolerance: drawdown,
        investment_experience: "未知",
        behavioral_bias: "未知",
      },
    };
  }

  function resetRunUI() {
    disposeCharts();
    clearCard();
    initStepper();
    resetTimeline();
    state.artifactsData = {};
    state.artifactMeta = {};
    state.lastSeq = 0;
    renderAllResults();
  }

  async function startNewRun(payload) {
    const wf = ($("workflowSelect") && $("workflowSelect").value) || "quick_goal";
    state.workflowType = wf;
    resetRunUI();
    resetStreamBubble();
    setStatus("running");
    closeSSE();
    try {
      const res = await fetch("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_name: "页面客户", workflow_type: wf }),
      });
      if (!res.ok) throw new Error(`创建会话失败（${res.status}）`);
      const created = await res.json();
      state.sid = created.session_id;
      history.replaceState(null, "", `?s=${encodeURIComponent(state.sid)}`);
      updateExportLink();
      openSSE(state.sid);
      const runRes = await fetch(`/api/sessions/${state.sid}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: "input", payload }),
      });
      if (!runRes.ok) {
        const data = await runRes.json().catch(() => ({}));
        throw new Error((data.error && data.error.message) || `启动失败（${runRes.status}）`);
      }
    } catch (err) {
      setStatus("failed");
      addAssistant(`启动失败：${err.message || err}`);
      addTimeline("error", `启动失败：${err.message || err}`);
    }
  }

  function onSendChat() {
    const input = $("chatInput");
    const text = input.value.trim();
    if (!text) return;
    if (BUSY_STATES.includes(state.status)) {
      addAssistant("当前会话还在进行中，请先完成中间的确认/回答，或点击“新建分析”。");
      return;
    }
    input.value = "";
    addChat("user", text);
    startNewRun({ text });
  }

  async function onStart(ev) {
    ev.preventDefault();
    let goalInput;
    try {
      goalInput = readForm();
    } catch (err) {
      showFormError(err.message || String(err));
      return;
    }
    if (BUSY_STATES.includes(state.status)) return;
    showFormError("");
    const w = goalInput.wishes[0];
    addChat("user", `通过表单提交：${w.wish_name}，${w.years} 年后使用，当前费用 ${fmtMoney(w.current_cost_reference)}，已准备 ${fmtMoney(w.current_savings)}`);
    startNewRun({ goal_input: goalInput });
  }

  async function loadFromUrl() {
    const sid = new URLSearchParams(location.search).get("s");
    if (!sid) return;
    state.sid = sid;
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(sid)}/state`);
      if (!res.ok) { state.sid = null; return; }
      const snapshot = await res.json();
      updateExportLink();
      state.workflowType = snapshot.workflow_type || "quick_goal";
      if ($("workflowSelect")) $("workflowSelect").value = state.workflowType;
      setModelBadge(snapshot.model || "", snapshot.skill && snapshot.skill.version);
      initStepper();
      state.lastSeq = snapshot.last_seq || 0;
      for (const [name, artifact] of Object.entries(snapshot.artifacts || {})) {
        if (artifact && artifact.data) {
          state.artifactsData[name] = artifact.data;
          state.artifactMeta[name] = { status: artifact.status, version: artifact.version };
        }
      }
      renderAllResults();
      setStatus(snapshot.status);
      if (snapshot.status === "completed") {
        finalizeSteps();
        addAssistant("已从会话状态恢复历史分析结果（实时时间线请查看审计）。");
        addTimeline("run", "已从会话状态恢复历史结果。");
      } else if (BUSY_STATES.includes(snapshot.status)) {
        for (const p of snapshot.pending_interrupts || []) {
          if (p.kind === "question") showQuestionCard();
          else if (p.gate === "param_confirm") showConfirmCard(p);
          else showApprovalCard(p);
        }
        openSSE(sid);
      }
    } catch (err) {
      setStatus("idle");
    }
  }

  function onNewAnalysis() {
    closeSSE();
    state.sid = null;
    updateExportLink();
    history.replaceState(null, "", location.pathname);
    state.workflowType = ($("workflowSelect") && $("workflowSelect").value) || "quick_goal";
    resetRunUI();
    clearChat();
    setStatus("idle");
    showFormError("");
  }

  async function init() {
    await loadAuth();
    initStepper();
    resetTimeline();
    renderAllResults();
    $("loginForm").addEventListener("submit", onLogin);
    $("loginBtn").addEventListener("click", () => { $("loginOverlay").hidden = false; });
    $("logoutBtn").addEventListener("click", onLogout);
    const range = $("max_drawdown_pct");
    const out = $("drawdownOut");
    const syncRange = () => { out.textContent = `${range.value}%`; };
    range.addEventListener("input", syncRange);
    syncRange();
    $("goalForm").addEventListener("submit", onStart);
    $("newBtn").addEventListener("click", onNewAnalysis);
    $("chatSend").addEventListener("click", onSendChat);
    $("companionEventBtn").addEventListener("click", onCompanionEvent);
    $("companionDriftBtn").addEventListener("click", onCompanionDrift);
    $("companionReviewBtn").addEventListener("click", onCompanionReview);
    $("chatInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        onSendChat();
      }
    });
    const wf = $("workflowSelect");
    if (wf) {
      wf.addEventListener("change", () => {
        if (!BUSY_STATES.includes(state.status)) {
          state.workflowType = wf.value;
          initStepper();
        }
      });
    }
    fetch("/api/health")
      .then((r) => r.json())
      .then((d) => { if (!state.sid) setModelBadge(d.model || "", ""); })
      .catch(() => {});
    loadFromUrl();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => { init(); });
  } else {
    init();
  }
})();
