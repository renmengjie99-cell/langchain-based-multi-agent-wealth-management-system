import asyncio
import copy
import json
import tempfile
import unittest
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from wealth_agent.db import Store
from wealth_agent.graph import MAX_STEPS, build_graph
from wealth_agent.mock_agents import StubGoalAgent

CASE_PATH = Path(__file__).resolve().parent.parent / "examples" / "education_case.json"


def load_case() -> dict:
    return json.loads(CASE_PATH.read_text(encoding="utf-8"))


def make_state(sid: str, data: dict) -> dict:
    return {
        "session_id": sid,
        "thread_id": sid,
        "workflow_type": "quick_goal",
        "goal_input": {**data, "session_id": sid},
        "structured_input": True,
    }


async def to_rigid_gate(graph, state: dict, config: dict) -> dict:
    """Approve the param_confirm gate and stop at the rigid_goal_review gate."""
    first = await graph.ainvoke(state, config)
    assert first["__interrupt__"][0].value["gate"] == "param_confirm"
    second = await graph.ainvoke(Command(resume={"action": "approve"}), config)
    assert second["__interrupt__"][0].value["gate"] == "rigid_goal_review"
    return second


class InterruptTests(unittest.TestCase):
    def test_reject_reruns_agent_with_comment(self):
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
                    r1 = await to_rigid_gate(graph, make_state(sid, data), config)
                    self.assertEqual(r1["__interrupt__"][0].value["gate"], "rigid_goal_review")

                    r2 = await graph.ainvoke(
                        Command(resume={"action": "reject", "comment": "请复核教育通胀假设"}),
                        config,
                    )
                    self.assertIn("__interrupt__", r2)
                    self.assertEqual(r2["__interrupt__"][0].value["gate"], "rigid_goal_review")
                    self.assertEqual(agent.calls, 2)
                    self.assertIn("请复核教育通胀假设", agent.prompts[1])
                    self.assertIn("review_comment", json.loads(agent.prompts[1]))

                    r3 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertTrue(r3["finalized"])
                store.close()

        asyncio.run(scenario())

    def test_edit_payload_rechecks_compliance_without_rerunning_agent(self):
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
                    r1 = await to_rigid_gate(graph, make_state(sid, data), config)
                    edited = copy.deepcopy(r1["goals"])
                    edited["quantified_goals"][0]["warnings"].append("人工修订说明")

                    r2 = await graph.ainvoke(
                        Command(resume={"action": "edit", "edited": edited}), config
                    )
                    # edited artifact goes through compliance_check and must be re-approved
                    self.assertIn("__interrupt__", r2)
                    self.assertEqual(r2["__interrupt__"][0].value["gate"], "rigid_goal_review")
                    self.assertEqual(agent.calls, 1)
                    self.assertTrue(r2["compliance_result"]["ok"])
                    self.assertIn("人工修订说明", r2["goals"]["quantified_goals"][0]["warnings"])

                    r3 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertTrue(r3["finalized"])
                    self.assertIn(
                        "人工修订说明", r3["goals"]["quantified_goals"][0]["warnings"]
                    )
                store.close()

        asyncio.run(scenario())

    def test_invalid_edit_is_sent_back_to_agent(self):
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
                    await to_rigid_gate(graph, make_state(sid, data), config)
                    r2 = await graph.ainvoke(
                        Command(resume={"action": "edit", "edited": {"bad": "data"}}), config
                    )
                    self.assertIn("__interrupt__", r2)
                    self.assertEqual(agent.calls, 2)
                    self.assertIn("人工修改格式非法", agent.prompts[1])
                store.close()

        asyncio.run(scenario())

    def test_state_survives_checkpointer_reopen(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_case()
                sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
                agent = StubGoalAgent()
                ckpt = str(tmp_path / "ckpt.db")
                config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                async with AsyncSqliteSaver.from_conn_string(ckpt) as saver:
                    graph = build_graph(store, agent, checkpointer=saver)
                    r1 = await to_rigid_gate(graph, make_state(sid, data), config)
                    self.assertIn("__interrupt__", r1)

                # Simulate a process restart: reopen the same checkpoint DB.
                async with AsyncSqliteSaver.from_conn_string(ckpt) as saver2:
                    graph2 = build_graph(store, agent, checkpointer=saver2)
                    snapshot = await graph2.aget_state(config)
                    self.assertEqual(tuple(snapshot.next), ("review_gate",))
                    pending = [i for task in snapshot.tasks for i in (task.interrupts or ())]
                    self.assertTrue(pending)
                    self.assertEqual(pending[0].value["gate"], "rigid_goal_review")
                    self.assertIn("goals", snapshot.values)

                    r2 = await graph2.ainvoke(Command(resume={"action": "approve"}), config)
                    self.assertTrue(r2["finalized"])
                    self.assertEqual(agent.calls, 1)
                store.close()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
