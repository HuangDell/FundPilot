from pathlib import Path

from fundpilot import __version__
from fundpilot.core.config import Settings
from fundpilot.core.paths import ensure_data_directories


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
