from __future__ import annotations

import json

import httpx
import pytest

from app.convoai import ConvoAIClient, ConvoAIUpstreamError
from app.models import StartAgentRequest
from app.payload import build_start_agent_payload


@pytest.mark.asyncio
async def test_start_agent_posts_expected_url_and_authorization(settings) -> None:
    captured_requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(
            status_code=200,
            json={"data": {"agent_id": "agent-1", "status": "started", "create_ts": 123}},
        )

    client = ConvoAIClient(settings, transport=httpx.MockTransport(handler))
    payload = {
        "name": "agent",
        "properties": {
            "channel": "room-a",
            "avatar": {"enable": True, "vendor": "spatius", "params": {"avatar_id": "a"}},
        },
    }

    response = await client.start_agent(token="rtc-token", payload=payload)

    assert response["data"]["agent_id"] == "agent-1"
    assert len(captured_requests) == 1
    request = captured_requests[0]
    assert str(request.url) == (
        "https://api.example.test/cn/api/conversational-ai-agent/v2/"
        "projects/test-app-id/join"
    )
    assert request.headers["Authorization"] == 'agora token="rtc-token"'
    assert json.loads(request.content) == payload


@pytest.mark.asyncio
async def test_convoai_http_exchange_is_logged_with_secrets_masked(settings) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=200,
            json={
                "agent_id": "agent-1",
                "token": "response-token",
                "nested": {"secret": "response-secret"},
            },
        )

    client = ConvoAIClient(settings, transport=httpx.MockTransport(handler))
    payload = {
        "name": "agent",
        "properties": {
            "channel": "room-a",
            "token": "agent-token",
            "llm": {"params": {"api_key": "llm-key"}},
            "avatar": {"params": {"agora_token": "avatar-token"}},
        },
    }

    await client.start_agent(token="rtc-token", payload=payload)

    log_file = settings.convoai_http_log_file
    assert log_file is not None
    [line] = log_file.read_text(encoding="utf-8").splitlines()
    record = json.loads(line)

    assert record["request"]["method"] == "POST"
    assert record["request"]["url"].endswith("/projects/test-app-id/join")
    assert record["request"]["headers"]["Authorization"] == "***"
    assert record["request"]["body"]["properties"]["token"] == "***"
    assert record["request"]["body"]["properties"]["llm"]["params"]["api_key"] == "***"
    assert record["request"]["body"]["properties"]["avatar"]["params"]["agora_token"] == "***"
    assert record["response"]["status_code"] == 200
    assert record["response"]["body"]["agent_id"] == "agent-1"
    assert record["response"]["body"]["token"] == "***"
    assert record["response"]["body"]["nested"]["secret"] == "***"


@pytest.mark.asyncio
async def test_speak_agent_posts_expected_payload(settings) -> None:
    captured_requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(status_code=200, json={"message": "ok"})

    client = ConvoAIClient(settings, transport=httpx.MockTransport(handler))

    response = await client.speak_agent(token="agent-token", agent_id="agent-1", text="read this")

    assert response == {"message": "ok"}
    request = captured_requests[0]
    assert str(request.url) == (
        "https://api.example.test/cn/api/conversational-ai-agent/v2/"
        "projects/test-app-id/agents/agent-1/speak"
    )
    assert request.headers["Authorization"] == 'agora token="agent-token"'
    assert json.loads(request.content) == {
        "text": "read this",
        "priority": "INTERRUPT",
        "interrupt": True,
    }


@pytest.mark.asyncio
async def test_think_agent_posts_expected_payload(settings) -> None:
    captured_requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        return httpx.Response(status_code=200, json={"message": "ok"})

    client = ConvoAIClient(settings, transport=httpx.MockTransport(handler))

    response = await client.think_agent(token="agent-token", agent_id="agent-1", text="hello")

    assert response == {"message": "ok"}
    request = captured_requests[0]
    assert str(request.url) == (
        "https://api.example.test/cn/api/conversational-ai-agent/v2/"
        "projects/test-app-id/agents/agent-1/think"
    )
    assert request.headers["Authorization"] == 'agora token="agent-token"'
    assert json.loads(request.content) == {"text": "hello"}


def test_start_agent_payload_contains_spatius_avatar(settings) -> None:
    payload = build_start_agent_payload(
        settings=settings,
        request=StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            avatar_rtc_uid=77777,
            name="named-agent",
            remote_rtc_uids=[12345, 22222],
        ),
        agent_uid=67890,
        avatar_uid=77777,
        remote_uids=[12345, 22222],
        agent_token="agent-token",
        avatar_token="avatar-token",
    )

    properties = payload["properties"]
    assert payload["name"] == "named-agent"
    assert properties["token"] == "agent-token"
    assert properties["agent_rtc_uid"] == "67890"
    assert properties["remote_rtc_uids"] == ["12345", "22222"]
    assert properties["enable_string_uid"] is False
    assert properties["parameters"] == {
        "enable_dump": True,
        "dump_params": {"enable_tts": True},
    }
    assert properties["avatar"] == {
        "enable": True,
        "vendor": "spatius",
        "params": {
            "spatius_api_key": "spatius-key",
            "spatius_app_id": "spatius-app",
            "spatius_avatar_id": "avatar-123",
            "agora_uid": "77777",
            "agora_token": "avatar-token",
            "region": "cn-beijing",
            "sample_rate": 24000,
            "session_expire_minutes": 30,
        },
    }


def test_start_agent_payload_can_omit_avatar(settings) -> None:
    payload = build_start_agent_payload(
        settings=settings,
        request=StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            enable_avatar=False,
        ),
        agent_uid=67890,
        avatar_uid=None,
        remote_uids=[12345],
        agent_token="agent-token",
        avatar_token=None,
    )

    properties = payload["properties"]
    assert properties["token"] == "agent-token"
    assert properties["agent_rtc_uid"] == "67890"
    assert properties["remote_rtc_uids"] == ["12345"]
    assert properties["parameters"] == {
        "enable_dump": True,
        "dump_params": {"enable_tts": True},
    }
    assert "avatar" not in properties


def test_tencent_asr_config_is_passed_through_without_generated_voice_id(settings) -> None:
    settings.convoai_asr_config_json = {
        "language": "zh-CN",
        "vendor": "tencent",
        "params": {
            "key": "asr-key",
            "app_id": "tencent-app",
            "secret": "asr-secret",
            "engine_model_type": "16k_zh",
        },
    }

    payload = build_start_agent_payload(
        settings=settings,
        request=StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            name="named-agent",
        ),
        agent_uid=67890,
        avatar_uid=77777,
        remote_uids=[12345],
        agent_token="agent-token",
        avatar_token="avatar-token",
    )

    assert "voice_id" not in payload["properties"]["asr"]["params"]


@pytest.mark.asyncio
async def test_upstream_error_is_sanitized(settings) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code=401,
            json={
                "code": "unauthorized",
                "message": "bad token",
                "secret": "must-not-leak",
            },
        )

    client = ConvoAIClient(settings, transport=httpx.MockTransport(handler))

    with pytest.raises(ConvoAIUpstreamError) as exc_info:
        await client.start_agent(token="bad-token", payload={})

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == {"code": "unauthorized", "message": "bad token"}
