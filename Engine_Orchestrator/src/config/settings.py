from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_file_encoding="utf-8")

    google_api_key: str = ""
    # Model choice is a setting, not hardcoded -- Gemini model
    # availability changes, and a deprecated model string is a common
    # and confusing failure mode.
    model_id: str = "gemini-3.5-flash"
    opik_api_key: str = ""
    opik_project_name: str = "engine-design-agent"


settings = Settings()
