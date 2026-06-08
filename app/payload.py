from __future__ import annotations

import secrets
import time
from copy import deepcopy
from typing import Any

from app.config import Settings
from app.models import StartAgentRequest

MAX_GENERATED_RTC_UID = 2_147_483_647


def build_start_agent_payload(
    *,
    settings: Settings,
    request: StartAgentRequest,
    agent_uid: int,
    avatar_uid: int | None,
    remote_uids: list[int],
    agent_token: str,
    avatar_token: str | None,
) -> dict[str, Any]:
    name = request.name or f"convoai-agent-{request.channel}-{agent_uid}-{int(time.time())}"
    payload: dict[str, Any] = {
        "name": name,
        "properties": {
            "channel": request.channel,
            "token": agent_token,
            "agent_rtc_uid": str(agent_uid),
            "remote_rtc_uids": [str(uid) for uid in remote_uids],
            "enable_string_uid": False,
            "idle_timeout": settings.convoai_idle_timeout_seconds,
            "asr": deepcopy(settings.convoai_asr_config),
            "llm": settings.convoai_llm_config,
            "tts": settings.convoai_tts_config,
            "parameters": {
                "enable_dump": True,
                "dump_params": {
                    "enable_tts": True,
                },
            },
        },
    }
    if request.enable_avatar:
        if avatar_uid is None or avatar_token is None:
            raise ValueError("avatar_uid and avatar_token are required when avatar is enabled")
        payload["properties"]["avatar"] = build_avatar_config(
            settings=settings,
            avatar_uid=avatar_uid,
            avatar_token=avatar_token,
        )
    return payload


def build_avatar_config(
    *,
    settings: Settings,
    avatar_uid: int,
    avatar_token: str,
) -> dict[str, Any]:
    params = deepcopy(settings.spatius_avatar_params)
    params.setdefault("region", "cn-beijing")
    params.setdefault("sample_rate", 24000)
    params.setdefault("session_expire_minutes", 30)
    params["agora_uid"] = str(avatar_uid)
    params["agora_token"] = avatar_token
    return {
        "enable": True,
        "vendor": "spatius",
        "params": params,
    }


def generate_uid(*, exclude: set[int] | None = None) -> int:
    excluded = exclude or set()
    while True:
        uid = secrets.randbelow(MAX_GENERATED_RTC_UID) + 1
        if uid not in excluded:
            return uid


def extract_upstream_value(upstream: dict[str, Any], key: str) -> Any:
    if key in upstream:
        return upstream[key]

    data = upstream.get("data")
    if isinstance(data, dict) and key in data:
        return data[key]

    return None


def extract_optional_string(upstream: dict[str, Any], key: str) -> str | None:
    value = extract_upstream_value(upstream, key)
    return str(value) if value is not None else None


def extract_optional_int(upstream: dict[str, Any], key: str) -> int | None:
    value = extract_upstream_value(upstream, key)
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
