from __future__ import annotations

from app.config import Settings
from app.token_service import TokenService


def test_token_service_generates_access_token2() -> None:
    settings = Settings(
        _env_file=None,
        agora_app_id="0" * 32,
        agora_app_certificate="1" * 32,
        convoai_config_file=None,
        convoai_llm_config_json={"vendor": "llm"},
        convoai_tts_config_json={"vendor": "tts"},
        spatius_avatar_params_json={"spatius_avatar_id": "avatar"},
    )

    token = TokenService(settings).build_rtc_token(channel="room-a", uid=12345)

    assert token.startswith("007")
