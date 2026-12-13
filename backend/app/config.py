from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    anthropic_api_key: str = ""
    claude_deep_model: str = "claude-sonnet-5-5"
    claude_fast_model: str = "claude-haiku-5-5"

    redis_url: str = ""
    tavily_api_key: str = ""
    firecrawl_api_key: str = ""
    jina_api_key: str = ""

    cache_ttl_seconds: int = 43200  # 12 hours
    max_page_chars: int = 14000
    max_agent_steps: int = 6

    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
