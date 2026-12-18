import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from wealth_agent.contracts import GoalInput
from wealth_agent.db import Store
from wealth_agent.graph import MAX_STEPS, build_companion_graph
from wealth_agent.mock_agents import (
    StubAllocationAgent,
    StubProfileAgent,
    StubScreeningAgent,
    build_goal_output,
)

CASE_PATH = Path(__file__).resolve().parent.parent / "examples" / "education_case.json"


def seed_completed_session(store: Store):
    """Create a completed advisory session with approved upstream artifacts."""
    data = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    sid = store.create_session("陪伴测试", data, workflow_type="full_advisory")
    store.update_session_status(sid, "completed")
    goal_input = {**data, "session_id": sid}
    goals = build_goal_output(GoalInput.model_validate(goal_input).model_dump()).model_dump()
    store.save_artifact(sid, "goal_quantification", goals, status="approved",
                        skill_id="GQ-CFP-002", skill_version="1.1.0")

    profile_agent = StubProfileAgent()
    profile_agent.invoke({"messages": [{"role": "user", "content": json.dumps({"goal_input": goal_input, "profile_transcript": []})}]})
    res = profile_agent.invoke({"messages": [{"role": "user", "content": json.dumps({"goal_input": goal_input, "profile_transcript": [{"question": "q", "answer": "我 45 岁，能接受 15% 回撤，不想碰地产和军工。"}]})}]})
    profile = res["structured_response"].profile.model_dump()
    profile["session_id"] = sid
    store.save_artifact(sid, "profile", profile, status="approved",
                        skill_id="CP-KYC-001", skill_version="1.0.0")

    allocation_agent = StubAllocationAgent()
    allocation = allocation_agent.invoke({"messages": [{"role": "user", "content": json.dumps({"goals": goals, "profile": profile, "market_state": None})}]})["structured_response"].model_dump()
    store.save_artifact(sid, "allocation", allocation, status="approved",
                        skill_id="AA-CFP-003", skill_version="1.0.0")

    screening_agent = StubScreeningAgent()
    screening = screening_agent.invoke({"messages": [{"role": "user", "content": json.dumps({"allocation": allocation, "profile": profile})}]})["structured_response"].model_dump()
    store.save_artifact(sid, "screening", screening, status="approved",
                        skill_id="wealth-product-screening", skill_version="1.0.0")
    return sid, allocation


def make_state(sid: str, trigger: dict, snapshot: dict | None = None, thread_id: str | None = None) -> dict:
    thread_id = thread_id or f"companion-{sid}-test"
    return {
        "session_id": sid,
        "thread_id": thread_id,
        "workflow_type": "companion",
        "trigger_id": "T-TEST",
        "trigger": trigger,
        "portfolio_snapshot": snapshot or {},
    }


