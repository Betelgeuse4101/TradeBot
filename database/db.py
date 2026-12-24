import asyncpg
from typing import Optional
from contextlib import asynccontextmanager
from logger import get_logger
from config import Config
from database.migrations import migrate

logger = get_logger('database')


class Database:
    """Управление подключением к PostgreSQL"""

    def __init__(self):
        self.pool: Optional[asyncpg.Pool] = None

    async def connect(self):
        """Создание пула подключений"""
        pool = await asyncpg.create_pool(
            host=Config.DB_HOST,
            port=Config.DB_PORT,
            database=Config.DB_NAME,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD,
            min_size=5,
            max_size=20,
            command_timeout=60,
            max_queries=50000,
            max_inactive_connection_lifetime=300
        )
        try:
            async with pool.acquire() as connection:
                await migrate(connection)
        except BaseException:
            # The pool has not been published to callers yet.
            pool.terminate()
            raise

        self.pool = pool
        logger.info("PostgreSQL is connected and schema migrations are current")

    async def disconnect(self):
        """Закрытие пула подключений"""
        pool, self.pool = self.pool, None
        if pool is not None:
            await pool.close()
            logger.info("👋 Подключение к БД закрыто")

    @asynccontextmanager
    async def acquire(self):
        """Получение соединения из пула"""
        if self.pool is None:
            raise RuntimeError("TradeBot database is not connected")
        async with self.pool.acquire() as conn:
            yield conn

    async def execute(self, query: str, *args):
        """Выполнение запроса"""
        async with self.acquire() as conn:
            return await conn.execute(query, *args)

    async def fetch(self, query: str, *args):
        """Получение нескольких записей"""
        async with self.acquire() as conn:
            return await conn.fetch(query, *args)

    async def fetchrow(self, query: str, *args):
        """Получение одной записи"""
        async with self.acquire() as conn:
            return await conn.fetchrow(query, *args)

    async def fetchval(self, query: str, *args):
        """Получение одного значения"""
        async with self.acquire() as conn:
            return await conn.fetchval(query, *args)


db = Database()
