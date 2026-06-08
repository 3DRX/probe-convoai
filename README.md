# Probe ConvoAI Debug CLI

Command-line tool for quickly starting an Agora/Shengwang ConvoAI agent with a
Spatius avatar, printing frontend join values, and cleaning up the agent after a
debug session.

Agora channels are created implicitly when RTC participants join. The CLI starts
the ConvoAI agent, generates separate RTC identities for the frontend user, the
agent, and the avatar worker, then prints the frontend values you can paste into
a demo app.

## Setup

```bash
uv sync --extra dev
cp .env.example .env
cp config/convoai.example.toml config/convoai.toml
```

Edit `.env` with real Agora/Shengwang credentials and provider secrets. Edit
`config/convoai.toml` for provider structure, model names, voices, and avatar params.

## Start A Debug Session

```bash
uv run probe-convoai start --channel room-a --user-uid 12345
```

The CLI will:

- Generate a token for the frontend user UID.
- Generate a separate token for the ConvoAI agent UID.
- Generate a separate token for the Spatius avatar worker UID.
- Dispatch the ConvoAI agent into the channel.
- Print the frontend `app_id`, `channel`, `uid`, and `token`.
- Save a local session file under `.probe-convoai/sessions/` for cleanup.

JSON output:

```json
{
  "frontend": {
    "app_id": "your-agora-app-id",
    "channel": "room-a",
    "uid": 12345,
    "token": "..."
  },
  "agent": {
    "agent_id": "...",
    "uid": 67890,
    "status": "started",
    "create_ts": 1760000000
  },
  "avatar": {
    "uid": 77777
  },
  "cleanup": {
    "command": "probe-convoai cleanup --session-file .probe-convoai/sessions/agent-id.json",
    "session_file": ".probe-convoai/sessions/agent-id.json"
  }
}
```

For shell-style paste output:

```bash
uv run probe-convoai start --channel room-a --user-uid 12345 --output env
```

## Cleanup

Use the cleanup command printed by `start`:

```bash
uv run probe-convoai cleanup --session-file .probe-convoai/sessions/agent-id.json
```

Cleanup stops the ConvoAI agent and deletes the saved local session file unless
`--keep-session` is passed. Tokens expire by TTL; the Agora channel becomes empty
once participants leave.

## Status And Polling

After `start`, use the saved session file to query state:

```bash
uv run probe-convoai status --session-file .probe-convoai/sessions/agent-id.json
```

Poll repeatedly while debugging startup failures:

```bash
uv run probe-convoai poll --session-file .probe-convoai/sessions/agent-id.json --interval 2 --timeout 60
```

`poll` prints each status response. If ConvoAI returns `TaskNotFound`, the CLI
prints that response and exits, which usually means the task ended before cleanup
or never became observable.

## Start, Wait, Cleanup

For a one-command debug loop:

```bash
uv run probe-convoai run --channel room-a --user-uid 12345
```

This starts the agent, prints frontend join values, waits for Enter, then stops
the ConvoAI agent. While running, it automatically polls agent status and keeps a
compact status indicator on stderr so stdout remains usable for frontend paste
values. If ConvoAI reports a terminal state such as `STOPPED`, `FAILED`,
`FINISHED`, or `TaskNotFound`, the run exits and cleans up.

```bash
uv run probe-convoai run --channel room-a --user-uid 12345 --poll-interval 2
```

For a temporary voice-only run without the Spatius avatar worker:

```bash
uv run probe-convoai run --channel room-a --user-uid 12345 --no-avatar
```

To test voice without AvatarKit, open `tools/agora-voice-probe.html` in a browser,
paste the `--output env` values, click `Parse Env`, then `Connect`. The probe logs
remote `user-published` events and calls `audioTrack.play()` for remote audio.

Interactive commands:

- `/status`: query the current agent status once and print the upstream payload.
- `/read <text>`: ask the agent to speak custom text through the ConvoAI
  `agent-speak` REST operation.
