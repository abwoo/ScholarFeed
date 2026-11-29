"""Settings from environment only. No real keys in code; see Infrastructure/.env.example."""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://scholarfeed:scholarfeed@localhost:5432/scholarfeed"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    crossref_mailto: str = ""  # polite-pool contact, e.g. user@example.com; empty = anonymous pool
    europepmc_email: str = ""
    apns_enabled: bool = False
    digest_time: str = "08:30"
    digest_timezone: str = "Asia/Shanghai"

    model_config = {"env_file": "../Infrastructure/.env", "extra": "ignore"}


settings = Settings()
