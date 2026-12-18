import unittest

from wealth_agent.compliance import check_text


class ComplianceTests(unittest.TestCase):
    def test_forbidden_phrase_is_caught(self):
        result = check_text("这个产品保本保息，稳赚不赔。")
        self.assertFalse(result["ok"])
        self.assertIn("保本保息", result["hits"])

    def test_standard_disclaimer_passes(self):
        result = check_text(
            "本测算仅为数学推演，不构成任何收益承诺或担保。"
        )
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
