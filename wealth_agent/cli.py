"""Command-line interface for the L0 LangChain/LangGraph runtime."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from .config import PROJECT_ROOT, Settings, get_settings
from .contracts import GoalInput, GoalOutput
from .db import Store
from .graph import MAX_STEPS, build_graph
from .llm import LLMConfigError
from .mock_agents import StubGoalAgent
from .nodes.goals import default_goal_agent
from .skill import load_skill

DEFAULT_DB = PROJECT_ROOT / "wealth_agent.db"
SKILL_LABEL = "goal-quantification-engine v1.1.0"


def print_summary(output: GoalOutput) -> None:
    print("\n" + "=" * 72)
    print("量化结果摘要")
    print("=" * 72)
    for goal in output.quantified_goals:
        target = goal.target_profile
        path = goal.implementation_path
        risk = goal.risk_budget
        print(f"\n[{goal.goal_id}] {goal.wish}")
        print(f"  目标金额 FV : {target.target_amount_fv:,.0f} 元")
        print(f"  现有资金 PV : {target.current_amount_pv:,.0f} 元")
        print(f"  期限        : {target.time_horizon_years} 年")
        print(f"  年投入      : {target.annual_savings_pmt:,.0f} 元")
        print(f"  所需年化    : {path.required_annual_return_pct:.2f}%")
        print(
            f"  风险预算    : 最大回撤 {risk.max_drawdown_tolerance:.0%}，"
            f"参考上限 {risk.risk_return_ceiling:.2%}，"
            f"{'在预算内' if risk.within_risk_budget else '超出预算'}"
        )
        if goal.warnings:
            print("  警告:")
            for warning in goal.warnings:
                print(f"    - {warning}")

    print("\n敏感性分析:")
    print(output.sensitivity_analysis)
    print("\n合规提示:")
    print(output.compliance_note)


async def _run_graph(
    goal_input: GoalInput,
    llm_mode: str,
    db_path: Path,
    settings: Settings,
) -> int:
    store = Store(db_path)
    session_id = store.create_session(
        goal_input.client_name,
        goal_input.model_dump(),
        workflow_type="quick_goal",
    )
    input_model = goal_input.model_copy(update={"session_id": session_id})
    store.save_message(
        session_id,
        "user",
        json.dumps(input_model.model_dump(), ensure_ascii=False, indent=2),
    )
    print(f"会话 ID: {session_id}")
    print(f"数据库 : {db_path}")

    try:
        if llm_mode == "fake":
            agent = StubGoalAgent()
            model_name = agent.model_name
            print("模式   : fake（确定性 StubAgent，无需 API Key）")
        else:
            agent = default_goal_agent(settings)
            model_name = settings.model
            print(f"模式   : openai-compatible（{settings.base_url} / {settings.model}）")
    except LLMConfigError as exc:
        store.update_session_status(session_id, "config_error")
        print(f"\n配置错误: {exc}", file=sys.stderr)
        store.close()
        return 2

    print(f"[启动] skill={SKILL_LABEL} model={model_name}")

    try:
        async with AsyncSqliteSaver.from_conn_string(
            str(settings.checkpoint_path)
        ) as saver:
            graph = build_graph(store, agent, checkpointer=saver, model_name=model_name)
            config = {
                "configurable": {"thread_id": session_id},
                "recursion_limit": MAX_STEPS,
            }
            initial_state = {
                "session_id": session_id,
                "thread_id": session_id,
                "workflow_type": "quick_goal",
                "goal_input": input_model.model_dump(),
                "structured_input": True,
            }
            result = await graph.ainvoke(initial_state, config)
            guard = 0
            while "__interrupt__" in result:
                guard += 1
                if guard > 10:
                    raise RuntimeError("中断次数过多，疑似循环")
                payloads = [
                    getattr(item, "value", item)
                    for item in (result.get("__interrupt__") or [])
                ]
                preview = json.dumps(payloads, ensure_ascii=False, default=str)
                print(f"\n[等待人工确认] {preview[:800]}")
                print("[CLI 演示] 自动批准（approve）；真实审批请在页面中操作")
                result = await graph.ainvoke(
                    Command(resume={"action": "approve"}), config
                )
    except KeyboardInterrupt:
        store.update_session_status(session_id, "interrupted")
        print("\n已中断。会话仍保存在数据库中。", file=sys.stderr)
        store.close()
        return 130
    except Exception as exc:
        store.update_session_status(session_id, "failed")
        store.log(
            session_id,
            session_id,
            "run_failed",
            {"error": str(exc), "type": exc.__class__.__name__, "agent": "cli"},
            agent="cli",
        )
        print(f"\n运行失败: {exc}", file=sys.stderr)
        store.close()
        return 1

    if result.get("failed_reason"):
        print(f"\n流程被人工终止: {result['failed_reason']}", file=sys.stderr)
        store.close()
        return 1

    goals_dict = result.get("goals")
    if not goals_dict:
        print("\n运行失败: 图中没有目标量化产物", file=sys.stderr)
        store.close()
        return 1

    output = GoalOutput.model_validate(goals_dict)
    store.save_message(
        session_id,
        "assistant",
        json.dumps(output.model_dump(), ensure_ascii=False, indent=2),
    )
    print_summary(output)
    print("\n完整 JSON:")
    print(json.dumps(output.model_dump(), ensure_ascii=False, indent=2))
    print(f"\n会话已保存: {session_id}")
    print(f"查看结果: python -m wealth_agent show {session_id}")
    print(f"查看审计: python -m wealth_agent audit {session_id}")
    store.close()
    return 0


def execute(
    input_model: GoalInput,
    llm_mode: str,
    db_path: Path,
    verbose: bool = False,
) -> int:
    from dataclasses import replace

    settings = get_settings()
    if db_path.resolve() != DEFAULT_DB.resolve():
        settings = replace(
            settings,
            db_path=db_path,
            checkpoint_path=Path(str(db_path) + ".checkpoints.db"),
        )
    if verbose:
        print(f"settings: model={settings.model} base_url={settings.base_url} "
              f"fake={settings.fake_model}")
    return asyncio.run(_run_graph(input_model, llm_mode, db_path, settings))


def load_case(path: Path) -> GoalInput:
    data = json.loads(path.read_text(encoding="utf-8"))
    return GoalInput.model_validate(data)


def cmd_demo(args: argparse.Namespace) -> int:
    case_path = PROJECT_ROOT / "examples" / "education_case.json"
    if not case_path.exists():
        print(f"示例文件不存在: {case_path}", file=sys.stderr)
        return 1
    print("=" * 72)
    print("财富管理 Agent · 目标量化（L0: LangGraph + create_agent）")
    print("=" * 72)
    print(f"案例: {case_path.name}")
    return execute(load_case(case_path), args.llm, Path(args.db), args.verbose)


def cmd_run(args: argparse.Namespace) -> int:
    path = Path(args.input)
    if not path.exists():
        print(f"输入文件不存在: {path}", file=sys.stderr)
        return 1
    try:
        input_model = load_case(path)
    except Exception as exc:
        print(f"输入 JSON 校验失败: {exc}", file=sys.stderr)
        return 1
    return execute(input_model, args.llm, Path(args.db), args.verbose)


def _ask(prompt: str, default: str, cast=str):
    value = input(f"{prompt} [{default}]: ").strip().lstrip("﻿")
    if not value:
        return cast(default)
    return cast(value)


def cmd_interview(args: argparse.Namespace) -> int:
    print("=" * 72)
    print("目标量化访谈（直接回车使用方括号中的默认值）")
    print("=" * 72)
    wish_name = _ask("目标名称", "子女海外教育")
    years = _ask("距离使用还有几年", "6", int)
    current_cost = _ask("当前总费用（元）", "1500000", float)
    current_savings = _ask("已为该目标准备的资金（元）", "800000", float)
    monthly = _ask("每月可投入（元）", "10000", float)
    drawdown_pct = _ask("可接受最大回撤（%）", "15", float)
    cost_type = _ask(
        "目标类型 education/medical/living/other", "education"
    )
    rigidity = _ask("刚性 rigid 或可调整 flexible", "rigid")

    data = {
        "input_type": "Customer_Wish_List",
        "client_name": "交互客户",
        "wishes": [
            {
                "goal_id": "G001",
                "wish_name": wish_name,
                "years": years,
                "current_cost_reference": current_cost,
                "current_savings": current_savings,
                "monthly_savings_capacity": monthly,
                "cost_type": cost_type,
                "rigidity": rigidity,
            }
        ],
        "customer_risk_profile": {
            "max_drawdown_tolerance": drawdown_pct / 100.0,
            "investment_experience": "unknown",
            "behavioral_bias": "unknown",
        },
    }
    try:
        input_model = GoalInput.model_validate(data)
    except Exception as exc:
        print(f"输入校验失败: {exc}", file=sys.stderr)
        return 1
    return execute(input_model, args.llm, Path(args.db), args.verbose)


def cmd_sessions(args: argparse.Namespace) -> int:
    store = Store(Path(args.db))
    sessions = store.list_sessions(args.limit)
    if not sessions:
        print("还没有会话。先运行: python -m wealth_agent demo")
        store.close()
        return 0
    print(f"{'会话 ID':<26} {'状态':<14} {'流程':<12} {'客户':<16} 创建时间")
    print("-" * 96)
    for session in sessions:
        print(
            f"{session['id']:<26} {session['status']:<14} "
            f"{(session.get('workflow_type') or '-'):<12} "
            f"{session['client_name']:<16} {session['created_at']}"
        )
    store.close()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    store = Store(Path(args.db))
    session = store.get_session(args.session_id)
    if session is None:
        print(f"找不到会话: {args.session_id}", file=sys.stderr)
        store.close()
        return 1
    print(f"会话: {session['id']}")
    print(f"客户: {session['client_name']}")
    print(f"状态: {session['status']}")
    print(f"流程: {session.get('workflow_type')}")
    print(f"线程: {session.get('thread_id')}")
    print(f"创建: {session['created_at']}")
    print(f"更新: {session['updated_at']}")
    artifacts = store.get_artifacts(args.session_id)
    if not artifacts:
        print("\n没有已保存的 artifact。")
    for artifact in artifacts:
        print(
            f"\n--- {artifact['name']} v{artifact['version']} "
            f"[{artifact.get('status')}] "
            f"({artifact.get('skill_id')} / {artifact.get('skill_version')}) "
            f"({artifact['created_at']}) ---"
        )
        print(json.dumps(artifact["data"], ensure_ascii=False, indent=2))
    store.close()
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    store = Store(Path(args.db))
    session = store.get_session(args.session_id)
    if session is None:
        print(f"找不到会话: {args.session_id}", file=sys.stderr)
        store.close()
        return 1
    events = store.get_audit(args.session_id)
    print(f"会话 {args.session_id} 共 {len(events)} 条审计事件")
    for event in events:
        agent = f" agent={event.get('agent')}" if event.get("agent") else ""
        print(
            f"\n[{event['created_at']}] {event['event']}{agent} "
            f"(trace={event['trace_id']})"
        )
        if args.full:
            print(json.dumps(event["payload"], ensure_ascii=False, indent=2))
        else:
            text = json.dumps(event["payload"], ensure_ascii=False)
            print(text[:600] + ("..." if len(text) > 600 else ""))
    store.close()
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    model = GoalInput if args.which == "input" else GoalOutput
    print(json.dumps(model.model_json_schema(), ensure_ascii=False, indent=2))
    return 0


def _module_ok(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def cmd_doctor(args: argparse.Namespace) -> int:
    settings = get_settings()
    meta, body = load_skill("goal-quantification")
    print("Python:", sys.version.split()[0])
    for mod in ["pydantic", "langchain", "langgraph", "langchain_openai", "langgraph.checkpoint.sqlite"]:
        print(f"{mod}:", "已安装" if _module_ok(mod) else "缺失")
    print("Skill:", meta.get("name"), meta.get("version"), "| skill_id:", meta.get("skill_id"))
    print("Skill 字符数:", len(body))
    print("数据库:", Path(args.db).resolve())
    print("检查点:", settings.checkpoint_path.resolve())
    print(
        "模型 Key:",
        "已设置" if settings.api_key else "未设置（可用 --llm fake）",
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wealth-agent",
        description="财富管理 Agent · 目标量化（LangGraph 版）",
    )
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB),
        help=f"SQLite 数据库路径（默认 {DEFAULT_DB}）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo = subparsers.add_parser(
        "demo", help="用内置教育金案例跑完整图（默认 fake 模型，无需 API Key）"
    )
    demo.add_argument("--llm", choices=["fake", "openai"], default="fake")
    demo.add_argument("--verbose", action="store_true", help="打印配置信息")
    demo.set_defaults(func=cmd_demo)

    run = subparsers.add_parser("run", help="运行一个 JSON 案例")
    run.add_argument("--input", required=True, help="案例 JSON 文件")
    run.add_argument(
        "--llm",
        choices=["fake", "openai"],
        default="fake",
        help="fake=确定性 StubAgent；openai=OpenAI 兼容接口（需 .env Key）",
    )
    run.add_argument("--verbose", action="store_true")
    run.set_defaults(func=cmd_run)

    interview = subparsers.add_parser(
        "interview", help="交互式录入一个目标并运行"
    )
    interview.add_argument("--llm", choices=["fake", "openai"], default="fake")
    interview.add_argument("--verbose", action="store_true")
    interview.set_defaults(func=cmd_interview)

    sessions = subparsers.add_parser("sessions", help="列出历史会话")
    sessions.add_argument("--limit", type=int, default=20)
    sessions.set_defaults(func=cmd_sessions)

    show = subparsers.add_parser("show", help="查看会话的 artifact")
    show.add_argument("session_id")
    show.set_defaults(func=cmd_show)

    audit = subparsers.add_parser("audit", help="查看会话的审计日志")
    audit.add_argument("session_id")
    audit.add_argument("--full", action="store_true", help="打印完整 payload")
    audit.set_defaults(func=cmd_audit)

    schema = subparsers.add_parser("schema", help="打印 JSON Schema")
    schema.add_argument(
        "--which", choices=["input", "output"], default="output"
    )
    schema.set_defaults(func=cmd_schema)

    doctor = subparsers.add_parser("doctor", help="检查运行环境")
    doctor.set_defaults(func=cmd_doctor)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        return 0
