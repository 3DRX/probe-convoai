from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.convoai import ConvoAIClient, ConvoAIUpstreamError
from app.models import (
    AgentStatusResult,
    CleanupResult,
    DebugSession,
    SpeakResult,
    StartAgentRequest,
    ThinkResult,
)
from app.payload import (
    build_start_agent_payload,
    extract_optional_int,
    extract_optional_string,
    extract_upstream_value,
    generate_uid,
)
from app.token_service import TokenService


class DebugSessionService:
    def __init__(
        self,
        *,
        settings: Settings,
        token_service: TokenService,
        convoai_client: ConvoAIClient,
    ) -> None:
        self._settings = settings
        self._token_service = token_service
        self._convoai_client = convoai_client

    async def start(self, request: StartAgentRequest) -> DebugSession:
        agent_uid = request.agent_rtc_uid or generate_uid()
        avatar_uid = (
            request.avatar_rtc_uid or generate_uid(exclude={agent_uid})
            if request.enable_avatar
            else None
        )
        remote_uids = request.remote_rtc_uids or [request.user_rtc_uid]

        user_token = self._token_service.build_rtc_token(
            channel=request.channel,
            uid=request.user_rtc_uid,
        )
        agent_token = self._token_service.build_rtc_token(channel=request.channel, uid=agent_uid)
        avatar_token = (
            self._token_service.build_rtc_token(channel=request.channel, uid=avatar_uid)
            if avatar_uid is not None
            else None
        )

        payload = build_start_agent_payload(
            settings=self._settings,
            request=request,
            agent_uid=agent_uid,
            avatar_uid=avatar_uid,
            remote_uids=remote_uids,
            agent_token=agent_token,
            avatar_token=avatar_token,
        )
        upstream = await self._convoai_client.start_agent(token=agent_token, payload=payload)
        agent_id = extract_upstream_value(upstream, "agent_id") or extract_upstream_value(
            upstream,
            "agentId",
        )
        if not agent_id:
            raise RuntimeError("ConvoAI start response did not include an agent_id")

        return DebugSession(
            agent_id=str(agent_id),
            status=extract_optional_string(upstream, "status"),
            create_ts=extract_optional_int(upstream, "create_ts"),
            app_id=self._settings.agora_app_id,
            channel=request.channel,
            user_rtc_uid=request.user_rtc_uid,
            user_rtc_token=user_token,
            agent_rtc_uid=agent_uid,
            agent_rtc_token=agent_token,
            avatar_rtc_uid=avatar_uid,
            avatar_rtc_token=avatar_token,
            upstream=upstream,
        )

    async def cleanup(self, session: DebugSession) -> CleanupResult:
        try:
            upstream = await self._convoai_client.leave_agent(
                token=session.agent_rtc_token,
                agent_id=session.agent_id,
            )
        except ConvoAIUpstreamError as exc:
            if exc.status_code == 404 and exc.detail.get("reason") == "TaskNotFound":
                return CleanupResult(
                    agent_id=session.agent_id,
                    status="NOT_FOUND",
                    upstream=exc.detail,
                )
            raise

        return CleanupResult(
            agent_id=session.agent_id,
            status=extract_optional_string(upstream, "status"),
            upstream=upstream,
        )

    async def status(self, session: DebugSession) -> AgentStatusResult:
        upstream = await self._convoai_client.query_agent(
            token=session.agent_rtc_token,
            agent_id=session.agent_id,
        )
        return AgentStatusResult(
            agent_id=session.agent_id,
            status=extract_optional_string(upstream, "status"),
            upstream=upstream,
        )

    async def speak(
        self,
        session: DebugSession,
        *,
        text: str,
        priority: str = "INTERRUPT",
        interrupt: bool = True,
    ) -> SpeakResult:
        upstream = await self._convoai_client.speak_agent(
            token=session.agent_rtc_token,
            agent_id=session.agent_id,
            text=text,
            priority=priority,
            interrupt=interrupt,
        )
        return SpeakResult(agent_id=session.agent_id, upstream=upstream)

    async def think(
        self,
        session: DebugSession,
        *,
        text: str,
    ) -> ThinkResult:
        upstream = await self._convoai_client.think_agent(
            token=session.agent_rtc_token,
            agent_id=session.agent_id,
            text=text,
        )
        return ThinkResult(agent_id=session.agent_id, upstream=upstream)


class SessionStore:
    def __init__(self, base_dir: Path = Path(".probe-convoai/sessions")) -> None:
        self._base_dir = base_dir

    def path_for_agent(self, agent_id: str) -> Path:
        return self._base_dir / f"{agent_id}.json"

    def save(self, session: DebugSession) -> Path:
        self._base_dir.mkdir(parents=True, exist_ok=True)
        path = self.path_for_agent(session.agent_id)
        path.write_text(session.model_dump_json(indent=2), encoding="utf-8")
        return path

    def load(self, *, agent_id: str | None = None, path: Path | None = None) -> DebugSession:
        session_path = path or self._path_for_required_agent_id(agent_id)
        return DebugSession.model_validate_json(session_path.read_text(encoding="utf-8"))

    def delete(self, *, agent_id: str | None = None, path: Path | None = None) -> None:
        session_path = path or self._path_for_required_agent_id(agent_id)
        session_path.unlink(missing_ok=True)

    def _path_for_required_agent_id(self, agent_id: str | None) -> Path:
        if not agent_id:
            raise ValueError("agent_id is required when session_file is not provided")
        return self.path_for_agent(agent_id)
