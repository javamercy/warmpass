"""Write a native, idle Claude Code session JSONL file under `<config>/projects/`."""

import json
import os
import re
import unicodedata
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, assert_never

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

_MAX_BUCKET_LENGTH: Final = 200
_NON_ALNUM_RE: Final = re.compile(r"[^A-Za-z0-9]")
_INVALID_TOOL_ID_RE: Final = re.compile(r"[^A-Za-z0-9_-]")
_DEFAULT_SYNTHETIC_MODEL: Final = "<synthetic>"


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _simple_hash_base36(text: str) -> str:
    """Compute Claude Code's 32-bit signed-int hash encoded in base 36."""
    value = 0
    for char in text:
        value = ((value << 5) - value + ord(char)) & 0xFFFFFFFF
        if value >= 0x80000000:
            value -= 0x100000000
    magnitude = abs(value)
    if magnitude == 0:
        return "0"
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    chars: list[str] = []
    while magnitude > 0:
        magnitude, remainder = divmod(magnitude, 36)
        chars.append(digits[remainder])
    return "".join(reversed(chars))


def encode_claude_project_dir(directory: Path) -> str:
    """Encode an absolute directory path into Claude Code's project bucket name."""
    canonical = unicodedata.normalize("NFC", str(directory.resolve()))
    encoded = _NON_ALNUM_RE.sub("-", canonical)
    if len(encoded) <= _MAX_BUCKET_LENGTH:
        return encoded
    return f"{encoded[:_MAX_BUCKET_LENGTH]}-{_simple_hash_base36(canonical)}"


class ClaudeSessionWriter:
    """Create new, idle Claude Code sessions in `<config>/projects/<bucket>/`."""

    def __init__(self, config_directory: Path) -> None:
        self._projects = config_directory / "projects"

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
        """Write a new Claude Code JSONL file with mode 0o600 and return its session UUID."""
        target_id = str(uuid.uuid4())
        utc_time = handoff_time.astimezone(UTC)
        bucket = encode_claude_project_dir(conversation.directory)
        path = self._projects / bucket / f"{target_id}.jsonl"
        records = _build_transcript_records(
            target_id=target_id,
            conversation=conversation,
            title=title,
            provenance=provenance,
            model=model,
            handoff_time=utc_time,
            agent_version=agent_version,
        )

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as exc:
            raise HandoffError(
                f"Failed to create target Claude Code session file: {exc.strerror}",
                code=HandoffErrorCode.WRITE_FAILED,
            ) from exc

        try:
            if os.name != "nt":
                os.chmod(path, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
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
                    f"Failed while writing target Claude Code session: {reason}. {detail}",
                    code=HandoffErrorCode.WRITE_FAILED,
                    leftover_paths=leftover,
                ) from exc
            raise

        return target_id


def _cleanup_partial_file(path: Path) -> list[Path]:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return [path]
    return []


def _sanitize_tool_id(raw_id: str, *, used: set[str], counter: int) -> str:
    cleaned = _INVALID_TOOL_ID_RE.sub("_", raw_id)
    candidate = cleaned if cleaned else f"toolu_{counter}"
    if candidate in used:
        candidate = f"{candidate}_{counter}"
    used.add(candidate)
    return candidate


def _sanitize_tool_name(raw_name: str) -> str:
    cleaned = _INVALID_TOOL_ID_RE.sub("_", raw_name)[:64]
    return cleaned or "tool"


def _build_transcript_records(
    *,
    target_id: str,
    conversation: SourceConversation,
    title: str,
    provenance: str,
    model: str | None,
    handoff_time: datetime,
    agent_version: str,
) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    cwd_str = str(conversation.directory)
    model_id = model if model is not None else _DEFAULT_SYNTHETIC_MODEL
    parent_uuid: str | None = None
    used_tool_ids: set[str] = set()
    tool_counter = 0

    def emit_row(
        *,
        row_type: str,
        message: dict[str, object],
        at: datetime,
        extra: dict[str, object] | None = None,
    ) -> str:
        nonlocal parent_uuid
        row_uuid = str(uuid.uuid4())
        record: dict[str, object] = {
            "parentUuid": parent_uuid,
            "isSidechain": False,
            "userType": "external",
            "cwd": cwd_str,
            "sessionId": target_id,
            "version": agent_version,
            "type": row_type,
            "uuid": row_uuid,
            "timestamp": _iso_utc(at),
            "message": message,
        }
        if extra:
            record.update(extra)
        records.append(record)
        parent_uuid = row_uuid
        return row_uuid

    def emit_user_text(text: str, *, at: datetime) -> str:
        return emit_row(
            row_type="user",
            message={"role": "user", "content": text},
            at=at,
        )

    def emit_assistant_blocks(
        content: list[dict[str, object]],
        *,
        stop_reason: str,
        at: datetime,
    ) -> str:
        return emit_row(
            row_type="assistant",
            message={
                "model": model_id,
                "id": f"msg_{uuid.uuid4().hex}",
                "type": "message",
                "role": "assistant",
                "content": content,
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
            at=at,
        )

    # Opening provenance note (R13)
    emit_user_text(provenance, at=handoff_time)

    for turn in conversation.turns:
        for item in turn.items:
            match item:
                case UserTextItem():
                    emit_user_text(item.text, at=item.timestamp)

                case AssistantTextItem():
                    emit_assistant_blocks(
                        [{"type": "text", "text": item.text}],
                        stop_reason="end_turn",
                        at=item.timestamp,
                    )

                case ToolCallItem():
                    tool_counter += 1
                    tool_id = _sanitize_tool_id(
                        item.call_id, used=used_tool_ids, counter=tool_counter
                    )
                    tool_name = _sanitize_tool_name(item.name)
                    assistant_uuid = emit_assistant_blocks(
                        [
                            {
                                "type": "tool_use",
                                "id": tool_id,
                                "name": tool_name,
                                "input": item.arguments,
                            }
                        ],
                        stop_reason="tool_use",
                        at=item.timestamp,
                    )
                    emit_row(
                        row_type="user",
                        message={
                            "role": "user",
                            "content": [
                                {
                                    "type": "tool_result",
                                    "tool_use_id": tool_id,
                                    "content": item.result,
                                    "is_error": item.is_error,
                                }
                            ],
                        },
                        at=item.timestamp,
                        extra={"sourceToolAssistantUUID": assistant_uuid},
                    )

                case LabeledTextItem():
                    rendered = f"[{item.label}] {item.text}"
                    if item.role == "user":
                        emit_user_text(rendered, at=item.timestamp)
                    else:
                        emit_assistant_blocks(
                            [{"type": "text", "text": rendered}],
                            stop_reason="end_turn",
                            at=item.timestamp,
                        )

                case DroppedItem():
                    placeholder = f"[Dropped {item.label}: {item.description}]"
                    if item.role == "user":
                        emit_user_text(placeholder, at=item.timestamp)
                    else:
                        emit_assistant_blocks(
                            [{"type": "text", "text": placeholder}],
                            stop_reason="end_turn",
                            at=item.timestamp,
                        )

                case _:
                    assert_never(item)

    # Target session display name (R32)
    records.append(
        {
            "type": "custom-title",
            "customTitle": title,
            "sessionId": target_id,
        }
    )

    return records
