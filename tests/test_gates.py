import asyncio
import tempfile
import unittest
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from wealth_agent.contracts import GoalInput, IntakeResult
from wealth_agent.db import Store
from wealth_agent.graph import MAX_STEPS, build_graph
from wealth_agent.mock_agents import StubGoalAgent, StubIntakeAgent


def full_goal_input() -> GoalInput:
    return GoalInput.model_validate(
        {
            "client_name": "测试客户",
            "wishes": [
                {
                    "goal_id": "G001",
                    "wish_name": "子女教育金",
                    "years": 8,
                    "current_cost_reference": 600000,
                    "current_savings": 100000,
                    "monthly_savings_capacity": 3000,
                    "cost_type": "education",
                    "rigidity": "rigid",
                }
            ],
            "customer_risk_profile": {"max_drawdown_tolerance": 0.15},
        }
    )


class SequenceIntakeAgent:
    """Returns preset IntakeResult objects in order and records prompts."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = 0
        self.prompts: list[str] = []

    def invoke(self, payload: dict, config: dict | None = None) -> dict:
        self.calls += 1
        messages = payload.get("messages", [])
        self.prompts.append(messages[-1]["content"] if messages else "{}")
        index = min(self.calls - 1, len(self.results) - 1)
        return {"messages": [], "structured_response": self.results[index]}


class IntakeStubTests(unittest.TestCase):
    def test_stub_intake_extracts_complete_sentence(self):
        result = StubIntakeAgent.extract(
            "女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%"
        )
        self.assertIsNotNone(result.goal_input)
        self.assertEqual(result.missing_fields, [])
        wish = result.goal_input.wishes[0]
        self.assertEqual(wish.years, 6)
        self.assertEqual(wish.current_cost_reference, 1500000)
        self.assertEqual(wish.current_savings, 800000)
        self.assertEqual(wish.monthly_savings_capacity, 10000)
        self.assertEqual(wish.cost_type, "education")
        self.assertAlmostEqual(result.goal_input.customer_risk_profile.max_drawdown_tolerance, 0.15)

    def test_stub_intake_missing_fields_asks_one_question(self):
        result = StubIntakeAgent.extract("我想给儿子攒大学学费")
        self.assertIsNone(result.goal_input)
        self.assertIn("years", result.missing_fields)
        self.assertIn("current_cost_reference", result.missing_fields)
        self.assertTrue(result.clarification_question)
        self.assertEqual(result.workflow_type, "quick_goal")


class ClarifyConfirmGraphTests(unittest.TestCase):
    def test_clarify_loop_then_confirm_and_complete(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                sid = store.create_session("测试客户", {}, workflow_type="quick_goal")
                intake = SequenceIntakeAgent(
                    [
                        IntakeResult(
                            goal_input=None,
                            missing_fields=["years", "current_cost_reference"],
                            clarification_question="这笔钱大概还有几年会用到？",
                        ),
                        IntakeResult(
                            goal_input=full_goal_input(),
                            missing_fields=[],
                            clarification_question=None,
                        ),
                    ]
                )
                goal_agent = StubGoalAgent()
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(
                        store, goal_agent, checkpointer=saver, intake_agent=intake
                    )
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    state = {
                        "session_id": sid,
                        "thread_id": sid,
                        "workflow_type": "quick_goal",
                        "user_input": "我想给儿子攒大学学费",
                        "structured_input": False,
                    }

                    r1 = await graph.ainvoke(state, config)
                    self.assertIn("__interrupt__", r1)
                    payload = r1["__interrupt__"][0].value
                    self.assertEqual(payload["kind"], "question")
                    self.assertEqual(payload["question"], "这笔钱大概还有几年会用到？")
                    self.assertEqual(intake.calls, 1)
                    snap = await graph.aget_state(config)
                    self.assertEqual(tuple(snap.next), ("clarify",))

                    r2 = await graph.ainvoke(
                        Command(resume={"answer": "8年后上大学，现在费用需要60万"}), config
                    )
                    self.assertIn("__interrupt__", r2)
                    confirm = r2["__interrupt__"][0].value
                    self.assertEqual(confirm["gate"], "param_confirm")
                    self.assertEqual(confirm["summary"]["wishes"][0]["years"], 8)
                    self.assertEqual(confirm["summary"]["wishes"][0]["current_cost_reference"], 600000)
                    self.assertEqual(confirm["summary"]["session_id"], sid)
                    self.assertEqual(intake.calls, 2)
                    self.assertIn("[补充] 8年后上大学", intake.prompts[1])
                    self.assertIn("我想给儿子攒大学学费", intake.prompts[1])

                    r3 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertIn("__interrupt__", r3)
                    self.assertEqual(r3["__interrupt__"][0].value["gate"], "rigid_goal_review")
                    self.assertEqual(goal_agent.calls, 1)

                    r4 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertTrue(r4["finalized"])
                    self.assertEqual(goal_agent.calls, 1)
                self.assertEqual(store.get_session(sid)["status"], "completed")
                audit_events = [e["event"] for e in store.get_audit(sid)]
                self.assertEqual(audit_events.count("intake_result"), 2)
                self.assertIn("completed", audit_events)
                store.close()

        asyncio.run(scenario())

    def test_confirm_edit_valid_invalid_and_cancel(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                sid = store.create_session("测试客户", {}, workflow_type="quick_goal")
                goal_input = full_goal_input().model_dump()
                goal_input["session_id"] = sid
                intake = SequenceIntakeAgent([IntakeResult()])
                agent = StubGoalAgent()
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(store, agent, checkpointer=saver, intake_agent=intake)
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    state = {
                        "session_id": sid,
                        "thread_id": sid,
                        "workflow_type": "quick_goal",
                        "goal_input": goal_input,
                        "structured_input": True,
                    }

                    r1 = await graph.ainvoke(state, config)
                    self.assertEqual(r1["__interrupt__"][0].value["gate"], "param_confirm")

                    # invalid edit -> same gate with form_error, no agent run
                    r2 = await graph.ainvoke(
                        Command(resume={"action": "edit", "edited": {"bad": 1}}), config
                    )
                    payload = r2["__interrupt__"][0].value
                    self.assertEqual(payload["gate"], "param_confirm")
                    self.assertIn("不合法", payload["error"])
                    self.assertEqual(agent.calls, 0)

                    # valid edit -> confirm gate shows updated values
                    edited = dict(goal_input)
                    edited["wishes"] = [dict(goal_input["wishes"][0], years=10)]
                    r3 = await graph.ainvoke(
                        Command(resume={"action": "edit", "edited": edited}), config
                    )
                    payload3 = r3["__interrupt__"][0].value
                    self.assertEqual(payload3["gate"], "param_confirm")
                    self.assertEqual(payload3["summary"]["wishes"][0]["years"], 10)
                    self.assertIsNone(payload3.get("error"))

                    # cancel -> finalize with failed_reason
                    r4 = await graph.ainvoke(Command(resume={"action": "cancel"}), config)
                    self.assertTrue(r4["finalized"])
                    self.assertEqual(r4["failed_reason"], "用户取消分析")
                    self.assertEqual(agent.calls, 0)
                self.assertEqual(store.get_session(sid)["status"], "failed")
                store.close()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
