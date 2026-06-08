from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.config import ProviderConfigError, Settings
from app.convoai import ConvoAIClient, ConvoAIUpstreamError
from app.debug_session import DebugSessionService, SessionStore
from app.models import AgentStatusResult, CleanupResult, DebugSession, StartAgentRequest
from app.token_service import TokenService

TERMINAL_AGENT_STATUSES = {"STOPPED", "FAILED", "FINISHED"}
TERMINAL_ERROR_REASONS = {"TaskNotFound"}
RUN_COMMAND_HELP = (
    "Commands: /status, /read <text>, /text <text>, /help, /exit. "
    "Blank line also cleans up and exits."
)


@dataclass(frozen=True)
class RunCommand:
    name: str
    argument: str = ""


@dataclass
class RunState:
    latest_status: AgentStatusResult | None = None
    stop_reason: str | None = None


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return asyncio.run(_run_command(args))
    except (ProviderConfigError, ValidationError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"error: session file not found: {exc.filename}", file=sys.stderr)
        return 1
    except ConvoAIUpstreamError as exc:
        print(
            json.dumps(
                {
                    "error": "ConvoAI request failed",
                    "upstream_status": exc.status_code,
                    "upstream": exc.detail,
                },
                indent=2,
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="probe-convoai",
        description="Debug ConvoAI room sessions from the command line.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    start_parser = subparsers.add_parser("start", help="Start an agent and print join info.")
    add_start_args(start_parser)
    start_parser.add_argument(
        "--no-save",
        action="store_true",
        help="Do not write a local session file for cleanup.",
    )

    run_parser = subparsers.add_parser(
        "run",
        help="Start an agent, print join info, wait for Enter, then clean up.",
    )
    add_start_args(run_parser)
    run_parser.add_argument(
        "--poll-interval",
        type=float,
        default=2.0,
        help="Status polling interval while waiting for Enter.",
    )
    run_parser.add_argument(
        "--no-poll",
        action="store_true",
        help="Disable automatic status polling while waiting for Enter.",
    )

    cleanup_parser = subparsers.add_parser("cleanup", help="Stop an agent from a saved session.")
    cleanup_parser.add_argument("--agent-id", help="Agent ID returned by ConvoAI.")
    cleanup_parser.add_argument("--session-file", type=Path, help="Path to a saved session JSON.")
    cleanup_parser.add_argument(
        "--keep-session",
        action="store_true",
        help="Keep the session file after successful cleanup.",
    )
    cleanup_parser.add_argument(
        "--output",
        choices=("json", "env"),
        default="json",
        help="Output format.",
    )

    status_parser = subparsers.add_parser("status", help="Query a saved agent session status.")
    add_session_lookup_args(status_parser)
    status_parser.add_argument(
        "--output",
        choices=("json", "env"),
        default="json",
        help="Output format.",
    )

    poll_parser = subparsers.add_parser("poll", help="Poll a saved agent session status.")
    add_session_lookup_args(poll_parser)
    poll_parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Polling interval seconds.",
    )
    poll_parser.add_argument("--timeout", type=float, default=60.0, help="Polling timeout seconds.")
    poll_parser.add_argument(
        "--output",
        choices=("json", "env"),
        default="json",
        help="Output format.",
    )

    return parser


def add_start_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--channel", required=True, help="Agora channel name.")
    parser.add_argument("--user-uid", type=int, required=True, help="Frontend/user RTC UID.")
    parser.add_argument("--agent-uid", type=int, help="Agent RTC UID. Generated if omitted.")
    parser.add_argument(
        "--avatar-uid",
        type=int,
        help="Avatar worker RTC UID. Generated if omitted.",
    )
    parser.add_argument(
        "--no-avatar",
        action="store_true",
        help="Do not include Spatius avatar config; start voice-only ConvoAI.",
    )
    parser.add_argument("--name", help="ConvoAI agent name. Generated if omitted.")
    parser.add_argument(
        "--remote-uid",
        type=int,
        action="append",
        dest="remote_uids",
        help="RTC UID the agent should listen to. Defaults to --user-uid.",
    )
    parser.add_argument(
        "--output",
        choices=("json", "env"),
        default="json",
        help="Output format.",
    )


def add_session_lookup_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--agent-id", help="Agent ID returned by ConvoAI.")
    parser.add_argument("--session-file", type=Path, help="Path to a saved session JSON.")


async def _run_command(args: argparse.Namespace) -> int:
    settings = Settings()
    settings.validate_provider_configs(include_avatar=not getattr(args, "no_avatar", False))
    service = DebugSessionService(
        settings=settings,
        token_service=TokenService(settings),
        convoai_client=ConvoAIClient(settings),
    )
    store = SessionStore()

    if args.command == "start":
        session = await _start_session(args=args, service=service)
        session_file = None if args.no_save else store.save(session)
        print(
            format_start_output(session, output=args.output, session_file=session_file),
            flush=True,
        )
        return 0

    if args.command == "run":
        session = await _start_session(args=args, service=service)
        print(format_start_output(session, output=args.output, session_file=None), flush=True)
        try:
            await _run_interactive_session(
                poll_enabled=not args.no_poll,
                poll_interval=args.poll_interval,
                service=service,
                session=session,
                stream=sys.stderr,
            )
        finally:
            print("Cleaning up the ConvoAI agent...", file=sys.stderr)
            result = await service.cleanup(session)
            print(format_cleanup_output(result, output=args.output), flush=True)
        return 0

    if args.command == "cleanup":
        if not args.agent_id and not args.session_file:
            raise ValueError("cleanup requires --agent-id or --session-file")
        session = store.load(agent_id=args.agent_id, path=args.session_file)
        result = await service.cleanup(session)
        if not args.keep_session:
            store.delete(agent_id=args.agent_id, path=args.session_file)
        print(format_cleanup_output(result, output=args.output))
        return 0

    if args.command == "status":
        session = _load_session_from_args(args=args, store=store, command="status")
        result = await service.status(session)
        print(format_status_output(result, output=args.output))
        return 0

    if args.command == "poll":
        session = _load_session_from_args(args=args, store=store, command="poll")
        await _poll_status(
            output=args.output,
            interval=args.interval,
            timeout=args.timeout,
            service=service,
            session=session,
            stream=sys.stdout,
        )
        return 0

    raise ValueError(f"unsupported command: {args.command}")


async def _start_session(
    *,
    args: argparse.Namespace,
    service: DebugSessionService,
) -> DebugSession:
    request = StartAgentRequest(
        channel=args.channel,
        user_rtc_uid=args.user_uid,
        agent_rtc_uid=args.agent_uid,
        avatar_rtc_uid=args.avatar_uid,
        enable_avatar=not args.no_avatar,
        name=args.name,
        remote_rtc_uids=args.remote_uids,
    )
    return await service.start(request)


def _load_session_from_args(
    *,
    args: argparse.Namespace,
    store: SessionStore,
    command: str,
) -> DebugSession:
    if not args.agent_id and not args.session_file:
        raise ValueError(f"{command} requires --agent-id or --session-file")
    return store.load(agent_id=args.agent_id, path=args.session_file)


async def _run_interactive_session(
    *,
    poll_enabled: bool,
    poll_interval: float,
    service: DebugSessionService,
    session: DebugSession,
    stream,
) -> None:
    state = RunState()
    stop_event = asyncio.Event()
    indicator = StatusIndicator(stream=stream)

    print("", file=stream)
    print(RUN_COMMAND_HELP, file=stream)
    indicator.render(
        AgentStatusResult(
            agent_id=session.agent_id,
            status=session.status,
            upstream=session.upstream,
        )
    )

    poll_task = None
    if poll_enabled:
        poll_task = asyncio.create_task(
            _poll_run_status(
                interval=poll_interval,
                indicator=indicator,
                service=service,
                session=session,
                state=state,
                stop_event=stop_event,
            )
        )

    try:
        while not stop_event.is_set():
            line = await _read_stdin_line(prompt="\n> ", stop_event=stop_event, stream=stream)
            if line is None:
                if not state.stop_reason:
                    state.stop_reason = "stdin closed"
                stop_event.set()
                break

            command = parse_run_command(line)
            should_exit = await _handle_run_command(
                command=command,
                indicator=indicator,
                service=service,
                session=session,
                state=state,
                stop_event=stop_event,
                stream=stream,
            )
            if should_exit:
                break
    finally:
        if poll_task is not None:
            poll_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await poll_task
        indicator.finish()
        if state.stop_reason:
            print(f"Run ended: {state.stop_reason}", file=stream)


async def _poll_run_status(
    *,
    interval: float,
    indicator: StatusIndicator,
    service: DebugSessionService,
    session: DebugSession,
    state: RunState,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        try:
            result = await service.status(session)
        except ConvoAIUpstreamError as exc:
            result = AgentStatusResult(
                agent_id=session.agent_id,
                status="ERROR",
                upstream={
                    "upstream_status": exc.status_code,
                    **exc.detail,
                },
            )
            state.latest_status = result
            indicator.render(result)
            if _is_terminal_upstream_error(exc):
                state.stop_reason = _format_terminal_reason(result)
                stop_event.set()
                return
            state.stop_reason = _format_terminal_reason(result)
            stop_event.set()
            return

        state.latest_status = result
        indicator.render(result)
        if _is_terminal_status(result):
            state.stop_reason = _format_terminal_reason(result)
            stop_event.set()
            return

        await asyncio.sleep(interval)


async def _handle_run_command(
    *,
    command: RunCommand,
    indicator: StatusIndicator,
    service: DebugSessionService,
    session: DebugSession,
    state: RunState,
    stop_event: asyncio.Event,
    stream,
) -> bool:
    if command.name == "exit":
        state.stop_reason = "requested by user"
        stop_event.set()
        return True

    if command.name == "help":
        indicator.message(RUN_COMMAND_HELP)
        return False

    if command.name == "unknown":
        indicator.message(
            f"Unknown command: {command.argument}. Use /help to list supported commands."
        )
        return False

    if command.name in {"read", "text"} and not command.argument:
        indicator.message(f"Usage: /{command.name} <text>")
        return False

    try:
        if command.name == "status":
            result = await service.status(session)
            state.latest_status = result
            indicator.render(result, force=True)
            indicator.message(format_compact_status(result))
            if _is_terminal_status(result):
                state.stop_reason = _format_terminal_reason(result)
                stop_event.set()
                return True
            return False

        if command.name == "read":
            result = await service.speak(session, text=command.argument)
            indicator.message(
                "Queued read request: "
                f"{json.dumps(result.upstream, ensure_ascii=False, separators=(',', ':'))}"
            )
            return False

        if command.name == "text":
            result = await service.think(session, text=command.argument)
            indicator.message(
                "Sent text request: "
                f"{json.dumps(result.upstream, ensure_ascii=False, separators=(',', ':'))}"
            )
            return False
    except ConvoAIUpstreamError as exc:
        error_result = AgentStatusResult(
            agent_id=session.agent_id,
            status="ERROR",
            upstream={
                "upstream_status": exc.status_code,
                **exc.detail,
            },
        )
        indicator.message(format_status_output(error_result, output="json"))
        if _is_terminal_upstream_error(exc):
            state.stop_reason = _format_terminal_reason(error_result)
            stop_event.set()
            return True
        return False

    print(f"Unsupported command: {command.name}", file=stream)
    return False


async def _read_stdin_line(*, prompt: str, stop_event: asyncio.Event, stream) -> str | None:
    stream.write(prompt)
    stream.flush()

    loop = asyncio.get_running_loop()
    future: asyncio.Future[str] = loop.create_future()

    def on_stdin_ready() -> None:
        if future.done():
            return
        line = sys.stdin.readline()
        future.set_result(line)

    try:
        loop.add_reader(sys.stdin.fileno(), on_stdin_ready)
    except (AttributeError, NotImplementedError, OSError):
        if stop_event.is_set():
            return None
        line = await asyncio.to_thread(sys.stdin.readline)
        return line if line else None

    stop_task = asyncio.create_task(stop_event.wait())
    try:
        done, _ = await asyncio.wait({future, stop_task}, return_when=asyncio.FIRST_COMPLETED)
        if stop_task in done:
            return None
        line = future.result()
    finally:
        with contextlib.suppress(Exception):
            loop.remove_reader(sys.stdin.fileno())
        stop_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await stop_task

    return line if line else None


def parse_run_command(line: str) -> RunCommand:
    stripped = line.strip()
    if not stripped:
        return RunCommand(name="exit")

    if not stripped.startswith("/"):
        return RunCommand(name="text", argument=stripped)

    name, _, argument = stripped[1:].partition(" ")
    normalized = name.lower()
    if normalized in {"exit", "quit", "q"}:
        return RunCommand(name="exit")
    if normalized in {"help", "h", "?"}:
        return RunCommand(name="help")
    if normalized in {"status", "s"}:
        return RunCommand(name="status")
    if normalized in {"read", "text"}:
        return RunCommand(name=normalized, argument=argument.strip())
    return RunCommand(name="unknown", argument=stripped)


class StatusIndicator:
    def __init__(self, *, stream) -> None:
        self._stream = stream
        self._last_line = ""
        self._needs_newline = False
        self._interactive = hasattr(stream, "isatty") and stream.isatty()

    def render(self, result: AgentStatusResult, *, force: bool = False) -> None:
        line = format_status_indicator(result)
        if not force and line == self._last_line:
            return
        self._last_line = line
        if self._interactive:
            self._stream.write(f"\r\x1b[2K{line}")
            self._needs_newline = True
        else:
            self._stream.write(f"{line}\n")
        self._stream.flush()

    def message(self, text: str) -> None:
        self._finish_current_line()
        print(text, file=self._stream)

    def finish(self) -> None:
        self._finish_current_line()

    def _finish_current_line(self) -> None:
        if self._needs_newline:
            self._stream.write("\n")
            self._stream.flush()
            self._needs_newline = False


def format_status_indicator(result: AgentStatusResult) -> str:
    status = (result.status or "UNKNOWN").upper()
    parts = [
        "[ConvoAI]",
        f"agent={_short_agent_id(result.agent_id)}",
        f"status={status}",
    ]
    start_ts = _extract_upstream_field(result, "start_ts", "create_ts")
    stop_ts = _extract_upstream_field(result, "stop_ts")
    if start_ts is not None:
        parts.append(f"start_ts={start_ts}")
    if stop_ts is not None:
        parts.append(f"stop_ts={stop_ts}")
    message = _extract_upstream_field(result, "message", "reason", "error")
    if message:
        parts.append(f"message={str(message)[:120]}")
    return " | ".join(parts)


def format_compact_status(result: AgentStatusResult) -> str:
    return (
        f"{format_status_indicator(result)}\n"
        f"upstream={json.dumps(result.upstream, ensure_ascii=False)}"
    )


def _is_terminal_status(result: AgentStatusResult) -> bool:
    return (result.status or "").upper() in TERMINAL_AGENT_STATUSES


def _is_terminal_upstream_error(exc: ConvoAIUpstreamError) -> bool:
    return exc.status_code == 404 and exc.detail.get("reason") in TERMINAL_ERROR_REASONS


def _format_terminal_reason(result: AgentStatusResult) -> str:
    status = (result.status or "UNKNOWN").upper()
    message = _extract_upstream_field(result, "message", "reason", "error")
    if message:
        return f"agent status {status}: {message}"
    return f"agent status {status}"


def _extract_upstream_field(result: AgentStatusResult, *keys: str) -> Any:
    for key in keys:
        if key in result.upstream:
            return result.upstream[key]
        data = result.upstream.get("data")
        if isinstance(data, dict) and key in data:
            return data[key]
    return None


def _short_agent_id(agent_id: str) -> str:
    if len(agent_id) <= 12:
        return agent_id
    return f"{agent_id[:6]}...{agent_id[-4:]}"


async def _poll_status(
    *,
    output: str,
    interval: float,
    timeout: float | None,
    service: DebugSessionService,
    session: DebugSession,
    stream,
) -> None:
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        try:
            result = await service.status(session)
            print(format_status_output(result, output=output), file=stream)
            if result.status in {"STOPPED", "FAILED", "FINISHED"}:
                return
        except ConvoAIUpstreamError as exc:
            result = AgentStatusResult(
                agent_id=session.agent_id,
                status="ERROR",
                upstream={
                    "upstream_status": exc.status_code,
                    **exc.detail,
                },
            )
            print(format_status_output(result, output=output), file=stream)
            if exc.status_code == 404 and exc.detail.get("reason") == "TaskNotFound":
                return
            raise

        if deadline is not None and time.monotonic() >= deadline:
            return

        await asyncio.sleep(interval)


def format_start_output(
    session: DebugSession,
    *,
    output: str,
    session_file: Path | None,
) -> str:
    payload: dict[str, Any] = {
        "frontend": {
            "app_id": session.app_id,
            "channel": session.channel,
            "uid": session.user_rtc_uid,
            "token": session.user_rtc_token,
        },
        "agent": {
            "agent_id": session.agent_id,
            "uid": session.agent_rtc_uid,
            "status": session.status,
            "create_ts": session.create_ts,
        },
        "avatar": {
            "enabled": session.avatar_rtc_uid is not None,
            "uid": session.avatar_rtc_uid,
        },
        "cleanup": {
            "command": _cleanup_command(session_file=session_file),
            "session_file": str(session_file) if session_file else None,
        },
    }

    if output == "env":
        return "\n".join(
            [
                f"AGORA_APP_ID={session.app_id}",
                f"AGORA_CHANNEL={session.channel}",
                f"AGORA_UID={session.user_rtc_uid}",
                f"AGORA_TOKEN={session.user_rtc_token}",
                f"CONVOAI_AGENT_ID={session.agent_id}",
                f"CONVOAI_AGENT_UID={session.agent_rtc_uid}",
                f"SPATIUS_AVATAR_ENABLED={str(session.avatar_rtc_uid is not None).lower()}",
                f"SPATIUS_AVATAR_UID={session.avatar_rtc_uid or ''}",
                f"CLEANUP_COMMAND={payload['cleanup']['command'] or ''}",
            ]
        )

    return json.dumps(payload, indent=2, ensure_ascii=False)


def format_cleanup_output(result: CleanupResult, *, output: str) -> str:
    if output == "env":
        return "\n".join(
            [
                f"CONVOAI_AGENT_ID={result.agent_id}",
                f"CONVOAI_CLEANUP_STATUS={result.status or ''}",
            ]
        )
    return result.model_dump_json(indent=2)


def format_status_output(result: AgentStatusResult, *, output: str) -> str:
    if output == "env":
        return "\n".join(
            [
                f"CONVOAI_AGENT_ID={result.agent_id}",
                f"CONVOAI_AGENT_STATUS={result.status or ''}",
                f"CONVOAI_AGENT_UPSTREAM={json.dumps(result.upstream, ensure_ascii=False)}",
            ]
        )
    return result.model_dump_json(indent=2)


def _cleanup_command(*, session_file: Path | None) -> str | None:
    if session_file:
        return f"probe-convoai cleanup --session-file {session_file}"
    return None


if __name__ == "__main__":
    raise SystemExit(main())
