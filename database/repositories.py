from typing import List, Optional, Dict, Any
from decimal import Decimal
from uuid import UUID
from database.db import db
from logger import get_logger

logger = get_logger('repositories')


class UserRepository:
    """Репозиторий для работы с пользователями"""

    @staticmethod
    async def create_or_update(user_id: int) -> bool:
        """Создание пользователя по ID"""
        query = """
        INSERT INTO users (id, created_at, updated_at)
        VALUES ($1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        ON CONFLICT (id) DO UPDATE SET
            updated_at = CURRENT_TIMESTAMP
        """
        try:
            await db.execute(query, user_id)
            logger.info(f"👤 Пользователь {user_id} сохранен")
            return True
        except Exception as e:
            logger.error(f"Ошибка сохранения пользователя {user_id}: {e}")
            return False

    @staticmethod
    async def get(user_id: int) -> Optional[Dict]:
        """Получение пользователя"""
        query = "SELECT id, created_at, updated_at FROM users WHERE id = $1"
        row = await db.fetchrow(query, user_id)
        return dict(row) if row else None


class PortfolioRepository:
    """Репозиторий для работы с портфелями"""

    @staticmethod
    async def create(user_id: int, name: str, description: str = None,
                     currency: str = 'RUB') -> Optional[int]:
        """Создание портфеля"""
        query = """
        INSERT INTO portfolios (user_id, name, description, currency)
        VALUES ($1, $2, $3, $4)
        RETURNING id
        """
        try:
            portfolio_id = await db.fetchval(query, user_id, name, description, currency)
            logger.info(f"📊 Портфель '{name}' создан для пользователя {user_id}")
            return portfolio_id
        except Exception as e:
            logger.error(f"Ошибка создания портфеля: {e}")
            return None

    @staticmethod
    async def get_user_portfolios(user_id: int) -> List[Dict]:
        """Получение всех портфелей пользователя"""
        query = """
        SELECT p.*, COUNT(a.id) as assets_count
        FROM portfolios p
        LEFT JOIN assets a ON p.id = a.portfolio_id
        WHERE p.user_id = $1
        GROUP BY p.id
        ORDER BY p.created_at
        """
        rows = await db.fetch(query, user_id)
        return [dict(row) for row in rows]

    @staticmethod
    async def check_name_exists(user_id: int, name: str) -> bool:
        """Проверка, существует ли портфель с таким именем у пользователя"""
        query = "SELECT 1 FROM portfolios WHERE user_id = $1 AND name = $2"
        result = await db.fetchval(query, user_id, name)
        return result is not None

    @staticmethod
    async def update_name(portfolio_id: int, name: str) -> bool:
        """Обновление названия портфеля"""
        query = """
        UPDATE portfolios 
        SET name = $1, updated_at = CURRENT_TIMESTAMP 
        WHERE id = $2
        """
        try:
            await db.execute(query, name, portfolio_id)
            logger.info(f"✏️ Название портфеля {portfolio_id} обновлено на '{name}'")
            return True
        except Exception as e:
            logger.error(f"Ошибка обновления названия портфеля {portfolio_id}: {e}")
            return False

    @staticmethod
    async def update_description(portfolio_id: int, description: str = None) -> bool:
        """Обновление описания портфеля"""
        query = """
        UPDATE portfolios 
        SET description = $1, updated_at = CURRENT_TIMESTAMP 
        WHERE id = $2
        """
        try:
            await db.execute(query, description, portfolio_id)
            logger.info(f"✏️ Описание портфеля {portfolio_id} обновлено")
            return True
        except Exception as e:
            logger.error(f"Ошибка обновления описания портфеля {portfolio_id}: {e}")
            return False

    @staticmethod
    async def get(portfolio_id: int) -> Optional[Dict]:
        """Получение портфеля по ID"""
        query = "SELECT * FROM portfolios WHERE id = $1"
        row = await db.fetchrow(query, portfolio_id)
        return dict(row) if row else None

    @staticmethod
    async def update_value(portfolio_id: int, total_value: Decimal):
        """Обновление общей стоимости портфеля"""
        query = "UPDATE portfolios SET total_value = $1, updated_at = CURRENT_TIMESTAMP WHERE id = $2"
        await db.execute(query, total_value, portfolio_id)

    @staticmethod
    async def delete(portfolio_id: int) -> bool:
        """Удаление портфеля"""
        query = "DELETE FROM portfolios WHERE id = $1"
        try:
            await db.execute(query, portfolio_id)
            logger.info(f"🗑️ Портфель {portfolio_id} удален")
            return True
        except Exception as e:
            logger.error(f"Ошибка удаления портфеля {portfolio_id}: {e}")
            return False


