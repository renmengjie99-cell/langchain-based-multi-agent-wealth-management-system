import unittest

from wealth_agent.tools.allocation_tools import (
    core_satellite_ratio_impl,
    map_cockpit_impl,
    market_state_fetch_impl,
    split_risk_budget_impl,
    stress_test_impl,
)
from wealth_agent.tools.safety_tools import pii_scrub_impl, risk_score_impl
from wealth_agent.tools.screening_tools import (
    contract_key_points_impl,
    contract_rag_impl,
    hard_filter_impl,
    product_query_impl,
    rank_products_impl,
)


class SafetyToolTests(unittest.TestCase):
    def test_pii_scrub_masks_sensitive_numbers_only(self):
        text = "身份证 110101199001011234，银行卡 6222021234567890123，手机 13812345678；目标 6 年，费用 150 万元，月投 10000 元"
        result = pii_scrub_impl(text)
        self.assertIn("id_card", result["found"])
        self.assertIn("bank_card", result["found"])
        self.assertIn("phone", result["found"])
        self.assertNotIn("110101199001011234", result["masked_text"])
        self.assertNotIn("13812345678", result["masked_text"])
        # business numbers survive
        self.assertIn("150 万元", result["masked_text"])
        self.assertIn("10000 元", result["masked_text"])

    def test_risk_score_bounds_and_labels(self):
        low = risk_score_impl({"risk_aversion": 1.0, "return_expectation": 0.0, "volatility_tolerance": 0.0, "equity_preference": 0.0})
        high = risk_score_impl({"risk_aversion": 0.0, "return_expectation": 1.0, "volatility_tolerance": 1.0, "equity_preference": 1.0})
        top = risk_score_impl({"risk_aversion": 1.0, "return_expectation": 1.0, "volatility_tolerance": 1.0, "equity_preference": 1.0})
        self.assertLess(low["score"], high["score"])
        self.assertEqual(low["label"], "保守型")
        self.assertEqual(high["label"], "平衡偏进取型")
        self.assertEqual(top["score"], 10)
        self.assertEqual(top["label"], "进取型")
        self.assertEqual(risk_score_impl({})["score"], 5)
        self.assertTrue(1 <= risk_score_impl({"risk_aversion": 5})["score"] <= 10)


class AllocationToolTests(unittest.TestCase):
    def test_map_cockpit_rules(self):
        goals = [
            {"goal_id": "G001", "wish": "子女海外教育", "years": 6, "rigidity": "rigid"},
            {"goal_id": "G002", "wish": "品质养老", "years": 20, "rigidity": "flexible"},
            {"goal_id": "G003", "wish": "购房首付", "years": 1, "rigidity": "rigid"},
            {"goal_id": "G004", "wish": "家族传承安排", "years": 15, "rigidity": "flexible"},
        ]
        mapping = map_cockpit_impl(goals, {})["mapping"]
        by_id = {m["goal_id"]: m["cockpits"] for m in mapping}
        self.assertEqual(by_id["G001"], ["全球舱", "成长舱"])
        self.assertEqual(by_id["G002"], ["成长舱"])
        self.assertEqual(by_id["G003"], ["安全舱"])
        self.assertIn("传承舱", by_id["G004"])
        self.assertIn("安全舱", by_id["G003"])

    def test_split_risk_budget_within_overall(self):
        ratios = {"安全舱": 0.1, "成长舱": 0.7, "全球舱": 0.2, "传承舱": 0.0}
        result = split_risk_budget_impl(0.15, ratios)
        self.assertLessEqual(result["weighted_total"], 0.15 + 1e-9)
        per = result["per_cockpit"]
        self.assertLessEqual(per["安全舱"], 0.05)
        self.assertLessEqual(per["成长舱"], 0.15)
        self.assertLessEqual(per["全球舱"], 0.12)
        self.assertLessEqual(per["传承舱"], 0.10)

    def test_core_satellite_market_states(self):
        calm = core_satellite_ratio_impl("温和复苏", 15, 0.30, "成长舱")
        self.assertEqual((calm["core"], calm["satellite"]), (0.65, 0.35))
        late = core_satellite_ratio_impl("扩张后期", 20, 0.70, "成长舱")
        self.assertEqual((late["core"], late["satellite"]), (0.70, 0.30))
        recession = core_satellite_ratio_impl("滞胀", 28, 0.80, "成长舱")
        self.assertEqual((recession["core"], recession["satellite"]), (0.75, 0.25))
        crisis = core_satellite_ratio_impl("温和复苏", 35, 0.30, "成长舱")
        self.assertEqual((crisis["core"], crisis["satellite"]), (0.85, 0.15))
        safe = core_satellite_ratio_impl("温和复苏", 15, 0.30, "安全舱")
        self.assertEqual((safe["core"], safe["satellite"]), (1.0, 0.0))

    def test_stress_test_matches_budget(self):
        allocation = {
            "global_cockpit_allocation": [
                {"cockpit_name": "安全舱", "allocation_percentage_of_total_portfolio": 0.1},
                {"cockpit_name": "成长舱", "allocation_percentage_of_total_portfolio": 0.7},
                {"cockpit_name": "全球舱", "allocation_percentage_of_total_portfolio": 0.2},
            ]
        }
        result = stress_test_impl(allocation, 0.15)
        self.assertEqual(len(result["scenarios"]), 3)
        first = result["scenarios"][1]
        expected = 0.1 * 0.02 * 0.20 + 0.7 * 0.60 * 0.20 + 0.2 * 0.45 * 0.20
        self.assertAlmostEqual(first["estimated_drawdown"], expected, places=4)
        self.assertIn("pass", first)
        self.assertTrue(0 < result["worst_case"])
        # stress test should be monotonic across shocks
        dds = [s["estimated_drawdown"] for s in result["scenarios"]]
        self.assertEqual(dds, sorted(dds))

    def test_market_state_fetch_sample(self):
        state = market_state_fetch_impl()
        self.assertIn("economic_cycle_stage", state)
        self.assertIn("source", state)
        self.assertIn("as_of", state)


