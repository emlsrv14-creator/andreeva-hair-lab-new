"""Safe, one-time PostgreSQL schema migrations for the deployed application."""

from pathlib import Path
import re

from psycopg import AsyncConnection

from app.config import settings

BASE_DIR = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = BASE_DIR / "database"
LEGACY_BASELINE_NUMBER = 9
ADVISORY_LOCK_KEY = 731904221

_MIGRATION_NAME = re.compile(r"^(\d{3})_.+\.sql$")

# The existing deployment already uses this schema. We baseline historical SQL
# files only after verifying the objects required by the current application.
_REQUIRED_SCHEMA_CHECKS = {
    "clients": "id",
    "appointments": "client_id",
    "payments": "actual_amount_rub",
    "coin_transactions": "appointment_id",
    "coin_lot_consumptions": "earn_transaction_id",
    "wheel_spins": "id",
    "business_expenses": "amount_rub",
}


def migration_sort_key(path: Path) -> tuple[int, str]:
    match = _MIGRATION_NAME.match(path.name)
    if not match:
        raise ValueError(f"Invalid migration filename: {path.name}")
    return int(match.group(1)), path.name


def is_legacy_migration(path: Path) -> bool:
    return migration_sort_key(path)[0] <= LEGACY_BASELINE_NUMBER


def discover_migrations(directory: Path = MIGRATIONS_DIR) -> list[Path]:
    paths = [path for path in directory.glob("*.sql") if _MIGRATION_NAME.match(path.name)]
    return sorted(paths, key=migration_sort_key)


async def _verify_existing_schema(cur) -> None:
    missing = []
    for table, column in _REQUIRED_SCHEMA_CHECKS.items():
        await cur.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = %s
                  AND column_name = %s
            )
            """,
            (table, column),
        )
        if not (await cur.fetchone())[0]:
            missing.append(f"{table}.{column}")

    if missing:
        joined = ", ".join(missing)
        raise RuntimeError(
            "Automatic migrations stopped: the existing database does not match "
            f"the expected deployed schema (missing: {joined}). No legacy SQL was "
            "executed. Verify DATABASE_URL before proceeding."
        )


async def run_migrations() -> list[str]:
    """Apply pending migrations once, under a PostgreSQL transaction lock."""
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is not configured; cannot run migrations")

    migrations = discover_migrations()
    applied_now: list[str] = []
    legacy_schema_baselined = False

    async with await AsyncConnection.connect(settings.database_url) as conn:
        async with conn.transaction():
            async with conn.cursor() as cur:
                await cur.execute("SELECT pg_advisory_xact_lock(%s)", (ADVISORY_LOCK_KEY,))
                await cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version TEXT PRIMARY KEY,
                        filename TEXT NOT NULL,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                    )
                    """
                )
                await cur.execute("SELECT COUNT(*) FROM schema_migrations")
                ledger_is_empty = (await cur.fetchone())[0] == 0

                if ledger_is_empty:
                    # A truly empty database must receive the complete schema
                    # from migration 001 onward. Only an already-populated
                    # legacy database may be baselined after schema verification.
                    await cur.execute(
                        """
                        SELECT COUNT(*)
                        FROM information_schema.tables
                        WHERE table_schema = current_schema()
                          AND table_type = 'BASE TABLE'
                          AND table_name <> 'schema_migrations'
                        """
                    )
                    existing_table_count = (await cur.fetchone())[0]
                    if existing_table_count > 0:
                        await _verify_existing_schema(cur)
                        legacy_schema_baselined = True
                        for path in migrations:
                            if is_legacy_migration(path):
                                await cur.execute(
                                    """
                                    INSERT INTO schema_migrations (version, filename)
                                    VALUES (%s, %s)
                                    ON CONFLICT (version) DO NOTHING
                                    """,
                                    (path.name, path.name),
                                )

                for path in migrations:
                    if legacy_schema_baselined and is_legacy_migration(path):
                        continue
                    await cur.execute(
                        "SELECT 1 FROM schema_migrations WHERE version = %s",
                        (path.name,),
                    )
                    if await cur.fetchone():
                        continue

                    sql = path.read_text(encoding="utf-8")
                    await cur.execute(sql, prepare=False)
                    await cur.execute(
                        """
                        INSERT INTO schema_migrations (version, filename)
                        VALUES (%s, %s)
                        """,
                        (path.name, path.name),
                    )
                    applied_now.append(path.name)

    return applied_now
