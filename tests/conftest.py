from __future__ import annotations

import pytest

from app.config import Settings


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        agora_app_id="test-app-id",
        agora_app_certificate="test-app-certificate",
        convoai_base_url="https://api.example.test/cn/api/conversational-ai-agent/v2",
        convoai_token_ttl_seconds=3600,
        convoai_idle_timeout_seconds=120,
        convoai_config_file=None,
        convoai_http_log_file=tmp_path / "convoai-api.log",
        convoai_asr_config_json={"language": "zh-CN"},
        convoai_llm_config_json={"vendor": "test-llm", "params": {"model": "test-model"}},
        convoai_tts_config_json={"vendor": "test-tts", "params": {"voice": "test-voice"}},
        spatius_avatar_params_json={
            "spatius_api_key": "spatius-key",
            "spatius_app_id": "spatius-app",
            "spatius_avatar_id": "avatar-123",
            "region": "cn-beijing",
            "sample_rate": 24000,
            "session_expire_minutes": 30,
        },
    )
