import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from langchain.agents import create_agent
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.types import Command

from server.bus import Bus
from server.runner import pump, translate
from tests.fakes import ScriptedChatModel, education_tool_args, tool_call_message
from wealth_agent.contracts import GoalOutput
from wealth_agent.db import Store
from wealth_agent.graph import MAX_STEPS, build_graph
from wealth_agent.mock_agents import build_goal_output
from wealth_agent.skill import load_skill
from wealth_agent.tools.compliance_tools import compliance_check
from wealth_agent.tools.finance_tools import calculate_goal

CASE_PATH = Path(__file__).resolve().parent.parent / "examples" / "education_case.json"


class StreamEventTests(unittest.TestCase):
    def test_translate_maps_interrupt_and_compliance(self):
        self.assertEqual(
            translate("updates", {"__interrupt__": (type("I", (), {"value": {"kind": "question", "question": "q"}})(),)})[0]["kind"],
            "question",
        )
        events = translate(
            "updates",
            {"compliance_check": {"compliance_result": {"ok": True, "hits": [], "severity": "none"}}},
        )
        self.assertEqual(events[0]["kind"], "compliance_result")
        self.assertTrue(events[0]["ok"])
        events = translate("updates", {"goals": {"goals": {"quantified_goals": []}}})
        self.assertEqual(events[0]["kind"], "artifact")
        events = translate("tasks", {"name": "intake", "input": {}})
        self.assertEqual(events[0]["kind"], "node_start")
        events = translate("tasks", {"name": "intake", "result": {}, "error": None, "interrupts": []})
        self.assertEqual(events[0]["kind"], "node_end")

    def test_pump_streams_tool_events_from_real_agent_loop(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                store = Store(tmp_path / "test.db")
                data = json.loads(CASE_PATH.read_text(encoding="utf-8"))
                sid = store.create_session(data["client_name"], data, workflow_type="quick_goal")
                goal_input = {**data, "session_id": sid}

                model = ScriptedChatModel(
                    responses=[
                        tool_call_message("calculate_goal", education_tool_args(), "call_1"),
                        tool_call_message("GoalOutput", build_goal_output(goal_input).model_dump(), "call_2"),
                    ]
                )
                _, body = load_skill("goal-quantification")
                agent = create_agent(
                    model=model,
                    tools=[calculate_goal, compliance_check],
                    system_prompt=body,
                    response_format=GoalOutput,
                )
                bus = Bus()
                async with AsyncSqliteSaver.from_conn_string(str(tmp_path / "ckpt.db")) as saver:
                    graph = build_graph(store, agent, checkpointer=saver, model_name="scripted")
                    config = {"configurable": {"thread_id": sid}, "recursion_limit": MAX_STEPS}
                    state = {
                        "session_id": sid,
                        "thread_id": sid,
                        "workflow_type": "quick_goal",
                        "goal_input": goal_input,
                        "structured_input": True,
                    }
                    # First run stops at the parameter-confirmation gate.
                    await pump(
                        graph, state, config, sid, bus, store,
                        model_name="scripted", skill_version="1.1.0",
                    )
                    gates_so_far = [
                        e["gate"] for e in bus.history(sid) if e["kind"] == "approval_required"
                    ]
                    self.assertEqual(gates_so_far, ["param_confirm"])
                    self.assertEqual(
                        [e["kind"] for e in bus.history(sid) if e["kind"] == "tool_call"], []
                    )

                    # Approve the params -> the real goals agent loop runs with tools.
                    await pump(
                        graph, Command(resume={"action": "approve"}), config, sid, bus, store,
                        model_name="scripted", skill_version="1.1.0",
                    )
                events = bus.history(sid)
                kinds = [e["kind"] for e in events]
                for expected_kind in (
                    "run_start", "node_start", "llm_response", "tool_call",
                    "tool_result", "artifact", "compliance_result",
                    "approval_required", "session_status",
                ):
                    self.assertIn(expected_kind, kinds)
                tool_calls = [e for e in events if e["kind"] == "tool_call"]
                self.assertEqual(tool_calls[0]["name"], "calculate_goal")
                self.assertEqual(tool_calls[0]["agent"], "goals")
                gates = [e["gate"] for e in events if e["kind"] == "approval_required"]
                self.assertEqual(gates, ["param_confirm", "rigid_goal_review"])
                seqs = [e["seq"] for e in events]
                self.assertEqual(seqs, sorted(seqs))
                self.assertEqual(len(set(seqs)), len(seqs))
                audit_events = [e["event"] for e in store.get_audit(sid)]
                self.assertIn("approval_required", audit_events)
                store.close()

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
