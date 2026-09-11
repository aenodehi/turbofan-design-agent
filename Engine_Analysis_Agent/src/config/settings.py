from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_file_encoding="utf-8")

    server_name: str = "Engine Analysis Agent"
    server_version: str = "0.1.0"


settings = Settings()
