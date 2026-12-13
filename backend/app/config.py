from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # agy CLI + Gemini 4 Neon configuration (no Anthropic API key needed on this branch!)
    agy_bin: str = "agy"
    agy_fast_model: str = "gemini-4-neon-low"
    agy_auto_model: str = "gemini-4-neon-medium"
    agy_deep_model: str = "gemini-4-neon-high"
    agy_timeout_seconds: int = 120

    # Optional external services (only used if + Mobalytics mode is toggled)
    redis_url: str = ""
    tavily_api_key: str = ""
    firecrawl_api_key: str = ""
    jina_api_key: str = ""

    cache_ttl_seconds: int = 43200  # 12 hours
    max_page_chars: int = 12000

    cors_origins: str = "http://localhost:3000,http://localhost:3001"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
