import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from langchain.agents import create_agent
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from tests.fakes import ScriptedChatModel, education_tool_args, tool_call_message
from wealth_agent.contracts import GoalOutput
from wealth_agent.db import Store
from wealth_agent.graph import MAX_STEPS, build_graph
from wealth_agent.mock_agents import StubGoalAgent, build_goal_output
from wealth_agent.nodes.goals import make_goal_node
from wealth_agent.skill import load_skill
from wealth_agent.tools.compliance_tools import compliance_check
from wealth_agent.tools.finance_tools import calculate_goal, calculate_goal_impl

CASE_PATH = Path(__file__).resolve().parent.parent / "examples" / "education_case.json"


def load_case() -> dict:
    return json.loads(CASE_PATH.read_text(encoding="utf-8"))


class FlakyGoalAgent(StubGoalAgent):
    """Returns a compliant output after `fail_times` outputs containing a forbidden phrase."""

    def __init__(self, fail_times: int, violating_text: str = "稳赚不赔"):
        super().__init__()
        self.fail_times = fail_times
        self.violating_text = violating_text

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        result = super().invoke(payload, config=config)
        if self.calls <= self.fail_times:
            output: GoalOutput = result["structured_response"]
            data = output.model_dump()
            data["quantified_goals"][0]["warnings"].append(self.violating_text)
            result["structured_response"] = GoalOutput.model_validate(data)
        return result


def make_initial_state(sid: str, data: dict, workflow_type: str = "quick_goal") -> dict:
    return {
        "session_id": sid,
        "thread_id": sid,
        "workflow_type": workflow_type,
        "goal_input": {**data, "session_id": sid},
        "structured_input": True,
    }


async def pass_param_confirm(graph, state: dict, config: dict):
    """Run until the parameter-confirmation gate, approve it, and return both results."""
    first = await graph.ainvoke(state, config)
    assert "__interrupt__" in first, "expected param_confirm interrupt"
    payload = first["__interrupt__"][0].value
    assert payload["gate"] == "param_confirm", payload
    second = await graph.ainvoke(Command(resume={"action": "approve"}), config)
    return first, second


