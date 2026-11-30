"""Settings from environment only. No real keys in code; see Infrastructure/.env.example."""
from pydantic_settings import BaseSettings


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

    model_config = {"env_file": "../Infrastructure/.env", "extra": "ignore"}


settings = Settings()