class AssetRepository:
    """Репозиторий для работы с активами"""

    @staticmethod
    async def add(portfolio_id: int, symbol: str, name: str, asset_type: str,
                  quantity: Decimal, purchase_price: Decimal, currency: str = 'RUB',
                  sector: str = None, notes: str = None) -> Optional[int]:
        """Добавление актива в портфель (с усреднением цены при совпадении)"""

        if quantity <= 0:
            raise ValueError("Количество должно быть положительным")
        if purchase_price <= 0:
            raise ValueError("Цена покупки должна быть положительной")

        query = """
            INSERT INTO assets (portfolio_id, symbol, name, asset_type, quantity, 
                               purchase_price, currency, sector, notes)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            ON CONFLICT (portfolio_id, symbol) DO UPDATE SET
                purchase_price = (assets.purchase_price * assets.quantity + EXCLUDED.purchase_price * EXCLUDED.quantity) / (assets.quantity + EXCLUDED.quantity),
                quantity = assets.quantity + EXCLUDED.quantity,
                updated_at = CURRENT_TIMESTAMP
            RETURNING id
            """
        try:
            asset_id = await db.fetchval(query, portfolio_id, symbol.upper(), name,
                                         asset_type, quantity, purchase_price,
                                         currency, sector, notes)
            logger.info(f"➕ Актив {symbol} добавлен (или усреднен) в портфель {portfolio_id}")
            return asset_id
        except Exception as e:
            logger.error(f"Ошибка добавления актива: {e}")
            return None

    @staticmethod
    async def get_portfolio_assets(portfolio_id: int) -> List[Dict]:
        """Получение всех активов портфеля"""
        query = """
        SELECT * FROM assets 
        WHERE portfolio_id = $1 
        ORDER BY symbol
        """
        rows = await db.fetch(query, portfolio_id)
        return [dict(row) for row in rows]

    @staticmethod
    async def get_all_assets() -> List[Dict]:
        """Получение всех активов всех пользователей"""
        query = """
        SELECT a.*, p.user_id 
        FROM assets a
        JOIN portfolios p ON a.portfolio_id = p.id
        """
        rows = await db.fetch(query)
        return [dict(row) for row in rows]

    @staticmethod
    async def get(asset_id: int) -> Optional[Dict]:
        """Получение актива по ID"""
        query = "SELECT * FROM assets WHERE id = $1"
        row = await db.fetchrow(query, asset_id)
        return dict(row) if row else None

    @staticmethod
    async def update_price(asset_id: int, current_price: Decimal):
        """Обновление текущей цены актива"""
        query = "UPDATE assets SET current_price = $1, updated_at = CURRENT_TIMESTAMP WHERE id = $2"
        await db.execute(query, current_price, asset_id)

    @staticmethod
    async def update_quantity(asset_id: int, quantity: Decimal):
        """Обновление количества актива"""
        if quantity < 0:
            raise ValueError("Количество не может быть отрицательным")

        query = "UPDATE assets SET quantity = $1, updated_at = CURRENT_TIMESTAMP WHERE id = $2"
        await db.execute(query, quantity, asset_id)

    @staticmethod
    async def delete(asset_id: int) -> bool:
        """Удаление актива"""
        query = "DELETE FROM assets WHERE id = $1"
        try:
            await db.execute(query, asset_id)
            logger.info(f"🗑️ Актив {asset_id} удален")
            return True
        except Exception as e:
            logger.error(f"Ошибка удаления актива {asset_id}: {e}")
            return False


