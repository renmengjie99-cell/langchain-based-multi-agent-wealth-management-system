import tempfile
import unittest
from pathlib import Path

from wealth_agent.db import Store


class StoreL0Tests(unittest.TestCase):
    def test_session_extended_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "test.db")
            sid = store.create_session(
                "测试客户", {"x": 1}, workflow_type="quick_goal", client_id="C001"
            )
            session = store.get_session(sid)
            self.assertEqual(session["workflow_type"], "quick_goal")
            self.assertEqual(session["client_id"], "C001")
            self.assertEqual(session["thread_id"], sid)
            store.close()

    def test_artifact_status_versioning_and_audit_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "test.db")
            sid = store.create_session("测试客户", {"x": 1})
            v1 = store.save_artifact(
                sid, "goal_quantification", {"value": 1}, status="draft",
                skill_id="GQ-CFP-002", skill_version="1.1.0", model="m",
            )
            self.assertEqual(v1, 1)
            store.set_latest_artifact_status(sid, "goal_quantification", "approved")
            v2 = store.save_artifact(
                sid, "goal_quantification", {"value": 2}, status="draft",
                skill_id="GQ-CFP-002", skill_version="1.1.0",
            )
            self.assertEqual(v2, 2)
            store.set_latest_artifact_status(sid, "goal_quantification", "approved")

            arts = store.get_artifacts(sid)
            self.assertEqual(len(arts), 2)
            latest, first = arts[0], arts[1]
            self.assertEqual(latest["version"], 2)
            self.assertEqual(latest["status"], "approved")
            self.assertEqual(first["status"], "superseded")
            self.assertEqual(latest["skill_id"], "GQ-CFP-002")
            self.assertEqual(latest["skill_version"], "1.1.0")

            store.log(sid, "t1", "tool_call", {"name": "x"}, agent="goals", parent_trace_id="t1")
            audit = store.get_audit(sid)
            self.assertEqual(audit[0]["agent"], "goals")
            self.assertEqual(audit[0]["parent_trace_id"], "t1")
            store.close()

    def test_old_database_is_migrated_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            import sqlite3

            conn = sqlite3.connect(path)
            conn.executescript(
                """
                CREATE TABLE sessions (id TEXT PRIMARY KEY, client_name TEXT NOT NULL,
                    status TEXT NOT NULL, input_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE artifacts (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL, name TEXT NOT NULL, version INTEGER NOT NULL,
                    data_json TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE audit (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL, trace_id TEXT NOT NULL, event TEXT NOT NULL,
                    payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
                    created_at TEXT NOT NULL);
                """
            )
            conn.commit()
            conn.close()
            store = Store(path)
            sid = store.create_session("旧客户", {"x": 1}, workflow_type="quick_goal")
            store.save_artifact(sid, "goal_quantification", {"v": 1})
            arts = store.get_artifacts(sid)
            self.assertEqual(arts[0]["status"], "approved")
            store.close()


if __name__ == "__main__":
    unittest.main()
