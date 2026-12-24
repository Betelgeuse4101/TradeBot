from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


ZERO = Decimal(0)


@dataclass(frozen=True)
class Quote:
    price: Decimal
    observed_at: datetime
    is_fresh: bool


@dataclass(frozen=True)
class ValuationTotals:
    total_value: Decimal
    total_cost: Decimal

    @property
    def total_profit(self) -> Decimal:
        return self.total_value - self.total_cost

    @property
    def total_profit_percent(self) -> Decimal:
        return self.total_profit / self.total_cost * 100 if self.total_cost > 0 else ZERO


@dataclass(frozen=True)
class PositionValuation:
    symbol: str
    asset_type: str
    currency: str
    quantity: Decimal
    purchase_price: Decimal
    market_price: Decimal
    observed_at: datetime | None
    is_fresh: bool
    has_market_quote: bool

    @property
    def totals(self) -> ValuationTotals:
        return ValuationTotals(
            self.quantity * self.market_price,
            self.quantity * self.purchase_price,
        )

    @property
    def profit_percent(self) -> Decimal:
        return self.totals.total_profit_percent


@dataclass(frozen=True)
class PortfolioValuation:
    currency: str | None
    assets: tuple[PositionValuation, ...]
    totals_by_currency: tuple[tuple[str, ValuationTotals], ...]

    @property
    def totals(self) -> ValuationTotals | None:
        if self.currency is None:
            return None
        return self.totals_by_currency[0][1]

    @property
    def total_value(self) -> Decimal | None:
        return self.totals.total_value if self.totals else None

    @property
    def total_cost(self) -> Decimal | None:
        return self.totals.total_cost if self.totals else None

    @property
    def total_profit_percent(self) -> Decimal | None:
        return self.totals.total_profit_percent if self.totals else None

    @property
    def stale_data(self) -> bool:
        return any(not asset.is_fresh for asset in self.assets)

    @property
    def has_market_quote(self) -> bool:
        return bool(self.assets) and all(asset.has_market_quote for asset in self.assets)
