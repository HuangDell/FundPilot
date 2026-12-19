from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from fundpilot import __version__
from fundpilot.core.config import Settings
from fundpilot.core.models import DataProvenance
from fundpilot.core.paths import ensure_data_directories, resolve_data_path
from fundpilot.core.time import require_aware


def test_version_is_available() -> None:
    assert __version__ == "0.0.1"


def test_default_settings() -> None:
    settings = Settings()
    assert settings.timezone == "Asia/Shanghai"
    assert settings.data_dir == Path("data")


def test_ensure_data_directories(tmp_path: Path) -> None:
    ensure_data_directories(tmp_path)
    assert (tmp_path / "raw").is_dir()
    assert (tmp_path / "database").is_dir()
    assert (tmp_path / "logs").is_dir()


def test_settings_validate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FUNDPILOT_TIMEZONE", "UTC")
    monkeypatch.setenv("FUNDPILOT_LOG_LEVEL", "debug")
    settings = Settings()
    assert settings.timezone == "UTC"
    assert settings.log_level == "DEBUG"


def test_settings_reject_invalid_timezone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FUNDPILOT_TIMEZONE", "Not/AZone")
    with pytest.raises(ValidationError):
        Settings()


def test_paths_reject_escape(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        resolve_data_path(tmp_path, "..", "secret")


def test_provenance_requires_source_and_aware_time() -> None:
    model = DataProvenance(
        fetched_at=datetime.now(UTC), source="test", version="1", quality_status="ok"
    )
    assert model.source == "test"
    with pytest.raises(ValueError):
        require_aware(datetime.now())
