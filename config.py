from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator

class Settings(BaseSettings):
    app_name: str = "VØRAX"
    app_version: str = "0.9.5"
    database_path: str = "./data/vorax.db"
    # Never commit real credentials. Configure these through the hosting provider's secret store.
    bale_bot_token: str = ""
    bale_webhook_secret: str = ""
    bale_webhook_url: str = ""
    admin_api_key: str = ""
    # Comma-separated trusted Bale user IDs for group settings.
    group_admin_ids: str = ""
    # Optional server-side key; never expose it to the browser or chat.
    fal_key: str = ""
    @field_validator("bale_bot_token", "bale_webhook_secret", "bale_webhook_url", "admin_api_key", "group_admin_ids", "fal_key", mode="before")
    @classmethod
    def strip_secret_values(cls, value):
        return value.strip() if isinstance(value, str) else value

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

settings = Settings()
