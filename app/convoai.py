from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings

SENSITIVE_KEY_PARTS = ("authorization", "certificate", "secret", "token", "api_key", "key")


class ConvoAIUpstreamError(Exception):
    def __init__(self, status_code: int, detail: dict[str, Any]) -> None:
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"ConvoAI upstream error {status_code}")


class ConvoAIClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    async def start_agent(self, token: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = (
            f"{self._settings.normalized_convoai_base_url}"
            f"/projects/{self._settings.agora_app_id}/join"
        )
        return await self._post_json(url=url, token=token, payload=payload)

    async def leave_agent(self, token: str, agent_id: str) -> dict[str, Any]:
        url = (
            f"{self._settings.normalized_convoai_base_url}"
            f"/projects/{self._settings.agora_app_id}/agents/{agent_id}/leave"
        )
        return await self._post_json(url=url, token=token, payload={})

    async def query_agent(self, token: str, agent_id: str) -> dict[str, Any]:
        url = (
            f"{self._settings.normalized_convoai_base_url}"
            f"/projects/{self._settings.agora_app_id}/agents/{agent_id}"
        )
        return await self._request_json(method="GET", url=url, token=token)

    async def speak_agent(
        self,
        *,
        token: str,
        agent_id: str,
        text: str,
        priority: str = "INTERRUPT",
        interrupt: bool = True,
    ) -> dict[str, Any]:
        url = (
            f"{self._settings.normalized_convoai_base_url}"
            f"/projects/{self._settings.agora_app_id}/agents/{agent_id}/speak"
        )
        return await self._post_json(
            url=url,
            token=token,
            payload={
                "text": text,
                "priority": priority,
                "interrupt": interrupt,
            },
        )

    async def think_agent(
        self,
        *,
        token: str,
        agent_id: str,
        text: str,
    ) -> dict[str, Any]:
        url = (
            f"{self._settings.normalized_convoai_base_url}"
            f"/projects/{self._settings.agora_app_id}/agents/{agent_id}/think"
        )
        return await self._post_json(
            url=url,
            token=token,
            payload={"text": text},
        )

    async def _post_json(self, url: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request_json(method="POST", url=url, token=token, payload=payload)

    async def _request_json(
        self,
        *,
        method: str,
        url: str,
        token: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = {"Authorization": f'agora token="{token}"'}
        started = time.perf_counter()
        response: httpx.Response | None = None
        async with httpx.AsyncClient(
            timeout=15.0,
            transport=self._transport,
        ) as client:
            try:
                response = await client.request(method, url, json=payload, headers=headers)
            except Exception as exc:
                self._log_http_exchange(
                    method=method,
                    url=url,
                    headers=headers,
                    payload=payload,
                    response=None,
                    duration_ms=_elapsed_ms(started),
                    error=exc,
                )
                raise

        self._log_http_exchange(
            method=method,
            url=url,
            headers=headers,
            payload=payload,
            response=response,
            duration_ms=_elapsed_ms(started),
            error=None,
        )

        if response.status_code >= 400:
            raise ConvoAIUpstreamError(
                status_code=response.status_code,
                detail=self._sanitize_response(response),
            )

        try:
            data = response.json()
        except ValueError as exc:
            raise ConvoAIUpstreamError(
                status_code=response.status_code,
                detail={"message": "ConvoAI returned a non-JSON response"},
            ) from exc

        if not isinstance(data, dict):
            raise ConvoAIUpstreamError(
                status_code=response.status_code,
                detail={"message": "ConvoAI returned an unexpected response shape"},
            )

        return data

    @staticmethod
    def _sanitize_response(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError:
            return {"message": response.text[:500]}

        if not isinstance(data, dict):
            return {"message": str(data)[:500]}

        allowed_keys = ("code", "message", "reason", "status", "error", "detail")
        sanitized = {key: data[key] for key in allowed_keys if key in data}
        return sanitized or {"message": "ConvoAI request failed"}

    def _log_http_exchange(
        self,
        *,
        method: str,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any] | None,
        response: httpx.Response | None,
        duration_ms: int,
        error: Exception | None,
    ) -> None:
        log_file = self._settings.convoai_http_log_file
        if log_file is None:
            return

        record: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "duration_ms": duration_ms,
            "request": {
                "method": method,
                "url": url,
                "headers": _sanitize_value(headers),
                "body": _sanitize_value(payload),
            },
        }

        if response is not None:
            record["response"] = {
                "status_code": response.status_code,
                "headers": _sanitize_value(dict(response.headers)),
                "body": _sanitize_value(_response_body(response)),
            }

        if error is not None:
            record["error"] = {
                "type": type(error).__name__,
                "message": str(error),
            }

        _append_jsonl(log_file, record)


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
        log_file.write("\n")


def _response_body(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text[:5000]


def _sanitize_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "***"
            if _is_sensitive_key(str(key))
            else _sanitize_value(nested_value)
            for key, nested_value in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = key.lower().replace("-", "_")
    return any(part in normalized for part in SENSITIVE_KEY_PARTS)
