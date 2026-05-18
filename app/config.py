from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    apify_token: str
    apify_actor_id: str = "nH2AHrwxeTRJoN5hX"
    apify_poll_interval: int = 5
    apify_run_timeout: int = 600

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")

    @field_validator("apify_token", mode="before")
    @classmethod
    def normalize_apify_token(cls, value: str) -> str:
        """Strip accidental `token=` prefix when copying from Apify console URLs."""
        token = str(value).strip()
        if token.lower().startswith("token="):
            token = token.split("=", 1)[1].strip()
        return token


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
