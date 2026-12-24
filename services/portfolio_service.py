from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from database.repositories import AssetRepository, PortfolioRepository
from services.price_service import price_service
from services.valuation import PortfolioValuation, PositionValuation, ValuationTotals, ZERO


class PortfolioService:
    def __init__(self, quotes=price_service, portfolios=PortfolioRepository, assets=AssetRepository):
        self.quotes = quotes
        self.portfolios = portfolios
        self.assets = assets

    async def get_position_valuation(self, asset: dict) -> PositionValuation:
        quote = await self.quotes.get_quote(asset['symbol'])
        stored_price = asset['current_price']
        return PositionValuation(
            symbol=asset['symbol'],
            asset_type=asset.get('asset_type', 'stock'),
            currency=asset.get('currency') or 'RUB',
            quantity=asset['quantity'],
            purchase_price=asset['purchase_price'],
            market_price=quote.price if quote else stored_price or asset['purchase_price'],
            observed_at=quote.observed_at if quote else None,
            is_fresh=quote.is_fresh if quote else False,
            has_market_quote=bool(quote or stored_price),
        )

    async def get_valuation(self, portfolio_id: int) -> PortfolioValuation | None:
        portfolio = await self.portfolios.get(portfolio_id)
        if not portfolio:
            return None
        return await self._value_positions(portfolio_id, portfolio.get('currency') or 'RUB')

    async def _value_positions(self, portfolio_id: int, default_currency: str) -> PortfolioValuation:
        positions = await self.assets.get_portfolio_assets(portfolio_id)
        valued_positions = []
        values = defaultdict(Decimal)
        costs = defaultdict(Decimal)
        for position in positions:
            valued = await self.get_position_valuation(position)
            valued_positions.append(valued)
            values[valued.currency] += valued.totals.total_value
            costs[valued.currency] += valued.totals.total_cost

        currencies = sorted(values) or [default_currency]
        totals = tuple((currency, ValuationTotals(values[currency], costs[currency]))
                       for currency in currencies)
        currency = currencies[0] if len(currencies) == 1 else None
        return PortfolioValuation(currency, tuple(valued_positions), totals)

    async def calculate_portfolio_summary(self, portfolio_id: int) -> dict:
        portfolio = await self.portfolios.get(portfolio_id)
        if not portfolio:
            return {}

        valuation = await self._value_positions(portfolio_id, portfolio.get('currency') or 'RUB')
        totals = valuation.totals
        rows = [self._position_details(asset) for asset in valuation.assets]
        allocation = defaultdict(Decimal)
        if totals:
            for row in rows:
                allocation[row['asset_type']] += row['current_value']
                if totals.total_value > ZERO:
                    row['weight'] = row['current_value'] / totals.total_value * 100
            rows.sort(key=lambda row: row['weight'], reverse=True)

        type_allocation = {}
        currency_allocation = {}
        if totals and totals.total_value > ZERO:
            type_allocation = {
                kind: float(value / totals.total_value * 100)
                for kind, value in sorted(allocation.items(), key=lambda item: -item[1])
            }
            currency_allocation = {valuation.currency: 100.0}

        return {
            'portfolio': portfolio,
            'currency': valuation.currency,
            'total_value': valuation.total_value,
            'total_cost': valuation.total_cost,
            'total_profit': totals.total_profit if totals else None,
            'total_profit_percent': valuation.total_profit_percent,
            'totals_by_currency': valuation.totals_by_currency,
            'assets_count': len(rows),
            'assets': rows,
            'type_allocation': type_allocation,
            'currency_allocation': currency_allocation,
            'updated_at': datetime.now().isoformat(),
            'is_market_open': self.quotes._is_market_open(),
            'stale_data': valuation.stale_data,
        }

    async def calculate_asset_details(self, asset_id: int) -> dict:
        asset = await self.assets.get(asset_id)
        if not asset:
            return {}
        valued = await self.get_position_valuation(asset)
        return {**asset, **self._position_details(valued),
                'is_market_open': self.quotes._is_market_open()}

    @staticmethod
    def _position_details(asset: PositionValuation) -> dict:
        return {
            'symbol': asset.symbol,
            'asset_type': asset.asset_type,
            'currency': asset.currency,
            'current_value': asset.totals.total_value,
            'cost': asset.totals.total_cost,
            'profit': asset.totals.total_profit,
            'profit_percent': asset.profit_percent,
            'weight': ZERO,
            'is_price_fresh': asset.is_fresh,
            'current_market_price': asset.market_price,
            'purchase_price_user': asset.purchase_price,
        }


portfolio_service = PortfolioService()
