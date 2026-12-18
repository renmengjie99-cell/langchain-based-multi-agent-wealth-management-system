import unittest

from wealth_agent.finance import (
    future_value,
    required_annual_pmt,
    required_return,
    risk_return_ceiling,
)


class FinanceTests(unittest.TestCase):
    def test_future_value_zero_rate(self):
        self.assertAlmostEqual(future_value(1000, 100, 0, 5), 1500.0)

    def test_required_return_roundtrip(self):
        pv, pmt, target, years = 800_000, 120_000, 1_800_000, 6
        rate = required_return(pv, pmt, target, years)
        self.assertAlmostEqual(
            future_value(pv, pmt, rate, years), target, delta=1.0
        )

    def test_education_case_uses_formula_not_document_rounding(self):
        target = 1_500_000 * 1.05**6
        self.assertGreater(target, 2_000_000)
        self.assertLess(target, 2_050_000)
        rate = required_return(800_000, 120_000, target, 6)
        self.assertGreater(rate, 0.05)
        self.assertLess(rate, 0.08)

    def test_required_annual_pmt_roundtrip(self):
        rate = 0.03
        pmt = required_annual_pmt(800_000, 2_010_000, rate, 6)
        self.assertAlmostEqual(
            future_value(800_000, pmt, rate, 6), 2_010_000, delta=1.0
        )

    def test_risk_ceiling_is_monotonic(self):
        self.assertLessEqual(
            risk_return_ceiling(0.05), risk_return_ceiling(0.20)
        )


if __name__ == "__main__":
    unittest.main()
