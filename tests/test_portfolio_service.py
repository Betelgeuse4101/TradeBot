import os
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

# Configuration loads when the production service modules are imported.
with patch.dict(os.environ, {"BOT_TOKEN": "unit-test-placeholder"}):
    from database.repositories import AssetRepository, PortfolioRepository
    from services.portfolio_service import PortfolioService
    from services.price_service import price_service
    from services.valuation import Quote


class PortfolioSummaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_latest_quote_drives_the_summary_and_alert_valuation(self):
        timestamp = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
        position = {
            "symbol": "DEMO", "quantity": Decimal("2"), "purchase_price": Decimal("100"),
            "current_price": Decimal("110"), "currency": "RUB", "asset_type": "stock",
        }
        with (
            patch.object(PortfolioRepository, "get", return_value={"currency": "RUB"}),
            patch.object(AssetRepository, "get_portfolio_assets", return_value=[position]),
            patch.object(price_service, "get_quote",
                         return_value=Quote(Decimal("120"), timestamp, True)),
        ):
            service = PortfolioService()
            valuation = await service.get_valuation(7)
            summary = await service.calculate_portfolio_summary(7)

        self.assertEqual(valuation.total_value, Decimal("240"))
        self.assertEqual(summary["total_value"], valuation.total_value)
        self.assertEqual(valuation.assets[0].observed_at, timestamp)

    async def test_values_positions_using_market_prices_and_purchase_cost(self):
        portfolio = {"id": 7, "name": "Demo portfolio"}
        assets = [
            {
                "symbol": "DEMO",
                "quantity": Decimal("2"),
                "purchase_price": Decimal("100"),
                "current_price": Decimal("110"),
                "asset_type": "stock",
                "currency": "RUB",
            },
            {
                "symbol": "DEMO2",
                "quantity": Decimal("5"),
                "purchase_price": Decimal("30"),
                "current_price": Decimal("32"),
                "asset_type": "stock",
                "currency": "RUB",
            },
        ]

        with (
            patch.object(PortfolioRepository, "get", return_value=portfolio),
            patch.object(AssetRepository, "get_portfolio_assets", return_value=assets),
            patch.object(
                price_service, "get_quote",
                side_effect=[Quote(Decimal("120"), datetime.now(timezone.utc), True), None],
            ),
            patch.object(price_service, "_is_market_open", return_value=True),
        ):
            result = await PortfolioService().calculate_portfolio_summary(7)

        self.assertEqual(result["total_cost"], Decimal("350"))
        self.assertEqual(result["total_value"], Decimal("400"))
        self.assertEqual(result["total_profit"], Decimal("50"))
        self.assertAlmostEqual(
            result["total_profit_percent"], Decimal("14.285714"), places=6
        )
        self.assertEqual(result["assets_count"], 2)
        self.assertEqual(result["assets"][0]["weight"], Decimal("60"))
        self.assertEqual(result["assets"][1]["current_market_price"], Decimal("32"))
        self.assertEqual(result["currency_allocation"], {"RUB": 100.0})
        self.assertTrue(result["stale_data"])

    async def test_empty_portfolio_returns_zero_without_fetching_quotes(self):
        portfolio = {"id": 7, "name": "Empty portfolio"}
        with (
            patch.object(PortfolioRepository, "get", return_value=portfolio),
            patch.object(AssetRepository, "get_portfolio_assets", return_value=[]),
            patch.object(price_service, "get_quote") as get_quote,
            patch.object(price_service, "_is_market_open", return_value=False),
        ):
            result = await PortfolioService().calculate_portfolio_summary(7)

        self.assertEqual(result["total_value"], Decimal("0"))
        self.assertEqual(result["total_cost"], Decimal("0"))
        self.assertEqual(result["total_profit_percent"], Decimal("0"))
        self.assertEqual(result["assets"], [])
        get_quote.assert_not_awaited()

    async def test_mixed_currency_totals_are_reported_separately(self):
        position = {
            "symbol": "DEMO", "quantity": Decimal("2"), "purchase_price": Decimal("100"),
            "current_price": Decimal("110"), "currency": "RUB", "asset_type": "stock",
        }
        usd_position = {**position, "symbol": "DEMO2", "currency": "USD"}
        with (
            patch.object(PortfolioRepository, "get", return_value={"currency": "RUB"}),
            patch.object(
                AssetRepository, "get_portfolio_assets", return_value=[position, usd_position]
            ),
            patch.object(price_service, "get_quote", return_value=None),
        ):
            valuation = await PortfolioService().get_valuation(7)

        self.assertIsNone(valuation.currency)
        self.assertIsNone(valuation.total_value)
        self.assertEqual(
            {currency: totals.total_value for currency, totals in valuation.totals_by_currency},
            {"RUB": Decimal("220"), "USD": Decimal("220")},
        )