class CompanionGraphTests(unittest.TestCase):
    def test_event_trigger_report_finalizes_without_gate(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                sid, _ = seed_completed_session(store)
                try:
                    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                        graph = build_companion_graph(store, checkpointer=saver)
                        config = {"configurable": {"thread_id": f"companion-{sid}-event"}, "recursion_limit": MAX_STEPS}
                        state = make_state(sid, {"trigger_type": "event", "event_description": "VIX 飙升突破 30"}, thread_id=config["configurable"]["thread_id"])
                        r = await graph.ainvoke(state, config)
                        self.assertNotIn("__interrupt__", r)
                        self.assertTrue(r["finalized"])
                        report = r["companion_report"]
                        self.assertEqual(report["report_type"], "Market_Volatility_Interpretation")
                        self.assertIn("what_happened", report["interpretation"])
                        self.assertIn("historical_precedent", report["interpretation"])
                        self.assertIn("impact_on_portfolio", report["interpretation"])
                        self.assertIn("2018-02", report["interpretation"]["historical_precedent"])
                        self.assertIn("不构成", report["compliance_note"])
                    art = store.get_latest_artifact(sid, "companion_report")
                    self.assertEqual(art["status"], "approved")
                    self.assertEqual(art["skill_id"], "dynamic-rebalancing-and-companion")
                    audit = [e["event"] for e in store.get_audit(sid)]
                    self.assertIn("companion_completed", audit)
                finally:
                    store.close()

        asyncio.run(scenario())

    def test_threshold_trigger_requires_confirmation(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                sid, allocation = seed_completed_session(store)
                ratios = {c["cockpit_name"]: c["allocation_percentage_of_total_portfolio"] for c in allocation["global_cockpit_allocation"]}
                names = list(ratios.keys())
                holdings = []
                for index, name in enumerate(names):
                    shift = 0.08 if index == 0 else (-0.08 if index == 1 else 0.0)
                    holdings.append({"cockpit_name": name, "market_value": (ratios[name] + shift) * 1_000_000})
                try:
                    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                        graph = build_companion_graph(store, checkpointer=saver)
                        config = {"configurable": {"thread_id": f"companion-{sid}-th"}, "recursion_limit": MAX_STEPS}
                        state = make_state(
                            sid,
                            {"trigger_type": "threshold", "event_description": "持仓偏离超过阈值", "rule": {"threshold": 0.05}},
                            {"holdings": holdings, "target_weights": ratios},
                            thread_id=config["configurable"]["thread_id"],
                        )
                        r = await graph.ainvoke(state, config)
                        self.assertIn("__interrupt__", r)
                        payload = r["__interrupt__"][0].value
                        self.assertEqual(payload["gate"], "rebalance_confirm")
                        self.assertEqual(payload["artifact"], "companion")
                        self.assertTrue(payload["summary"]["action_list"])
                        self.assertEqual(r["companion_report"]["report_type"], "Discipline_Reminder")
                        self.assertTrue(r["companion_report"]["action_list"])

                        r2 = await graph.ainvoke(Command(resume={"action": "approve"}), config)
                        self.assertTrue(r2["finalized"])
                    art = store.get_latest_artifact(sid, "companion_report")
                    self.assertEqual(art["status"], "approved")
                    decisions = [e["payload"] for e in store.get_audit(sid) if e["event"] == "approval_decision"]
                    self.assertEqual(decisions[-1]["gate"], "rebalance_confirm")
                    self.assertEqual(decisions[-1]["action"], "approve")
                    # upstream artifacts untouched
                    for name in ("profile", "goal_quantification", "allocation", "screening"):
                        self.assertEqual(store.get_latest_artifact(sid, name)["version"], 1)
                        self.assertEqual(store.get_latest_artifact(sid, name)["status"], "approved")
                finally:
                    store.close()

        asyncio.run(scenario())

    def test_threshold_reject_marks_artifact_rejected(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                sid, allocation = seed_completed_session(store)
                ratios = {c["cockpit_name"]: c["allocation_percentage_of_total_portfolio"] for c in allocation["global_cockpit_allocation"]}
                names = list(ratios.keys())
                holdings = []
                for index, name in enumerate(names):
                    shift = 0.10 if index == 0 else (-0.10 if index == 1 else 0.0)
                    holdings.append({"cockpit_name": name, "market_value": (ratios[name] + shift) * 1_000_000})
                try:
                    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                        graph = build_companion_graph(store, checkpointer=saver)
                        config = {"configurable": {"thread_id": f"companion-{sid}-rej"}, "recursion_limit": MAX_STEPS}
                        state = make_state(
                            sid,
                            {"trigger_type": "threshold", "event_description": "偏离", "rule": {"threshold": 0.05}},
                            {"holdings": holdings, "target_weights": ratios},
                            thread_id=config["configurable"]["thread_id"],
                        )
                        await graph.ainvoke(state, config)
                        r2 = await graph.ainvoke(Command(resume={"action": "reject"}), config)
                        self.assertTrue(r2["finalized"])
                    self.assertEqual(store.get_latest_artifact(sid, "companion_report")["status"], "rejected")
                finally:
                    store.close()

        asyncio.run(scenario())

    def test_schedule_trigger_quarterly_review(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                sid, _ = seed_completed_session(store)
                try:
                    async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                        graph = build_companion_graph(store, checkpointer=saver)
                        config = {"configurable": {"thread_id": f"companion-{sid}-sch"}, "recursion_limit": MAX_STEPS}
                        state = make_state(sid, {"trigger_type": "schedule", "event_description": "定期复盘（quarterly）"}, thread_id=config["configurable"]["thread_id"])
                        r = await graph.ainvoke(state, config)
                        self.assertNotIn("__interrupt__", r)
                        self.assertTrue(r["finalized"])
                        report = r["companion_report"]
                        self.assertEqual(report["report_type"], "Quarterly_Review_Report")
                        self.assertTrue(report["goal_progress_check"])
                        for key in ("total_return", "allocation_contribution", "selection_contribution", "interaction_contribution"):
                            self.assertIn(key, report["portfolio_attribution"])
                        self.assertIn("conclusion", report["risk_budget_audit"])
                        self.assertTrue(report["next_steps"])
                finally:
                    store.close()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
