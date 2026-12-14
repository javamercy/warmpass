"""Write a native, idle Codex rollout JSONL file under `<CODEX_HOME>/sessions/`."""

import json
import os
import subprocess
import threading
import tomllib
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Protocol, assert_never

from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import (
    AssistantTextItem,
    DroppedItem,
    HandoffErrorCode,
    LabeledTextItem,
    SourceConversation,
    ToolCallItem,
    UserTextItem,
)
from warmpass.process import open_subprocess

_DEFAULT_MODEL_PROVIDER: Final = "openai"
_APP_SERVER_TIMEOUT_SECONDS: Final = 15


class _ThreadNameSetter(Protocol):
    def __call__(self, *, thread_id: str, name: str, cwd: Path) -> None: ...


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _read_configured_model_provider(codex_home: Path) -> str:
    """Return Codex's configured `model_provider` from `config.toml`, or `'openai'`."""
    config_path = codex_home / "config.toml"
    if not config_path.is_file():
        return _DEFAULT_MODEL_PROVIDER
    try:
        parsed = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError, tomllib.TOMLDecodeError:
        return _DEFAULT_MODEL_PROVIDER
    provider = parsed.get("model_provider")
    if isinstance(provider, str) and provider.strip():
        return provider.strip()
    return _DEFAULT_MODEL_PROVIDER


def set_codex_thread_name(
    *,
    codex_home: Path,
    cwd: Path,
    thread_id: str,
    name: str,
    command: list[str] | None = None,
    timeout_seconds: int = _APP_SERVER_TIMEOUT_SECONDS,
) -> None:
    """Set a Codex thread's name via `codex app-server` `thread/name/set` over stdio JSON-RPC."""
    argv = command if command is not None else ["codex", "app-server"]
    env = {**os.environ, "CODEX_HOME": str(codex_home)}
    proc = open_subprocess(argv, cwd=str(cwd), env=env)
    timed_out = False

    def _kill_on_timeout() -> None:
        nonlocal timed_out
        timed_out = True
        proc.kill()

    timer = threading.Timer(timeout_seconds, _kill_on_timeout)
    timer.start()
    try:
        if proc.stdin is None or proc.stdout is None:
            raise OSError("Codex app-server pipes unavailable")

        def send(message: dict[str, object]) -> None:
            assert proc.stdin is not None
            proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            proc.stdin.flush()

        def await_response(request_id: int) -> None:
            assert proc.stdout is not None
            while True:
                line = proc.stdout.readline()
                if not line:
                    if timed_out:
                        raise OSError("Timed out setting Codex thread name")
                    raise OSError("Codex app-server exited before acknowledging")
                try:
                    parsed = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(parsed, dict) or parsed.get("id") != request_id:
                    continue
                if "error" in parsed:
                    raise OSError("Codex app-server rejected thread/name/set")
                return

        send(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "clientInfo": {"name": "warmpass", "version": "0.1.0"},
                    "capabilities": {},
                },
            }
        )
        await_response(0)
        send({"jsonrpc": "2.0", "method": "initialized"})
        send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "thread/name/set",
                "params": {"threadId": thread_id, "name": name},
            }
        )
        await_response(1)
    finally:
        timer.cancel()
        if proc.stdin is not None:
            proc.stdin.close()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


