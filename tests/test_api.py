import json
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from server.app import create_app
from wealth_agent.config import Settings

CASE_PATH = Path(__file__).resolve().parent.parent / "examples" / "education_case.json"


def load_case() -> dict:
    return json.loads(CASE_PATH.read_text(encoding="utf-8"))


class ApiTests(unittest.TestCase):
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
        self.fail(f"state predicate not met in {timeout}s; last={json.dumps(last, ensure_ascii=False)[:800]}")

    def _resume(self, sid: str, payload: dict):
        res = self.client.post(
            f"/api/sessions/{sid}/resume",
            json={"type": "resume", "payload": payload},
        )
        self.assertEqual(res.status_code, 202, res.text)

    def _start_education(self) -> str:
        res = self.client.post("/api/sessions", json={"client_name": "测试客户", "workflow_type": "quick_goal"})
        self.assertEqual(res.status_code, 200)
        sid = res.json()["session_id"]
        run = self.client.post(
            f"/api/sessions/{sid}/run",
            json={"type": "input", "payload": {"goal_input": load_case()}},
        )
        self.assertEqual(run.status_code, 202)
        return sid

    def _pass_param_confirm(self, sid: str) -> dict:
        state = self._wait_state(sid, lambda s: s["status"] == "waiting_approval")
        self.assertEqual(state["pending_interrupts"][0]["gate"], "param_confirm")
        self.assertEqual(state["pending_interrupts"][0]["summary"]["wishes"][0]["years"], 6)
        self._resume(sid, {"action": "approve"})
        return state

    def test_index_and_static_assets_served(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("LangChain 多智能体财富管理系统", res.text)
        self.assertIn("/app.js", res.text)
        js = self.client.get("/app.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn("EventSource", js.text)
        css = self.client.get("/styles.css")
        self.assertEqual(css.status_code, 200)

    def test_quick_goal_flow_with_confirmation_and_approval(self):
        sid = self._start_education()

        confirm_state = self._pass_param_confirm(sid)
        self.assertEqual(confirm_state["compliance"], None)

        # After param confirm -> goals -> compliance -> rigid goal gate
        state = self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"][0].get("gate") == "rigid_goal_review",
        )
        artifact = state["artifacts"]["goal_quantification"]
        goal = artifact["data"]["quantified_goals"][0]
        self.assertAlmostEqual(goal["target_profile"]["target_amount_fv"], 2010143.46, places=2)
        self.assertEqual(state["compliance"]["ok"], True)

        # SSE history replay contains the expected event stream so far
        replay = self.client.get(f"/api/sessions/{sid}/events?replay=1")
        self.assertEqual(replay.status_code, 200)
        text = replay.text
        for kind in ("run_start", "node_start", "artifact", "compliance_result", "approval_required"):
            self.assertIn(f"event: {kind}", text)
        self.assertIn('"gate": "param_confirm"', text)
        self.assertNotIn("event: completed", text)

        self._resume(sid, {"action": "approve"})
        done = self._wait_state(sid, lambda s: s["status"] == "completed")
        self.assertEqual(done["pending_interrupts"], [])
        latest = self.app.state.store.get_artifacts(sid)[0]
        self.assertEqual(latest["version"], 1)
        self.assertEqual(latest["status"], "approved")

        replay2 = self.client.get(f"/api/sessions/{sid}/events?replay=1")
        self.assertIn("event: completed", replay2.text)
        self.assertIn("event: review_decision", replay2.text)

        sessions = self.client.get("/api/sessions").json()["sessions"]
        self.assertTrue(any(s["id"] == sid and s["status"] == "completed" for s in sessions))
        audit = self.client.get(f"/api/sessions/{sid}/audit").json()["events"]
        decisions = [e for e in audit if e["event"] == "approval_decision"]
        self.assertEqual([e["payload"]["gate"] for e in decisions],
                         ["param_confirm", "rigid_goal_review"])

        # Nothing pending after completion
        res = self.client.post(
            f"/api/sessions/{sid}/resume",
            json={"type": "resume", "payload": {"action": "approve"}},
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "no_pending_interrupt")

    def test_reject_creates_new_artifact_version(self):
        sid = self._start_education()
        self._pass_param_confirm(sid)
        self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"][0].get("gate") == "rigid_goal_review",
        )

        self._resume(sid, {"action": "reject", "comment": "请复核假设"})
        self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"][0].get("gate") == "rigid_goal_review"
            and s["artifacts"]["goal_quantification"]["version"] >= 2,
        )
        arts = self.client.get(f"/api/sessions/{sid}/artifacts").json()["artifacts"]
        versions = sorted(a["version"] for a in arts)
        self.assertEqual(versions, [1, 2])

        self._resume(sid, {"action": "approve"})
        done = self._wait_state(sid, lambda s: s["status"] == "completed")
        self.assertEqual(done["artifacts"]["goal_quantification"]["version"], 2)

    def test_text_input_clarify_then_confirm(self):
        sid = self.client.post("/api/sessions", json={"client_name": "文本客户"}).json()["session_id"]
        run = self.client.post(
            f"/api/sessions/{sid}/run",
            json={"type": "input", "payload": {"text": "我想给儿子攒大学学费"}},
        )
        self.assertEqual(run.status_code, 202)

        asking = self._wait_state(sid, lambda s: s["status"] == "waiting_user")
        self.assertEqual(asking["pending_interrupts"][0]["kind"], "question")
        self.assertIn("几年", asking["pending_interrupts"][0]["question"])

        self._resume(sid, {"answer": "8年后上大学，现在费用需要60万，每月能投3000元"})
        confirm = self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"][0].get("gate") == "param_confirm",
        )
        wish = confirm["pending_interrupts"][0]["summary"]["wishes"][0]
        self.assertEqual(wish["years"], 8)
        self.assertEqual(wish["current_cost_reference"], 600000)
        self.assertEqual(confirm["pending_interrupts"][0]["summary"]["session_id"], sid)

        self._resume(sid, {"action": "approve"})
        self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"][0].get("gate") == "rigid_goal_review",
        )
        self._resume(sid, {"action": "approve"})
        done = self._wait_state(sid, lambda s: s["status"] == "completed")
        artifact = done["artifacts"]["goal_quantification"]["data"]
        self.assertEqual(artifact["session_id"], sid)

        audit = self.client.get(f"/api/sessions/{sid}/audit").json()["events"]
        intake_events = [e for e in audit if e["event"] == "intake_result"]
        self.assertEqual([e["payload"]["ready"] for e in intake_events], [False, True])

    def test_confirm_edit_invalid_edit_and_cancel(self):
        sid = self._start_education()
        self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"][0].get("gate") == "param_confirm",
        )

        # valid edit -> confirm gate re-appears with updated values
        edited = load_case()
        edited["wishes"][0]["current_cost_reference"] = 2000000
        self._resume(sid, {"action": "edit", "edited": edited})
        updated = self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"][0].get("gate") == "param_confirm"
            and s["pending_interrupts"][0]["summary"]["wishes"][0]["current_cost_reference"] == 2000000,
        )
        self.assertIsNone(updated["pending_interrupts"][0].get("error"))

        # invalid edit -> error included in the next interrupt payload
        self._resume(sid, {"action": "edit", "edited": {"bad": 1}})
        invalid = self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"]
            and bool(s["pending_interrupts"][0].get("error")),
        )
        self.assertIn("不合法", invalid["pending_interrupts"][0]["error"])
        self.assertEqual(
            invalid["pending_interrupts"][0]["summary"]["wishes"][0]["current_cost_reference"],
            2000000,
        )

        # cancel -> finalize as failed
        self._resume(sid, {"action": "cancel"})
        failed = self._wait_state(sid, lambda s: s["status"] == "failed")
        self.assertEqual(failed["failed_reason"], "用户取消分析")
        replay = self.client.get(f"/api/sessions/{sid}/events?replay=1").text
        self.assertIn("event: failed", replay)

    def test_validation_and_error_shapes(self):
        # unknown session
        res = self.client.get("/api/sessions/S-NOPE/state")
        self.assertEqual(res.status_code, 404)
        self.assertEqual(res.json()["error"]["code"], "session_not_found")

        # neither text nor goal_input
        sid = self.client.post("/api/sessions", json={}).json()["session_id"]
        res = self.client.post(
            f"/api/sessions/{sid}/run",
            json={"type": "input", "payload": {"other": 1}},
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["error"]["code"], "unsupported_input")

        # schema validation failure
        bad = load_case()
        bad["wishes"][0]["years"] = 0
        res = self.client.post(
            f"/api/sessions/{sid}/run",
            json={"type": "input", "payload": {"goal_input": bad}},
        )
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["error"]["code"], "validation_error")

        # resume without a pending interrupt
        res = self.client.post(
            f"/api/sessions/{sid}/resume",
            json={"type": "resume", "payload": {"action": "approve"}},
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["error"]["code"], "no_pending_interrupt")

        # session busy lock
        self.app.state.running.add(sid)
        try:
            res = self.client.post(
                f"/api/sessions/{sid}/run",
                json={"type": "input", "payload": {"goal_input": load_case()}},
            )
            self.assertEqual(res.status_code, 409)
            self.assertEqual(res.json()["error"]["code"], "session_busy")
        finally:
            self.app.state.running.discard(sid)

        # initial state is idle
        state = self.client.get(f"/api/sessions/{sid}/state").json()
        self.assertEqual(state["status"], "idle")

    def test_replay_after_seq_returns_only_newer_events(self):
        sid = self._start_education()
        self._wait_state(sid, lambda s: s["status"] == "waiting_approval")
        full = self.client.get(f"/api/sessions/{sid}/events?replay=1").text
        seqs = [int(line.split(":", 1)[1]) for line in full.splitlines() if line.startswith("id: ")]
        self.assertTrue(seqs and seqs == sorted(seqs))
        mid = seqs[len(seqs) // 2]
        tail = self.client.get(f"/api/sessions/{sid}/events?replay=1&after={mid}").text
        tail_seqs = [int(line.split(":", 1)[1]) for line in tail.splitlines() if line.startswith("id: ")]
        self.assertTrue(all(s > mid for s in tail_seqs))
        # /state exposes the latest event seq so a restored page can resume SSE incrementally
        state = self.client.get(f"/api/sessions/{sid}/state").json()
        self.assertEqual(state["last_seq"], seqs[-1])


if __name__ == "__main__":
    unittest.main()
