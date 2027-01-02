from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """From the environment, or from `.env` (see .env.example)."""

    model_config = SettingsConfigDict(env_prefix="NOTESEARCH_", env_file=".env", extra="ignore")

    database_url: PostgresDsn
    pool_size: int = Field(default=10, ge=1)
