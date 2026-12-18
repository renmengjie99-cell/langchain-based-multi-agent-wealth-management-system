# 更新日志

## v0.2.0（2026-12-18）首个公开版本

- **L0 基础**：从手写 Agent 循环迁移到 LangChain 1.x（`create_agent`）+ LangGraph（`StateGraph` / `interrupt` / `AsyncSqliteSaver`）；确定性 StubAgent 离线可跑；artifact 版本化与审计落 SQLite。
- **L1–L2 交互页面与中断审批**：FastAPI 服务 + SSE 实时事件流（带序号与历史回放）+ 原生 HTML/CSS/JS 三栏页面；自然语言槽位抽取、追问、参数确认、审批门（同意 / 驳回 / 修改 JSON）。
- **L3 完整投顾五步法**：客户画像 → 目标量化 → 配置方案 → 产品筛选 → 合规检查 → 人工复核；新增 Skill、工具层、Pydantic 契约、三层合规检查（词表 + LLM 语义判定 + 标准揭示注入）与确定性兜底。
- **L4 动态陪伴**：独立陪伴图，支持事件触发（市场异动）、阈值触发（持仓偏离 → 再平衡确认门）、定时触发（季度复盘）；APScheduler 调度；页面模拟触发工具条。
- **L5 产品化**：本地登录与 advisor/client 角色、审批留名、可打印 HTML 报告导出、`/api/metrics` 与运维脚本（备份 / 指标 / 建用户）、systemd 与 nginx（SSE）部署示例、外部数据环境变量覆盖。
- **测试**：79 个离线测试（`pytest -q`）。