class AlertRepository:
    """Persist alert rules and coordinate recoverable one-time deliveries."""

    @staticmethod
    async def create_portfolio_alert(user_id: int, portfolio_id: int,
                                     condition_type: str, direction: str,
                                     target_value: Decimal, currency: str | None) -> Optional[int]:
        """Создание уведомления для портфеля"""
        if target_value <= 0:
            raise ValueError("Целевое значение должно быть положительным")

        query = """
        INSERT INTO alerts (user_id, portfolio_id, alert_type, condition_type, 
                           direction, target_value, target_currency)
        VALUES ($1, $2, 'portfolio', $3, $4, $5, $6)
        RETURNING id
        """
        try:
            alert_id = await db.fetchval(query, user_id, portfolio_id,
                                         condition_type, direction, target_value, currency)
            logger.info(f"🔔 Создано уведомление портфеля {alert_id}")
            return alert_id
        except Exception as e:
            logger.error(f"Ошибка создания уведомления портфеля: {e}")
            return None

    @staticmethod
    async def create_asset_alert(user_id: int, asset_id: int,
                                 condition_type: str, direction: str,
                                 target_value: Decimal, currency: str | None) -> Optional[int]:
        """Создание уведомления для актива"""
        if target_value <= 0:
            raise ValueError("Целевое значение должно быть положительным")

        query = """
        INSERT INTO alerts (user_id, asset_id, alert_type, condition_type, 
                           direction, target_value, target_currency)
        VALUES ($1, $2, 'asset', $3, $4, $5, $6)
        RETURNING id
        """
        try:
            alert_id = await db.fetchval(query, user_id, asset_id,
                                         condition_type, direction, target_value, currency)
            logger.info(f"🔔 Создано уведомление актива {alert_id}")
            return alert_id
        except Exception as e:
            logger.error(f"Ошибка создания уведомления актива: {e}")
            return None

    @staticmethod
    async def get_user_alerts(user_id: int) -> List[Dict]:
        """Получение всех уведомлений пользователя"""
        query = """
        SELECT a.*, 
               p.name as portfolio_name,
               p.currency as portfolio_currency,
               ast.symbol as asset_symbol,
               ast.name as asset_name,
               ast.currency as asset_currency
        FROM alerts a
        LEFT JOIN portfolios p ON a.portfolio_id = p.id
        LEFT JOIN assets ast ON a.asset_id = ast.id
        WHERE a.user_id = $1 AND a.delivered_at IS NULL
        ORDER BY a.created_at DESC
        """
        rows = await db.fetch(query, user_id)
        return [dict(row) for row in rows]

    @staticmethod
    async def get_active_alerts() -> List[Dict]:
        """Find alert rules to evaluate and queued deliveries eligible for retry."""
        query = """
        SELECT a.*, 
               p.user_id as portfolio_user_id,
               p.name as portfolio_name,
               ast.portfolio_id as asset_portfolio_id,
               ast.symbol as asset_symbol,
               ast.name as asset_name,
               ast.current_price as asset_current_price
        FROM alerts a
        LEFT JOIN portfolios p ON a.portfolio_id = p.id
        LEFT JOIN assets ast ON a.asset_id = ast.id
        WHERE a.delivered_at IS NULL
          AND (a.delivery_lease_until IS NULL OR a.delivery_lease_until <= clock_timestamp())
        ORDER BY a.id
        """
        rows = await db.fetch(query)
        return [dict(row) for row in rows]

    @staticmethod
    async def get(alert_id: int, user_id: int) -> Optional[Dict]:
        """Получение уведомления по ID"""
        query = """
        SELECT a.*, 
               p.name as portfolio_name,
               ast.symbol as asset_symbol,
               ast.name as asset_name
        FROM alerts a
        LEFT JOIN portfolios p ON a.portfolio_id = p.id
        LEFT JOIN assets ast ON a.asset_id = ast.id
        WHERE a.id = $1 AND a.user_id = $2 AND a.delivered_at IS NULL
        """
        row = await db.fetchrow(query, alert_id, user_id)
        return dict(row) if row else None

    @staticmethod
    async def update_current_value(alert_id: int, current_value: Decimal):
        """Обновление текущего значения"""
        query = """
        UPDATE alerts SET current_value = $1
        WHERE id = $2 AND delivery_token IS NULL AND delivered_at IS NULL
        """
        await db.execute(query, current_value, alert_id)

    @staticmethod
    async def claim_delivery(
        alert_id: int, token: UUID, observed_value: Decimal | None,
        currency: str | None, lease_seconds: int,
    ) -> dict | None:
        """Freeze an observation on the first claim and lease the queued delivery."""
        query = """
        UPDATE alerts
        SET current_value = CASE WHEN delivery_token IS NULL THEN $3::numeric ELSE current_value END,
            delivery_currency = CASE WHEN delivery_token IS NULL THEN $4::text ELSE delivery_currency END,
            delivery_token = $2,
            delivery_lease_until = clock_timestamp() + $5::integer * INTERVAL '1 second'
        WHERE id = $1 AND delivered_at IS NULL
          AND (delivery_lease_until IS NULL OR delivery_lease_until <= clock_timestamp())
          AND (delivery_token IS NOT NULL OR $3::numeric IS NOT NULL)
        RETURNING current_value, delivery_currency
        """
        row = await db.fetchrow(query, alert_id, token, observed_value, currency, lease_seconds)
        return dict(row) if row is not None else None

    @staticmethod
    async def mark_delivered(alert_id: int, token: UUID) -> bool:
        """Acknowledge delivery if the claim is still owned by this worker."""
        query = """
        UPDATE alerts
        SET delivered_at = clock_timestamp(), delivery_token = NULL, delivery_lease_until = NULL
        WHERE id = $1 AND delivery_token = $2 AND delivered_at IS NULL
        RETURNING id
        """
        return await db.fetchval(query, alert_id, token) is not None

    @staticmethod
    async def release_delivery(alert_id: int, token: UUID, retry_seconds: int) -> bool:
        """Defer retry while keeping the frozen alert ready for another claim."""
        query = """
        UPDATE alerts
        SET delivery_lease_until = clock_timestamp() + $3::integer * INTERVAL '1 second'
        WHERE id = $1 AND delivery_token = $2 AND delivered_at IS NULL
        RETURNING id
        """
        return await db.fetchval(query, alert_id, token, retry_seconds) is not None

    @staticmethod
    async def delete(alert_id: int, user_id: int) -> bool:
        """Cancel an active alert owned by the caller."""
        query = """
        DELETE FROM alerts WHERE id = $1 AND user_id = $2 AND delivered_at IS NULL
          AND (delivery_lease_until IS NULL OR delivery_lease_until <= clock_timestamp())
        RETURNING id
        """
        try:
            return await db.fetchval(query, alert_id, user_id) is not None
        except Exception as e:
            logger.error(f"Ошибка удаления уведомления {alert_id}: {e}")
            return False

    @staticmethod
    async def delete_user_alerts(user_id: int) -> int:
        """Удаление всех уведомлений пользователя"""
        query = "DELETE FROM alerts WHERE user_id = $1 RETURNING id"
        try:
            rows = await db.fetch(query, user_id)
            deleted = len(rows)
            logger.info(f"🗑️ Удалено {deleted} уведомлений пользователя {user_id}")
            return deleted
        except Exception as e:
            logger.error(f"Ошибка удаления уведомлений пользователя {user_id}: {e}")
            return 0

    @staticmethod
    async def delete_portfolio_alerts(portfolio_id: int) -> int:
        """Удаление всех уведомлений портфеля"""
        query = "DELETE FROM alerts WHERE portfolio_id = $1 RETURNING id"
        try:
            rows = await db.fetch(query, portfolio_id)
            deleted = len(rows)
            logger.info(f"🗑️ Удалено {deleted} уведомлений портфеля {portfolio_id}")
            return deleted
        except Exception as e:
            logger.error(f"Ошибка удаления уведомлений портфеля {portfolio_id}: {e}")
            return 0

    @staticmethod
    async def delete_asset_alerts(asset_id: int) -> int:
        """Удаление всех уведомлений актива"""
        query = "DELETE FROM alerts WHERE asset_id = $1 RETURNING id"
        try:
            rows = await db.fetch(query, asset_id)
            deleted = len(rows)
            logger.info(f"🗑️ Удалено {deleted} уведомлений актива {asset_id}")
            return deleted
        except Exception as e:
            logger.error(f"Ошибка удаления уведомлений актива {asset_id}: {e}")
            return 0

    @staticmethod
    async def get_alerts_by_portfolio(portfolio_id: int) -> List[Dict]:
        """Получение всех уведомлений для портфеля"""
        query = """
        SELECT a.*, 
               ast.symbol as asset_symbol,
               ast.name as asset_name
        FROM alerts a
        LEFT JOIN assets ast ON a.asset_id = ast.id
        WHERE a.portfolio_id = $1 AND a.delivered_at IS NULL
        ORDER BY a.created_at DESC
        """
        rows = await db.fetch(query, portfolio_id)
        return [dict(row) for row in rows]

    @staticmethod
    async def get_alerts_by_asset(asset_id: int) -> List[Dict]:
        """Получение всех уведомлений для актива"""
        query = """
        SELECT * FROM alerts 
        WHERE asset_id = $1 AND delivered_at IS NULL
        ORDER BY created_at DESC
        """
        rows = await db.fetch(query, asset_id)
        return [dict(row) for row in rows]

    @staticmethod
    async def count_user_alerts(user_id: int) -> int:
        """Подсчет количества уведомлений пользователя"""
        query = "SELECT COUNT(*) FROM alerts WHERE user_id = $1 AND delivered_at IS NULL"
        count = await db.fetchval(query, user_id)
        return count or 0


