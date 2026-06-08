from __future__ import annotations

from app.cli import (
    _is_terminal_status,
    format_status_indicator,
    parse_run_command,
)
from app.models import AgentStatusResult


def test_parse_run_command_supports_interactive_commands() -> None:
    assert parse_run_command("").name == "exit"
    assert parse_run_command("/exit").name == "exit"
    assert parse_run_command("/quit").name == "exit"
    assert parse_run_command("/help").name == "help"
    assert parse_run_command("/status").name == "status"
    assert parse_run_command("/read hello").name == "read"
    assert parse_run_command("/read hello").argument == "hello"
    assert parse_run_command("/text hi there").name == "text"
    assert parse_run_command("/text hi there").argument == "hi there"


def test_parse_run_command_treats_plain_text_as_text_message() -> None:
    command = parse_run_command("hello agent")

    assert command.name == "text"
    assert command.argument == "hello agent"


def test_format_status_indicator_is_compact() -> None:
    result = AgentStatusResult(
        agent_id="A42AN55LK88JF24FM54AP64JD67HV49C",
        status="STOPPED",
        upstream={
            "agent_id": "A42AN55LK88JF24FM54AP64JD67HV49C",
            "message": "agent exits with reason: Idle for too long",
            "name": "convoai-agent-room-a",
            "start_ts": 1780507651,
            "stop_ts": 1780507773,
            "status": "STOPPED",
        },
    )

    assert format_status_indicator(result) == (
        "[ConvoAI] | agent=A42AN5...V49C | status=STOPPED | start_ts=1780507651 "
        "| stop_ts=1780507773 | message=agent exits with reason: Idle for too long"
    )


def test_stopped_status_is_terminal() -> None:
    assert _is_terminal_status(
        AgentStatusResult(agent_id="agent-1", status="STOPPED", upstream={})
    )
    assert not _is_terminal_status(
        AgentStatusResult(agent_id="agent-1", status="RUNNING", upstream={})
    )
