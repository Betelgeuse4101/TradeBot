import asyncio
from decimal import Decimal
from html import escape
from typing import Protocol
from uuid import UUID, uuid4

from config import Config
from database.repositories import AlertRepository, AssetRepository
from logger import get_logger
from services.portfolio_service import PortfolioService, portfolio_service
from utils import format_money, format_percent

logger = get_logger("alert_service")

DELIVERY_TIMEOUT_SECONDS = 30
DELIVERY_LEASE_SECONDS = 120


class AlertSender(Protocol):
    async def send_message(self, chat_id: int, text: str, /) -> object: ...


class DeliveryRepository(Protocol):
    async def get_active_alerts(self) -> list[dict]: ...

    async def update_current_value(self, alert_id: int, current_value: Decimal) -> None: ...

    async def claim_delivery(
        self, alert_id: int, token: UUID, observed_value: Decimal | None,
        currency: str | None, lease_seconds: int,
    ) -> dict | None: ...

    async def mark_delivered(self, alert_id: int, token: UUID) -> bool: ...

    async def release_delivery(self, alert_id: int, token: UUID, retry_seconds: int) -> bool: ...


class PositionRepository(Protocol):
    async def get(self, asset_id: int) -> dict | None: ...


class AlertService:
    """Evaluate one-time alerts and recover pending deliveries after a restart."""

    def __init__(
        self,
        bot: AlertSender,
        *,
        repository: DeliveryRepository = AlertRepository,
        assets: PositionRepository = AssetRepository,
        valuation: PortfolioService = portfolio_service,
        retry_seconds: int = Config.ALERT_ERROR_DELAY,
    ):
        self.sender = bot
        self.repository = repository
        self.assets = assets
        self.valuation = valuation
        self.retry_seconds = retry_seconds
        self.is_running = False

    async def start(self):
        self.is_running = True
        logger.info("Starting the alert worker")
        try:
            while self.is_running:
                try:
                    await self.check_alerts()
                    await asyncio.sleep(Config.ALERT_CHECK_INTERVAL)
                except Exception as error:
                    logger.error("Alert polling failed (%s)", type(error).__name__)
                    await asyncio.sleep(self.retry_seconds)
        finally:
            self.is_running = False

    async def stop(self):
        self.is_running = False

    async def check_alerts(self):
        for alert in await self.repository.get_active_alerts():
            try:
                await self.check_alert(alert)
            except Exception as error:
                logger.error("Alert %s failed (%s)", alert["id"], type(error).__name__)

    async def check_alert(self, alert: dict):
        if alert.get("delivery_token") is not None:
            await self._deliver(alert, None, None)
            return

        observation = await self._observe(alert)
        if observation is None:
            return

        current_value, currency = observation
        if alert["condition_type"] == "price" and alert.get("target_currency", currency) != currency:
            return
        if _threshold_met(alert, current_value):
            await self._deliver(alert, current_value, currency)
        else:
            await self.repository.update_current_value(alert["id"], current_value)

    async def _observe(self, alert: dict) -> tuple[Decimal, str] | None:
        is_percent = alert["condition_type"] == "percent"
        if alert["alert_type"] == "portfolio":
            value = await self.valuation.get_valuation(alert["portfolio_id"])
            if not value or not value.assets or not value.currency or not value.has_market_quote:
                return None
            amount = value.total_profit_percent if is_percent else value.total_value
            return amount, value.currency

        asset = await self.assets.get(alert["asset_id"])
        if asset is None:
            return None
        value = await self.valuation.get_position_valuation(asset)
        if not value.has_market_quote:
            return None
        amount = value.profit_percent if is_percent else value.market_price
        return amount, value.currency

    async def _deliver(self, alert: dict, observed_value: Decimal | None, currency: str | None):
        alert_id = alert["id"]
        token = uuid4()
        claim = await self.repository.claim_delivery(
            alert_id, token, observed_value, currency, DELIVERY_LEASE_SECONDS,
        )
        if claim is None:
            return

        text = _format_alert(alert, claim["current_value"], claim["delivery_currency"])
        try:
            await asyncio.wait_for(
                self.sender.send_message(alert["user_id"], text),
                timeout=DELIVERY_TIMEOUT_SECONDS,
            )
        except Exception as error:
            logger.warning("Alert %s delivery failed (%s)", alert_id, type(error).__name__)
            await self.repository.release_delivery(alert_id, token, self.retry_seconds)
            return

        if not await self.repository.mark_delivered(alert_id, token):
            logger.warning("Alert %s delivery could not be acknowledged by its lease owner", alert_id)


def _threshold_met(alert: dict, value: Decimal) -> bool:
    target = alert["target_value"]
    if alert["direction"] == "up":
        return value >= target
    if alert["direction"] == "down":
        return value <= (-target if alert["condition_type"] == "percent" else target)
    return False


def _format_alert(alert: dict, current_value: Decimal, currency: str | None) -> str:
    target = alert["target_value"]
    goes_up = alert["direction"] == "up"
    direction = "📈 Не ниже" if goes_up else "📉 Не выше"
    if alert["condition_type"] == "percent":
        target_text = format_percent(target if goes_up else -target)
        current_text = format_percent(current_value)
    else:
        denomination = escape(currency or "RUB")
        target_text = format_money(target, denomination)
        current_text = format_money(current_value, denomination)

    if alert["alert_type"] == "portfolio":
        name = escape(alert.get("portfolio_name") or f"ID:{alert['portfolio_id']}")
        title = f"🚨 <b>Уведомление по портфелю</b>\n\n📊 Портфель: <b>{name}</b>"
    else:
        symbol = alert.get("asset_symbol") or f"ID:{alert['asset_id']}"
        name = escape(alert.get("asset_name") or symbol)
        title = f"🚨 <b>Уведомление по активу</b>\n\n💎 Актив: <b>{name}</b> ({escape(symbol)})"

    return (
        f"{title}\n\n"
        f"{direction}: {target_text}\n"
        f"Значение при срабатывании: <b>{current_text}</b>"
    )
