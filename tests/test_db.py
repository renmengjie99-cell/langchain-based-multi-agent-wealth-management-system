import tempfile
import unittest
from pathlib import Path

from wealth_agent.db import Store


class StoreTests(unittest.TestCase):
    def test_artifacts_are_versioned_and_audited(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "test.db")
            session_id = store.create_session("测试客户", {"x": 1})

            v1 = store.save_artifact(
                session_id, "goal_quantification", {"value": 1}
            )
            v2 = store.save_artifact(
                session_id, "goal_quantification", {"value": 2}
            )
            self.assertEqual((v1, v2), (1, 2))

            artifacts = store.get_artifacts(session_id)
            self.assertEqual(len(artifacts), 2)
            self.assertEqual(artifacts[0]["version"], 2)

            store.log(session_id, "trace-1", "tool_call", {"name": "x"})
            audit = store.get_audit(session_id)
            self.assertEqual(audit[0]["event"], "tool_call")

            store.update_session_status(session_id, "completed")
            self.assertEqual(
                store.get_session(session_id)["status"], "completed"
            )
            self.assertEqual(len(store.list_sessions()), 1)
            store.close()


if __name__ == "__main__":
    unittest.main()
