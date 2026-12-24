import asyncio
import os
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from itertools import count
from unittest.mock import patch
from uuid import uuid4

import asyncpg
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.methods import AnswerCallbackQuery, DeleteMessage, EditMessageText, GetMe, SendMessage
from aiogram.types import Message, Update, User

with patch.dict(os.environ, {"BOT_TOKEN": "unit-test-placeholder"}):
    from database.db import db
    from database.migrations import migrate
    from database.repositories import AlertRepository, PriceHistoryRepository
    from main import TradeBot
    from services.alert_service import AlertService
    from services.price_service import moex_client

TEST_DSN = os.environ.get("TRADEBOT_TEST_POSTGRES_DSN")
USER_ID = 101
SYMBOL = "DEMO"
BOT_ID = 100001
CLIENT = User(id=USER_ID, is_bot=False, first_name="Demo")
BOT_USER = User(id=BOT_ID, is_bot=True, first_name="TradeBot", username="DemoTradeBot")


class TelegramTransport(AiohttpSession):
    """Return Bot API response models and record outgoing messages without HTTP."""

    def __init__(self):
        super().__init__()
        self.message_ids = count(1000)
        self.messages = []
        self.last_message = None

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetMe):
            return BOT_USER
        if isinstance(method, (AnswerCallbackQuery, DeleteMessage)):
            return True
        if isinstance(method, (SendMessage, EditMessageText)):
            self.messages.append(method)
            self.last_message = Message.model_validate(
                {
                    "message_id": getattr(method, "message_id", None) or next(self.message_ids),
                    "date": datetime.now(timezone.utc),
                    "chat": {"id": method.chat_id, "type": "private"},
                    "from": BOT_USER,
                    "text": method.text,
                    "reply_markup": method.reply_markup
                    if hasattr(method.reply_markup, "inline_keyboard") else None,
                },
                context={"bot": bot},
            )
            return self.last_message
        raise AssertionError(f"Unexpected Bot API method {type(method).__name__}")


