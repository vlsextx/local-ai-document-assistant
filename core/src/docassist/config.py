"""Settings of the core, from `DOCASSIST_*` environment variables and `.env` (ADR-0009)."""

from pydantic import AnyHttpUrl, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DOCASSIST_",
        env_file=".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,  # a key pasted into the wrong variable stays out of errors
    )

    llama_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:9931")
    llama_api_key: SecretStr | None = None  # masked in repr, dumps and logs
