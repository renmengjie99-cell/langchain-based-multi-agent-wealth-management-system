---
title: LangChain-based Multi-Agent Wealth Management System
emoji: 💰
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: LangChain 多智能体财富管理系统（离线演示）
---

# LangChain 多智能体财富管理系统 · 在线演示

> **技术原型，仅供学习与演示，不构成任何投资建议或收益承诺，也不连接任何真实交易系统。**

基于 **LangChain 1.x + LangGraph + FastAPI + SSE** 的财富管理多 Agent 原型：自然语言输入 → 槽位抽取与追问 → 参数确认 → 客户画像 → 目标量化 → 资产配置 → 产品筛选 → 三层合规检查 → 人工审批门 → 版本化结果与审计；另含独立的「动态陪伴」图（事件 / 阈值 / 定时三类触发报告）、本地登录角色、可打印 HTML 报告导出。

![页面总览](docs/screenshots/overview.png)

## 这个在线演示怎么用

1. 顶部流程下拉框选 **「完整投顾五步法」**（或「快捷目标量化」）。
2. 在左栏输入示例并发送：

   > 女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%。

3. 中间出现「参数确认」卡片 → 点 **「确认并开始分析」**；如有追问，在卡片里回答。
4. 之后依次出现「待审批」卡片（客户画像复核 → 刚性目标复核 → 配置方案复核 → 产品短名单复核），逐步点 **「同意并继续」**。
5. 右栏会逐步出现客户画像、目标量化、配置方案、产品短名单；点顶栏 **「导出报告」** 可打开可打印的 HTML 报告。
6. 配置方案产出后，右栏顶部「动态陪伴（模拟触发）」工具条可点 **模拟市场异动 / 模拟持仓偏离 / 模拟季度复盘**。

更多说明、架构与 CLI 用法见 GitHub 仓库：
**https://github.com/renmengjie99-cell/langchain-based-multi-agent-wealth-management-system**

## 说明：离线演示模式（StubAgent）

- 本 Space 以 `WEALTH_FAKE_MODEL=1` 运行，**不调用任何外部大模型 API**，不需要 API Key，也不产生费用。
- 所有分析结果由内置的确定性 `StubAgent` 生成，走的是与真实模型相同的图流程、工具协议、Schema 校验、合规检查与审计流程；内容仅用于演示，不是真实投顾意见。
- `data/` 下的产品、合同节选、行情、历史事件均为合成演示数据。
- 演示数据存放在 Space 的临时磁盘，**重启后会清空**。
- 演示未开启登录（`WEALTH_AUTH_REQUIRED=0`）；如需体验角色权限，可参考 GitHub 仓库 README 在本地以 `WEALTH_AUTH_REQUIRED=1` 运行。

## License

MIT
