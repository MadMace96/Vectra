import unittest
from decimal import Decimal

from app.portfolio import money


class PortfolioMathTests(unittest.TestCase):
    def test_money_rounds_to_cents(self):
        self.assertEqual(money(Decimal("1.005")), Decimal("1.01"))

    def test_store_credit_promotion_factor(self):
        credit = Decimal("60")
        buying_power = credit / (Decimal("1") - Decimal("0.15"))
        self.assertEqual(buying_power.quantize(Decimal("0.01")), Decimal("70.59"))

    def test_60_and_70_percent_trade_values(self):
        market_value = Decimal("100")
        self.assertEqual(market_value * Decimal("0.60"), Decimal("60.00"))
        self.assertEqual(market_value * Decimal("0.70"), Decimal("70.00"))


if __name__ == "__main__":
    unittest.main()
