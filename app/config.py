"""Application settings, loaded from .env via pydantic-settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed settings for DéjàVu. Values come from the .env file / environment."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    hindsight_base_url: str = ""
    hindsight_api_key: str = ""
    hindsight_bank_id: str = "acme-pay-incidents"

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"

    demo_mode: bool = False


settings = Settings()
