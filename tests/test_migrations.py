import asyncio
import os
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import asyncpg

from database.migrations import migrate

with patch.dict(os.environ, {"BOT_TOKEN": "unit-test-placeholder"}):
    from database.db import Database


class DatabaseStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_migration_failure_leaves_no_pool_available(self):
        connection = MagicMock()
        acquisition = MagicMock()
        acquisition.__aenter__.return_value = connection
        pool = MagicMock()
        pool.acquire.return_value = acquisition
        database = Database()

        with (
            patch("database.db.asyncpg.create_pool", new=AsyncMock(return_value=pool)),
            patch("database.db.migrate", side_effect=RuntimeError("schema migration failed")),
            self.assertRaisesRegex(RuntimeError, "schema migration failed"),
        ):
            await database.connect()

        self.assertIsNone(database.pool)
        acquisition.__aexit__.assert_awaited_once()
        pool.terminate.assert_called_once_with()


@unittest.skipUnless(
    os.getenv("TRADEBOT_TEST_POSTGRES_DSN"),
    "Set TRADEBOT_TEST_POSTGRES_DSN to run PostgreSQL integration tests",
)
class PostgresMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dsn = os.environ["TRADEBOT_TEST_POSTGRES_DSN"]
        self.connection = await asyncpg.connect(self.dsn)
        self.addAsyncCleanup(self.connection.close)
        self.schema = f"tradebot_test_{uuid4().hex}"
        await self.connection.execute(f"CREATE SCHEMA {self.schema}")
        self.addAsyncCleanup(self.connection.execute, f"DROP SCHEMA {self.schema} CASCADE")
        await self.connection.execute(f"SET search_path TO {self.schema}")

    async def test_fresh_migration_is_repeatable_under_concurrent_startup(self):
        other = await asyncpg.connect(self.dsn)
        self.addAsyncCleanup(other.close)
        await other.execute(f"SET search_path TO {self.schema}")

        await asyncio.gather(migrate(self.connection), migrate(other))

        versions = await self.connection.fetch(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
        self.assertEqual([row["version"] for row in versions], [1, 2])
        await self.connection.execute(
            "SELECT delivery_token, delivery_lease_until, delivered_at FROM alerts"
        )

    async def test_upgrade_preserves_existing_portfolio_and_alert(self):
        migrations_dir = Path(__file__).resolve().parents[1] / "database" / "migrations"
        await self.connection.execute(
            (migrations_dir / "0001_initial.sql").read_text(encoding="utf-8")
        )
        await self.connection.execute("INSERT INTO users (id) VALUES (42)")
        portfolio_id = await self.connection.fetchval(
            "INSERT INTO portfolios (user_id, name) VALUES (42, 'Existing') RETURNING id"
        )
        await self.connection.execute(
            """
            INSERT INTO alerts (user_id, portfolio_id, alert_type, condition_type,
                                direction, target_value)
            VALUES (42, $1, 'portfolio', 'price', 'up', 120)
            """,
            portfolio_id,
        )

        await migrate(self.connection)

        portfolio_name = await self.connection.fetchval(
            "SELECT name FROM portfolios WHERE id = $1", portfolio_id
        )
        alert = await self.connection.fetchrow(
            "SELECT target_value, delivery_token, delivered_at FROM alerts WHERE portfolio_id = $1",
            portfolio_id,
        )
        self.assertEqual(portfolio_name, "Existing")
        self.assertEqual(alert["target_value"], 120)
        self.assertIsNone(alert["delivery_token"])
        self.assertIsNone(alert["delivered_at"])

    async def test_failed_migration_rolls_back_schema_and_version_table(self):
        await self.connection.execute("CREATE TABLE alerts (id INTEGER PRIMARY KEY)")

        with self.assertRaises(asyncpg.UndefinedColumnError):
            await migrate(self.connection)

        self.assertIsNone(await self.connection.fetchval("SELECT to_regclass('users')"))
        self.assertIsNone(
            await self.connection.fetchval("SELECT to_regclass('schema_migrations')")
        )
        self.assertIsNotNone(await self.connection.fetchval("SELECT to_regclass('alerts')"))

    async def test_incomplete_legacy_schema_is_rejected_before_it_is_adopted(self):
        migrations_dir = Path(__file__).resolve().parents[1] / "database" / "migrations"
        await self.connection.execute(
            (migrations_dir / "0001_initial.sql").read_text(encoding="utf-8")
        )
        await self.connection.execute("ALTER TABLE assets DROP COLUMN purchase_price")

        with self.assertRaises(asyncpg.UndefinedColumnError):
            await migrate(self.connection)

        self.assertIsNone(
            await self.connection.fetchval("SELECT to_regclass('schema_migrations')")
        )
