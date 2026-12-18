import json
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from server.app import create_app
from wealth_agent.config import Settings


class ApiL4Tests(unittest.TestCase):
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
        self.sid = self._seed_completed_session()

    def tearDown(self):
        self._cm.__exit__(None, None, None)
        self._tmp.cleanup()

    def _seed_completed_session(self) -> str:
        store = self.app.state.store
        sid = store.create_session("陪伴API客户", {}, workflow_type="full_advisory")
        store.save_artifact(sid, "profile", {"risk_profile": {"max_drawdown_tolerance": 0.15, "behavioral_bias": "损失厌恶倾向"}, "constraint_profile": {"prohibited_investments": ["地产", "军工"]}}, status="approved", skill_id="CP-KYC-001", skill_version="1.0.0")
        store.save_artifact(
            sid,
            "goal_quantification",
            {
                "quantified_goals": [
                    {
                        "goal_id": "G001",
                        "wish": "子女教育",
                        "target_profile": {"target_amount_fv": 2010143.46, "time_horizon_years": 6},
                        "risk_budget": {"within_risk_budget": True},
                    }
                ],
                "sensitivity_analysis": "演示",
                "compliance_note": "本测算基于明示假设，仅为数学推演，不构成任何收益承诺或担保。",
            },
            status="approved",
            skill_id="GQ-CFP-002",
            skill_version="1.1.0",
        )
        allocation = {
            "allocation_type": "Allocation_Plan_V1",
            "global_cockpit_allocation": [
                {"cockpit_name": "成长舱", "allocation_percentage_of_total_portfolio": 0.7},
                {"cockpit_name": "全球舱", "allocation_percentage_of_total_portfolio": 0.3},
            ],
            "portfolio_summary": {"total_allocation_check": 1.0},
        }
        store.save_artifact(sid, "allocation", allocation, status="approved", skill_id="AA-CFP-003", skill_version="1.0.0")
        store.save_artifact(sid, "screening", {"screened_portfolio": []}, status="approved", skill_id="wealth-product-screening", skill_version="1.0.0")
        store.update_session_status(sid, "completed")
        return sid

    def _wait_state(self, predicate, timeout: float = 8.0) -> dict:
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            res = self.client.get(f"/api/sessions/{self.sid}/state")
            self.assertEqual(res.status_code, 200)
            last = res.json()
            if predicate(last):
                return last
            time.sleep(0.05)
        self.fail(f"state predicate not met; last={json.dumps(last, ensure_ascii=False)[:900]}")

    def test_event_trigger_idempotency_and_report(self):
        res = self.client.post(
            "/api/events/market",
            json={
                "session_id": self.sid,
                "event_description": "VIX 飙升突破 30",
                "trigger_id": "T-FIXED-EVENT-1",
            },
        )
        self.assertEqual(res.status_code, 202, res.text)
        body = res.json()
        self.assertEqual(body["trigger_id"], "T-FIXED-EVENT-1")
        self.assertEqual(body["session_id"], self.sid)

        state = self._wait_state(
            lambda s: s["artifacts"].get("companion_report")
            and any(r["trigger_id"] == "T-FIXED-EVENT-1" and r["status"] == "completed" for r in s.get("companion_runs", []))
        )
        report = state["artifacts"]["companion_report"]["data"]
        self.assertEqual(report["report_type"], "Market_Volatility_Interpretation")
        self.assertIn("VIX", report["trigger_event"])
        self.assertEqual(state["artifacts"]["companion_report"]["status"], "approved")
        self.assertEqual(state["status"], "completed")

        replay = self.client.get(f"/api/sessions/{self.sid}/events?replay=1").text
        self.assertIn("companion_report", replay)
        self.assertIn("event: completed", replay)

        dup = self.client.post(
            "/api/events/market",
            json={"session_id": self.sid, "event_description": "重复", "trigger_id": "T-FIXED-EVENT-1"},
        )
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(dup.json()["error"]["code"], "duplicate_trigger")

    def test_portfolio_threshold_trigger_and_gate_resume(self):
        # small deviation -> not triggered
        res = self.client.post(
            f"/api/sessions/{self.sid}/portfolio",
            json={
                "holdings": [
                    {"cockpit_name": "成长舱", "market_value": 720000},
                    {"cockpit_name": "全球舱", "market_value": 280000},
                ],
                "threshold": 0.05,
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.json()["triggered"])

        # large deviation -> triggered -> waiting approval gate
        res = self.client.post(
            f"/api/sessions/{self.sid}/portfolio",
            json={
                "holdings": [
                    {"cockpit_name": "成长舱", "market_value": 850000},
                    {"cockpit_name": "全球舱", "market_value": 150000},
                ],
                "threshold": 0.05,
            },
        )
        self.assertEqual(res.status_code, 202, res.text)
        self.assertTrue(res.json()["triggered"])
        trigger_id = res.json()["trigger_id"]

        waiting = self._wait_state(
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"]
            and s["pending_interrupts"][0].get("gate") == "rebalance_confirm"
        )
        summary = waiting["pending_interrupts"][0]["summary"]
        self.assertEqual(summary["report_type"], "Discipline_Reminder")
        self.assertTrue(summary["action_list"])
        self.assertEqual(waiting["artifacts"]["companion_report"]["data"]["report_type"], "Discipline_Reminder")
        self.assertEqual(waiting["artifacts"]["companion_report"]["status"], "pending_review")

        resume = self.client.post(
            f"/api/sessions/{self.sid}/resume",
            json={"type": "resume", "payload": {"action": "approve"}},
        )
        self.assertEqual(resume.status_code, 202, resume.text)
        done = self._wait_state(
            lambda s: any(r["trigger_id"] == trigger_id and r["status"] == "completed" for r in s.get("companion_runs", []))
            and s["status"] == "completed"
        )
        self.assertEqual(done["artifacts"]["companion_report"]["status"], "approved")
        self.assertEqual(done["pending_interrupts"], [])
        # parent main artifacts unchanged
        self.assertEqual(done["artifacts"]["goal_quantification"]["version"], 1)
        self.assertEqual(done["artifacts"]["allocation"]["version"], 1)

    def test_schedule_trigger_create_fire_dedupe_disable(self):
        res = self.client.post(
            "/api/triggers",
            json={"session_id": self.sid, "frequency": "quarterly"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        trig = res.json()["trigger"]
        self.assertEqual(trig["kind"], "schedule")
        self.assertTrue(trig["enabled"])
        self.assertEqual(trig["rule"]["frequency"], "quarterly")

        listed = self.client.get(f"/api/triggers?session_id={self.sid}").json()["triggers"]
        self.assertTrue(any(t["id"] == trig["id"] for t in listed))

        fire = self.client.post(f"/api/triggers/{trig['id']}/fire")
        self.assertEqual(fire.status_code, 202, fire.text)
        state = self._wait_state(
            lambda s: s["artifacts"].get("companion_report")
            and s["artifacts"]["companion_report"]["data"]["report_type"] == "Quarterly_Review_Report"
            and any(r["trigger_type"] == "schedule" and r["status"] == "completed" for r in s.get("companion_runs", []))
        )
        report = state["artifacts"]["companion_report"]["data"]
        self.assertTrue(report["goal_progress_check"])
        self.assertIn("next_steps", report)

        # same day -> dedupe
        again = self.client.post(f"/api/triggers/{trig['id']}/fire")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.json()["error"]["code"], "duplicate_trigger")

        disabled = self.client.delete(f"/api/triggers/{trig['id']}")
        self.assertEqual(disabled.status_code, 200)
        self.assertTrue(disabled.json()["disabled"])
        fire_disabled = self.client.post(f"/api/triggers/{trig['id']}/fire")
        self.assertEqual(fire_disabled.status_code, 400)
        self.assertEqual(fire_disabled.json()["error"]["code"], "trigger_disabled")

    def test_validation_errors(self):
        res = self.client.post("/api/events/market", json={"session_id": "S-NOPE", "event_description": "x"})
        self.assertEqual(res.status_code, 404)
        res = self.client.post("/api/triggers", json={"session_id": "S-NOPE"})
        self.assertEqual(res.status_code, 404)
        res = self.client.post("/api/triggers/999999/fire")
        self.assertEqual(res.status_code, 404)
        res = self.client.delete("/api/triggers/999999")
        self.assertEqual(res.status_code, 404)


if __name__ == "__main__":
    unittest.main()
