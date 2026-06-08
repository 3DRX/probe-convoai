from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Mapping
from functools import cached_property
from pathlib import Path
from typing import Annotated, Any

from dotenv import dotenv_values
from pydantic import BeforeValidator, Field, HttpUrl, PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"expected a JSON object string: {exc.msg}") from exc

    if not isinstance(value, Mapping):
        raise ValueError("expected a JSON object")

    return dict(value)


def parse_optional_path(value: Any) -> Any:
    if isinstance(value, str) and value.strip().lower() in {"", "none", "null", "off", "false"}:
        return None
    return value


JsonObject = Annotated[dict[str, Any], BeforeValidator(parse_json_object)]
OptionalPath = Annotated[Path | None, BeforeValidator(parse_optional_path)]

ENV_PLACEHOLDER_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
SUPPORTED_LLM_VENDORS = {"aliyun", "bytedance", "deepseek", "tencent", "custom"}


class ProviderConfigError(ValueError):
    pass


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    agora_app_id: str = Field(min_length=1)
    agora_app_certificate: str = Field(min_length=1)

    convoai_base_url: HttpUrl = Field(
        default="https://api.agora.io/cn/api/conversational-ai-agent/v2"
    )
    convoai_token_ttl_seconds: PositiveInt = 3600
    convoai_idle_timeout_seconds: PositiveInt = 120
    convoai_config_file: Path | None = Path("config/convoai.toml")
    convoai_http_log_file: OptionalPath = Path(".probe-convoai/convoai-api.log")
    provider_env_file: Path | None = Path(".env")

    convoai_asr_config_json: JsonObject | None = Field(
        default=None,
        validation_alias="CONVOAI_ASR_CONFIG_JSON",
    )
    convoai_llm_config_json: JsonObject | None = Field(
        default=None,
        validation_alias="CONVOAI_LLM_CONFIG_JSON",
    )
    convoai_tts_config_json: JsonObject | None = Field(
        default=None,
        validation_alias="CONVOAI_TTS_CONFIG_JSON",
    )
    spatius_avatar_params_json: JsonObject | None = Field(
        default=None,
        validation_alias="SPATIUS_AVATAR_PARAMS_JSON",
    )

    log_level: str = "info"

    @property
    def normalized_convoai_base_url(self) -> str:
        return str(self.convoai_base_url).rstrip("/")

    @cached_property
    def provider_file_config(self) -> dict[str, Any]:
        if self.convoai_config_file is None:
            return {}

        if not self.convoai_config_file.exists():
            return {}

        with self.convoai_config_file.open("rb") as config_file:
            config = tomllib.load(config_file)

        return _interpolate_env_placeholders(config, env=self.placeholder_env)

    @cached_property
    def placeholder_env(self) -> dict[str, str]:
        values: dict[str, str] = {}
        if self.provider_env_file is not None and self.provider_env_file.exists():
            dotenv_values_map = dotenv_values(self.provider_env_file)
            values.update(
                {
                    key: value
                    for key, value in dotenv_values_map.items()
                    if value is not None
                }
            )
        values.update(os.environ)
        return values

    @property
    def convoai_asr_config(self) -> dict[str, Any]:
        return self._section_config(
            section="asr",
            json_override=self.convoai_asr_config_json,
            required=False,
            default={"language": "zh-CN"},
        )

    @property
    def convoai_llm_config(self) -> dict[str, Any]:
        return self._section_config(
            section="llm",
            json_override=self.convoai_llm_config_json,
            required=True,
        )

    @property
    def convoai_tts_config(self) -> dict[str, Any]:
        return self._section_config(
            section="tts",
            json_override=self.convoai_tts_config_json,
            required=True,
        )

    @property
    def spatius_avatar_params(self) -> dict[str, Any]:
        if self.spatius_avatar_params_json is not None:
            return self.spatius_avatar_params_json

        avatar_config = self._section_config(
            section="avatar",
            json_override=None,
            required=True,
        )
        vendor = avatar_config.get("vendor", "spatius")
        if vendor != "spatius":
            raise ProviderConfigError('Avatar vendor must be "spatius"')

        params = avatar_config.get("params")
        if not isinstance(params, Mapping):
            raise ProviderConfigError("Avatar config must define [avatar.params]")

        return dict(params)

    def validate_provider_configs(self, *, include_avatar: bool = True) -> None:
        _ = self.convoai_asr_config
        _validate_llm_config(self.convoai_llm_config)
        _validate_tts_config(self.convoai_tts_config)
        if include_avatar:
            _ = self.spatius_avatar_params

    def _section_config(
        self,
        *,
        section: str,
        json_override: dict[str, Any] | None,
        required: bool,
        default: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if json_override is not None:
            return json_override

        file_section = self.provider_file_config.get(section)
        if file_section is None:
            if required:
                raise ProviderConfigError(
                    f"Missing [{section}] in {self.convoai_config_file} or "
                    f"CONVOAI_{section.upper()}_CONFIG_JSON override"
                )
            return dict(default or {})

        if not isinstance(file_section, Mapping):
            raise ProviderConfigError(f"[{section}] config must be a TOML table")

        return dict(file_section)


def _interpolate_env_placeholders(value: Any, *, env: Mapping[str, str]) -> Any:
    if isinstance(value, str):
        return _interpolate_string(value, env=env)

    if isinstance(value, list):
        return [_interpolate_env_placeholders(item, env=env) for item in value]

    if isinstance(value, Mapping):
        return {
            key: _interpolate_env_placeholders(item, env=env)
            for key, item in value.items()
        }

    return value


def _interpolate_string(value: str, *, env: Mapping[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        env_name = match.group(1)
        env_value = env.get(env_name)
        if env_value is None:
            raise ProviderConfigError(
                f"Environment variable {env_name} is required by {value!r}"
            )
        return env_value

    return ENV_PLACEHOLDER_PATTERN.sub(replace, value)


def _validate_llm_config(config: Mapping[str, Any]) -> None:
    vendor = config.get("vendor")
    if vendor is not None and vendor not in SUPPORTED_LLM_VENDORS:
        allowed = ", ".join(sorted(SUPPORTED_LLM_VENDORS))
        raise ProviderConfigError(f"LLM vendor must be one of: {allowed}")

    params = config.get("params")
    if isinstance(params, Mapping):
        misplaced_keys = sorted({"api_key", "url"} & set(params.keys()))
        if misplaced_keys:
            joined = ", ".join(misplaced_keys)
            raise ProviderConfigError(
                f"LLM config has misplaced key(s) under [llm.params]: {joined}. "
                "Move provider connection fields such as url and api_key to [llm]."
            )

    if not config.get("url"):
        raise ProviderConfigError("LLM config must define top-level url")


def _validate_tts_config(config: Mapping[str, Any]) -> None:
    vendor = config.get("vendor")
    params = config.get("params")
    if not isinstance(params, Mapping):
        raise ProviderConfigError("TTS config must define [tts.params]")

    if vendor == "minimax":
        missing = [
            key
            for key in ("key", "group_id", "model")
            if not str(params.get(key, "")).strip()
        ]
        if missing:
            joined = ", ".join(missing)
            raise ProviderConfigError(f"MiniMax TTS config is missing required field(s): {joined}")
