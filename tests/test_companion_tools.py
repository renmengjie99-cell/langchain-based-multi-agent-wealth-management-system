import unittest

from wealth_agent.contracts import CompanionReportEnvelope, REPORT_MODELS
from wealth_agent.tools.companion_tools import (
    attribution_brinson_impl,
    historical_analog_impl,
    portfolio_status_impl,
    rebalance_calc_impl,
)


class CompanionToolTests(unittest.TestCase):
    def test_portfolio_status_and_deviations(self):
        holdings = [
            {"cockpit_name": "成长舱", "market_value": 700000},
            {"cockpit_name": "安全舱", "market_value": 300000},
        ]
        target = {"成长舱": 0.6, "安全舱": 0.4}
        status = portfolio_status_impl(holdings, target)
        self.assertAlmostEqual(status["current_weights"]["成长舱"], 0.7, places=6)
        self.assertAlmostEqual(status["deviations"]["成长舱"], 0.1, places=6)
        self.assertAlmostEqual(status["deviations"]["安全舱"], -0.1, places=6)
        self.assertAlmostEqual(status["max_abs_deviation"], 0.1, places=6)
        self.assertEqual(status["total_market_value"], 1000000)

    def test_rebalance_calc_triggers_only_above_threshold(self):
        holdings = [
            {"cockpit_name": "成长舱", "market_value": 700000},
            {"cockpit_name": "安全舱", "market_value": 300000},
        ]
        target = {"成长舱": 0.6, "安全舱": 0.4}
        triggered = rebalance_calc_impl(holdings, target, threshold=0.05)
        self.assertTrue(triggered["triggered"])
        self.assertEqual(len(triggered["actions"]), 2)
        actions = {a["asset_class"]: a for a in triggered["actions"]}
        self.assertEqual(actions["成长舱"]["action"], "sell")
        self.assertAlmostEqual(actions["成长舱"]["amount"], 100000, places=2)
        self.assertEqual(actions["安全舱"]["action"], "buy")
        self.assertIn("赎回费", triggered["fee_note"])

        not_triggered = rebalance_calc_impl(holdings, target, threshold=0.15)
        self.assertFalse(not_triggered["triggered"])
        self.assertEqual(not_triggered["actions"], [])

    def test_attribution_brinson_identity(self):
        result = attribution_brinson_impl(
            {"股票": 0.6, "债券": 0.4},
            {"股票": 0.5, "债券": 0.5},
            {"股票": 0.10, "债券": 0.02},
            {"股票": 0.08, "债券": 0.03},
        )
        self.assertAlmostEqual(result["total_return"], 0.068, places=6)
        self.assertAlmostEqual(result["benchmark_return"], 0.055, places=6)
        self.assertAlmostEqual(result["alloc" "ation_contribution"], 0.005, places=6)
        self.assertAlmostEqual(result["selection_contribution"], 0.005, places=6)
        self.assertAlmostEqual(result["interaction_contribution"], 0.003, places=6)
        total_excess = result["allocation_contribution"] + result["selection_contribution"] + result["interaction_contribution"]
        self.assertAlmostEqual(total_excess, result["excess_return"], places=9)

    def test_historical_analog_matches_keywords(self):
        result = historical_analog_impl("VIX 飙升突破 30，美股大跌")
        self.assertTrue(result["found"])
        self.assertEqual(result["analogs"][0]["period"], "2018-02")
        for key in ("period", "event", "summary", "aftermath"):
            self.assertIn(key, result["analogs"][0])

    def test_report_envelope_contract(self):
        env = CompanionReportEnvelope(report_type="Discipline_Reminder", report={"action_list": ["a"]})
        self.assertEqual(env.report_type, "Discipline_Reminder")
        self.assertIn("Quarterly_Review_Report", REPORT_MODELS)


if __name__ == "__main__":
    unittest.main()
