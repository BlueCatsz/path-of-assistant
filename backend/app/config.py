from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

CliProvider = Literal["agy", "gemini", "codex", "claude", "opencode"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Local CLI runtime provider (selected during setup: agy | gemini | codex | claude | opencode)
    cli_provider: CliProvider = "agy"
    cli_timeout_seconds: int = 120

    # Antigravity (agy) CLI configuration
    agy_bin: str = "agy"
    agy_fast_model: str = "gemini-4-neon-low"
    agy_auto_model: str = "gemini-4-neon-medium"
    agy_deep_model: str = "gemini-4-neon-high"
    agy_timeout_seconds: int = 120

    # Google Gemini CLI configuration
    gemini_bin: str = "gemini"
    gemini_fast_model: str = "gemini-2.5-flash"
    gemini_auto_model: str = "gemini-2.5-pro"
    gemini_deep_model: str = "gemini-2.5-pro"

    # OpenAI Codex CLI configuration (empty string = use Codex CLI default model)
    codex_bin: str = "codex"
    codex_fast_model: str = ""
    codex_auto_model: str = ""
    codex_deep_model: str = ""

    # Claude Code CLI configuration (use at your own risk / API auth recommended per Anthropic ToS)
    claude_bin: str = "claude"
    claude_fast_model: str = "haiku"
    claude_auto_model: str = "sonnet"
    claude_deep_model: str = "opus"

    # OpenCode CLI configuration (empty string = use OpenCode's default model; or set provider/model)
    opencode_bin: str = "opencode"
    opencode_fast_model: str = ""
    opencode_auto_model: str = ""
    opencode_deep_model: str = ""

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

    def active_cli_bin(self) -> str:
        return {
            "agy": self.agy_bin,
            "gemini": self.gemini_bin,
            "codex": self.codex_bin,
            "claude": self.claude_bin,
            "opencode": self.opencode_bin,
        }[self.cli_provider]

    def active_cli_models(self) -> dict[str, str]:
        if self.cli_provider == "gemini":
            return {
                "fast": self.gemini_fast_model,
                "auto": self.gemini_auto_model,
                "deep": self.gemini_deep_model,
            }
        if self.cli_provider == "codex":
            return {
                "fast": self.codex_fast_model,
                "auto": self.codex_auto_model,
                "deep": self.codex_deep_model,
            }
        if self.cli_provider == "claude":
            return {
                "fast": self.claude_fast_model,
                "auto": self.claude_auto_model,
                "deep": self.claude_deep_model,
            }
        if self.cli_provider == "opencode":
            return {
                "fast": self.opencode_fast_model,
                "auto": self.opencode_auto_model,
                "deep": self.opencode_deep_model,
            }
        return {
            "fast": self.agy_fast_model,
            "auto": self.agy_auto_model,
            "deep": self.agy_deep_model,
        }

    def active_cli_timeout(self) -> int:
        if self.cli_provider == "agy":
            return self.agy_timeout_seconds
        return self.cli_timeout_seconds


@lru_cache
def get_settings() -> Settings:
    return Settings()
