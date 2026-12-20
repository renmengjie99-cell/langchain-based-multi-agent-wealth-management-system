# LangChain 多智能体财富管理系统

> **LangChain-based Multi-Agent Wealth Management System** · 基于 LangChain 1.x + LangGraph + FastAPI 的多智能体财富管理原型
>
> 把客户的一句话理财目标，变成可量化、可拦截、可审批、可追溯的分析报告。
>
> **技术原型，仅供学习与演示，不构成任何投资建议或收益承诺，也不连接任何真实交易系统。**

`Python 3.11+` · `LangChain 1.x` · `LangGraph` · `FastAPI` · `Pydantic v2` · `SSE` · `SQLite` · `APScheduler` · `Qwen (DashScope)` · `pytest` · `MIT`

[![CI](https://github.com/renmengjie99-cell/langchain-based-multi-agent-wealth-management-system/actions/workflows/ci.yml/badge.svg)](https://github.com/renmengjie99-cell/langchain-based-multi-agent-wealth-management-system/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](#快速开始)
[![FastAPI](https://img.shields.io/badge/FastAPI-Web%20API-009688?logo=fastapi&logoColor=white)](#后端架构)
[![LangChain 1.x](https://img.shields.io/badge/LangChain-1.x-1C3C3C)](#技术栈)
[![LangGraph](https://img.shields.io/badge/LangGraph-Orchestration-ff6f61)](#后端架构)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

**LangChain 多智能体财富管理系统** 是一个基于 **LangChain 1.x + LangGraph + FastAPI** 的多智能体财富管理原型：
自然语言输入 → 槽位抽取与追问 → 参数确认 → 客户画像 → 目标量化 → 资产配置 → 产品筛选 → 三层合规检查 → 人工审批门 → 版本化结果与审计；另有独立的「动态陪伴」图，支持事件 / 阈值 / 定时三类触发报告，以及一个带登录角色、报告导出与运维脚本的交互页面。

没有 API Key 也能完整运行：内置确定性 `StubAgent` 走同一套图、工具协议、Schema 校验和审计流程。

[![▶ 观看 40 秒演示视频](docs/demo-poster.jpg)](https://renmengjie99-cell.github.io/langchain-based-multi-agent-wealth-management-system/)

▶ **在线播放**：[演示视频播放页](https://renmengjie99-cell.github.io/langchain-based-multi-agent-wealth-management-system/)（点击封面直接播放 · 40 秒 · 离线 Stub 演示实录） · [下载 MP4](docs/demo.mp4)

![页面总览：完整投顾五步法完成后的三栏工作区（真实 qwen-plus 运行）](docs/screenshots/overview.png)

---

## 全局框架图

![LangChain 多智能体财富管理系统 · 全局框架图与前后端交互时序图](docs/architecture-diagram.png)

> 高清原图：[PNG](docs/architecture-diagram.png) · [可编辑 SVG](docs/architecture-diagram.svg)（2560×1520，可直接导入 Figma / draw.io 二次编辑）

> 图中以概念名词展示前端、后端与多 Agent 协作：主Agent（LangGraph 主图）、槽位抽取 / 客户画像 / 目标量化 / 资产配置 / 产品筛选 / 合规审查 / 动态陪伴 Agent，以及 Skill、确定性工具、Pydantic 契约、图记忆与业务记忆、三层合规、HITL 审批门；底部 8 步归纳前后端交互时序。

---

## 目录

- [全局框架图](#全局框架图)
- [功能特性](#功能特性)
- [技术栈](#技术栈)
- [页面截图](#页面截图)
- [后端架构](#后端架构)
- [快速开始](#快速开始)
- [页面演示怎么走](#页面演示怎么走)
- [配置项](#配置项)
- [CLI 命令](#cli-命令)
- [HTTP API 概览](#http-api-概览)
- [动态陪伴（L4）](#动态陪伴l4)
- [登录与角色（L5）](#登录与角色l5)
- [运维脚本与部署](#运维脚本与部署)
- [测试](#测试)
- [目录结构](#目录结构)
- [数据与内容声明](#数据与内容声明)
- [已知限制与路线图](#已知限制与路线图)
- [合规与安全声明](#合规与安全声明)
- [License](#license)

---

## 功能特性

| 阶段 | 能力 |
| --- | --- |
| L0 基础 | LangGraph 状态图、`interrupt`/resume、`AsyncSqliteSaver` 检查点、SQLite artifact 版本化与审计、确定性 Stub 兜底 |
| L1–L2 交互 | 原生 HTML/CSS/JS 三栏页面（输入 / 过程 / 结果）、SSE 实时事件流（带序号、历史回放与 `after=` 增量）、自然语言槽位抽取、缺字段追问、参数确认卡、审批卡（同意 / 驳回+意见 / 修改 JSON） |
| L3 五步法 | `quick_goal`（目标量化）与 `full_advisory`（客户画像 → 目标量化 → 配置方案 → 产品筛选 → 合规检查 → 审批门）；4 个可版本化 Skill；确定性计算工具；三层合规（词表 + 否定语境豁免 → LLM 语义判定 fail-closed → 标准揭示注入） |
| L4 动态陪伴 | 独立陪伴图：市场异动解读、纪律提醒（再平衡确认门）、季度复盘；APScheduler 调度；幂等触发器与运行记录；只新增 `companion_report`，不改写上游 artifact |
| L5 产品化 | 本地登录与 `advisor`/`client` 角色、审批留名（`decided_by`）、可打印 HTML 报告导出、`/api/metrics`、备份 / 指标 / 建用户脚本、systemd 与 nginx 部署样例、外部数据环境变量覆盖 |
| 后端工程 | FastAPI 应用工厂 + 后台 `asyncio` 任务、进程内事件总线（单调 `seq` / 历史回放 / `after=` 断点续传）、SSE 实时推送、SQLite WAL + 线程锁、PBKDF2 鉴权、APScheduler 调度、幂等触发器 |
| 工程化 | 79 个离线测试（无需 Key / 无需网络）、GitHub Actions CI（Python 3.11 / 3.12）、模型输出异常自动重试 + 确定性 Stub 回退（审计记录 `agent_fallback`） |

### 几个核心设计原则

- **路由是确定性的**（`wealth_agent/routing.py`）：LLM 只负责生成符合契约的产物，不决定流程走向；是否需要人工复核由代码规则判定。
- **数字不经过模型心算**：所有金额、收益率、目标金额、再平衡数量都由 Python 工具（`@tool`）计算，Skill 文档明确禁止模型自算。
- **Skill 是独立、可版本化的 Markdown**：`skills/<skill_id>/SKILL.md` + `manifest.yml`，加载时带版本号写入产物元数据。
- **输出有 Pydantic 契约**：`create_agent(..., response_format=...)` 校验每个节点的结构化输出；校验失败会重试，最终失败则回退到确定性 Stub 并在审计里留痕。
- **合规是硬门**：禁用话术词表（带否定语境豁免）→ LLM 语义判定（失败即拦截，fail-closed）→ 注入标准揭示与免责声明；合规失败会回到生产者重做，超过上限升级人工。
- **人在环上（HITL）**：画像、刚性目标、配置方案、产品短名单、再平衡确认等关键步骤通过 LangGraph `interrupt()` 暂停，等待审批 / 驳回 / 人工修订。
- **可追溯**：会话、消息、artifact 多版本、审计事件存入 SQLite（`wealth_agent.db`），图检查点存 `checkpoints.db`。

---

## 技术栈

| 层次 | 技术 | 在本项目中的用途 |
| --- | --- | --- |
| 语言 / 运行时 | **Python 3.11+** | 后端、Agent 节点、确定性工具、测试 |
| 多智能体编排 | **LangChain 1.x**（`create_agent`、工具调用、`response_format` 结构化输出）、**LangGraph 1.x**（`StateGraph`、`Command`、`interrupt()`、`AsyncSqliteSaver`） | 各业务 Agent 用 `create_agent` 生成 Pydantic 契约产物；主图 / 陪伴图用确定性 LangGraph 编排；人工审批门用 `interrupt()` 挂起、`Command(resume=…)` 恢复同一 `thread_id` 检查点 |
| 模型接入 | `langchain-openai`（`ChatOpenAI`）→ 阿里云百炼 DashScope OpenAI 兼容接口；主模型 `qwen-plus`，合规判定 `qwen-flash` | 所有模型调用走同一 OpenAI 兼容层（可换成任意兼容服务）；未配置 Key 时自动切换离线 `StubAgent` |
| Web 后端 | **FastAPI** + Uvicorn（ASGI）、Pydantic v2 | REST API、请求体校验、静态页面托管、SSE `StreamingResponse`、鉴权中间件与角色依赖 |
| 实时通信 | **SSE**（Server-Sent Events）+ 自研事件总线 `server/bus.py` | 节点进度、工具调用、合规结果、审批中断实时推送；事件带单调 `seq`，支持历史回放与 `after=` 增量续传 |
| 数据契约 | Pydantic v2（`wealth_agent/contracts/`） | 每个 Agent 的输入 / 输出强类型契约，`create_agent(response_format=…)` 自动校验 |
| 持久化 | **SQLite**（WAL、跨线程锁）+ LangGraph `AsyncSqliteSaver` | 业务表（会话 / 消息 / artifact 多版本 / 审计 / 触发器 / 陪伴运行 / 用户 / token）与图检查点（`checkpoints.db`） |
| 定时调度 | **APScheduler** | 动态陪伴的季度 / 年度 cron 触发（`interval_seconds` 可用于秒级演示），触发幂等去重 |
| 安全 / 鉴权 | 标准库 `hashlib.pbkdf2_hmac`（SHA-256，随机盐）+ 随机不透明 token + HttpOnly Cookie | 本地登录、`advisor` / `client` 角色、审批留名（`decided_by`） |
| 前端 | 原生 HTML / CSS / JavaScript + ECharts（CDN） | 三栏工作台、步骤条、审批卡、结果可视化（零构建、单页） |
| 测试 / CI / 部署 | **pytest**（79 条离线测试）、**GitHub Actions**（3.11 / 3.12）、Docker、systemd / nginx 样例 | 全离线测试（StubAgent + 本地假 HTTP 服务）；CI 自动跑测试；SSE 反代需 `proxy_buffering off`；`Dockerfile` 提供离线 Stub 演示镜像 |

---

## 页面截图

以下截图来自一次真实的完整投顾流程（`qwen-plus`，示例输入：“女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%”）：

| 参数确认：从自然语言抽取、可修改后开始分析 | 人工复核门：同意 / 驳回 / 人工修订 JSON |
| --- | --- |
| ![参数确认](docs/screenshots/param-confirm.png) | ![人工复核](docs/screenshots/approval.png) |
| 配置方案：舱位环形图、压力测试与约束校验 | 产品短名单：主推产品、指标与剔除记录 |
| ![配置方案](docs/screenshots/allocation.png) | ![产品短名单](docs/screenshots/screening.png) |
| 动态陪伴：市场异动解读报告（触发后经合规检查） | 报告导出：可打印的独立 HTML 报告 |
| ![动态陪伴报告](docs/screenshots/companion.png) | ![导出报告](docs/screenshots/report.png) |

> 截图为演示数据下的真实页面输出；页面依赖 CDN 加载 ECharts（离线环境图表不显示，其余功能不受影响）。

### 演示视频

- 在线播放（GitHub Pages）：<https://renmengjie99-cell.github.io/langchain-based-multi-agent-wealth-management-system/>
- 文件：`docs/demo.mp4`（1440×900，H.264 / yuv420p，25fps，约 40 秒，约 2.9MB），封面 `docs/demo-poster.jpg`
- 内容：选择「完整投顾五步法」→ 输入一句话目标 → 参数确认 → 客户画像追问 → 客户画像 / 刚性目标 / 产品短名单人工复核 → 结果展示 → 动态陪伴（模拟市场异动）→ 合规提示
- 说明：**离线 Stub 演示模式实录**（确定性演示数据，不调用外部模型，无需 API Key）；页面中的产品、行情、合同均为合成演示数据

---

## 后端架构

### 多 Agent 系统编排（主 Agent 与子 Agent 的交互）

![多 Agent 编排 · 主 Agent 与子 Agent 怎么配合（通俗版流程图）](docs/multi-agent-orchestration.png)

> 高清原图：[PNG](docs/multi-agent-orchestration.png) · [可编辑 SVG](docs/multi-agent-orchestration.svg)（2560×1560，与全局框架图同一风格；图中用通俗说法，不使用专业术语）

本系统的“主 Agent”不是另一个大模型，而是 **LangGraph 主图 / 陪伴图 + `routing.py` 确定性路由 + 共享 `AdvisoryState`**：它负责拆解流程、选择下一个子 Agent、决定何时暂停等人工、汇总结果并收尾。**子 Agent** 是用 LangChain 1.x `create_agent` 构建的 6 个岗位 Agent，各自只有一份 Skill 说明书、一组固定工具和一个 Pydantic 输出契约；它们不保存对话历史，也不直接互相调用。

#### 角色与交互协议

| 角色 | 实现 | 职责 |
| --- | --- | --- |
| 主 Agent（编排器） | LangGraph `StateGraph` 主图 / 陪伴图 + `routing.py` + `State` + `AsyncSqliteSaver` | 按流程调度子 Agent；把上游产物裁剪后打包成 JSON 任务；校验返回值；调用合规检查；在审批门处 `interrupt()` 暂停；维护状态、版本化产物与检查点 |
| 子 Agent（6 个） | `create_agent(model, tools, system_prompt=Skill, response_format=契约)` + 节点包装函数 | 在单岗位内自主调用工具、观察结果、提交结构化产物（或向用户追问） |
| 合规评审 | `compliance_check` 节点（词表 + 语义判定小模型 + 标准揭示注入） | 对每个子 Agent 的产物做三层合规检查，决定放行 / 退回 / 升级 |
| 人工 | 审批门节点（`interrupt` / `Command(resume=…)`） | 参数确认、画像 / 刚性目标 / 配置 / 短名单复核、再平衡确认、升级处理 |

**统一调用约定**（主 Agent → 子 Agent → 主 Agent）：

```python
result = sub_agent.invoke(
    {"messages": [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]},
    config={"callbacks": [AuditCallbackHandler(...)]},
)
artifact = result["structured_response"]   # 已由 Pydantic 契约校验
```

- **下发任务**：主 Agent 只把该岗位需要的上游字段拼成一条 JSON 用户消息（如配置岗位拿 `goals + goal_list_for_mapping + profile + market_state + review_comment + validation_errors`），不传其他岗位的对话历史；重做时把审核 / 校验意见一并带上。
- **子 Agent 内部循环**：LangChain tool-calling 循环（思考 → 选工具 → 填参数 → 调工具 → 观察结果 → 再思考），直到调用 `response_format` 工具提交结构化结果。
- **返回与校验**：节点把 `structured_response` 转成 Pydantic 对象，执行岗位校验 / 兜底，`store.save_artifact(...)` 落版本，返回状态增量给主 Agent。
- **过程可观测**：`AuditCallbackHandler` 把工具调用、返回、出错、模型响应写入审计表，同时通过 `get_stream_writer` 推送 SSE `custom` 事件，页面时间线实时可见。

**一次 `full_advisory` 的交互时序**：

```text
用户输入
  → [主 Agent] intake 子 Agent ──(IntakeResult)──▶ 缺字段? clarify(interrupt 追问) → 回到 intake
                                                  齐全? confirm_gate(interrupt 确认/修改/取消)
  → [主 Agent] 按 workflow_type 依次调度：profile → goals → allocation → screening
       对每个子 Agent：
         主 Agent 拼 JSON 任务 → 子 Agent（工具循环）→ structured_response
         → 节点校验 / 兜底 → save_artifact(draft)
         → compliance_check（三层）
              ├─ 不通过 → 带 review_comment 重调同一子 Agent（≤3 次）→ escalate(人工 retry/abort)
              ├─ 通过且需复核 → review_gate(interrupt：approve→下一个 / reject→带意见重做 / edit→校验后再合规)
              └─ 通过且无需复核 → 下一个子 Agent 或 finalize
  → [主 Agent] finalize：会话置 completed，发 completed 事件
```

**子 Agent 与主 Agent 的输入 / 输出一览**：

| 子 Agent | 主 Agent 传入 | 子 Agent 返回（契约） | 可调用工具 | 人工复核门 |
| --- | --- | --- | --- | --- |
| 需求接收 `intake` | `user_input` | `IntakeResult` | 无 | `param_confirm`（参数确认） |
| 客户画像 `profile` | `goal_input`、`profile_transcript`、`review_comment` | `ProfileAskResult`（`done` + `CustomerProfile` 或 `question`） | `risk_score`、`pii_scrub`、`compliance_check` | `profile_review`（必过） |
| 目标量化 `goals` | `goal_input`、`review_comment` | `GoalOutput` | `calculate_goal`、`compliance_check` | `rigid_goal_review`（刚性或超预算时） |
| 资产配置 `allocation` | `goals`、`goal_list_for_mapping`、`profile`、`market_state`、`review_comment`、`validation_errors` | `AllocationPlan` | `map_cockpit`、`split_risk_budget`、`core_satellite_ratio`、`stress_test`、`compliance_check` | `allocation_review`（目标跨舱位时） |
| 产品筛选 `screening` | `allocation`、`constraints`、`preselected_by_role`、`review_comment`、`validation_errors` | `ScreenedPortfolio` | `product_query`、`hard_filter`、`rank_products`、`contract_rag`、`contract_key_points`、`compliance_check` | `screening_review`（必过） |
| 动态陪伴 `companion` | `trigger`、`portfolio_snapshot`、`profile_summary`、`goals_summary`、`allocation_summary`、`screening_summary`、`validation_errors` | `CompanionReportEnvelope` | `portfolio_status`、`rebalance_calc`、`attribution_brinson`、`historical_analog`、`compliance_check` | `rebalance_confirm`（有 `action_list` 时） |

主 Agent 自身还负责两类“非子 Agent 节点”：`compliance_check`（合规评审）和 `gates`（追问、参数确认、复核、升级），以及首尾的 `finalize`。

#### 各子 Agent 的工作流程与能力

##### 1) 需求接收子 Agent（`intake`）

- **能力**：从自然语言抽取目标参数（目标名称、年限、当前费用、已准备资金、每月可投入、目标类型、刚性、可接受回撤），完成单位换算；缺字段时一次只问一个最关键的问题；根据用户表述判断 `workflow_type`；只抽明确说的信息、不编造；表单 / 接口直接传入 `goal_input` 时跳过模型。
- **工作流程**：
  1. 主 Agent 把 `{"user_input": ...}` 交给子 Agent（无工具，直接按提示词规则抽取）；
  2. 返回 `IntakeResult`：`goal_input` 完整且无缺失 → 主 Agent 进入 `confirm_gate` 参数确认；否则把 `missing_fields` 与 `clarification_question` 交给 `clarify` 节点暂停追问；
  3. 用户回答后以 `[补充] ...` 追加到 `user_input`，主 Agent 重新调度本子 Agent；
  4. 参数确认卡可确认 / 修改后再次确认 / 取消；通过后进入画像或目标量化。
- **输入 / 输出**：`user_input` → `IntakeResult`。
- **稳定性**：最多 2 次尝试；离线切换为规则版 `StubIntakeAgent`。

##### 2) 客户画像子 Agent（`profile`）

- **能力**：多轮 KYC 追问并整理画像——基本情况、风险画像（风险评分 / 可接受回撤 / 投资经验 / 行为偏差）、约束画像（禁止品类、流动性需求、币种需求、ESG 偏好）、目标画像、待确认问题；调用风险评分与敏感信息脱敏工具；用禁用词工具自检。
- **工作流程**：
  1. 主 Agent 传入 `goal_input`、已有 `profile_transcript`（历史问答）与 `review_comment`；
  2. 子 Agent 判断信息够不够：不够 → 返回 `ProfileAskResult(done=False, question=...)`；够了 → 返回 `ProfileAskResult(done=True, profile=CustomerProfile)`；
  3. 不够时：主 Agent 进 `profile_wait` 节点 `interrupt` 展示问题，用户回答后把 `{question, answer}` 追加进记录，再调度本子 Agent；
  4. 够了时：保存 `profile` 产物（状态 `pending_review`）→ 合规检查 → `profile_review` 审批门（不同意则清空画像并带意见重新追问）。
- **输入 / 输出**：`goal_input` + `profile_transcript` + `review_comment` → `ProfileAskResult`。
- **审批门**：`profile_review`（必过）。
- **稳定性**：最多 2 次尝试；离线用 `StubProfileAgent`。

##### 3) 目标量化子 Agent（`goals`）

- **能力**：调用确定性计算工具算未来目标金额（含通胀）、当前缺口、所需年化收益率、风险预算上限、是否在预算内；给出低收益情景与替代方案（提高月投 / 延长期限 / 降低目标）、敏感性分析、关键假设与警告；支持多目标。
- **工作流程**：
  1. 主 Agent 传入确认后的 `goal_input` 与 `review_comment`；
  2. 子 Agent 循环调用 `calculate_goal` 计算每个目标、调用 `compliance_check` 自检，提交 `GoalOutput`；
  3. 主 Agent 保存 `goal_quantification` 产物 → 合规检查 → 若存在刚性目标或超风险预算 → `rigid_goal_review` 审批门，否则直接完成或进入下一岗位；
  4. 若审批被驳回，带 `review_comment` 重新调度本子 Agent；人工修订后重新走合规检查。
- **输入 / 输出**：`goal_input` + `review_comment` → `GoalOutput`。
- **审批门**：`rigid_goal_review`（刚性 / 超预算时）。
- **稳定性**：最多 2 次尝试；离线用 `StubGoalAgent` 按公式生成。

##### 4) 资产配置子 Agent（`allocation`）

- **能力**：把目标映射到舱位，拆风险预算，计算核心-卫星比例，做压力测试（市场下跌 10%/20%/30% 估算回撤）；产出各舱比例、资产类别、关联目标、预期收益区间（标注非收益承诺）、估算最大回撤、流动性储备、约束校验、配置逻辑推演。
- **工作流程**：
  1. 主 Agent 先准备 `market_state`（状态中没有则调用市场状态工具），并传入 `goals`、`goal_list_for_mapping`、`profile`、`review_comment`；
  2. 子 Agent 调工具循环 → 提交 `AllocationPlan`；
  3. 主 Agent 用校验函数检查：各舱合计 100%、舱内资产类别合计 100%、汇总校验为 1、每个目标有归属；不通过则带 `validation_errors` 重试一轮；
  4. 两轮仍失败 → `StubAllocationAgent` 兜底（审计 `agent_fallback`，模型标记 `+stub-fallback`）；
  5. 保存 `allocation` 产物 → 合规检查 → 有目标跨多个舱位 → `allocation_review` 审批门。
- **输入 / 输出**：`goals`、`goal_list_for_mapping`、`profile`、`market_state`、`review_comment`、`validation_errors` → `AllocationPlan`。
- **审批门**：`allocation_review`（跨舱位依赖时）。
- **稳定性**：两轮重试 + 校验回灌 + 确定性兜底。

##### 5) 产品筛选子 Agent（`screening`）

- **能力**：在配置方案给定的每个“舱位 × 资产类别”中挑出 1–3 只产品短名单（主推 + 备选），附指标与合同三要点；记录被剔除产品及原因；禁止编造产品代码或指标。
- **工作流程**：
  1. 主 Agent 先算出 `preselected_by_role`（确定性硬筛 + 排序后的候选池与合同要点）和约束（回撤容忍、禁止品类、流动性、币种需求），连同 `allocation`、`review_comment` 一起传入；
  2. 子 Agent 在候选池内调用查询 / 筛选 / 排序 / 合同检索 / 合同要点工具，提交 `ScreenedPortfolio`；
  3. 主 Agent 运行 `enrich_screened_portfolio`：校验代码在产品库中、回撤不超过容忍度、每类 ≤3 只，并用产品库真实数据重写指标 / 合同要点 / 中性选择逻辑；不合格的名单按固定规则重建并生成 `excluded_log`；
  4. 校验不通过带 `validation_errors` 重试一轮；两轮失败 `StubScreeningAgent` 兜底；
  5. 保存 `screening` 产物 → 合规检查 → `screening_review` 审批门（必过）。
- **输入 / 输出**：`allocation`、`constraints`、`preselected_by_role`、`review_comment`、`validation_errors` → `ScreenedPortfolio`。
- **审批门**：`screening_review`（必过）。
- **稳定性**：两轮重试 + 确定性净化 / 重建 + 兜底并标注。

##### 6) 动态陪伴子 Agent（`companion`，独立编排图）

- **能力**：按三种触发生成三类报告之一——市场异动（事件触发）→ 市场异动解读；持仓偏离 ≥±5%（阈值触发）→ 纪律提醒 + 再平衡清单；季度 / 年度（定时触发）→ 定期复盘报告；读取主会话最新上游产物作为上下文；只新增 `companion_report`，不改写上游产物与父会话状态。
- **工作流程**：
  1. 触发入口（模拟按钮 / 定时器 / API）创建 `trigger_id`（幂等，重复 409），调度独立陪伴图；
  2. 主 Agent（陪伴图）`trigger_load` 节点读取主会话最新 `profile / goals / allocation / screening`；
  3. 子 Agent 接收 `trigger`、`portfolio_snapshot`、各项摘要，调用组合现状 / 再平衡 / 归因 / 历史类比 / 自检工具，提交 `CompanionReportEnvelope`；
  4. 主 Agent 校验 `report_type` 与触发类型一致，并用对应报告模型校验；`_normalize_report` 统一字段、缺的解读用工具回填；失败重试一轮，再失败 `StubCompanionAgent` 兜底；
  5. 保存 `companion_report` 产物 → 合规检查 → 若 `action_list` 非空 → `companion_gate`（`rebalance_confirm`）人工确认 → `finalize_report` 归档；无操作清单直接归档。
- **输入 / 输出**：触发信息 + 持仓快照 + 上游摘要 → `CompanionReportEnvelope`。
- **审批门**：`rebalance_confirm`（有操作清单时）。
- **稳定性**：两轮重试 + 字段规范化回填 + 确定性兜底。

> **说明**：本项目中的“主 Agent”是 **LangGraph 图 + 确定性路由**，不是 LLM 主管；子 Agent 之间不直接对话，也不做 LLM 自主 Handoff，所有交接都通过共享状态里的结构化产物和代码规则完成。这样流程可控、可审计，也便于用 `StubAgent` 替换真实模型做离线测试。

### 多智能体图（LangGraph）

主图（投顾分析）：

![投顾主图 · LangGraph 多智能体编排](docs/multi-agent-graph.png)

> 高清原图：[PNG](docs/multi-agent-graph.png) · [可编辑 SVG](docs/multi-agent-graph.svg)

- `quick_goal` 生产者顺序：`goals`。
- `full_advisory` 生产者顺序：`profile → goals → allocation → screening`。
- `review_gate` 的审批门名称按生产者决定：`profile_review`、`rigid_goal_review`、`allocation_review`、`screening_review`（陪伴图为 `rebalance_confirm`）。

动态陪伴图（独立 `StateGraph`，与主图共用 checkpointer，但只追加新的 `companion_report` artifact）：图中底部轨道展示了完整链路 —— `trigger_load → companion → compliance_check → [companion_gate 仅当 action_list 非空] → finalize → END`。

### 分层架构

![分层架构 · 从交互页面到多智能体内核](docs/layered-architecture.png)

> 高清原图：[PNG](docs/layered-architecture.png) · [可编辑 SVG](docs/layered-architecture.svg)

### 后端模块职责

| 模块 | 职责 |
| --- | --- |
| `server/app.py` | FastAPI 应用工厂、全部路由、鉴权中间件与角色校验、SSE 端点、报告 / 指标接口、静态页面挂载、lifespan 启动 store / 图 / 调度器 |
| `server/runner.py` | `pump()` 在后台执行图并消费 `tasks / updates / custom` 流；`translate()` 把 LangGraph 流块翻译为统一事件并落审计 |
| `server/bus.py` | 进程内事件总线：单调 `seq`、有界历史（500 条）用于回放、订阅队列 fan-out |
| `server/companion.py` | 陪伴图的后台任务、按 `trigger_id` 幂等启动、挂起中断查询与恢复 |
| `server/scheduler.py` | APScheduler 定时触发（季度 / 年度 cron，支持秒级演示），同日去重 |
| `server/auth.py` | PBKDF2-HMAC-SHA256 密码哈希、用户 / token 管理、Cookie 与 Bearer 鉴权 |
| `server/report.py` | 独立可打印 HTML 报告渲染（五部分 + 合规提示 + 免责声明） |
| `wealth_agent/graph.py` | 主图 `build_graph` 与陪伴图 `build_companion_graph` 装配（节点、条件边、checkpointer） |
| `wealth_agent/routing.py` | 确定性路由：下一生产者、是否需要人工复核、审批门名称、合规失败重试 / 升级规则 |
| `wealth_agent/nodes/*` | 各生产者（intake / profile / goals / allocation / screening / companion）、`compliance_check`、审批门 `gates`，含重试与 Stub 兜底 |
| `wealth_agent/tools/*` | 确定性 `@tool`：金融计算、合规词表、PII 脱敏 / 风险评分、配置、筛选、陪伴工具 |
| `wealth_agent/contracts/*` | Pydantic 输入 / 输出契约与标准合规揭示模板 |
| `wealth_agent/callbacks.py` | LangChain 回调：把工具调用 / 返回 / 错误 / 模型响应写审计，并通过 `get_stream_writer` 推送 SSE `custom` 事件 |
| `wealth_agent/db.py` | SQLite `Store`：会话、消息、artifact 多版本、审计、触发器、陪伴运行、用户、token；WAL + 跨线程锁 |

### 一次完整分析的后端请求链路

1. **创建会话** `POST /api/sessions`：选择流程（`quick_goal` / `full_advisory`），写入 `sessions` 表，返回 `session_id`（同时作为图执行的 `thread_id`）。
2. **提交输入** `POST /api/sessions/{sid}/run`：参数校验后 `asyncio.create_task(runner.pump(...))` 在后台启动，接口立即返回 `202`；前端随后打开 SSE 订阅。
3. **推进图并翻译事件** `runner.pump()`：以 `graph.astream(..., stream_mode=["tasks", "updates", "custom"])` 驱动 LangGraph；`callbacks.py` 通过 `get_stream_writer` 把工具调用 / 返回接入 `custom` 流；`translate()` 统一翻译为 `run_start`、`session_status`、`node_start` / `node_end`、`tool_call` / `tool_result`、`artifact`、`compliance_result`、`approval_required`、`question`、`review_decision`、`completed` / `failed` 等事件。
4. **事件总线与审计** `bus.publish()`：为事件分配单调递增 `seq`，写入有界历史并 fan-out 给 SSE 订阅者；同时 `Store.log()` 写入审计表。SSE `/events?after=seq` 先回放历史再持续推送；`/state` 返回 `last_seq`，刷新后的页面据此续订，不重放旧事件。
5. **中断与恢复**：遇到 `interrupt()` 时图挂起，`pump` 发出 `approval_required` / `question` 并结束本轮；前端 `POST /resume` 构造 `Command(resume=payload)` 从 checkpoint 恢复同一线程继续执行（approve / reject / edit / cancel / answer）。
6. **产物版本化与收尾**：生产者产物以 `artifact` 事件推送并写入 `artifacts` 表（`draft → pending_review → approved / rejected / superseded`，同名多版本）；`finalize` 将会话置为 `completed`。

### 后端关键机制

| 机制 | 实现 |
| --- | --- |
| 确定性编排 | `routing.py` 决定下一生产者、是否需要人工复核与审批门名称；LLM 只产出符合契约的产物，不控制流程走向 |
| 结构化输出 + 降级 | `create_agent(response_format=PydanticModel)` 校验；节点内失败重试，最终失败回退确定性 Stub 并写 `agent_fallback` 审计，产物 `model` 标记 `+stub-fallback` |
| 人在环（HITL） | LangGraph `interrupt()` + `Command(resume=…)`；审批门覆盖画像、刚性目标、配置方案、产品短名单、再平衡确认 |
| 三层合规硬门 | ① 禁用话术词表 + 否定语境豁免 → ② LLM 语义判定（fail-closed，异常降级人工）→ ③ 注入标准揭示 / 免责声明；不通过则回生产者重做，超过上限 `escalate` 升级人工 |
| 事件流可靠性 | 事件带单调 `seq`；`/events?after=N` 历史回放 + 实时队列；`/state.last_seq` 让恢复页面只订阅新事件 |
| 产物状态机 | `draft` → `pending_review`（需人工门）→ `approved` / `rejected` / `superseded`，每次重做生成新版本 |
| 并发与线程安全 | SQLite WAL + `check_same_thread=False` + 锁；同步节点在线程池执行；会话与陪伴任务各自独立后台任务 |
| 幂等 | `trigger_id` 重复请求返回 `409`；定时触发同一触发器同日去重；`companion_runs` 记录运行状态 |
| 认证与角色 | PBKDF2 密码哈希 + 随机 token（HttpOnly Cookie / Bearer）；`client` 仅可发起、回答与参数确认，审批与运营接口仅 `advisor`；审批记录写入真实显示名 |
| 运维可观测 | 全量 `audit` 表、`GET /api/metrics` 聚合、`scripts/backup.py` SQLite 在线备份、`scripts/metrics.py` |

### 后端调用示例（curl）

```bash
# 1) 创建会话（完整投顾五步法）
curl -X POST http://127.0.0.1:8000/api/sessions \
  -H "Content-Type: application/json" \
  -d '{"client_name":"示例客户","workflow_type":"full_advisory"}'

# 2) 提交自然语言目标：异步执行，立即返回 202
curl -X POST http://127.0.0.1:8000/api/sessions/<SID>/run \
  -H "Content-Type: application/json" \
  -d '{"type":"input","payload":{"text":"女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%。"}}'

# 3) 查询当前状态与待处理中断（参数确认 / 追问 / 审批门）
curl http://127.0.0.1:8000/api/sessions/<SID>/state

# 4) 回放全部事件快照 / 实时订阅 SSE
curl "http://127.0.0.1:8000/api/sessions/<SID>/events?replay=1"
curl -N "http://127.0.0.1:8000/api/sessions/<SID>/events"

# 5) 审批通过（或 reject / edit / answer），从 checkpoint 继续执行
curl -X POST http://127.0.0.1:8000/api/sessions/<SID>/resume \
  -H "Content-Type: application/json" \
  -d '{"type":"resume","payload":{"action":"approve"}}'
```

---

## 快速开始

环境要求：**Python 3.11+**（开发与测试使用 3.11）。无需数据库服务，SQLite 文件自动创建；无需 API Key 即可离线演示。

```bash
# 1. 创建虚拟环境并安装依赖
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 2. 检查环境（不强依赖 Key）
python -m wealth_agent doctor

# 3. 离线跑一遍完整目标量化图（使用确定性 StubAgent，不调用任何外部 API）
python -m wealth_agent demo
```

Windows 下也可以用 `run.cmd demo`（等价于 `python -m wealth_agent demo`）。

### 启动交互页面

```bash
python -m uvicorn server.app:app --host 127.0.0.1 --port 8000
# 浏览器打开 http://127.0.0.1:8000/
```

- 未设置 `WEALTH_LLM_API_KEY`（或 `WEALTH_FAKE_MODEL=1`）时，服务自动使用离线 StubAgent。
- 配置 `.env` 后自动调用真实模型；页面顶栏会显示模型与 Skill 版本。
- 默认免登录（`WEALTH_AUTH_REQUIRED=0`），便于本地演示；登录与角色见下文。

### 接入真实模型

默认使用**阿里云百炼 DashScope 的 OpenAI 兼容接口**（主模型 `qwen-plus`，合规判定模型 `qwen-flash`）。复制模板并填入自己的 Key：

```bash
cp .env.example .env    # Windows PowerShell: Copy-Item .env.example .env
```

```dotenv
WEALTH_LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
WEALTH_LLM_API_KEY=sk-your-dashscope-key-here
WEALTH_LLM_MODEL=qwen-plus
WEALTH_LLM_JUDGE_MODEL=qwen-flash
WEALTH_LLM_TEMPERATURE=0.2
WEALTH_LLM_MAX_TOKENS=8192
```

然后：

```bash
python -m wealth_agent demo --llm openai --verbose
```

换成其他兼容服务只需改 `WEALTH_LLM_BASE_URL` / `WEALTH_LLM_API_KEY` / `WEALTH_LLM_MODEL`：要求实现 `POST {base_url}/chat/completions`，支持 `tools` / `tool_calls` 与 OpenAI 消息格式。

> `.env` 已被 `.gitignore` 忽略，请勿提交；也不要使用真实客户的个人信息。

---

## 页面演示怎么走

页面三栏：**① 输入**（聊天框 + 可选的精确表单）→ **② 分析过程**（步骤条 + 追问/确认/审批卡片 + 事件时间线）→ **③ 分析结果**（画像 / 目标量化 / 配置方案 / 产品短名单 / 动态陪伴报告，逐块累积）。

1. 顶部流程下拉框选择 **「完整投顾五步法」**（或「快捷目标量化」）。
2. 左栏输入示例并发送（Ctrl+Enter）：

   > 女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%。

3. 中间出现 **「参数确认」** 卡片，可修改字段，点 **「确认并开始分析」**。
4. 步骤条与时间线实时更新：节点开始/完成、工具调用、合规检查、产物版本。
5. 依次出现 **待审批卡片**（客户画像复核、刚性目标复核、配置方案复核、产品短名单复核等）：可 **「同意并继续」**、填写意见后 **「驳回重做」**，或展开 **「修改 JSON（人工修订）」** 后再提交。
6. 完成后在右栏查看各结果块；点顶栏 **「导出报告」** 打开可打印的独立 HTML（Ctrl+P 可另存为 PDF）。
7. 配置方案产出后，右栏顶部出现 **「动态陪伴（模拟触发）」** 工具条：**模拟市场异动 / 模拟持仓偏离 / 模拟季度复盘**。其中“模拟持仓偏离”会生成再平衡清单并弹出「再平衡确认」审批卡。

> 真实模型下每个节点可能需要十几秒到几十秒；某步模型未能返回合法结构化输出时会自动重试，仍失败则由确定性兜底继续，并在审计中记录 `agent_fallback`。

---

## 配置项

全部通过环境变量或项目根目录 `.env` 配置（已存在的环境变量优先）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WEALTH_LLM_BASE_URL` | DashScope 兼容模式地址 | OpenAI 兼容接口地址 |
| `WEALTH_LLM_API_KEY` | 空 | 为空则使用离线 StubAgent；**不要提交到仓库** |
| `WEALTH_LLM_MODEL` | `qwen-plus` | 主模型 |
| `WEALTH_LLM_JUDGE_MODEL` | `qwen-flash` | 合规语义判定模型（`qwen-turbo` 在部分账号不可用） |
| `WEALTH_LLM_TEMPERATURE` | `0.2` | 采样温度 |
| `WEALTH_LLM_MAX_TOKENS` | `8192` | 单次最大输出 token |
| `WEALTH_FAKE_MODEL` | `0` | 设为 `1` 强制使用确定性 StubAgent |
| `WEALTH_DB_PATH` | `wealth_agent.db` | 业务库（会话 / artifact / 审计 / 用户 / 触发器） |
| `WEALTH_CHECKPOINT_PATH` | `checkpoints.db` | LangGraph 检查点库 |
| `WEALTH_SERVER_HOST` / `WEALTH_SERVER_PORT` | `127.0.0.1` / `8000` | 服务地址提示（uvicorn 启动参数为准） |
| `WEALTH_AUTH_REQUIRED` | `0` | `1` 开启登录门禁与角色 |
| `WEALTH_ADVISOR_USERNAME` / `WEALTH_ADVISOR_PASSWORD` | `advisor` / `advisor123` | 首次启动创建的演示顾问账号（**部署前修改**） |
| `WEALTH_CLIENT_USERNAME` / `WEALTH_CLIENT_PASSWORD` | `client` / `client123` | 首次启动创建的演示客户账号（**部署前修改**） |
| `WEALTH_PRODUCTS_PATH` | `data/products.json` | 可指向同步后的产品 JSON（外部数据覆盖） |
| `WEALTH_MARKET_STATE_URL` | 空 | 可指向行情/估值 HTTP JSON（5 秒超时，失败回退本地样例并标记 `degraded_to_local_sample`） |

---

## CLI 命令

| 命令 | 作用 |
| --- | --- |
| `python -m wealth_agent doctor` | 检查 Python、依赖、Skill、数据库、Key 配置 |
| `python -m wealth_agent demo [--llm fake\|openai] [--verbose]` | 用内置教育金案例跑完整图（默认 `fake` 离线 Stub） |
| `python -m wealth_agent interview [--llm fake\|openai]` | 交互式录入一个目标并运行 |
| `python -m wealth_agent run --input examples/education_case.json [--llm fake\|openai] [--verbose]` | 运行一个 JSON 案例；`examples/two_goals_case.json` 为双目标示例 |
| `python -m wealth_agent sessions [--limit N]` | 列出历史会话 |
| `python -m wealth_agent show <会话ID>` | 查看会话的 artifact |
| `python -m wealth_agent audit <会话ID> [--full]` | 查看审计日志（模型决定、工具调用、合规结果等） |
| `python -m wealth_agent schema --which input\|output` | 打印输入/输出 JSON Schema |

---

## HTTP API 概览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查与当前模型名 |
| POST | `/api/auth/login` · `/api/auth/logout` · GET `/api/auth/me` | 登录（`{username, password}`，写入 HttpOnly Cookie）、退出、当前登录状态 |
| POST | `/api/sessions` | 创建会话（`{client_name?, workflow_type?: "quick_goal" \| "full_advisory"}`） |
| POST | `/api/sessions/{sid}/run` | 启动运行（`{type:"input", payload:{text:"..."}}` 或 `payload:{goal_input:{...}}`） |
| POST | `/api/sessions/{sid}/resume` | 恢复中断（`{type:"resume", payload:{answer} \| {action:"approve"\|"reject"\|"edit"\|"cancel"\|"retry", ...}}`） |
| GET | `/api/sessions/{sid}/state` | 当前状态、产物、待处理中断（用于刷新恢复） |
| GET | `/api/sessions/{sid}/events[?after=seq]` | SSE 事件流（带序号、历史回放、增量续传） |
| GET | `/api/sessions` · `/api/sessions/{sid}/artifacts` · `/api/sessions/{sid}/audit` | 会话列表、产物版本、审计日志 |
| GET | `/api/sessions/{sid}/report?format=html` | 导出独立可打印 HTML 报告 |
| POST | `/api/events/market` | 事件触发：模拟市场异动 → 生成陪伴报告（advisor） |
| POST | `/api/sessions/{sid}/portfolio` | 阈值触发：模拟持仓偏离 → 生成纪律提醒（advisor） |
| POST / GET / DELETE / POST | `/api/triggers` · `/api/triggers/{id}` · `/api/triggers/{id}/fire` | 定时触发器管理、触发（advisor） |
| GET | `/api/sessions/{sid}/companion_runs` | 陪伴运行记录 |
| GET | `/api/metrics` | 运维指标聚合（advisor） |

> 开启 `WEALTH_AUTH_REQUIRED=1` 后，除 `/`、静态资源、`/api/health`、`/api/auth/*` 外的接口均需登录；标记 `advisor` 的接口仅顾问角色可访问（否则 `403 advisor_required`）。

---

## 动态陪伴（L4）

- **事件触发**：`POST /api/events/market` → `Market_Volatility_Interpretation`（定性归因 / 历史对标 / 持仓影响 / 应对建议）。
- **阈值触发**：`POST /api/sessions/{sid}/portfolio` → 根据配置方案舱位构造 ±8% 偏离演示持仓；偏离 ≥ ±5% 时生成 `Discipline_Reminder` 再平衡清单，并进入 `rebalance_confirm` 审批门。
- **定时触发**：创建触发器后由 APScheduler 按季度/年度 cron 调度（`rule.interval_seconds` 可用于秒级演示）；同一 `trigger_id` 重复请求返回 409，同一触发器同日去重。
- 工具（`wealth_agent/tools/companion_tools.py`）：`portfolio_status`、`rebalance_calc`、`attribution_brinson`、`historical_analog`；历史事件样例在 `data/historical_events.json`。
- 陪伴图不修改上游 artifact，只新增 `companion_report`（多版本），也不改写父会话状态。
- 代码侧会对报告做规范化（固定字段、由确定性工具回填再平衡明细与操作清单），并对接三层合规检查。

---

## 登录与角色（L5）

在 `.env` 中设置 `WEALTH_AUTH_REQUIRED=1` 并重启服务：

- 密码以 PBKDF2-HMAC-SHA256（随机盐）哈希存储；登录后签发不透明 token 写入 HttpOnly Cookie `wealth_auth`（7 天），也支持 `Authorization: Bearer <token>`。
- 首次启动且 `users` 表为空时自动创建演示账号 `advisor / advisor123`（顾问）与 `client / client123`（客户）；可用环境变量覆盖；新增用户用 `python scripts/create_user.py <username> <password> --role advisor|client --name 显示名`。
- 权限：`client` 可发起分析、回答追问、做参数确认（`param_confirm`）、查看与导出报告；**所有审批门与运营接口仅 `advisor` 可操作**。审批记录 `audit.approval_decision.decided_by` 写入真实用户的显示名。
- 页面：顶栏显示用户徽标 / 登录 / 退出；客户视角隐藏“修改 JSON”、原始 JSON 详情、动态陪伴工具条与审批按钮（审批卡提示“需持牌顾问处理”）。

---

## 运维脚本与部署

```bash
# 在线备份 wealth_agent.db 与 checkpoints.db（SQLite online backup API）
python scripts/backup.py --out ./backups/wealth

# 运维指标（与 GET /api/metrics 同一份数据）
python scripts/metrics.py

# 创建本地登录用户
python scripts/create_user.py alice 'strong-password' --role client --name 客户甲
```

- 部署样例见 `deploy/wealth-agent.service.example`（systemd）与 `deploy/nginx.conf.example`（反向代理）。
- nginx 反代必须关闭缓冲（`proxy_buffering off`）并设置较长的 `proxy_read_timeout`，否则 SSE 实时推送会被缓存。
- SQLite 场景建议单 worker 运行：`uvicorn server.app:app --host 127.0.0.1 --port 8000`，并定期执行备份脚本。
- 对外部署前务必：设置 `WEALTH_AUTH_REQUIRED=1`、修改默认演示密码、加 HTTPS、限制访问来源。

### Docker 与在线演示部署（Render 免费版 / Hugging Face Spaces）

仓库提供 [Dockerfile](Dockerfile)，默认以**离线 Stub 模式**运行（`WEALTH_FAKE_MODEL=1`，无需 API Key，不调用外部模型；端口读 `$PORT`，默认 7860）：

```bash
docker build -t wealth-agent .
docker run --rm -p 7860:7860 wealth-agent
# 打开 http://127.0.0.1:7860/
```

**Render 免费 Web Service**：根目录已带 [`render.yaml`](render.yaml)（free 计划、512MB、闲置会休眠、冷启动约 30–60 秒），点下面按钮登录 Render 即可按模板创建：

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/renmengjie99-cell/langchain-based-multi-agent-wealth-management-system)

**Hugging Face Spaces（Docker SDK）**：Space 用的 README 模板见 [`deploy/huggingface/README.md`](deploy/huggingface/README.md)（含 `sdk: docker` 与 `app_port: 7860` front matter）。注意：截至 2026-12，Hugging Face 对免费账号不再开放 Docker / Gradio Space（需要 PRO 订阅）；有订阅时将该 README 作为 Space 仓库根目录的 `README.md`，连同 `Dockerfile` 及运行所需目录一起推送即可。公开演示建议保持 Stub 离线模式，**不要把真实模型 Key 放进公共空间**。

---

## 测试

```bash
pytest -q
```

- 共 79 个测试，**全部离线运行**：使用 StubAgent、本地假 HTTP 服务与 `tests/fakes.py`，不需要 API Key 或网络。
- 覆盖：金融计算回代、合规词表与语义层判定、SQLite 版本化与审计、各节点图流程、中断/恢复/审批门（同意/驳回/修改）、完整五步法、三类陪伴图与工具、SSE 事件流、FastAPI 接口、登录/角色/报告导出/指标/备份脚本等。
- GitHub Actions（`.github/workflows/ci.yml`）在 Python 3.11 / 3.12 上运行同一套测试。

---

## 目录结构

```text
wealth-agent/
├── wealth_agent/              # 核心包
│   ├── graph.py               # 主图 + 陪伴图装配
│   ├── routing.py             # 确定性路由、审批门规则
│   ├── state.py               # AdvisoryState 定义
│   ├── config.py / llm.py     # 配置加载与 OpenAI 兼容模型适配
│   ├── compliance.py          # 禁用话术词表与否定语境豁免
│   ├── mock_agents.py         # 无 Key 可用的确定性 StubAgent
│   ├── skill.py / db.py / callbacks.py / cli.py / finance.py / models.py
│   ├── nodes/                 # intake, goals, profile, allocation, screening, compliance, gates, companion
│   ├── tools/                 # finance, compliance, safety, allocation, screening, companion
│   └── contracts/             # 各步骤输入/输出 Pydantic 契约
├── server/                    # FastAPI：API、SSE、陪伴运行、调度、鉴权、报告导出
├── web/                       # 原生 HTML/CSS/JS 单页（ECharts 走 CDN）
├── skills/                    # 可版本化 Skill（SKILL.md + manifest.yml）
├── data/                      # 合成演示数据（产品、合同节选、市场状态、历史事件）
├── examples/                  # CLI 示例输入 JSON
├── scripts/                   # backup.py / metrics.py / create_user.py
├── deploy/                    # systemd / nginx / Hugging Face Space README 模板
├── tests/                     # pytest 测试（离线）
├── docs/                      # GitHub Pages 演示页（index.html、demo.mp4、封面）与页面截图
├── .github/                   # CI 与 Issue/PR 模板
├── Dockerfile / .dockerignore / render.yaml  # 离线 Stub 演示镜像与 Render 免费部署模板
├── .env.example
├── requirements.txt           # 依赖范围；requirements.lock.txt 为开发机精确锁定快照
├── run.cmd
├── LICENSE
├── SECURITY.md
├── CONTRIBUTING.md
└── CHANGELOG.md
```

---

## 数据与内容声明

- `data/` 下全部为**合成演示数据**：产品名称、指标、合同节选均为虚构（详见 `data/README.md`），不构成任何真实产品信息或投资依据。
- `skills/` 下的规则文档是作者为演示多 Agent 流程整理的学习用规则摘要，仅用于本项目演示；如其中引用了学习资料内容，版权归原作者/机构所有，商用前请自行确认授权。
- 本项目是一个学习/作品性质的技术原型，不代表任何金融机构，与任何真实产品、机构无关。

---

## 已知限制与路线图

**已知限制**

- 不接真实交易，也不下单。
- 产品库、行情、合同均为本地样例；真实产品库 API、实时行情源、合同向量库（RAG）尚未接入（仅留有 `WEALTH_PRODUCTS_PATH` / `WEALTH_MARKET_STATE_URL` 两个替换口）。
- 语义合规判定依赖 LLM，可能误判/漏判；模型输出格式不稳定时依赖重试与确定性 Stub 兜底（审计中记录 `agent_fallback`）。
- SQLite 单机存储，仅适合单 worker / 小规模演示；多租户与生产级监控未做。
- 前端为原生单页，仅通过 HTTP/SSE 测试，未做浏览器自动化测试；ECharts 走 CDN，离线环境图表不可用。
- APScheduler 长周期 cron 未做长时间运行验证。

**路线图（按需）**

- 接入真实产品库/行情 API 与合同 RAG（如 Zilliz + DashScope embedding）。
- 评测集与自动化 Eval 脚本、CI 中加入端到端回归。
- 结构化日志与告警、更多部署样例。
- 真正的多用户/多租户隔离与权限细分。

---

## 合规与安全声明

- 这是一个**技术原型**，不是可以直接对客上线的投顾系统。
- 所有收益率、目标金额均为基于明示假设的数学推演，不是收益预测，不构成任何承诺或担保。
- `risk_return_ceiling` 等阈值是原型启发式，生产使用前必须用公司资本市场假设和历史回测校准。
- 真实上线前需要：持牌顾问复核、合规审查、数据脱敏、权限控制、审计留痕、模型评测与故障降级。
- **不要**把真实客户身份证号、银行卡号、手机号放进 Prompt；**不要**把原型连接真实交易系统。
- 安全报告方式见 [SECURITY.md](SECURITY.md)。

---

## License

[MIT](LICENSE) © 2026 Mengjie Ren
