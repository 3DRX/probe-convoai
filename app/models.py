from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator

RtcUid = int


class StartAgentRequest(BaseModel):
    channel: str = Field(min_length=1)
    user_rtc_uid: RtcUid = Field(ge=1, le=4_294_967_295)
    agent_rtc_uid: RtcUid | None = Field(default=None, ge=1, le=4_294_967_295)
    avatar_rtc_uid: RtcUid | None = Field(default=None, ge=1, le=4_294_967_295)
    enable_avatar: bool = True
    name: str | None = Field(default=None, min_length=1)
    remote_rtc_uids: list[RtcUid] | None = None

    @model_validator(mode="after")
    def validate_distinct_worker_uids(self) -> StartAgentRequest:
        if not self.enable_avatar and self.avatar_rtc_uid is not None:
            raise ValueError("avatar_rtc_uid cannot be set when avatar is disabled")
        if self.agent_rtc_uid is not None and self.agent_rtc_uid == self.avatar_rtc_uid:
            raise ValueError("avatar_rtc_uid must be different from agent_rtc_uid")
        return self


class DebugSession(BaseModel):
    agent_id: str
    status: str | None = None
    create_ts: int | None = None
    app_id: str
    channel: str
    user_rtc_uid: RtcUid
    user_rtc_token: str
    agent_rtc_uid: RtcUid
    agent_rtc_token: str
    avatar_rtc_uid: RtcUid | None = None
    avatar_rtc_token: str | None = None
    upstream: dict[str, Any]


class CleanupResult(BaseModel):
    agent_id: str
    status: str | None = None
    upstream: dict[str, Any]


class AgentStatusResult(BaseModel):
    agent_id: str
    status: str | None = None
    upstream: dict[str, Any]


class SpeakResult(BaseModel):
    agent_id: str
    upstream: dict[str, Any]


class ThinkResult(BaseModel):
    agent_id: str
    upstream: dict[str, Any]
