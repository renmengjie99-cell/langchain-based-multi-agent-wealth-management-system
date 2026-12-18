import unittest

from wealth_agent.skill import load_skill


class SkillTests(unittest.TestCase):
    def test_load_goal_quantification_manifest(self):
        meta, body = load_skill("goal-quantification")
        self.assertEqual(meta["skill_id"], "GQ-CFP-002")
        self.assertEqual(meta["version"], "1.1.0")
        self.assertEqual(meta["artifact_name"], "goal_quantification")
        self.assertIn("calculate_goal", meta["tools"])
        self.assertIn("calculate_goal", body)
        self.assertIn("GoalOutput", body)

    def test_unknown_skill_raises(self):
        with self.assertRaises(FileNotFoundError):
            load_skill("no-such-skill")


if __name__ == "__main__":
    unittest.main()