class GoalGraphTests(unittest.TestCase):
    def test_quick_goal_stub_completes_with_review_gate(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_case()
                sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
                agent = StubGoalAgent()
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(store, agent, checkpointer=saver)
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    first, result = await pass_param_confirm(
                        graph, make_initial_state(sid, data), config
                    )
                    self.assertEqual(
                        first["__interrupt__"][0].value["summary"]["wishes"][0]["years"], 6
                    )
                    self.assertEqual(agent.calls, 1)

                    self.assertIn("__interrupt__", result)
                    payload = result["__interrupt__"][0].value
                    self.assertEqual(payload["gate"], "rigid_goal_review")
                    self.assertEqual(payload["artifact"], "goals")
                    self.assertAlmostEqual(payload["summary"]["goals"][0]["fv"], 2010143.46, places=2)

                    result2 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertNotIn("__interrupt__", result2)
                    self.assertTrue(result2["finalized"])
                    output = GoalOutput.model_validate(result2["goals"])
                    goal = output.quantified_goals[0]
                    self.assertAlmostEqual(goal.target_profile.target_amount_fv, 2010143.46, places=2)
                    self.assertGreater(goal.implementation_path.required_annual_return, 0.06)
                    self.assertLess(goal.implementation_path.required_annual_return, 0.07)
                    self.assertTrue(goal.risk_budget.within_risk_budget)
                arts = store.get_artifacts(sid)
                self.assertEqual(len(arts), 1)
                self.assertEqual(arts[0]["name"], "goal_quantification")
                self.assertEqual(arts[0]["version"], 1)
                self.assertEqual(arts[0]["status"], "approved")
                self.assertEqual(arts[0]["skill_id"], "GQ-CFP-002")
                self.assertEqual(store.get_session(sid)["status"], "completed")
                events = [e["event"] for e in store.get_audit(sid)]
                self.assertIn("compliance_result", events)
                self.assertIn("approval_decision", events)
                self.assertIn("completed", events)
                store.close()

        asyncio.run(scenario())

    def test_flexible_goal_skips_review_gate(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_case()
                data["wishes"][0]["rigidity"] = "flexible"
                sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(store, StubGoalAgent(), checkpointer=saver)
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    _, result = await pass_param_confirm(
                        graph, make_initial_state(sid, data), config
                    )
                    self.assertNotIn("__interrupt__", result)
                    self.assertTrue(result["finalized"])
                    self.assertEqual(result["compliance_result"]["ok"], True)
                self.assertEqual(store.get_session(sid)["status"], "completed")
                store.close()

        asyncio.run(scenario())

    def test_compliance_failure_retries_then_passes(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_case()
                sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
                agent = FlakyGoalAgent(fail_times=1)
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(store, agent, checkpointer=saver)
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    _, result = await pass_param_confirm(
                        graph, make_initial_state(sid, data), config
                    )
                    # second attempt is clean -> compliance passes -> rigid goal gate
                    self.assertIn("__interrupt__", result)
                    self.assertEqual(result["__interrupt__"][0].value["gate"], "rigid_goal_review")
                    self.assertEqual(agent.calls, 2)
                    self.assertEqual(result["compliance_attempts"]["goals"], 1)
                    self.assertTrue(result["compliance_result"]["ok"])
                    self.assertIn("合规检查未通过", agent.prompts[1])

                    result2 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertTrue(result2["finalized"])
                audits = store.get_audit(sid)
                compliance_events = [e for e in audits if e["event"] == "compliance_result"]
                self.assertEqual([e["payload"]["ok"] for e in compliance_events], [False, True])
                arts = store.get_artifacts(sid)
                self.assertEqual(len(arts), 2)
                self.assertEqual(arts[0]["version"], 2)
                self.assertEqual(arts[0]["status"], "approved")
                self.assertEqual(arts[1]["status"], "superseded")
                store.close()

        asyncio.run(scenario())

    def test_three_compliance_failures_escalate_and_abort(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_case()
                sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
                agent = FlakyGoalAgent(fail_times=99)
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(store, agent, checkpointer=saver)
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    _, result = await pass_param_confirm(
                        graph, make_initial_state(sid, data), config
                    )
                    self.assertIn("__interrupt__", result)
                    payload = result["__interrupt__"][0].value
                    self.assertEqual(payload["gate"], "escalation")
                    self.assertEqual(payload["summary"]["compliance_attempts"]["goals"], 3)
                    self.assertEqual(agent.calls, 3)

                    result2 = await graph.ainvoke(
                        Command(resume={"action": "abort", "comment": "测试终止"}), config
                    )
                    self.assertTrue(result2["finalized"])
                    self.assertEqual(result2["failed_reason"], "测试终止")
                self.assertEqual(store.get_session(sid)["status"], "failed")
                store.close()

        asyncio.run(scenario())

    def test_escalation_retry_resets_attempts(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_case()
                sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
                agent = FlakyGoalAgent(fail_times=3)  # 4th call is clean
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(store, agent, checkpointer=saver)
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    _, result = await pass_param_confirm(
                        graph, make_initial_state(sid, data), config
                    )
                    self.assertEqual(result["__interrupt__"][0].value["gate"], "escalation")
                    result2 = await graph.ainvoke(Command(resume={"action": "retry"}), config)
                    # after retry: clean -> compliance ok -> rigid goal gate
                    self.assertIn("__interrupt__", result2)
                    self.assertEqual(result2["__interrupt__"][0].value["gate"], "rigid_goal_review")
                    self.assertEqual(agent.calls, 4)
                    result3 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertTrue(result3["finalized"])
                self.assertEqual(store.get_session(sid)["status"], "completed")
                store.close()

        asyncio.run(scenario())

    def test_real_create_agent_tool_loop_with_scripted_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            store = Store(tmp_path / "test.db")
            data = load_case()
            sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
            goal_input = {**data, "session_id": sid}
            expected = build_goal_output(goal_input)
            tool_args = education_tool_args()
            self.assertAlmostEqual(
                calculate_goal_impl(**tool_args)["target_profile"]["target_amount_fv"],
                2010143.46,
                places=2,
            )

            model = ScriptedChatModel(
                responses=[
                    tool_call_message("calculate_goal", tool_args, "call_1"),
                    tool_call_message("GoalOutput", expected.model_dump(), "call_2"),
                ]
            )
            _, body = load_skill("goal-quantification")
            agent = create_agent(
                model=model,
                tools=[calculate_goal, compliance_check],
                system_prompt=body,
                response_format=GoalOutput,
            )
            node = make_goal_node(store, agent, model_name="scripted")
            out = node({"session_id": sid, "thread_id": sid, "goal_input": goal_input})

            self.assertIn("calculate_goal", model.bound_tool_names)
            self.assertIn("compliance_check", model.bound_tool_names)
            self.assertIn("GoalOutput", model.bound_tool_names)
            self.assertEqual(out["last_producer"], "goals")
            self.assertIsNone(out["review_comment"])
            goal = GoalOutput.model_validate(out["goals"]).quantified_goals[0]
            self.assertAlmostEqual(goal.target_profile.target_amount_fv, 2010143.46, places=2)

            arts = store.get_artifacts(sid)
            self.assertEqual(arts[0]["status"], "draft")
            self.assertEqual(arts[0]["model"], "scripted")
            audit = store.get_audit(sid)
            events = [e["event"] for e in audit]
            self.assertIn("llm_response", events)
            self.assertIn("tool_call", events)
            self.assertIn("tool_result", events)
            self.assertIn("artifact_saved", events)
            tool_calls = [e for e in audit if e["event"] == "tool_call"]
            self.assertEqual(tool_calls[0]["payload"]["name"], "calculate_goal")
            self.assertEqual(tool_calls[0]["agent"], "goals")
            tool_results = [e for e in audit if e["event"] == "tool_result"]
            self.assertEqual(tool_results[0]["payload"]["name"], "calculate_goal")
            store.close()


if __name__ == "__main__":
    unittest.main()
