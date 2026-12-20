"""Settings of the core, from `DOCASSIST_*` environment variables and `.env` (ADR-0009)."""

from ipaddress import ip_address
from typing import Annotated

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator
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
    llama_model: Annotated[str, Field(min_length=1)] = "Qwen3.5-9B-DeepSeek-V4-Flash-MTP"
    llama_timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 120

    @field_validator("llama_url")
    @classmethod
    def _loopback_only(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        # Document data must not leave the machine through the model client (QA-8, ADR-0010).
        if not _is_loopback(url.host or ""):
            raise ValueError("the model address must be a loopback address")
        return url


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host.strip("[]")).is_loopback
    except ValueError:  # a host name other than localhost
        return False
