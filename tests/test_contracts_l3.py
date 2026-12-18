import unittest

from wealth_agent.contracts import (
    AllocationPlan,
    CustomerProfile,
    ScreenedPortfolio,
)
from wealth_agent.skill import load_skill


class ContractL3Tests(unittest.TestCase):
    def test_new_skills_load_with_manifests(self):
        expected = {
            "customer-profile": ("CP-KYC-001", "profile"),
            "asset-allocation": ("AA-CFP-003", "allocation"),
            "product-screening": ("wealth-product-screening", "screening"),
            "dynamic-companion": ("dynamic-rebalancing-and-companion", "companion_report"),
        }
        for skill_id, (code, artifact) in expected.items():
            meta, body = load_skill(skill_id)
            self.assertEqual(meta["skill_id"], code)
            self.assertEqual(meta["artifact_name"], artifact)
            self.assertTrue(meta.get("tools"))
            self.assertIn("合规", body)

    def test_customer_profile_minimal(self):
        profile = CustomerProfile.model_validate(
            {
                "session_id": "S-1",
                "basic_profile": {"age": 45},
                "goal_profile": [{"goal_name": "子女教育", "target_amount": 1500000, "time_horizon": 3, "priority": "高"}],
                "risk_profile": {"risk_tolerance_score": 6, "max_drawdown_tolerance": 0.15},
                "constraint_profile": {"prohibited_investments": ["地产", "军工"]},
            }
        )
        self.assertEqual(profile.review_status, "pending_review")
        self.assertIn("不构成", profile.compliance_note)
        self.assertEqual(profile.risk_profile.risk_tolerance_score, 6)

    def test_allocation_plan_alias_and_validation(self):
        plan = AllocationPlan.model_validate(
            {
                "global_cockpit_allocation": [
                    {
                        "cockpit_name": "安全舱",
                        "purpose": "流动性",
                        "mapped_goals": ["G001"],
                        "allocation_percentage_of_total_portfolio": 0.1,
                        "internal_core_satellite_split": {"core": 1.0, "satellite": 0.0},
                        "asset_classes": [
                            {"class": "货币基金", "percentage_within_cockpit": 1.0, "role_in_portfolio": "流动性缓冲", "link_to_goal": "G001"}
                        ],
                    }
                ],
                "portfolio_summary": {
                    "total_allocation_check": 1.0,
                    "simulated_characteristics": {
                        "expected_annual_return_range": "基于历史模拟的概率性推断：2%–4%",
                        "estimated_max_drawdown": "1%",
                        "liquidity_reserve_months": 6,
                    },
                    "stress_test_summary": "ok",
                    "constraint_compliance": {"risk_budget_met": True, "liquidity_needs_met": True},
                },
                "logic_deduction_summary": "test",
            }
        )
        self.assertEqual(plan.global_cockpit_allocation[0].asset_classes[0].asset_class, "货币基金")
        self.assertIn("不构成", plan.compliance_note)

    def test_screened_portfolio_minimal(self):
        portfolio = ScreenedPortfolio.model_validate(
            {
                "screened_portfolio": [
                    {
                        "cockpit_name": "安全舱",
                        "asset_class": "货币基金",
                        "role_in_portfolio": "流动性缓冲",
                        "target_weight": 0.1,
                        "shortlist": [
                            {
                                "rank": 1,
                                "fund_code": "000001.OF",
                                "fund_name": "示例货币A",
                                "is_primary": True,
                                "key_metrics": {"max_drawdown_3y": 0.001, "sharpe_ratio": 2.6},
                            }
                        ],
                    }
                ],
                "excluded_log": [{"fund_code": "000009.OF", "reason": "命中客户禁止品类：地产"}],
            }
        )
        self.assertEqual(portfolio.screened_portfolio[0].shortlist[0].fund_code, "000001.OF")
        self.assertIn("收益保证", portfolio.compliance_note)


if __name__ == "__main__":
    unittest.main()
