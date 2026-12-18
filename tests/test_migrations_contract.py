from pathlib import Path

from app.migrations import (
    discover_migrations,
    is_legacy_migration,
    migration_sort_key,
)


def test_migrations_are_discovered_in_numeric_filename_order():
    names = [path.name for path in discover_migrations()]
    assert names == sorted(names, key=lambda name: (int(name[:3]), name))
    assert "010_coupon_coin_attribution.sql" in names


def test_existing_schema_migrations_are_baselined_without_replaying_them():
    paths = discover_migrations()
    legacy = [path.name for path in paths if is_legacy_migration(path)]
    pending = [path.name for path in paths if not is_legacy_migration(path)]
    assert "009_business_expenses.sql" in legacy
    assert "010_coupon_coin_attribution.sql" in pending
    assert all(int(name[:3]) <= 9 for name in legacy)
    assert all(int(name[:3]) > 9 for name in pending)


def test_duplicate_migration_numbers_have_deterministic_order():
    paths = discover_migrations()
    names_007 = [path.name for path in paths if path.name.startswith("007_")]
    assert names_007 == sorted(names_007)