class CodexSessionWriter:
    """Create new, idle Codex sessions in `<CODEX_HOME>/sessions/YYYY/MM/DD/`."""

    def __init__(
        self,
        codex_home: Path,
        *,
        name_setter: _ThreadNameSetter | None = None,
    ) -> None:
        self._codex_home = codex_home
        self._name_setter = name_setter

    def write(
        self,
        conversation: SourceConversation,
        *,
        title: str,
        provenance: str,
        model: str | None,
        handoff_time: datetime,
        agent_version: str,
    ) -> str:
        """Write a new Codex rollout file with mode 0o600 and return its thread ID."""
        target_id = str(uuid.uuid7())
        utc_time = handoff_time.astimezone(UTC)
        path = self._rollout_path(target_id=target_id, utc_time=utc_time)
        model_provider = _read_configured_model_provider(self._codex_home)
        records = _build_rollout_records(
            target_id=target_id,
            conversation=conversation,
            provenance=provenance,
            model=model,
            model_provider=model_provider,
            handoff_time=utc_time,
            agent_version=agent_version,
        )

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as exc:
            raise HandoffError(
                f"Failed to create target Codex session file: {exc.strerror}",
                code=HandoffErrorCode.WRITE_FAILED,
            ) from exc

        try:
            if os.name != "nt":
                os.chmod(path, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            if self._name_setter is not None:
                self._name_setter(
                    thread_id=target_id,
                    name=title,
                    cwd=conversation.directory,
                )
            else:
                set_codex_thread_name(
                    codex_home=self._codex_home,
                    cwd=conversation.directory,
                    thread_id=target_id,
                    name=title,
                )
        except BaseException as exc:
            leftover = _cleanup_partial_file(path)
            if isinstance(exc, OSError):
                detail = (
                    f"Partial file left behind: {leftover[0]}"
                    if leftover
                    else "Partial data removed."
                )
                reason = exc.strerror or str(exc)
                raise HandoffError(
                    f"Failed while writing target Codex session: {reason}. {detail}",
                    code=HandoffErrorCode.WRITE_FAILED,
                    leftover_paths=leftover,
                ) from exc
            raise

        return target_id

    def _rollout_path(self, *, target_id: str, utc_time: datetime) -> Path:
        day_dir = (
            self._codex_home
            / "sessions"
            / utc_time.strftime("%Y")
            / utc_time.strftime("%m")
            / utc_time.strftime("%d")
        )
        stamp = utc_time.strftime("%Y-%m-%dT%H-%M-%S")
        return day_dir / f"rollout-{stamp}-{target_id}.jsonl"


def _cleanup_partial_file(path: Path) -> list[Path]:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return [path]
    return []


def _build_rollout_records(
    *,
    target_id: str,
    conversation: SourceConversation,
    provenance: str,
    model: str | None,
    model_provider: str,
    handoff_time: datetime,
    agent_version: str,
) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    ordinal = 0
    item_counter = 0

    def emit(record_type: str, payload: dict[str, object], *, at: datetime) -> None:
        nonlocal ordinal
        records.append(
            {
                "timestamp": _iso_utc(at),
                "ordinal": ordinal,
                "type": record_type,
                "payload": payload,
            }
        )
        ordinal += 1

    def next_item_id() -> str:
        nonlocal item_counter
        item_counter += 1
        return f"item-{item_counter}"

    def emit_user_message(text: str, *, turn_id: str, at: datetime) -> None:
        emit(
            "event_msg",
            {
                "type": "item_completed",
                "thread_id": target_id,
                "turn_id": turn_id,
                "item": {
                    "type": "UserMessage",
                    "id": next_item_id(),
                    "content": [{"type": "text", "text": text, "text_elements": []}],
                },
            },
            at=at,
        )
        emit(
            "response_item",
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": text}],
            },
            at=at,
        )

    def emit_assistant_message(text: str, *, turn_id: str, at: datetime) -> None:
        emit(
            "event_msg",
            {
                "type": "item_completed",
                "thread_id": target_id,
                "turn_id": turn_id,
                "item": {
                    "type": "AgentMessage",
                    "id": next_item_id(),
                    "content": [{"type": "Text", "text": text}],
                },
            },
            at=at,
        )
        emit(
            "response_item",
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": text}],
            },
            at=at,
        )

    emit(
        "session_meta",
        {
            "id": target_id,
            "session_id": target_id,
            "timestamp": _iso_utc(handoff_time),
            "cwd": str(conversation.directory),
            "runtime_workspace_roots": [str(conversation.directory)],
            "originator": "codex_cli_rs",
            "cli_version": agent_version,
            "source": "cli",
            "model_provider": model_provider,
            "thread_source": "user",
            "history_mode": "paginated",
        },
        at=handoff_time,
    )

    if model is not None:
        emit(
            "turn_context",
            {
                "turn_id": "turn-0",
                "cwd": str(conversation.directory),
                "approval_policy": "on-request",
                "sandbox_policy": {"type": "read-only"},
                "model": model,
                "summary": "none",
            },
            at=handoff_time,
        )

    # Opening provenance turn (R13)
    emit(
        "event_msg",
        {"type": "task_started", "turn_id": "turn-0", "root_turn_id": "turn-0"},
        at=handoff_time,
    )
    emit_user_message(provenance, turn_id="turn-0", at=handoff_time)
    emit(
        "event_msg",
        {
            "type": "task_complete",
            "turn_id": "turn-0",
            "root_turn_id": "turn-0",
            "last_agent_message": None,
        },
        at=handoff_time,
    )

    for turn_number, turn in enumerate(conversation.turns, start=1):
        turn_id = f"turn-{turn_number}"
        first_at = turn.items[0].timestamp
        last_at = turn.items[-1].timestamp
        last_agent_text: str | None = None

        emit(
            "event_msg",
            {"type": "task_started", "turn_id": turn_id, "root_turn_id": turn_id},
            at=first_at,
        )

        for item in turn.items:
            match item:
                case UserTextItem():
                    emit_user_message(item.text, turn_id=turn_id, at=item.timestamp)

                case AssistantTextItem():
                    emit_assistant_message(
                        item.text, turn_id=turn_id, at=item.timestamp
                    )
                    last_agent_text = item.text

                case ToolCallItem():
                    emit(
                        "response_item",
                        {
                            "type": "function_call",
                            "name": item.name,
                            "arguments": json.dumps(item.arguments, ensure_ascii=False),
                            "call_id": item.call_id,
                        },
                        at=item.timestamp,
                    )
                    emit(
                        "response_item",
                        {
                            "type": "function_call_output",
                            "call_id": item.call_id,
                            "output": item.result,
                        },
                        at=item.timestamp,
                    )
                    mcp_item: dict[str, object] = {
                        "type": "McpToolCall",
                        "id": item.call_id,
                        "server": conversation.agent.value,
                        "tool": item.name,
                        "status": "failed" if item.is_error else "completed",
                        "arguments": item.arguments,
                    }
                    if item.is_error:
                        mcp_item["error"] = {"message": item.result}
                    else:
                        mcp_item["result"] = {
                            "content": [{"type": "text", "text": item.result}]
                        }
                    emit(
                        "event_msg",
                        {
                            "type": "item_completed",
                            "thread_id": target_id,
                            "turn_id": turn_id,
                            "item": mcp_item,
                        },
                        at=item.timestamp,
                    )

                case LabeledTextItem():
                    rendered = f"[{item.label}] {item.text}"
                    if item.role == "user":
                        emit_user_message(rendered, turn_id=turn_id, at=item.timestamp)
                    else:
                        emit_assistant_message(
                            rendered, turn_id=turn_id, at=item.timestamp
                        )
                        last_agent_text = rendered

                case DroppedItem():
                    placeholder = f"[Dropped {item.label}: {item.description}]"
                    if item.role == "user":
                        emit_user_message(
                            placeholder, turn_id=turn_id, at=item.timestamp
                        )
                    else:
                        emit_assistant_message(
                            placeholder, turn_id=turn_id, at=item.timestamp
                        )

                case _:
                    assert_never(item)

        emit(
            "event_msg",
            {
                "type": "task_complete",
                "turn_id": turn_id,
                "root_turn_id": turn_id,
                "last_agent_message": last_agent_text,
            },
            at=last_at,
        )

    return records
