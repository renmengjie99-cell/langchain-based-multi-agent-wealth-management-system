import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from server.app import create_app
from server.auth import create_user
from wealth_agent.config import Settings

ROOT = Path(__file__).resolve().parent.parent
CASE_PATH = ROOT / "examples" / "education_case.json"


class AuthL5Tests(unittest.TestCase):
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
            auth_required=True,
        )
        self.app = create_app(self.settings)
        self._cm = TestClient(self.app)
        self.client = self._cm.__enter__()
        store = self.app.state.store
        create_user(store, "adv_test", "advpass123", "advisor", "顾问甲")
        create_user(store, "cli_test", "clipass123", "client", "客户乙")

    def tearDown(self):
        self._cm.__exit__(None, None, None)
        self._tmp.cleanup()

    def _login(self, username, password):
        return self.client.post("/api/auth/login", json={"username": username, "password": password})

    def _logout(self):
        self.client.post("/api/auth/logout")

    def _wait_state(self, sid, predicate, timeout=8.0):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            res = self.client.get(f"/api/sessions/{sid}/state")
            self.assertEqual(res.status_code, 200, res.text)
            last = res.json()
            if predicate(last):
                return last
            time.sleep(0.05)
        self.fail(f"state predicate not met; last={json.dumps(last, ensure_ascii=False)[:700]}")

    def test_login_required_and_auth_endpoints(self):
        # static & public endpoints remain accessible
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        me = self.client.get("/api/auth/me").json()
        self.assertTrue(me["auth_required"])
        self.assertIsNone(me["user"])

        # protected API requires login
        res = self.client.get("/api/sessions")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json()["error"]["code"], "unauthorized")

        # wrong password
        bad = self._login("adv_test", "wrong")
        self.assertEqual(bad.status_code, 401)
        self.assertEqual(bad.json()["error"]["code"], "invalid_credentials")

        # advisor login sets cookie
        ok = self._login("adv_test", "advpass123")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["user"]["role"], "advisor")
        self.assertIn("wealth_auth", ok.cookies)
        self.assertEqual(self.client.get("/api/sessions").status_code, 200)
        me = self.client.get("/api/auth/me").json()
        self.assertEqual(me["user"]["username"], "adv_test")
        self.assertEqual(me["user"]["display_name"], "顾问甲")

        # logout invalidates the session
        self._logout()
        self.assertEqual(self.client.get("/api/sessions").status_code, 401)

    def test_client_cannot_approve_gates_but_can_confirm_params(self):
        self.assertEqual(self._login("cli_test", "clipass123").status_code, 200)
        case = json.loads(CASE_PATH.read_text(encoding="utf-8"))
        sid = self.client.post("/api/sessions", json={"client_name": "权限测试客户"}).json()["session_id"]
        run = self.client.post(
            f"/api/sessions/{sid}/run",
            json={"type": "input", "payload": {"goal_input": case}},
        )
        self.assertEqual(run.status_code, 202)

        # client may confirm extracted params
        self._wait_state(sid, lambda s: s["status"] == "waiting_approval")
        res = self.client.post(
            f"/api/sessions/{sid}/resume",
            json={"type": "resume", "payload": {"action": "approve"}},
        )
        self.assertEqual(res.status_code, 202, res.text)

        # client may NOT approve the rigid-goal review gate
        self._wait_state(
            sid,
            lambda s: s["status"] == "waiting_approval"
            and s["pending_interrupts"]
            and s["pending_interrupts"][0].get("gate") == "rigid_goal_review",
        )
        denied = self.client.post(
            f"/api/sessions/{sid}/resume",
            json={"type": "resume", "payload": {"action": "approve"}},
        )
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(denied.json()["error"]["code"], "advisor_required")

        # client cannot use advisor-only operational endpoints
        for method, path, body in [
            ("post", "/api/events/market", {"session_id": sid, "event_description": "x"}),
            ("post", "/api/triggers", {"session_id": sid}),
            ("get", "/api/metrics", None),
        ]:
            if method == "post":
                r = self.client.post(path, json=body)
            else:
                r = self.client.get(path)
            self.assertEqual(r.status_code, 403, f"{method} {path}: {r.text}")
            self.assertEqual(r.json()["error"]["code"], "advisor_required")

        # report export is readable for the client
        report = self.client.get(f"/api/sessions/{sid}/report")
        self.assertEqual(report.status_code, 200)
        self.assertIn("权限测试客户", report.text)

        # advisor approves -> completes; audit records real user names
        self._logout()
        self.assertEqual(self._login("adv_test", "advpass123").status_code, 200)
        ok = self.client.post(
            f"/api/sessions/{sid}/resume",
            json={"type": "resume", "payload": {"action": "approve"}},
        )
        self.assertEqual(ok.status_code, 202, ok.text)
        self._wait_state(sid, lambda s: s["status"] == "completed")

        audit = self.client.get(f"/api/sessions/{sid}/audit").json()["events"]
        decisions = [e["payload"] for e in audit if e["event"] == "approval_decision"]
        by_gate = {d["gate"]: d for d in decisions}
        self.assertEqual(by_gate["param_confirm"]["decided_by"], "客户乙")
        self.assertEqual(by_gate["rigid_goal_review"]["decided_by"], "顾问甲")
        self.assertEqual(by_gate["rigid_goal_review"]["action"], "approve")

        # report export as advisor contains the analysis sections
        report = self.client.get(f"/api/sessions/{sid}/report").text
        self.assertIn("财富规划报告", report)
        self.assertIn("目标量化", report)
        self.assertIn("不构成", report)
        bad_format = self.client.get(f"/api/sessions/{sid}/report?format=xml")
        self.assertEqual(bad_format.status_code, 400)

        metrics = self.client.get("/api/metrics").json()
        self.assertGreaterEqual(metrics["sessions"]["total"], 1)
        self.assertIn("approve", metrics["approval_decisions"])
        self.assertGreaterEqual(metrics["approval_decisions"]["approve"], 2)

    def test_backup_script_copies_sqlite_databases(self):
        # make sure both database files exist
        sqlite3.connect(self.settings.checkpoint_path).close()
        out_dir = Path(self._tmp.name) / "backups"
        env = dict(os.environ)
        env.update(
            {
                "WEALTH_DB_PATH": str(self.settings.db_path),
                "WEALTH_CHECKPOINT_PATH": str(self.settings.checkpoint_path),
            }
        )
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "backup.py"), "--out", str(out_dir)],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((out_dir / self.settings.db_path.name).exists())
        self.assertTrue((out_dir / self.settings.checkpoint_path.name).exists())
        self.assertGreater((out_dir / self.settings.db_path.name).stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