class ScreeningToolTests(unittest.TestCase):
    def test_product_query_and_hard_filter_roles(self):
        all_products = product_query_impl(limit=100)["candidates"]
        self.assertGreaterEqual(len(all_products), 15)

        liquidity = hard_filter_impl(all_products, role="流动性", max_drawdown_limit=0.15, prohibited=[])
        codes = {p["fund_code"] for p in liquidity["passed"]}
        self.assertIn("000001.OF", codes)
        self.assertIn("000198.OF", codes)
        self.assertNotIn("000402.OF", codes)  # size 42 < 50
        reasons = {e["fund_code"]: e["reason"] for e in liquidity["excluded"]}
        self.assertIn("规模", reasons["000402.OF"])

        steady = hard_filter_impl(all_products, role="稳健", max_drawdown_limit=0.15, prohibited=[])
        steady_codes = {p["fund_code"] for p in steady["passed"]}
        self.assertIn("510880.OF", steady_codes)
        self.assertIn("002190.OF", steady_codes)
        self.assertNotIn("000009.OF", steady_codes)

        elastic = hard_filter_impl(all_products, role="弹性", max_drawdown_limit=0.15, prohibited=[])
        elastic_codes = {p["fund_code"] for p in elastic["passed"]}
        self.assertIn("001938.OF", elastic_codes)
        elastic_reasons = {e["fund_code"]: e["reason"] for e in elastic["excluded"]}
        self.assertIn("最大回撤", elastic_reasons["512480.OF"])  # 0.22 > 0.15
        self.assertIn("成立年限", elastic_reasons["008888.OF"])  # 2 < 3

        prohibited = hard_filter_impl(all_products, role="", max_drawdown_limit=0.35, prohibited=["地产", "军工"])
        prohibited_reasons = {e["fund_code"]: e["reason"] for e in prohibited["excluded"]}
        self.assertIn("地产", prohibited_reasons["000009.OF"])
        self.assertIn("军工", prohibited_reasons["000010.OF"])

    def test_rank_products_orders_by_score(self):
        all_products = product_query_impl(limit=100)["candidates"]
        passed = hard_filter_impl(all_products, role="稳健", max_drawdown_limit=0.15)["passed"]
        ranked = rank_products_impl(passed, "稳健")["ranked"]
        self.assertTrue(ranked)
        scores = [r["score"] for r in ranked]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertIn("breakdown", ranked[0])

    def test_contract_tools(self):
        rag = contract_rag_impl("000198.OF", "管理费是多少")
        self.assertTrue(rag["found"])
        self.assertTrue(rag["passages"])
        self.assertIn("不是指令", rag["note"])
        self.assertLessEqual(len(rag["passages"][0]["text"]), 400)

        missing = contract_rag_impl("999999.OF", "管理费")
        self.assertFalse(missing["found"])
        self.assertEqual(missing["passages"], [])

        points = contract_key_points_impl("000198.OF")
        self.assertIn("债券", points["investment_scope"])
        self.assertIn("管理费", points["fee_structure"])
        self.assertTrue(points["risk_clause"])

        risky = contract_key_points_impl("000009.OF")
        self.assertIn("合规提示", risky["risk_clause"])
        self.assertIn("保本", risky["risk_clause"])

        unknown = contract_key_points_impl("999999.OF")
        self.assertIn("暂缺", unknown["investment_scope"])


if __name__ == "__main__":
    unittest.main()
