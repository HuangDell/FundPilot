from pathlib import Path

import pytest

from fundpilot.core.config import Settings
from fundpilot.core.context import ApplicationContext
from fundpilot.storage import SQLiteStore, StorageError


def test_sqlite_store_roundtrip_and_reopen(tmp_path: Path) -> None:
    path = tmp_path / "database" / "fundpilot.sqlite3"
    with SQLiteStore(path) as store:
        with store.transaction() as connection:
            connection.execute(
                "INSERT INTO app_metadata(key, value) VALUES (?, ?)", ("env", "test")
            )
        assert store.healthcheck()
        assert (
            store.execute("SELECT value FROM app_metadata WHERE key = ?", ("env",)).fetchone()[0]
            == "test"
        )
    with SQLiteStore(path) as reopened:
        assert (
            reopened.execute("SELECT value FROM app_metadata WHERE key = ?", ("env",)).fetchone()[0]
            == "test"
        )


def test_transaction_rolls_back(tmp_path: Path) -> None:
    with SQLiteStore(tmp_path / "db.sqlite3") as store:
        with pytest.raises(StorageError):
            with store.transaction() as connection:
                connection.execute("INSERT INTO app_metadata(key, value) VALUES (?, ?)", ("x", "1"))
                connection.execute("INSERT INTO missing_table VALUES (1)")
        assert store.execute("SELECT COUNT(*) FROM app_metadata").fetchone()[0] == 0


def test_application_context_creates_database(tmp_path: Path) -> None:
    context = ApplicationContext.create(Settings(data_dir=tmp_path))
    try:
        assert context.store.healthcheck()
        assert (tmp_path / "database" / "fundpilot.sqlite3").exists()
    finally:
        context.close()
