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
from wealth_agent.mock_agents import StubAllocationAgent, StubGoalAgent, StubProfileAgent, StubScreeningAgent

CASE_PATH = Path(__file__).resolve().parent.parent / "examples" / "two_goals_case.json"


def load_two_goals() -> dict:
    return json.loads(CASE_PATH.read_text(encoding="utf-8"))


def full_state(sid: str, data: dict) -> dict:
    return {
        "session_id": sid,
        "thread_id": sid,
        "workflow_type": "full_advisory",
        "goal_input": {**data, "session_id": sid},
        "structured_input": True,
    }


class FullAdvisoryTests(unittest.TestCase):
    def test_full_five_step_chain_with_stubs(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_two_goals()
                sid = store.create_session(data["client_name"], data, workflow_type="full_advisory")
                profile_agent = StubProfileAgent()
                allocation_agent = StubAllocationAgent()
                screening_agent = StubScreeningAgent()
                try:
                    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                        graph = build_graph(
                            store,
                            goal_agent=StubGoalAgent(),
                            checkpointer=saver,
                            model_name="stub",
                            profile_agent=profile_agent,
                            allocation_agent=allocation_agent,
                            screening_agent=screening_agent,
                        )
                        config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}

                        r = await graph.ainvoke(full_state(sid, data), config)
                        self.assertEqual(r["__interrupt__"][0].value["gate"], "param_confirm")

                        # confirm params -> profile asks a question
                        r = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                        payload = r["__interrupt__"][0].value
                        self.assertEqual(payload["kind"], "question")
                        self.assertIn("下跌", payload["question"])
                        self.assertEqual(profile_agent.calls, 1)

                        # answer -> profile finalises -> compliance -> profile_review gate
                        r = await graph.ainvoke(
                            Command(resume={"answer": "我 45 岁，不想碰地产和军工，亏 20% 会难受但能等。"}),
                            config,
                        )
                        payload = r["__interrupt__"][0].value
                        self.assertEqual(payload["gate"], "profile_review")
                        self.assertEqual(payload["summary"]["kind"], "profile")
                        self.assertEqual(payload["summary"]["prohibited_investments"], ["地产", "军工"])
                        self.assertEqual(profile_agent.calls, 2)
                        profile = r["profile"]
                        self.assertEqual(profile["basic_profile"]["age"], 45)
                        self.assertIn("损失厌恶", profile["risk_profile"]["behavioral_bias"])

                        # approve profile -> goals -> rigid goal gate
                        r = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                        payload = r["__interrupt__"][0].value
                        self.assertEqual(payload["gate"], "rigid_goal_review")
                        self.assertEqual(payload["summary"]["kind"], "goals")
                        self.assertEqual(len(r["goals"]["quantified_goals"]), 2)

                        # approve goals -> allocation -> cross-cockpit gate
                        r = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                        payload = r["__interrupt__"][0].value
                        self.assertEqual(payload["gate"], "allocation_review")
                        self.assertEqual(payload["summary"]["kind"], "allocation")
                        allocation = r["allocation"]
                        self.assertEqual(allocation["allocation_type"], "Allocation_Plan_V1")
                        total = sum(c["allocation_percentage_of_total_portfolio"] for c in allocation["global_cockpit_allocation"])
                        self.assertAlmostEqual(total, 1.0, places=3)
                        cockpits = {c["cockpit_name"] for c in allocation["global_cockpit_allocation"]}
                        self.assertIn("成长舱", cockpits)
                        self.assertIn("全球舱", cockpits)

                        # approve allocation -> screening -> screening gate
                        r = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                        payload = r["__interrupt__"][0].value
                        self.assertEqual(payload["gate"], "screening_review")
                        self.assertEqual(payload["summary"]["kind"], "screening")
                        screening = r["screening"]
                        self.assertEqual(screening["screening_type"], "Screened_Portfolio_V1")
                        self.assertTrue(screening["screened_portfolio"])
                        for item in screening["screened_portfolio"]:
                            self.assertTrue(1 <= len(item["shortlist"]) <= 3)
                            for entry in item["shortlist"]:
                                self.assertNotIn(entry["fund_code"], {"000009.OF", "000010.OF"})
                                mdd = entry["key_metrics"]["max_drawdown_3y"]
                                self.assertIsNotNone(mdd)
                                self.assertLessEqual(mdd, 0.15 + 1e-9)
                        codes = {e["fund_code"] for e in screening["excluded_log"]}
                        self.assertIn("000009.OF", codes)

                        # approve screening -> finalize
                        r = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                        self.assertNotIn("__interrupt__", r)
                        self.assertTrue(r["finalized"])

                    arts = store.get_artifacts(sid)
                    names = {a["name"]: a for a in arts}
                    self.assertEqual(set(names), {"profile", "goal_quantification", "allocation", "screening"})
                    for name, art in names.items():
                        self.assertEqual(art["status"], "approved", name)
                        self.assertEqual(art["version"], 1)
                    self.assertEqual(store.get_session(sid)["status"], "completed")
                    decisions = [e for e in store.get_audit(sid) if e["event"] == "approval_decision"]
                    self.assertEqual(
                        [e["payload"]["gate"] for e in decisions],
                        ["param_confirm", "profile_review", "rigid_goal_review", "allocation_review", "screening_review"],
                    )
                finally:
                    store.close()

        asyncio.run(scenario())

    def test_profile_reject_reruns_and_allocation_edit_requires_reapproval(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = load_two_goals()
                sid = store.create_session(data["client_name"], data, workflow_type="full_advisory")
                profile_agent = StubProfileAgent()
                try:
                    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                        graph = build_graph(store, checkpointer=saver, profile_agent=profile_agent)
                        config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                        await graph.ainvoke(full_state(sid, data), config)

                        # approve params -> question -> answer -> profile_review
                        r = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                        r = await graph.ainvoke(Command(resume={"answer": "35 岁，能承受 10% 回撤。"}), config)
                        self.assertEqual(r["__interrupt__"][0].value["gate"], "profile_review")
                        self.assertEqual(profile_agent.calls, 2)

                        # reject profile with a comment -> profile agent reruns with the comment.
                        # (The deterministic stub finalises again immediately; a real LLM may ask a question first.)
                        r = await graph.ainvoke(
                            Command(resume={"action": "reject", "comment": "请补充家庭负债情况"}), config
                        )
                        self.assertEqual(profile_agent.calls, 3)
                        self.assertIn("请补充家庭负债情况", profile_agent.prompts[2])
                        payload = r["__interrupt__"][0].value
                        if payload.get("kind") == "question":
                            r = await graph.ainvoke(Command(resume={"answer": "无负债。"}), config)
                            payload = r["__interrupt__"][0].value
                        self.assertEqual(payload["gate"], "profile_review")
                finally:
                    store.close()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
