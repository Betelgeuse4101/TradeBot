import asyncio
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

with patch.dict(os.environ, {"BOT_TOKEN": "unit-test-placeholder"}):
    from services.alert_service import AlertService


class AlertServiceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.alert = {
            "id": 11,
            "user_id": 42,
            "alert_type": "asset",
            "asset_id": 6,
            "asset_name": "A < B",
            "asset_symbol": "DEMO",
            "condition_type": "price",
            "direction": "up",
            "target_value": Decimal("100"),
        }
        self.repository = SimpleNamespace(
            get_active_alerts=AsyncMock(),
            update_current_value=AsyncMock(),
            claim_delivery=AsyncMock(),
            mark_delivered=AsyncMock(return_value=True),
            release_delivery=AsyncMock(return_value=True),
        )
        self.sender = SimpleNamespace(send_message=AsyncMock())
        self.assets = SimpleNamespace(
            get=AsyncMock(return_value={"symbol": "DEMO", "purchase_price": Decimal("100")})
        )
        self.valuation = SimpleNamespace(
            get_valuation=AsyncMock(),
            get_position_valuation=AsyncMock(),
        )
        self.service = self.make_service()

    def make_service(self):
        return AlertService(
            self.sender,
            repository=self.repository,
            assets=self.assets,
            valuation=self.valuation,
            retry_seconds=20,
        )

    def set_position_price(self, price, *, has_market_quote=True):
        amount = Decimal(price)
        self.valuation.get_position_valuation.return_value = SimpleNamespace(
            market_price=amount,
            profit_percent=amount - Decimal("100"),
            currency="USD",
            has_market_quote=has_market_quote,
        )

    async def test_threshold_is_inclusive_and_delivery_is_recorded_after_sending(self):
        self.set_position_price("100")
        self.repository.claim_delivery.return_value = {
            "current_value": Decimal("100"), "delivery_currency": "USD",
        }

        async def send(recipient, message):
            self.repository.mark_delivered.assert_not_awaited()
            self.assertEqual(recipient, 42)
            self.assertIn("A &lt; B", message)
            self.assertIn("DEMO", message)
            self.assertIn("USD", message)

        self.sender.send_message.side_effect = send
        await self.service.check_alert(self.alert)

        claim = self.repository.claim_delivery.await_args.args
        self.assertEqual(claim[0], 11)
        self.assertIsInstance(claim[1], UUID)
        self.assertEqual(claim[2:4], (Decimal("100"), "USD"))
        self.sender.send_message.assert_awaited_once()
        self.repository.mark_delivered.assert_awaited_once_with(11, claim[1])

    async def test_values_below_price_threshold_update_display_without_claiming(self):
        self.set_position_price("99.99")
        await self.service.check_alert(self.alert)

        self.repository.update_current_value.assert_awaited_once_with(11, Decimal("99.99"))
        self.repository.claim_delivery.assert_not_awaited()
        self.sender.send_message.assert_not_awaited()

    async def test_percentage_loss_uses_negative_inclusive_threshold(self):
        self.alert.update(condition_type="percent", direction="down", target_value=Decimal("10"))
        self.set_position_price("90")
        self.repository.claim_delivery.return_value = None
        await self.service.check_alert(self.alert)
        self.assertEqual(self.repository.claim_delivery.await_args.args[2], Decimal("-10"))

    async def test_percentage_loss_smaller_than_threshold_does_not_notify(self):
        self.alert.update(condition_type="percent", direction="down", target_value=Decimal("10"))
        self.set_position_price("90.01")
        await self.service.check_alert(self.alert)

        self.repository.update_current_value.assert_awaited_once_with(11, Decimal("-9.99"))
        self.repository.claim_delivery.assert_not_awaited()

    async def test_purchase_price_fallback_does_not_trigger_alert(self):
        self.set_position_price("100", has_market_quote=False)
        await self.service.check_alert(self.alert)
        self.repository.claim_delivery.assert_not_awaited()

    async def test_price_alert_waits_when_the_valuation_currency_changes(self):
        self.alert["target_currency"] = "RUB"
        self.set_position_price("150")
        await self.service.check_alert(self.alert)
        self.repository.claim_delivery.assert_not_awaited()
        self.repository.update_current_value.assert_not_awaited()

    async def test_portfolio_uses_shared_valuation_at_newer_price(self):
        self.alert.update(alert_type="portfolio", portfolio_id=3, target_value=Decimal("230"))
        self.valuation.get_valuation.return_value = SimpleNamespace(
            total_value=Decimal("240"),
            currency="RUB",
            assets=(object(),),
            has_market_quote=True,
        )
        self.repository.claim_delivery.return_value = None

        await self.service.check_alert(self.alert)

        self.valuation.get_valuation.assert_awaited_once_with(3)
        self.assertEqual(self.repository.claim_delivery.await_args.args[2:4], (Decimal("240"), "RUB"))

    async def test_transport_failure_defers_delivery_and_next_worker_reuses_it(self):
        self.set_position_price("110")
        self.repository.claim_delivery.return_value = {
            "current_value": Decimal("110"), "delivery_currency": "USD",
        }
        self.sender.send_message.side_effect = OSError("Temporary transport failure")
        await self.service.check_alert(self.alert)

        failed_token = self.repository.claim_delivery.await_args.args[1]
        self.repository.release_delivery.assert_awaited_once_with(11, failed_token, 20)
        self.repository.mark_delivered.assert_not_awaited()

        self.sender.send_message.side_effect = None
        self.valuation.get_position_valuation.reset_mock()
        await self.make_service().check_alert({**self.alert, "delivery_token": failed_token})

        retry_claim = self.repository.claim_delivery.await_args.args
        self.assertNotEqual(retry_claim[1], failed_token)
        self.assertEqual(retry_claim[2:4], (None, None))
        self.valuation.get_position_valuation.assert_not_awaited()
        self.repository.mark_delivered.assert_awaited_once_with(11, retry_claim[1])

    async def test_competing_workers_send_only_after_successful_claim(self):
        self.set_position_price("100")
        self.repository.claim_delivery.side_effect = [
            {"current_value": Decimal("100"), "delivery_currency": "USD"}, None,
        ]
        await asyncio.gather(
            self.service.check_alert(self.alert),
            self.make_service().check_alert(self.alert),
        )

        self.assertEqual(self.repository.claim_delivery.await_count, 2)
        self.sender.send_message.assert_awaited_once()
        self.repository.mark_delivered.assert_awaited_once()

    async def test_failed_acknowledgement_keeps_lease_for_recovery(self):
        self.set_position_price("100")
        self.repository.claim_delivery.return_value = {
            "current_value": Decimal("100"), "delivery_currency": "USD",
        }
        self.repository.mark_delivered.side_effect = OSError("Database disconnected")

        with self.assertRaises(OSError):
            await self.service.check_alert(self.alert)

        self.sender.send_message.assert_awaited_once()
        self.repository.release_delivery.assert_not_awaited()
