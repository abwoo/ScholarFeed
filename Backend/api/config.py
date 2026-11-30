"""Settings from environment only. No real keys in code; see Infrastructure/.env.example."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# .env lives at the repo root's Infrastructure/ dir; resolve it from this
# file, not from the process working directory. The old relative path
# "../Infrastructure/.env" only worked when the process happened to start
# with CWD=Backend, and in the Docker image (WORKDIR /app = Backend, no
# Infrastructure/ dir) it silently resolved nowhere — so keys a deployer
# put in Infrastructure/.env never reached the app. A missing file is
# still ignored, exactly as before; only the lookup location is now
# deterministic.
_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://scholarfeed:scholarfeed@localhost:5432/scholarfeed"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    crossref_mailto: str = ""  # polite-pool contact, e.g. user@example.com; empty = anonymous pool
    # Same contact, read from SCHOLARFEED_CONTACT_EMAIL (the env name the
    # 2026-11-30 wiring pass standardised on). When both are set this one
    # wins; when neither is set enrichment runs with an empty mailto —
    # never an invented address.
    scholarfeed_contact_email: str = ""
    europepmc_email: str = ""
    apns_enabled: bool = False
    digest_time: str = "08:30"
    digest_timezone: str = "Asia/Shanghai"

    model_config = {"env_file": _REPO_ROOT / "Infrastructure" / ".env", "extra": "ignore"}


settings = Settings()


# ---------------------------------------------------------------------------
# AIConfig (2026-11-30, A group): generic OpenAI-compatible AI interface.
#
# No vendor is hardcoded: base_url / api_key / model are all configurable,
# so any OpenAI-compatible endpoint works (OpenAI, a self-hosted gateway,
# or any compatible provider). The default base_url is only the public
# OpenAI API address as an example — it is not a commitment to that
# provider, and no real key is ever written here.
#
# Environment variables (all under the SCHOLARFEED_AI_ prefix):
#   SCHOLARFEED_AI_BASE_URL   e.g. https://api.openai.com/v1
#   SCHOLARFEED_AI_API_KEY    secret; empty = AI not configured
#   SCHOLARFEED_AI_MODEL      e.g. the model name the endpoint serves
#   SCHOLARFEED_AI_TEMPERATURE (default 0.2)
#   SCHOLARFEED_AI_MAX_TOKENS (default 2000)
#
# There is intentionally NO default model and NO default key: a missing
# key (or model) means "AI not configured", reported explicitly as a 503
# by the /ai endpoints — never silently filled with an invented value.
# ---------------------------------------------------------------------------

class AIConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCHOLARFEED_AI_", extra="ignore")

    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = ""
    temperature: float = 0.2
    max_tokens: int = 2000

    @property
    def is_configured(self) -> bool:
        """True only when a key AND a model AND a base URL are all set."""
        return bool(self.api_key.strip() and self.model.strip()
                    and self.base_url.strip())

    @property
    def missing(self) -> list[str]:
        """Names of the unset pieces, for an explicit 'not configured' error."""
        out: list[str] = []
        if not self.base_url.strip():
            out.append("base_url")
        if not self.api_key.strip():
            out.append("api_key")
        if not self.model.strip():
            out.append("model")
        return out

    def require_configured(self) -> None:
        """Raise ValueError naming what is missing; callers map it to 503."""
        if not self.is_configured:
            raise ValueError(
                "AI 未配置：缺少 " + "、".join(self.missing)
                + "。请设置环境变量 SCHOLARFEED_AI_API_KEY"
                  "（及 SCHOLARFEED_AI_MODEL）后再试。"
            )


def get_ai_config() -> AIConfig:
    """Fresh AIConfig from the current environment (reads env on each call,
    so tests can monkeypatch env vars without reloading the module)."""
    return AIConfig()


ai_config = AIConfig()
