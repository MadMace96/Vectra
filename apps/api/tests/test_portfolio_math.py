import unittest
from decimal import Decimal

from app.portfolio import ExitQuoteRequest, exit_quote, money, realized_cash_return


class PortfolioMathTests(unittest.TestCase):
    def test_money_rounds_to_cents(self):
        self.assertEqual(money(Decimal("1.005")), Decimal("1.01"))

    def test_realized_cash_return_does_not_double_count_fees(self):
        self.assertEqual(realized_cash_return(Decimal("84"), Decimal("50"), Decimal("10")), Decimal("24.00"))

    def test_default_sixty_percent_credit_with_promo(self):
        result = exit_quote(ExitQuoteRequest(
            market_price=Decimal("10"), quantity=10,
            online_fee_pct=Decimal("15"), shipping_cost=Decimal("1"),
            lgs_trade_pct=Decimal("60"), promo_discount_pct=Decimal("15"),
            promo_eligible=True,
        ))
        self.assertEqual(result["gross_market_value"], Decimal("100.00"))
        self.assertEqual(result["online_net_cash"], Decimal("84.00"))
        self.assertEqual(result["lgs_store_credit"], Decimal("60.00"))
        self.assertEqual(result["credit_buying_power"], Decimal("70.59"))

    def test_seventy_percent_is_a_scenario_not_the_default(self):
        result = exit_quote(ExitQuoteRequest(
            market_price=Decimal("10"), quantity=10,
            lgs_trade_pct=Decimal("70"), promo_eligible=False,
        ))
        self.assertEqual(result["lgs_store_credit"], Decimal("70.00"))
        self.assertEqual(result["credit_buying_power"], Decimal("70.00"))
        self.assertFalse(result["promo_applied"])

    def test_ineligible_promotion_does_not_inflate_credit(self):
        result = exit_quote(ExitQuoteRequest(
            market_price=Decimal("10"), quantity=10,
            lgs_trade_pct=Decimal("60"), promo_discount_pct=Decimal("15"),
            promo_eligible=False,
        ))
        self.assertEqual(result["credit_buying_power"], Decimal("60.00"))


if __name__ == "__main__":
    unittest.main()
