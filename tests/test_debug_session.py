from __future__ import annotations

from typing import Any

import pytest

from app.convoai import ConvoAIUpstreamError
from app.debug_session import DebugSessionService, SessionStore
from app.models import StartAgentRequest
from app.payload import MAX_GENERATED_RTC_UID, generate_uid


class FakeTokenService:
    expires_in = 3600

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def build_rtc_token(self, channel: str, uid: int) -> str:
        self.calls.append((channel, uid))
        return f"token:{channel}:{uid}"


class FakeConvoAIClient:
    def __init__(self) -> None:
        self.start_calls: list[tuple[str, dict[str, Any]]] = []
        self.leave_calls: list[tuple[str, str]] = []
        self.query_calls: list[tuple[str, str]] = []
        self.speak_calls: list[tuple[str, str, str, str, bool]] = []
        self.think_calls: list[tuple[str, str, str]] = []
        self.leave_error: ConvoAIUpstreamError | None = None

    async def start_agent(self, token: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.start_calls.append((token, payload))
        return {"agent_id": "agent-1", "status": "started", "create_ts": 123}

    async def leave_agent(self, token: str, agent_id: str) -> dict[str, Any]:
        self.leave_calls.append((token, agent_id))
        if self.leave_error:
            raise self.leave_error
        return {"status": "stopped"}

    async def query_agent(self, token: str, agent_id: str) -> dict[str, Any]:
        self.query_calls.append((token, agent_id))
        return {"status": "RUNNING"}

    async def speak_agent(
        self,
        *,
        token: str,
        agent_id: str,
        text: str,
        priority: str = "INTERRUPT",
        interrupt: bool = True,
    ) -> dict[str, Any]:
        self.speak_calls.append((token, agent_id, text, priority, interrupt))
        return {"message": "speak queued"}

    async def think_agent(self, *, token: str, agent_id: str, text: str) -> dict[str, Any]:
        self.think_calls.append((token, agent_id, text))
        return {"message": "think queued"}


@pytest.mark.asyncio
async def test_debug_session_start_generates_frontend_and_worker_tokens(settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )

    session = await service.start(
        StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            avatar_rtc_uid=77777,
        )
    )

    assert session.app_id == "test-app-id"
    assert session.channel == "room-a"
    assert session.user_rtc_uid == 12345
    assert session.user_rtc_token == "token:room-a:12345"
    assert session.agent_id == "agent-1"
    assert session.agent_rtc_uid == 67890
    assert session.agent_rtc_token == "token:room-a:67890"
    assert session.avatar_rtc_uid == 77777
    assert session.avatar_rtc_token == "token:room-a:77777"
    assert token_service.calls == [
        ("room-a", 12345),
        ("room-a", 67890),
        ("room-a", 77777),
    ]

    token, payload = convoai_client.start_calls[0]
    assert token == "token:room-a:67890"
    assert payload["properties"]["token"] == "token:room-a:67890"
    assert payload["properties"]["parameters"] == {
        "enable_dump": True,
        "dump_params": {"enable_tts": True},
    }
    assert payload["properties"]["avatar"]["params"]["agora_uid"] == "77777"
    assert payload["properties"]["avatar"]["params"]["agora_token"] == "token:room-a:77777"


@pytest.mark.asyncio
async def test_debug_session_start_can_disable_avatar(settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )

    session = await service.start(
        StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            enable_avatar=False,
        )
    )

    assert session.avatar_rtc_uid is None
    assert session.avatar_rtc_token is None
    assert token_service.calls == [
        ("room-a", 12345),
        ("room-a", 67890),
    ]
    _token, payload = convoai_client.start_calls[0]
    assert "avatar" not in payload["properties"]


@pytest.mark.asyncio
async def test_debug_session_cleanup_uses_agent_token(settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )
    session = await service.start(
        StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            avatar_rtc_uid=77777,
        )
    )

    result = await service.cleanup(session)

    assert result.agent_id == "agent-1"
    assert result.status == "stopped"
    assert convoai_client.leave_calls == [("token:room-a:67890", "agent-1")]


@pytest.mark.asyncio
async def test_debug_session_cleanup_tolerates_task_not_found(settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    convoai_client.leave_error = ConvoAIUpstreamError(
        status_code=404,
        detail={"reason": "TaskNotFound"},
    )
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )
    session = await service.start(
        StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            avatar_rtc_uid=77777,
        )
    )

    result = await service.cleanup(session)

    assert result.agent_id == "agent-1"
    assert result.status == "NOT_FOUND"
    assert result.upstream == {"reason": "TaskNotFound"}


@pytest.mark.asyncio
async def test_debug_session_status_uses_agent_token(settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )
    session = await service.start(
        StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            avatar_rtc_uid=77777,
        )
    )

    result = await service.status(session)

    assert result.agent_id == "agent-1"
    assert result.status == "RUNNING"
    assert convoai_client.query_calls == [("token:room-a:67890", "agent-1")]


@pytest.mark.asyncio
async def test_debug_session_speak_uses_agent_token(settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )
    session = await service.start(
        StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            avatar_rtc_uid=77777,
        )
    )

    result = await service.speak(session, text="read this")

    assert result.upstream == {"message": "speak queued"}
    assert convoai_client.speak_calls == [
        ("token:room-a:67890", "agent-1", "read this", "INTERRUPT", True)
    ]


@pytest.mark.asyncio
async def test_debug_session_think_uses_agent_token(settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )
    session = await service.start(
        StartAgentRequest(
            channel="room-a",
            user_rtc_uid=12345,
            agent_rtc_uid=67890,
            avatar_rtc_uid=77777,
        )
    )

    result = await service.think(session, text="answer this")

    assert result.upstream == {"message": "think queued"}
    assert convoai_client.think_calls == [("token:room-a:67890", "agent-1", "answer this")]


def test_session_store_roundtrip(tmp_path, settings) -> None:
    token_service = FakeTokenService()
    convoai_client = FakeConvoAIClient()
    service = DebugSessionService(
        settings=settings,
        token_service=token_service,
        convoai_client=convoai_client,
    )

    async def start_session():
        return await service.start(
            StartAgentRequest(
                channel="room-a",
                user_rtc_uid=12345,
                agent_rtc_uid=67890,
                avatar_rtc_uid=77777,
            )
        )

    debug_session = __import__("asyncio").run(start_session())
    store = SessionStore(base_dir=tmp_path / "sessions")

    path = store.save(debug_session)
    loaded = store.load(path=path)
    store.delete(path=path)

    assert loaded == debug_session
    assert not path.exists()


def test_generated_debug_uids_stay_in_safe_signed_range() -> None:
    for _ in range(100):
        uid = generate_uid()
        assert 1 <= uid <= MAX_GENERATED_RTC_UID
