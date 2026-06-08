from __future__ import annotations

from app.agora_token2 import build_rtc_token_v2
from app.config import Settings


class TokenService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def expires_in(self) -> int:
        return self._settings.convoai_token_ttl_seconds

    def build_rtc_token(self, channel: str, uid: int) -> str:
        return build_rtc_token_v2(
            app_id=self._settings.agora_app_id,
            app_certificate=self._settings.agora_app_certificate,
            channel=channel,
            uid=uid,
            expire_seconds=self._settings.convoai_token_ttl_seconds,
        )
