# 贡献指南

欢迎提 Issue 和 Pull Request。这个项目是一个学习/演示导向的多 Agent 原型，改动请尽量保持“小、清晰、可测试”。

## 本地开发

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 无需 API Key 的离线测试
pytest -q

# 有 Key 时可手工联调真实模型（参考 .env.example 创建 .env）
python -m wealth_agent demo --llm openai --verbose
```

## 提交前请确认

- 新增或修改的行为有对应的测试；测试必须能在**没有 API Key、没有网络**的环境下通过（使用 `StubAgent`、本地假 HTTP 服务或 `tests/fakes.py`）。
- 不要在测试、夹具、截图或日志里写入真实 API Key、真实客户信息或真实个人路径。
- 涉及模型输出契约的改动，请同步更新 `wealth_agent/contracts/` 的 Pydantic 模型、相关 Skill 文档（`skills/*/SKILL.md`）与测试。
- 涉及路由/审批门/合规规则的改动，请在 PR 描述里说明原因与影响范围。
- 保持合规边界：不新增收益承诺类话术、不接入真实交易接口。

## PR 说明建议包含

1. 改了什么、为什么；
2. 如何验证（测试命令或手工步骤）；
3. 是否有兼容性影响（数据库结构、API、环境变量）。

## 行为准则

请保持友善、就事论事；不提交真实客户数据或任何违法、误导性内容。开源许可为 [MIT](LICENSE)。
