import json
import tempfile
import unittest
from pathlib import Path

from wealth_agent.compliance import check_text, find_forbidden
from wealth_agent.contracts import ComplianceVerdict, GOAL_COMPLIANCE_NOTE, GoalInput
from wealth_agent.db import Store
from wealth_agent.mock_agents import build_goal_output
from wealth_agent.nodes.compliance import make_compliance_node


class StubJudge:
    def __init__(self, verdict=None, raise_error=False):
        self.verdict = verdict
        self.raise_error = raise_error
        self.prompts: list[str] = []

    def with_structured_output(self, schema):
        return self

    def invoke(self, prompt):
        self.prompts.append(prompt)
        if self.raise_error:
            raise RuntimeError("judge down")
        return self.verdict


CASE_PATH = Path(__file__).resolve().parent.parent / "examples" / "education_case.json"


def goal_artifact(session_id="S-1", note=GOAL_COMPLIANCE_NOTE):
    data = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    input_model = GoalInput.model_validate({**data, "session_id": session_id})
    output = build_goal_output(input_model.model_dump()).model_dump()
    output["compliance_note"] = note
    return output


class KeywordExemptionTests(unittest.TestCase):
    def test_negated_disclosure_is_not_a_violation(self):
        result = check_text("本测算不构成预期收益承诺，也不承诺保本保息，严禁使用稳赚不赔等表述。")
        self.assertTrue(result["ok"], result)
        self.assertEqual(find_forbidden("不构成预期收益承诺"), [])

    def test_positive_violation_still_caught(self):
        result = check_text("该产品预期收益 8%，稳赚不赔。")
        self.assertFalse(result["ok"])
        self.assertIn("预期收益", result["hits"])
        self.assertIn("稳赚不赔", result["hits"])

    def test_mixed_negated_and_positive_occurrence(self):
        text = "不构成预期收益承诺；但本产品预期收益可达 8%。"
        self.assertIn("预期收益", find_forbidden(text))


class ComplianceNodeTests(unittest.TestCase):
    def test_keyword_layer_blocks_and_counts_attempt(self):
        node = make_compliance_node(judge_llm=None)
        artifact = goal_artifact()
        artifact["quantified_goals"][0]["warnings"].append("稳赚不赔")
        result = node(
            {
                "session_id": "S-1",
                "last_producer": "goals",
                "goals": artifact,
                "compliance_attempts": {},
            }
        )
        self.assertFalse(result["compliance_result"]["ok"])
        self.assertIn("稳赚不赔", result["compliance_result"]["hits"])
        self.assertEqual(result["compliance_attempts"]["goals"], 1)
        self.assertIn("合规检查未通过", result["review_comment"])

    def test_semantic_judge_pass_and_fail(self):
        artifact = goal_artifact()
        passing = StubJudge(ComplianceVerdict(passed=True, violations=[], severity="none", reason="ok"))
        node = make_compliance_node(judge_llm=passing)
        result = node({"session_id": "S-1", "last_producer": "goals", "goals": artifact, "compliance_attempts": {}})
        self.assertTrue(result["compliance_result"]["ok"], result)
        self.assertFalse(result["compliance_result"]["degraded"])
        self.assertIn("产物类型：goals", passing.prompts[0])

        failing = StubJudge(
            ComplianceVerdict(passed=False, violations=["将所需收益率表述为预期收益"], severity="high", reason="promise")
        )
        node = make_compliance_node(judge_llm=failing)
        result = node({"session_id": "S-1", "last_producer": "goals", "goals": artifact, "compliance_attempts": {}})
        self.assertFalse(result["compliance_result"]["ok"])
        self.assertEqual(result["compliance_result"]["severity"], "high")
        self.assertIn("将所需收益率表述为预期收益", result["compliance_result"]["hits"])
        self.assertEqual(result["compliance_attempts"]["goals"], 1)

    def test_judge_failure_is_fail_closed(self):
        artifact = goal_artifact()
        node = make_compliance_node(judge_llm=StubJudge(raise_error=True))
        result = node({"session_id": "S-1", "last_producer": "goals", "goals": artifact, "compliance_attempts": {}})
        self.assertFalse(result["compliance_result"]["ok"])
        self.assertTrue(result["compliance_result"]["degraded"])
        self.assertEqual(result["compliance_result"]["severity"], "high")
        self.assertEqual(result["compliance_attempts"]["goals"], 1)

    def test_disclosure_injection_fixes_artifact_and_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "t.db")
            sid = store.create_session("测试", {}, workflow_type="quick_goal")
            artifact = goal_artifact(session_id=sid, note="")
            store.save_artifact(sid, "goal_quantification", artifact, status="draft")
            node = make_compliance_node(store, judge_llm=None)
            result = node({"session_id": sid, "thread_id": sid, "last_producer": "goals", "goals": artifact, "compliance_attempts": {}})
            self.assertTrue(result["compliance_result"]["ok"])
            self.assertTrue(result["compliance_result"]["injected"])
            self.assertEqual(result["goals"]["compliance_note"], GOAL_COMPLIANCE_NOTE)
            latest = store.get_latest_artifact(sid, "goal_quantification")
            self.assertEqual(latest["data"]["compliance_note"], GOAL_COMPLIANCE_NOTE)
            # Rigid goal artefact waits for the human review gate.
            self.assertEqual(latest["status"], "pending_review")
            store.close()


if __name__ == "__main__":
    unittest.main()
