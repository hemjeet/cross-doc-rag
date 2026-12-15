from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


KNOWN_PRODUCTS: tuple[str, ...] = (
    "PayFast",
    "SwiftPay",
    "NovaGate",
    "QuickLink",
    "VaultPay",
    "OmniSettle",
)

KNOWN_SUITES: tuple[str, ...] = (
    "Merchant Checkout Suite",
    "Liquidity Management Suite",
)

DEFAULT_DOCS_DIR = Path(__file__).resolve().parent.parent / "data" / "sample_docs"


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: Optional[str] = None
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    postgres_uri: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("POSTGRES_URI", "DATABASE_URL"),
    )
    supabase_url: Optional[str] = None
    supabase_key: Optional[str] = None

    use_mock_db: bool = True
    use_mock_llm: bool = False

    docs_dir: Path = DEFAULT_DOCS_DIR

    @model_validator(mode="before")
    @classmethod
    def _auto_detect_live_db(cls, data: Any) -> Any:
        """Disable mock DB automatically when live DB credentials exist and USE_MOCK_DB is unset."""
        if not isinstance(data, dict):
            return data
        if "use_mock_db" not in data and "USE_MOCK_DB" not in data:
            has_pg = bool(data.get("postgres_uri") or data.get("POSTGRES_URI") or data.get("DATABASE_URL"))
            has_supa = bool(
                (data.get("supabase_url") or data.get("SUPABASE_URL"))
                and (data.get("supabase_key") or data.get("SUPABASE_KEY"))
            )
            if has_pg or has_supa:
                data = dict(data)
                data["use_mock_db"] = False
        return data


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
