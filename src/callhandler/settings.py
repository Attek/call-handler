from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    public_base_url: str
    telnyx_api_key: str
    webhook_timeout_s: float = 5.0
    log_retention_days: int = 30


def get_settings() -> Settings:
    return Settings()
