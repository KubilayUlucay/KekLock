"""Configuration, loaded from environment / .env."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_prefix="KEKLOCK_",
        extra="ignore",
    )

    account_id: int = 176980248
    deadlock_api_key: str | None = None
    statlocker_api_key: str | None = None

    data_dir: Path = ROOT / "data"

    @property
    def raw_dir(self) -> Path:
        """Immutable API responses, cached forever. Matches never change."""
        return self.data_dir / "raw"

    @property
    def parquet_dir(self) -> Path:
        """Derived tabular data."""
        return self.data_dir / "parquet"

    def ensure_dirs(self) -> None:
        for d in (self.raw_dir, self.parquet_dir):
            d.mkdir(parents=True, exist_ok=True)


settings = Settings()