- `/text <text>`: send a custom text instruction through the ConvoAI
  `agent-think` REST operation. Plain non-slash input is treated as `/text`.
- `/help`: print the command list.
- `/exit`, `/quit`, or a blank line: clean up and exit.

Disable automatic polling:

```bash
uv run probe-convoai run --channel room-a --user-uid 12345 --no-poll
```

## ConvoAI API Logs

Every ConvoAI REST request writes a JSONL record to
`.probe-convoai/convoai-api.log` by default. Override or disable it with:

```bash
CONVOAI_HTTP_LOG_FILE=.probe-convoai/convoai-api.log
CONVOAI_HTTP_LOG_FILE=
```

The log includes method, URL, sanitized request headers/body, response status/body,
duration, and transport errors. Credential-like fields such as authorization,
tokens, API keys, and secrets are masked as `***`.

## Useful Options

```bash
uv run probe-convoai start \
  --channel room-a \
  --user-uid 12345 \
  --agent-uid 67890 \
  --avatar-uid 77777 \
  --name demo-agent \
  --remote-uid 12345
```

- `--user-uid`: the UID your frontend demo will use.
- `--agent-uid`: optional ConvoAI agent RTC UID; generated when omitted.
- `--avatar-uid`: optional Spatius avatar worker RTC UID; generated when omitted.
- `--no-avatar`: omit `properties.avatar` and start ConvoAI voice-only for isolation.
- `--remote-uid`: UID the agent listens to; defaults to `--user-uid`.

`agent-uid` and `avatar-uid` must be distinct. `--avatar-uid` cannot be used with
`--no-avatar`.

## Provider Config

Provider config lives in TOML so developers do not need to maintain escaped JSON
strings in `.env`:

```toml
[asr]
language = "zh-CN"
vendor = "tencent"

[asr.params]
key = "${TENCENT_ASR_KEY}"
app_id = "${TENCENT_APP_ID}"
secret = "${TENCENT_ASR_SECRET}"
engine_model_type = "16k_zh"

[llm]
vendor = "bytedance"
url = "https://ark.cn-beijing.volces.com/api/v3/chat/completions"
api_key = "${LLM_API_KEY}"

[llm.params]
model = "doubao-1-5-lite-32k-250115"

[tts]
vendor = "minimax"

[tts.params]
key = "${MINIMAX_TTS_KEY}"
group_id = "${MINIMAX_TTS_GROUP_ID}"
model = "speech-01-turbo"
language_boost = "auto"

[tts.params.voice_setting]
voice_id = "${MINIMAX_TTS_VOICE_ID}"
speed = 1.0
vol = 1.0
pitch = 0
latex_read = false
english_normalization = true

[tts.params.audio_setting]
sample_rate = 16000

[avatar]
vendor = "spatius"

[avatar.params]
spatius_api_key = "${SPATIUS_API_KEY}"
spatius_app_id = "${SPATIUS_APP_ID}"
spatius_avatar_id = "${SPATIUS_AVATAR_ID}"
agora_uid = ""
agora_token = ""
region = "cn-beijing"
sample_rate = 24000
session_expire_minutes = 30
```

`${NAME}` placeholders are resolved from `.env` and process environment variables.
Real process environment variables take precedence over `.env`. Missing placeholders
fail at startup.

Provider connection fields must follow the ConvoAI start-agent schema. For LLM,
`url` and `api_key` are top-level `[llm]` fields, while model options belong under
`[llm.params]`. The default config uses the documented `bytedance` LLM vendor and
Volcengine Ark's OpenAI-compatible chat completions URL.

Tencent ASR examples include `voice_id`, but the CLI does not generate one. Add it
under `[asr.params]` only if your Tencent ASR setup requires it.

MiniMax TTS requires `key`, `group_id`, and `model` under `[tts.params]`.
For Spatius, `agora_uid` and `agora_token` are overwritten at start time with the
avatar worker RTC UID and token.

## Tests

```bash
uv run pytest
uv run ruff check .
```
