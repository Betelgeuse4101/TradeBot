from pathlib import Path

from asyncpg import Connection

_MIGRATION_LOCK = int.from_bytes(b"TradeBot", "big")
_MIGRATION_DIR = Path(__file__).parent
_MIGRATIONS = (
    (1, "0001_initial.sql"),
    (2, "0002_alert_delivery.sql"),
)


async def migrate(connection: Connection) -> None:
    """Apply pending schema versions atomically on one PostgreSQL connection."""
    async with connection.transaction(isolation="read_committed"):
        # Acquire the lock before the first schema read so startup processes see
        # each other's committed versions and do not apply the same file twice.
        await connection.execute("SELECT pg_advisory_xact_lock($1::bigint)", _MIGRATION_LOCK)
        await connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        recorded = await connection.fetch("SELECT version FROM schema_migrations ORDER BY version")
        versions = tuple(row["version"] for row in recorded)
        expected = tuple(version for version, _ in _MIGRATIONS[:len(versions)])
        if versions != expected:
            raise RuntimeError(f"Unsupported TradeBot schema history: {versions}")

        for version, filename in _MIGRATIONS[len(versions):]:
            sql = (_MIGRATION_DIR / filename).read_text(encoding="utf-8")
            await connection.execute(sql)
            await connection.execute(
                "INSERT INTO schema_migrations (version) VALUES ($1)", version
            )

        schema_check = (_MIGRATION_DIR / "schema_check.sql").read_text(encoding="utf-8")
        await connection.execute(schema_check)