class PriceHistoryRepository:
    """Репозиторий для кэширования цен MOEX по символам (тикерам)"""

    @staticmethod
    async def update_price(symbol: str, price: Decimal, currency: str = 'RUB'):
        """Обновление или создание кэша цены для символа"""
        query = """
        INSERT INTO price_history (symbol, price, currency, updated_at)
        VALUES ($1, $2, $3, CURRENT_TIMESTAMP)
        ON CONFLICT (symbol) DO UPDATE SET
            price = EXCLUDED.price,
            currency = EXCLUDED.currency,
            updated_at = CURRENT_TIMESTAMP
        RETURNING id
        """
        try:
            result = await db.fetchval(query, symbol.upper(), price, currency)
            logger.debug(f"💰 Кэш цены для {symbol} обновлен: {price} {currency}")
            return result
        except Exception as e:
            logger.error(f"Ошибка обновления кэша для {symbol}: {e}")
            return None

    @staticmethod
    async def get_price(symbol: str) -> Optional[Dict]:
        """Получение кэшированной цены для символа"""
        query = """
            SELECT symbol, price, currency, updated_at,
                   updated_at AT TIME ZONE current_setting('TimeZone') AS observed_at
            FROM price_history WHERE symbol = $1
        """
        row = await db.fetchrow(query, symbol.upper())
        return dict(row) if row else None

    @staticmethod
    async def get_all_prices() -> List[Dict]:
        """Получение всех кэшированных цен"""
        rows = await db.fetch("SELECT symbol, price, currency, updated_at FROM price_history ORDER BY symbol")
        return [dict(row) for row in rows]

    @staticmethod
    async def get_multiple_prices(symbols: List[str]) -> Dict[str, Dict]:
        """Получение цен для нескольких символов за один запрос"""
        if not symbols:
            return {}

        placeholders = ','.join(f'${i + 1}' for i in range(len(symbols)))
        query = f"""
        SELECT symbol, price, currency, updated_at
        FROM price_history 
        WHERE symbol IN ({placeholders})
        """
        rows = await db.fetch(query, *[s.upper() for s in symbols])
        return {row['symbol']: dict(row) for row in rows}

    @staticmethod
    async def delete_price(symbol: str) -> bool:
        """Удаление кэша цены для символа"""
        query = "DELETE FROM price_history WHERE symbol = $1"
        try:
            await db.execute(query, symbol.upper())
            logger.debug(f"🗑️ Кэш цены для {symbol} удален")
            return True
        except Exception as e:
            logger.error(f"Ошибка удаления кэша для {symbol}: {e}")
            return False

    @staticmethod
    async def get_price_age(symbol: str) -> Optional[float]:
        """Получение возраста кэша в минутах"""
        query = """
        SELECT EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - updated_at))/60 as age_minutes
        FROM price_history 
        WHERE symbol = $1
        """
        age = await db.fetchval(query, symbol.upper())
        return float(age) if age is not None else None

    @staticmethod
    async def is_cache_fresh(symbol: str, max_age_minutes: int = 15) -> bool:
        """Проверка, является ли кэш свежим"""
        age = await PriceHistoryRepository.get_price_age(symbol)
        if age is None:
            return False
        return age < max_age_minutes