@unittest.skipUnless(TEST_DSN, "Set TRADEBOT_TEST_POSTGRES_DSN to run PostgreSQL integration tests")
class TelegramPostgresFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = f"tradebot_flow_{uuid4().hex}"
        admin = await asyncpg.connect(TEST_DSN)
        self.addAsyncCleanup(admin.close)
        await admin.execute(f"CREATE SCHEMA {self.schema}")
        self.addAsyncCleanup(admin.execute, f"DROP SCHEMA {self.schema} CASCADE")
        pool = await asyncpg.create_pool(
            TEST_DSN, min_size=1, max_size=4, server_settings={"search_path": self.schema}
        )
        self.addAsyncCleanup(pool.close)
        self.enterContext(patch.object(db, "pool", pool))
        async with pool.acquire() as connection:
            await migrate(connection)

        self.transport = TelegramTransport()
        self.addAsyncCleanup(self.transport.close)
        with (
            patch("main.AiohttpSession", return_value=self.transport),
            patch("main.Config.BOT_TOKEN", f"{BOT_ID}:" + "fixture"),
        ):
            self.app = TradeBot()
        self.update_ids = count(1)

    async def send_text(self, text):
        message_id = next(self.update_ids)
        update = Update.model_validate(
            {
                "update_id": message_id,
                "message": {
                    "message_id": message_id,
                    "date": datetime.now(timezone.utc),
                    "chat": {"id": USER_ID, "type": "private"},
                    "from": CLIENT,
                    "text": text,
                    "entities": [{"type": "bot_command", "offset": 0, "length": len(text)}]
                    if text.startswith("/") else [],
                },
            }
        )
        self.assertIsNot(await self.app.dp.feed_update(self.app.bot, update), UNHANDLED)

    async def tap(self, data):
        current = self.transport.last_message
        self.assertIsNotNone(current.reply_markup, current.text)
        buttons = {button.callback_data for row in current.reply_markup.inline_keyboard for button in row}
        self.assertIn(data, buttons, current.text)
        update_id = next(self.update_ids)
        update = Update.model_validate(
            {
                "update_id": update_id,
                "callback_query": {
                    "id": str(update_id),
                    "from": CLIENT,
                    "chat_instance": "integration",
                    "data": data,
                    "message": current,
                },
            }
        )
        self.assertIsNot(await self.app.dp.feed_update(self.app.bot, update), UNHANDLED)

    async def test_portfolio_valuation_and_one_time_alert_across_workers(self):
        info = {"name": "Demo Shares", "asset_type": "stock", "currency": "RUB"}
        with (
            patch.object(moex_client, "validate_symbol", return_value=(True, info)),
            patch.object(moex_client, "get_current_price", return_value=Decimal("100")) as quote,
        ):
            await self.send_text("/start")
            await self.send_text("➕ Создать портфель")
            await self.send_text("Integration portfolio")
            await self.tap("skip")
            portfolio_id = await db.fetchval("SELECT id FROM portfolios WHERE user_id = $1", USER_ID)
            self.assertIsNotNone(portfolio_id)
            await self.tap(f"add_asset_{portfolio_id}")
            await self.send_text(SYMBOL)
            await self.send_text("2")
            await self.tap("use_moex_price")
            await self.tap("confirm_add_asset")
            asset = await db.fetchrow(
                "SELECT id, quantity, purchase_price FROM assets WHERE portfolio_id = $1",
                portfolio_id,
            )
            self.assertIsNotNone(asset)
            self.assertEqual((asset["quantity"], asset["purchase_price"]), (Decimal("2"), Decimal("100")))

            quote.return_value = Decimal("120")
            await db.execute("UPDATE assets SET current_price = $1 WHERE id = $2", Decimal("110"), asset["id"])
            await PriceHistoryRepository.update_price(SYMBOL, Decimal("120"))
            await self.tap(f"stats_{portfolio_id}")
            self.assertIn("240 RUB", self.transport.last_message.text)
            await self.tap(f"portfolio_{portfolio_id}")
            await self.tap(f"alert_portfolio_{portfolio_id}")
            # Keep the position's cached price behind the latest market quote.
            await db.execute("UPDATE assets SET current_price = $1 WHERE id = $2", Decimal("110"), asset["id"])
            await self.tap(f"alert_target_portfolio_{portfolio_id}")
            await self.tap(f"alert_type_price_up_{portfolio_id}")
            self.assertIn("240 RUB", self.transport.last_message.text)
            await self.send_text("235")
            self.assertEqual(await AlertRepository.get_user_alerts(USER_ID), [])
            await self.send_text("250")
            active = await AlertRepository.get_user_alerts(USER_ID)
            self.assertEqual(len(active), 1)
            self.assertEqual(active[0]["target_value"], Decimal("250"))
            self.assertEqual(active[0]["target_currency"], "RUB")
            alert_id = active[0]["id"]

            await self.app.alert_service.check_alerts()
            self.assertEqual(len(await AlertRepository.get_user_alerts(USER_ID)), 1)
            quote.return_value = Decimal("125")
            await PriceHistoryRepository.update_price(SYMBOL, Decimal("125"))
            with patch.object(self.app.bot, "send_message", side_effect=OSError("test transport unavailable")):
                await AlertService(self.app.bot, retry_seconds=0).check_alerts()
            pending = await db.fetchrow(
                "SELECT delivery_token, delivered_at, current_value FROM alerts WHERE id = $1", alert_id
            )
            self.assertIsNotNone(pending["delivery_token"])
            self.assertIsNone(pending["delivered_at"])
            self.assertEqual(pending["current_value"], Decimal("250"))
            await PriceHistoryRepository.update_price(SYMBOL, Decimal("120"))

            outbound_before = len(self.transport.messages)
            await asyncio.gather(
                AlertService(self.app.bot).check_alerts(),
                AlertService(self.app.bot).check_alerts(),
            )
            await AlertService(self.app.bot).check_alerts()

        outbound = self.transport.messages[outbound_before:]
        self.assertEqual(len(outbound), 1)
        self.assertIsInstance(outbound[0], SendMessage)
        self.assertEqual(outbound[0].chat_id, USER_ID)
        self.assertIn("250 RUB", outbound[0].text)
        self.assertEqual(await AlertRepository.get_user_alerts(USER_ID), [])
        self.assertIsNotNone(await db.fetchval("SELECT delivered_at FROM alerts WHERE id = $1", alert_id))
