import json
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from server.app import create_app
from wealth_agent.config import Settings

TWO_GOALS = Path(__file__).resolve().parent.parent / "examples" / "two_goals_case.json"


class ApiL3Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp_path = Path(self._tmp.name)
        self.settings = Settings(
            base_url="http://127.0.0.1:9",
            api_key="",
            model="qwen-plus",
            judge_model="qwen-flash",
            temperature=0.2,
            max_tokens=4096,
            db_path=tmp_path / "web.db",
            checkpoint_path=tmp_path / "web_ckpt.db",
            fake_model=True,
        )
        self.app = create_app(self.settings)
        self._cm = TestClient(self.app)
        self.client = self._cm.__enter__()

    def tearDown(self):
        self._cm.__exit__(None, None, None)
        self._tmp.cleanup()

    def _wait_state(self, sid: str, predicate, timeout: float = 8.0) -> dict:
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            res = self.client.get(f"/api/sessions/{sid}/state")
            self.assertEqual(res.status_code, 200)
            last = res.json()
            if predicate(last):
                return last
            time.sleep(0.05)
        self.fail(f"state predicate not met; last={json.dumps(last, ensure_ascii=False)[:800]}")

    def _resume(self, sid: str, payload: dict):
        res = self.client.post(
            f"/api/sessions/{sid}/resume",
            json={"type": "resume", "payload": payload},
        )
        self.assertEqual(res.status_code, 202, res.text)

    def _drive_full_advisory(self, sid: str, max_steps: int = 20) -> dict:
        gates_seen: list[str] = []
        state = self._wait_state(
            sid,
            lambda s: s["status"] in ("waiting_approval", "waiting_user", "completed", "failed"),
        )
        steps = 0
        while state["status"] in ("waiting_approval", "waiting_user") and steps < max_steps:
            steps += 1
            interrupt = state["pending_interrupts"][0]
            if interrupt.get("kind") == "question":
                gates_seen.append("question")
                self._resume(sid, {"answer": "我 45 岁，不想碰地产和军工，亏 20% 心里难受但能等。"})
            else:
                gate = interrupt.get("gate")
                gates_seen.append(gate)
                self._resume(sid, {"action": "approve"})
            state = self._wait_state(
                sid,
                lambda s: s["status"] in ("waiting_approval", "waiting_user", "completed", "failed"),
            )
        self.assertEqual(state["status"], "completed", json.dumps(state, ensure_ascii=False)[:600])
        return {"state": state, "gates": gates_seen}

    def test_full_advisory_structured_flow(self):
        data = json.loads(TWO_GOALS.read_text(encoding="utf-8"))
        res = self.client.post("/api/sessions", json={"client_name": "全链客户", "workflow_type": "full_advisory"})
        sid = res.json()["session_id"]
        run = self.client.post(
            f"/api/sessions/{sid}/run",
            json={"type": "input", "payload": {"goal_input": data}},
        )
        self.assertEqual(run.status_code, 202)

        result = self._drive_full_advisory(sid)
        self.assertEqual(
            result["gates"],
            ["param_confirm", "question", "profile_review", "rigid_goal_review", "allocation_review", "screening_review"],
        )
        state = result["state"]
        artifacts = state["artifacts"]
        self.assertEqual(
            set(artifacts), {"profile", "goal_quantification", "allocation", "screening"}
        )
        for name, artifact in artifacts.items():
            self.assertEqual(artifact["status"], "approved", name)
            self.assertEqual(artifact["version"], 1)
        self.assertEqual(state["workflow_type"], "full_advisory")
        self.assertIn("成长舱", {
            c["cockpit_name"] for c in artifacts["allocation"]["data"]["global_cockpit_allocation"]
        })
        screening = artifacts["screening"]["data"]
        for item in screening["screened_portfolio"]:
            for entry in item["shortlist"]:
                self.assertLessEqual(entry["key_metrics"]["max_drawdown_3y"], 0.15 + 1e-9)
                self.assertTrue(entry["contract_key_points"]["investment_scope"])

        replay = self.client.get(f"/api/sessions/{sid}/events?replay=1").text
        for kind in ("artifact", "approval_required", "compliance_result", "completed"):
            self.assertIn(f"event: {kind}", replay)
        self.assertIn('"name": "profile"', replay)
        self.assertIn('"name": "allocation"', replay)
        self.assertIn('"name": "screening"', replay)

        audit = self.client.get(f"/api/sessions/{sid}/audit").json()["events"]
        decisions = [e["payload"]["gate"] for e in audit if e["event"] == "approval_decision"]
        self.assertEqual(decisions, ["param_confirm", "profile_review", "rigid_goal_review", "allocation_review", "screening_review"])
        saved = [e["payload"]["name"] for e in audit if e["event"] == "artifact_saved"]
        self.assertEqual(sorted(saved), ["allocation", "goal_quantification", "profile", "screening"])

    def test_full_advisory_text_input(self):
        text = "女儿 6 年后出国读本科，目前费用约 150 万，已准备 80 万，每月能投 1 万，稳健，可接受最大回撤 15%"
        sid = self.client.post(
            "/api/sessions", json={"client_name": "文本全链客户", "workflow_type": "full_advisory"}
        ).json()["session_id"]
        run = self.client.post(
            f"/api/sessions/{sid}/run",
            json={"type": "input", "payload": {"text": text}},
        )
        self.assertEqual(run.status_code, 202)
        result = self._drive_full_advisory(sid)
        self.assertEqual(result["gates"][0], "param_confirm")
        self.assertIn("screening_review", result["gates"])
        self.assertEqual(result["state"]["artifacts"]["goal_quantification"]["data"]["quantified_goals"][0]["target_profile"]["target_amount_fv"], 2010143.46)


if __name__ == "__main__":
    unittest.main()