class FSMStorageRepository:
    """Репозиторий для работы с FSM состояниями"""

    @staticmethod
    async def save_state(key: str, user_id: int, state: Optional[str] = None, data: Optional[Dict] = None) -> Optional[
        int]:
        """Сохранение FSM состояния с привязкой к пользователю"""
        import json
        from decimal import Decimal
        from datetime import datetime

        def json_serializer(obj):
            if isinstance(obj, Decimal):
                return float(obj) if obj.is_finite() else str(obj)
            if isinstance(obj, datetime):
                return obj.isoformat()
            raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

        json_data = json.dumps(data, default=json_serializer) if data else None

        query = """
        INSERT INTO fsm_states (key, user_id, state, data, updated_at)
        VALUES ($1, $2, $3, $4, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE SET
            user_id = EXCLUDED.user_id,
            state = EXCLUDED.state,
            data = EXCLUDED.data,
            updated_at = CURRENT_TIMESTAMP
        RETURNING id
        """
        try:
            state_id = await db.fetchval(query, key, user_id, state, json_data)
            logger.debug(f"FSM: состояние сохранено для key={key}, user_id={user_id}, id={state_id}")
            return state_id
        except Exception as e:
            logger.error(f"Ошибка сохранения FSM состояния: {e}")
            return None

    @staticmethod
    async def get_state(key: str) -> Optional[Dict]:
        """Получение FSM состояния по ключу"""
        import json

        query = "SELECT id, key, user_id, state, data, updated_at, created_at FROM fsm_states WHERE key = $1"
        row = await db.fetchrow(query, key)

        if not row:
            return None

        result = {
            'id': row['id'],
            'key': row['key'],
            'user_id': row['user_id'],
            'state': row['state'],
            'updated_at': row['updated_at'],
            'created_at': row['created_at']
        }

        if row['data']:
            result['data'] = json.loads(row['data'])

        return result

    @staticmethod
    async def get_state_by_id(state_id: int) -> Optional[Dict]:
        """Получение FSM состояния по ID"""
        import json

        query = "SELECT id, key, user_id, state, data, updated_at, created_at FROM fsm_states WHERE id = $1"
        row = await db.fetchrow(query, state_id)

        if not row:
            return None

        result = {
            'id': row['id'],
            'key': row['key'],
            'user_id': row['user_id'],
            'state': row['state'],
            'updated_at': row['updated_at'],
            'created_at': row['created_at']
        }

        if row['data']:
            result['data'] = json.loads(row['data'])

        return result

    @staticmethod
    async def delete_state(key: str) -> bool:
        """Удаление FSM состояния по ключу"""
        query = "DELETE FROM fsm_states WHERE key = $1"
        try:
            result = await db.execute(query, key)
            deleted = result.startswith('DELETE')
            if deleted:
                logger.debug(f"FSM: состояние с key={key} удалено")
            return deleted
        except Exception as e:
            logger.error(f"Ошибка удаления FSM состояния: {e}")
            return False

    @staticmethod
    async def delete_state_by_id(state_id: int) -> bool:
        """Удаление FSM состояния по ID"""
        query = "DELETE FROM fsm_states WHERE id = $1"
        try:
            result = await db.execute(query, state_id)
            deleted = result.startswith('DELETE')
            if deleted:
                logger.debug(f"FSM: состояние с id={state_id} удалено")
            return deleted
        except Exception as e:
            logger.error(f"Ошибка удаления FSM состояния: {e}")
            return False

    @staticmethod
    async def cleanup_old_states(max_age_hours: int = 24) -> int:
        """Очистка старых FSM состояний"""
        query = """
        DELETE FROM fsm_states 
        WHERE updated_at < NOW() - INTERVAL '1 hour' * $1
        RETURNING id
        """
        try:
            rows = await db.fetch(query, max_age_hours)
            deleted = len(rows)
            if deleted > 0:
                logger.info(f"🧹 Очищено {deleted} устаревших FSM состояний (старше {max_age_hours} часов)")
            return deleted
        except Exception as e:
            logger.error(f"Ошибка очистки FSM состояний: {e}")
            return 0

    @staticmethod
    async def get_user_states(user_id: int) -> List[Dict]:
        """Получение всех FSM состояний пользователя"""
        import json

        query = """
        SELECT id, key, state, data, updated_at, created_at 
        FROM fsm_states 
        WHERE user_id = $1 
        ORDER BY updated_at DESC
        """
        rows = await db.fetch(query, user_id)

        result = []
        for row in rows:
            state_data = {
                'id': row['id'],
                'key': row['key'],
                'state': row['state'],
                'updated_at': row['updated_at'],
                'created_at': row['created_at']
            }
            if row['data']:
                state_data['data'] = json.loads(row['data'])
            result.append(state_data)

        return result

    @staticmethod
    async def update_state_data(key: str, data: Dict[str, Any]) -> bool:
        """Обновление только данных FSM состояния"""
        import json
        from decimal import Decimal
        from datetime import datetime

        def json_serializer(obj):
            if isinstance(obj, Decimal):
                return float(obj) if obj.is_finite() else str(obj)
            if isinstance(obj, datetime):
                return obj.isoformat()
            raise TypeError(f"Object of type {type(obj)} is not JSON serializable")

        json_data = json.dumps(data, default=json_serializer)

        query = """
        UPDATE fsm_states 
        SET data = $1, updated_at = CURRENT_TIMESTAMP 
        WHERE key = $2
        """
        try:
            await db.execute(query, json_data, key)
            logger.debug(f"FSM: обновлены данные для key={key}")
            return True
        except Exception as e:
            logger.error(f"Ошибка обновления данных FSM: {e}")
            return False
