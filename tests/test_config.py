from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import ProviderConfigError, Settings


def test_settings_load_provider_config_file(tmp_path, monkeypatch) -> None:
    config_path = tmp_path / "convoai.toml"
    config_path.write_text(
        """
[asr]
language = "zh-CN"
vendor = "tencent"

[asr.params]
key = "${TENCENT_ASR_KEY}"
app_id = "${TENCENT_APP_ID}"
secret = "${TENCENT_ASR_SECRET}"
engine_model_type = "16k_zh"

[llm]
vendor = "bytedance"
url = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
api_key = "${LLM_API_KEY}"

[llm.params]
model = "test-model"

[tts]
vendor = "test-tts"

[tts.params]
api_key = "${TTS_API_KEY}"
voice = "test-voice"

[avatar]
vendor = "spatius"

[avatar.params]
spatius_api_key = "${SPATIUS_API_KEY}"
spatius_app_id = "${SPATIUS_APP_ID}"
spatius_avatar_id = "${SPATIUS_AVATAR_ID}"
agora_uid = ""
agora_token = ""
region = "cn-beijing"
sample_rate = 24000
session_expire_minutes = 30
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("TENCENT_ASR_KEY", "asr-key")
    monkeypatch.setenv("TENCENT_APP_ID", "tencent-app")
    monkeypatch.setenv("TENCENT_ASR_SECRET", "asr-secret")
    monkeypatch.setenv("LLM_API_KEY", "llm-key")
    monkeypatch.setenv("TTS_API_KEY", "tts-key")
    monkeypatch.setenv("SPATIUS_API_KEY", "spatius-key")
    monkeypatch.setenv("SPATIUS_APP_ID", "spatius-app")
    monkeypatch.setenv("SPATIUS_AVATAR_ID", "avatar-123")

    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=config_path,
    )

    assert settings.convoai_asr_config == {
        "language": "zh-CN",
        "vendor": "tencent",
        "params": {
            "key": "asr-key",
            "app_id": "tencent-app",
            "secret": "asr-secret",
            "engine_model_type": "16k_zh",
        },
    }
    assert settings.convoai_llm_config["api_key"] == "llm-key"
    assert settings.convoai_llm_config["params"]["model"] == "test-model"
    assert settings.convoai_tts_config["params"]["api_key"] == "tts-key"
    assert settings.spatius_avatar_params == {
        "spatius_api_key": "spatius-key",
        "spatius_app_id": "spatius-app",
        "spatius_avatar_id": "avatar-123",
        "agora_uid": "",
        "agora_token": "",
        "region": "cn-beijing",
        "sample_rate": 24000,
        "session_expire_minutes": 30,
    }


def test_provider_config_placeholders_resolve_from_dotenv_file(tmp_path) -> None:
    config_path = tmp_path / "convoai.toml"
    env_path = tmp_path / ".env"
    config_path.write_text(
        """
[llm]
vendor = "bytedance"
url = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
api_key = "${LLM_API_KEY}"

[tts]
vendor = "test-tts"

[tts.params]
api_key = "${TTS_API_KEY}"

[avatar]
vendor = "spatius"

[avatar.params]
spatius_api_key = "${SPATIUS_API_KEY}"
spatius_app_id = "${SPATIUS_APP_ID}"
spatius_avatar_id = "${SPATIUS_AVATAR_ID}"
""",
        encoding="utf-8",
    )
    env_path.write_text(
        "\n".join(
            [
                "LLM_API_KEY=dotenv-llm-key",
                "TTS_API_KEY=dotenv-tts-key",
                "SPATIUS_API_KEY=dotenv-spatius-key",
                "SPATIUS_APP_ID=dotenv-spatius-app",
                "SPATIUS_AVATAR_ID=dotenv-avatar",
            ]
        ),
        encoding="utf-8",
    )

    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=config_path,
        provider_env_file=env_path,
    )

    assert settings.convoai_llm_config["api_key"] == "dotenv-llm-key"
    assert settings.convoai_tts_config["params"]["api_key"] == "dotenv-tts-key"
    assert settings.spatius_avatar_params["spatius_api_key"] == "dotenv-spatius-key"


def test_example_provider_config_defaults_to_minimax_tts(monkeypatch) -> None:
    monkeypatch.setenv("TENCENT_ASR_KEY", "asr-key")
    monkeypatch.setenv("TENCENT_APP_ID", "tencent-app")
    monkeypatch.setenv("TENCENT_ASR_SECRET", "asr-secret")
    monkeypatch.setenv("LLM_API_KEY", "llm-key")
    monkeypatch.setenv("MINIMAX_TTS_KEY", "tts-key")
    monkeypatch.setenv("MINIMAX_TTS_GROUP_ID", "tts-group")
    monkeypatch.setenv("MINIMAX_TTS_VOICE_ID", "female-shaonv")
    monkeypatch.setenv("SPATIUS_API_KEY", "spatius-key")
    monkeypatch.setenv("SPATIUS_APP_ID", "spatius-app")
    monkeypatch.setenv("SPATIUS_AVATAR_ID", "avatar-123")

    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=Path("config/convoai.example.toml"),
    )

    assert settings.convoai_tts_config == {
        "vendor": "minimax",
        "params": {
            "key": "tts-key",
            "group_id": "tts-group",
            "model": "speech-01-turbo",
            "language_boost": "auto",
            "voice_setting": {
                "voice_id": "female-shaonv",
                "speed": 1.0,
                "vol": 1.0,
                "pitch": 0,
                "latex_read": False,
                "english_normalization": True,
            },
            "audio_setting": {"sample_rate": 16000},
        },
    }


def test_settings_parse_legacy_json_env_strings() -> None:
    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=None,
        convoai_llm_config_json='{"vendor":"llm"}',
        convoai_tts_config_json='{"vendor":"tts"}',
        spatius_avatar_params_json='{"avatar_id":"spatius-avatar"}',
    )

    assert settings.convoai_llm_config == {"vendor": "llm"}
    assert settings.convoai_tts_config == {"vendor": "tts"}
    assert settings.spatius_avatar_params == {"avatar_id": "spatius-avatar"}
    assert settings.convoai_asr_config == {"language": "zh-CN"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("convoai_llm_config_json", "{bad-json"),
        ("convoai_tts_config_json", "[1, 2, 3]"),
        ("spatius_avatar_params_json", "not-json"),
    ],
)
def test_settings_reject_invalid_json_objects(field: str, value: str) -> None:
    kwargs = {
        "agora_app_id": "app",
        "agora_app_certificate": "certificate",
        "convoai_config_file": None,
        "convoai_llm_config_json": {"vendor": "llm"},
        "convoai_tts_config_json": {"vendor": "tts"},
        "spatius_avatar_params_json": {"avatar_id": "spatius-avatar"},
    }
    kwargs[field] = value

    with pytest.raises(ValidationError):
        Settings(_env_file=None, **kwargs)


def test_settings_require_agora_credentials() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            convoai_config_file=None,
            convoai_llm_config_json={"vendor": "llm"},
            convoai_tts_config_json={"vendor": "tts"},
            spatius_avatar_params_json={"avatar_id": "spatius-avatar"},
        )


def test_missing_required_provider_config_fails_at_validation() -> None:
    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=None,
    )

    with pytest.raises(ProviderConfigError):
        settings.validate_provider_configs()


def test_provider_config_validation_can_skip_avatar() -> None:
    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=None,
        convoai_llm_config_json={
            "vendor": "bytedance",
            "url": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
        },
        convoai_tts_config_json={
            "vendor": "minimax",
            "params": {"key": "tts-key", "group_id": "tts-group", "model": "speech-01-turbo"},
        },
    )

    settings.validate_provider_configs(include_avatar=False)


@pytest.mark.parametrize(
    ("llm_config", "message"),
    [
        ({"vendor": "replace-me", "url": "https://example.test/chat/completions"}, "vendor"),
        ({"vendor": "bytedance"}, "top-level url"),
        (
            {
                "vendor": "bytedance",
                "params": {
                    "url": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
                    "api_key": "llm-key",
                },
            },
            "Move provider connection fields",
        ),
    ],
)
def test_provider_config_validation_rejects_invalid_llm_shape(
    llm_config: dict[str, object], message: str
) -> None:
    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=None,
        convoai_llm_config_json=llm_config,
        convoai_tts_config_json={
            "vendor": "minimax",
            "params": {"key": "tts-key", "group_id": "tts-group", "model": "speech-01-turbo"},
        },
    )

    with pytest.raises(ProviderConfigError, match=message):
        settings.validate_provider_configs(include_avatar=False)


def test_provider_config_validation_requires_minimax_group_id() -> None:
    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=None,
        convoai_llm_config_json={
            "vendor": "bytedance",
            "url": "https://ark.cn-beijing.volces.com/api/v3/chat/completions",
        },
        convoai_tts_config_json={
            "vendor": "minimax",
            "params": {"key": "tts-key", "model": "speech-01-turbo"},
        },
    )

    with pytest.raises(ProviderConfigError, match="group_id"):
        settings.validate_provider_configs(include_avatar=False)


def test_unresolved_config_env_placeholder_fails(tmp_path) -> None:
    config_path = tmp_path / "convoai.toml"
    config_path.write_text(
        """
[llm]
vendor = "bytedance"

[llm.params]
api_key = "${MISSING_LLM_API_KEY}"
""",
        encoding="utf-8",
    )

    settings = Settings(
        _env_file=None,
        agora_app_id="app",
        agora_app_certificate="certificate",
        convoai_config_file=config_path,
        convoai_tts_config_json={"vendor": "tts"},
        spatius_avatar_params_json={"avatar_id": "spatius-avatar"},
    )

    with pytest.raises(ProviderConfigError):
        settings.validate_provider_configs()
