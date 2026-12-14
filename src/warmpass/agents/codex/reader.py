"""Read a full Codex rollout file into normalized completed turns.

The JSONL format is internal to Codex. Only fields handoff needs are validated;
unknown extra fields and internal telemetry records are tolerated.
"""

import json
import logging
from compression import zstd
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from warmpass.agents.session_files import (
    first_line,
    parse_json_lines,
    read_session_file,
)
from warmpass.handoff.base import HandoffError, UnreadableSessionError
from warmpass.handoff.models import (
    AssistantTextItem,
    ConversationItem,
    ConversationTurn,
    DroppedItem,
    HandoffAgent,
    HandoffErrorCode,
    LabeledTextItem,
    SourceConversation,
    ToolCallItem,
    UserTextItem,
)

logger = logging.getLogger(__name__)

_ROLLOUT_SUFFIXES: Final = (".jsonl", ".jsonl.zst")

_INJECTED_USER_PREFIXES: Final = (
    "<environment_context>",
    "<permissions instructions>",
    "<collaboration_mode>",
    "<user_instructions>",
    "<AGENTS_INSTRUCTIONS>",
    "# AGENTS.md",
    "<turn_aborted>",
)

_IMAGE_BLOCK_TYPES: Final = frozenset({"image", "local_image", "input_image"})


# Codex adds fields frequently; extra="ignore" keeps newer versions readable.
class _RolloutLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    timestamp: AwareDatetime
    type: str
    payload: object = None


class _SessionMeta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    cwd: str


class _SessionMetaLine(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: Literal["session_meta"]
    payload: _SessionMeta


class _EventPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    item: dict[str, object] | None = None
    message: str | None = None
    text: str | None = None
    reason: str | None = None
    thread_name: str | None = None
    name: str | None = None
    images: list[object] = []
    local_images: list[object] = []


class _ResponsePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    role: str | None = None
    content: list[dict[str, object]] | str | None = None
    summary: list[dict[str, object]] | None = None
    call_id: str | None = None
    name: str | None = None
    arguments: str | None = None
    input: str | None = None
    output: str | list[dict[str, object]] | None = None
    action: dict[str, object] | None = None


class _CompactedPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    message: str | None = None


class _ThreadNameEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str
    thread_name: str


@dataclass
class _PendingTool:
    call_id: str
    name: str
    arguments: dict[str, object]
    timestamp: AwareDatetime


class _UserMessageSource(Enum):
    ITEM_COMPLETED = "item_completed"
    EVENT_USER_MESSAGE = "event_user_message"
    RESPONSE_ITEM = "response_item"


@dataclass
class _TurnBuilder:
    slots: list[ConversationItem | _PendingTool] = field(default_factory=list)
    pending_index: dict[str, int] = field(default_factory=dict)
    seen_call_ids: set[str] = field(default_factory=set)
    has_assistant_activity: bool = False
    saw_task_started: bool = False
    saw_task_complete: bool = False
    last_assistant_text: str | None = None
    last_reasoning_text: str | None = None

    def add_tool_call(self, tool: _PendingTool) -> None:
        self.has_assistant_activity = True
        self.seen_call_ids.add(tool.call_id)
        self.pending_index[tool.call_id] = len(self.slots)
        self.slots.append(tool)

    def resolve_tool(self, call_id: str, *, result: str, is_error: bool) -> bool:
        slot_idx = self.pending_index.pop(call_id, None)
        if slot_idx is None:
            return False
        pending = self.slots[slot_idx]
        if not isinstance(pending, _PendingTool):
            return False
        self.slots[slot_idx] = ToolCallItem(
            call_id=pending.call_id,
            name=pending.name,
            arguments=pending.arguments,
            result=result,
            is_error=is_error,
            timestamp=pending.timestamp,
        )
        return True

    def add_assistant_text(self, text: str, *, at: AwareDatetime) -> None:
        if not text:
            return
        self.has_assistant_activity = True
        if self.last_assistant_text == text and isinstance(
            self.slots[-1] if self.slots else None, AssistantTextItem
        ):
            return
        self.slots.append(AssistantTextItem(text=text, timestamp=at))
        self.last_assistant_text = text

    def add_reasoning(self, text: str, *, at: AwareDatetime) -> None:
        if not text:
            return
        self.has_assistant_activity = True
        if self.last_reasoning_text == text:
            return
        self.slots.append(
            LabeledTextItem(
                label="Reasoning",
                text=text,
                role="assistant",
                timestamp=at,
            )
        )
        self.last_reasoning_text = text

    def is_in_progress(self) -> bool:
        if self.pending_index:
            return True
        if self.saw_task_started and not self.saw_task_complete:
            return True
        return not self.has_assistant_activity

    def finalize(self) -> ConversationTurn:
        items: list[ConversationItem] = []
        for slot in self.slots:
            if isinstance(slot, _PendingTool):
                items.append(
                    ToolCallItem(
                        call_id=slot.call_id,
                        name=slot.name,
                        arguments=slot.arguments,
                        result="[No tool result recorded]",
                        is_error=True,
                        timestamp=slot.timestamp,
                    )
                )
            else:
                items.append(slot)
        return ConversationTurn(items=items)


class CodexConversationReader:
    """Read a Codex rollout file into normalized completed turns."""

    def __init__(self, codex_home: Path) -> None:
        self._codex_home = codex_home

    def read(self, session_id: str, *, agent_version: str) -> SourceConversation:
        """Load the rollout by ID without modifying source files, or raise HandoffError."""
        path = self._find_rollout(session_id)
        if path is None:
            raise HandoffError(
                f"Codex session '{session_id}' not found.",
                code=HandoffErrorCode.NO_SESSION,
            )

        try:
            records = _load_rollout_records(path)
            indexed_title = self._read_indexed_title(session_id)
            return _parse_conversation(
                session_id=session_id,
                records=records,
                indexed_title=indexed_title,
                agent_version=agent_version,
            )
        except (UnreadableSessionError, ValidationError) as exc:
            raise HandoffError(
                f"Could not read codex (version {agent_version}) session '{session_id}': "
                "unrecognized or malformed rollout format.",
                code=HandoffErrorCode.UNREADABLE_SESSION,
            ) from exc

    def _find_rollout(self, session_id: str) -> Path | None:
        sessions_dir = self._codex_home / "sessions"
        if not sessions_dir.is_dir():
            return None
        matches: list[Path] = []
        for path in sorted(sessions_dir.rglob("rollout-*")):
            if not path.is_file() or not path.name.endswith(_ROLLOUT_SUFFIXES):
                continue
            stem = _rollout_stem(path.name)
            if stem.endswith(f"-{session_id}") or f"-{session_id}_" in stem:
                matches.append(path)
        return matches[-1] if matches else None

    def _read_indexed_title(self, session_id: str) -> str | None:
        path = self._codex_home / "session_index.jsonl"
        if not path.is_file():
            return None
        try:
            records = parse_json_lines(read_session_file(path), path=path)
        except UnreadableSessionError as exc:
            logger.debug("Ignored unreadable Codex session_index.jsonl: %s", exc)
            return None

        title: str | None = None
        for record in records:
            try:
                entry = _ThreadNameEntry.model_validate(record)
            except ValidationError:
                continue
            if entry.id == session_id:
                title = first_line(entry.thread_name)
        return title


def _rollout_stem(filename: str) -> str:
    if filename.endswith(".jsonl.zst"):
        return filename.removesuffix(".jsonl.zst")
    return filename.removesuffix(".jsonl")


def _load_rollout_records(path: Path) -> list[object]:
    data = read_session_file(path)
    if path.name.endswith(".zst"):
        try:
            data = zstd.decompress(data)
        except zstd.ZstdError as exc:
            raise UnreadableSessionError(f"{path} is not valid zstd data") from exc
    return parse_json_lines(data, path=path)


def _parse_conversation(
    *,
    session_id: str,
    records: list[object],
    indexed_title: str | None,
    agent_version: str,
) -> SourceConversation:
    if not records:
        raise HandoffError(
            f"Could not read codex (version {agent_version}) session '{session_id}': "
            "rollout file is empty.",
            code=HandoffErrorCode.UNREADABLE_SESSION,
        )

    meta = _SessionMetaLine.model_validate(records[0]).payload
    lines = [_RolloutLine.model_validate(raw) for raw in records[1:]]
    user_source = _choose_user_message_source(lines)
    builders: list[_TurnBuilder] = []
    rollout_title: str | None = None
    pending_task_started = False

    for line in lines:
        at = line.timestamp
        if line.type == "event_msg" and isinstance(line.payload, dict):
            payload = _EventPayload.model_validate(line.payload)
            if payload.type == "thread_name_updated":
                updated = payload.thread_name or payload.name
                if updated:
                    rollout_title = first_line(updated)
                continue
            if payload.type == "task_started":
                pending_task_started = True
                continue
            if payload.type == "task_complete":
                pending_task_started = False
                if builders:
                    builders[-1].saw_task_complete = True
                continue
            pending_task_started = _consume_event(
                payload,
                at=at,
                builders=builders,
                user_source=user_source,
                pending_task_started=pending_task_started,
            )
        elif line.type == "response_item" and isinstance(line.payload, dict):
            pending_task_started = _consume_response_item(
                _ResponsePayload.model_validate(line.payload),
                at=at,
                builders=builders,
                user_source=user_source,
                pending_task_started=pending_task_started,
            )
        elif line.type == "compacted" and isinstance(line.payload, dict):
            compacted = _CompactedPayload.model_validate(line.payload)
            turn = _current_or_new_turn(builders)
            turn.slots.append(
                LabeledTextItem(
                    label="Codex event: compacted",
                    text=compacted.message or "Conversation compacted",
                    role="assistant",
                    timestamp=at,
                )
            )

    dropped_in_progress = False
    if builders and builders[-1].is_in_progress():
        builders.pop()
        dropped_in_progress = True

    turns = [builder.finalize() for builder in builders if builder.slots]
    return SourceConversation(
        agent=HandoffAgent.CODEX,
        session_id=meta.id,
        directory=Path(meta.cwd),
        turns=turns,
        dropped_in_progress_turn=dropped_in_progress,
        title=indexed_title or rollout_title,
    )


def _choose_user_message_source(lines: list[_RolloutLine]) -> _UserMessageSource:
    """Pick one authoritative user-message stream so paired records never duplicate turns."""
    has_event_user_message = False
    for line in lines:
        if line.type != "event_msg" or not isinstance(line.payload, dict):
            continue
        payload_type = line.payload.get("type")
        if payload_type == "item_completed":
            item = line.payload.get("item")
            if isinstance(item, dict) and item.get("type") == "UserMessage":
                return _UserMessageSource.ITEM_COMPLETED
        elif payload_type == "user_message":
            has_event_user_message = True
    if has_event_user_message:
        return _UserMessageSource.EVENT_USER_MESSAGE
    return _UserMessageSource.RESPONSE_ITEM


def _current_or_new_turn(builders: list[_TurnBuilder]) -> _TurnBuilder:
    if not builders:
        builders.append(_TurnBuilder())
    return builders[-1]


def _start_turn(
    builders: list[_TurnBuilder],
    items: list[ConversationItem],
    *,
    pending_task_started: bool,
) -> bool:
    turn = _TurnBuilder(
        slots=list(items),
        saw_task_started=pending_task_started,
    )
    builders.append(turn)
    return False


def _consume_event(
    payload: _EventPayload,
    *,
    at: AwareDatetime,
    builders: list[_TurnBuilder],
    user_source: _UserMessageSource,
    pending_task_started: bool,
) -> bool:
    if payload.type == "item_completed" and payload.item is not None:
        return _consume_completed_item(
            payload.item,
            at=at,
            builders=builders,
            user_source=user_source,
            pending_task_started=pending_task_started,
        )

    if payload.type == "user_message":
        if user_source is not _UserMessageSource.EVENT_USER_MESSAGE:
            return pending_task_started
        items: list[ConversationItem] = []
        if payload.message and payload.message.strip():
            items.append(UserTextItem(text=payload.message, timestamp=at))
        image_count = len(payload.images) + len(payload.local_images)
        for _ in range(image_count):
            items.append(
                DroppedItem(
                    label="image",
                    description="Dropped image from codex session",
                    role="user",
                    timestamp=at,
                )
            )
        if items:
            return _start_turn(
                builders,
                items,
                pending_task_started=pending_task_started,
            )
        return pending_task_started

    if payload.type == "agent_message" and payload.message:
        _current_or_new_turn(builders).add_assistant_text(payload.message, at=at)
        return pending_task_started

    if payload.type == "agent_reasoning":
        reasoning_text = payload.text or payload.message
        if reasoning_text:
            _current_or_new_turn(builders).add_reasoning(reasoning_text, at=at)
        return pending_task_started

    if payload.type == "context_compacted":
        turn = _current_or_new_turn(builders)
        turn.slots.append(
            LabeledTextItem(
                label="Codex event: context_compacted",
                text=payload.message or "Conversation compacted",
                role="assistant",
                timestamp=at,
            )
        )
        return pending_task_started

    if payload.type == "turn_aborted":
        if builders:
            builders[-1].saw_task_complete = True
            builders[-1].slots.append(
                LabeledTextItem(
                    label="Codex event: turn_aborted",
                    text=payload.reason or payload.message or "Turn aborted",
                    role="assistant",
                    timestamp=at,
                )
            )
        return False

    if payload.type in {
        "entered_review_mode",
        "exited_review_mode",
        "warning",
        "error",
        "background_event",
    }:
        detail = payload.message or payload.text or payload.reason
        if detail:
            turn = _current_or_new_turn(builders)
            turn.slots.append(
                LabeledTextItem(
                    label=f"Codex event: {payload.type}",
                    text=detail,
                    role="assistant",
                    timestamp=at,
                )
            )
        return pending_task_started

    return pending_task_started


def _consume_completed_item(
    item: dict[str, object],
    *,
    at: AwareDatetime,
    builders: list[_TurnBuilder],
    user_source: _UserMessageSource,
    pending_task_started: bool,
) -> bool:
    item_type = item.get("type")
    if item_type == "UserMessage":
        if user_source is not _UserMessageSource.ITEM_COMPLETED:
            return pending_task_started
        user_items = _parse_user_content(item.get("content"), at=at)
        if user_items:
            return _start_turn(
                builders,
                user_items,
                pending_task_started=pending_task_started,
            )
        return pending_task_started

    if item_type == "AgentMessage":
        text = _extract_text_blocks(item.get("content"))
        if text:
            _current_or_new_turn(builders).add_assistant_text(text, at=at)
        return pending_task_started

    if item_type == "Reasoning":
        text = _extract_reasoning_text(item.get("summary"), item.get("content"))
        if text:
            _current_or_new_turn(builders).add_reasoning(text, at=at)
        return pending_task_started

    if item_type == "McpToolCall":
        call_id = item.get("id")
        tool_name = item.get("tool")
        if isinstance(call_id, str) and isinstance(tool_name, str):
            turn = _current_or_new_turn(builders)
            if call_id not in turn.seen_call_ids:
                turn.has_assistant_activity = True
                turn.seen_call_ids.add(call_id)
                args = item.get("arguments")
                arg_dict: dict[str, object] = (
                    dict(args) if isinstance(args, dict) else {}
                )
                result_text, is_error = _extract_mcp_result(item)
                turn.slots.append(
                    ToolCallItem(
                        call_id=call_id,
                        name=tool_name,
                        arguments=arg_dict,
                        result=result_text,
                        is_error=is_error,
                        timestamp=at,
                    )
                )
        return pending_task_started

    if item_type == "Plan":
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            turn = _current_or_new_turn(builders)
            turn.has_assistant_activity = True
            turn.slots.append(
                LabeledTextItem(
                    label="Codex plan",
                    text=text,
                    role="assistant",
                    timestamp=at,
                )
            )
        return pending_task_started

    return pending_task_started


def _consume_response_item(
    payload: _ResponsePayload,
    *,
    at: AwareDatetime,
    builders: list[_TurnBuilder],
    user_source: _UserMessageSource,
    pending_task_started: bool,
) -> bool:
    if payload.type == "message":
        if payload.role == "user":
            if user_source is not _UserMessageSource.RESPONSE_ITEM:
                return pending_task_started
            user_items = _parse_response_user_content(payload.content, at=at)
            if user_items:
                return _start_turn(
                    builders,
                    user_items,
                    pending_task_started=pending_task_started,
                )
            return pending_task_started
        if payload.role == "assistant":
            text = _extract_text_blocks(payload.content)
            if text:
                _current_or_new_turn(builders).add_assistant_text(text, at=at)
            return pending_task_started
        return pending_task_started

    if payload.type == "reasoning":
        text = _extract_reasoning_text(payload.summary, payload.content)
        if text:
            _current_or_new_turn(builders).add_reasoning(text, at=at)
        return pending_task_started

    if payload.type == "function_call":
        if payload.call_id is not None and payload.name is not None:
            turn = _current_or_new_turn(builders)
            turn.add_tool_call(
                _PendingTool(
                    call_id=payload.call_id,
                    name=payload.name,
                    arguments=_parse_arguments_json(payload.arguments),
                    timestamp=at,
                )
            )
        return pending_task_started

    if payload.type == "custom_tool_call":
        if payload.call_id is not None and payload.name is not None:
            turn = _current_or_new_turn(builders)
            args: dict[str, object] = (
                {"input": payload.input} if payload.input is not None else {}
            )
            turn.add_tool_call(
                _PendingTool(
                    call_id=payload.call_id,
                    name=payload.name,
                    arguments=args,
                    timestamp=at,
                )
            )
        return pending_task_started

    if payload.type == "local_shell_call":
        if payload.call_id is not None:
            turn = _current_or_new_turn(builders)
            turn.add_tool_call(
                _PendingTool(
                    call_id=payload.call_id,
                    name="local_shell",
                    arguments=dict(payload.action) if payload.action else {},
                    timestamp=at,
                )
            )
        return pending_task_started

    if payload.type in {"function_call_output", "custom_tool_call_output"}:
        if payload.call_id is not None:
            turn = _current_or_new_turn(builders)
            result_text, dropped = _extract_tool_output(payload.output, at=at)
            turn.resolve_tool(payload.call_id, result=result_text, is_error=False)
            turn.slots.extend(dropped)
        return pending_task_started

    if payload.type == "web_search_call":
        detail = (
            json.dumps(payload.action, sort_keys=True)
            if payload.action
            else "Web search"
        )
        turn = _current_or_new_turn(builders)
        turn.has_assistant_activity = True
        turn.slots.append(
            LabeledTextItem(
                label="Codex event: web_search",
                text=detail,
                role="assistant",
                timestamp=at,
            )
        )
        return pending_task_started

    return pending_task_started


def _parse_user_content(
    content: object, *, at: AwareDatetime
) -> list[ConversationItem]:
    if not isinstance(content, list):
        return []
    items: list[ConversationItem] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        block_type = str(block.get("type", ""))
        if block_type in {"text", "input_text"}:
            text = block.get("text")
            if isinstance(text, str) and text.strip():
                items.append(UserTextItem(text=text, timestamp=at))
        elif block_type in _IMAGE_BLOCK_TYPES:
            items.append(
                DroppedItem(
                    label="image",
                    description="Dropped image from codex session",
                    role="user",
                    timestamp=at,
                )
            )
        else:
            items.append(
                LabeledTextItem(
                    label=block_type or "codex_block",
                    text=json.dumps(block, sort_keys=True),
                    role="user",
                    timestamp=at,
                )
            )
    return items


def _parse_response_user_content(
    content: list[dict[str, object]] | str | None, *, at: AwareDatetime
) -> list[ConversationItem]:
    if isinstance(content, str):
        stripped = content.lstrip()
        if not stripped or stripped.startswith(_INJECTED_USER_PREFIXES):
            return []
        return [UserTextItem(text=content, timestamp=at)]
    if not isinstance(content, list):
        return []
    items: list[ConversationItem] = []
    for block in content:
        block_type = str(block.get("type", ""))
        if block_type in {"text", "input_text"}:
            text = block.get("text")
            if (
                isinstance(text, str)
                and text.strip()
                and not text.lstrip().startswith(_INJECTED_USER_PREFIXES)
            ):
                items.append(UserTextItem(text=text, timestamp=at))
        elif block_type in _IMAGE_BLOCK_TYPES:
            items.append(
                DroppedItem(
                    label="image",
                    description="Dropped image from codex session",
                    role="user",
                    timestamp=at,
                )
            )
    return items


def _extract_text_blocks(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        text = block.get("text")
        if isinstance(text, str) and text:
            parts.append(text)
    return "\n".join(parts)


def _extract_reasoning_text(summary: object, content: object) -> str:
    parts: list[str] = []
    for source in (summary, content):
        if isinstance(source, str) and source.strip():
            parts.append(source.strip())
        elif isinstance(source, list):
            for entry in source:
                if isinstance(entry, str) and entry.strip():
                    parts.append(entry.strip())
                elif isinstance(entry, dict):
                    text = entry.get("text")
                    if isinstance(text, str) and text.strip():
                        parts.append(text.strip())
    return "\n".join(parts)


def _parse_arguments_json(raw: str | None) -> dict[str, object]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}
    if isinstance(parsed, dict):
        return parsed
    return {"value": parsed}


def _extract_tool_output(
    output: str | list[dict[str, object]] | None, *, at: AwareDatetime
) -> tuple[str, list[DroppedItem]]:
    if output is None:
        return "", []
    if isinstance(output, str):
        return output, []
    parts: list[str] = []
    dropped: list[DroppedItem] = []
    for block in output:
        block_type = str(block.get("type", ""))
        text = block.get("text")
        if block_type in {"text", "input_text", "output_text"} and isinstance(
            text, str
        ):
            parts.append(text)
        elif block_type in _IMAGE_BLOCK_TYPES:
            parts.append("[Dropped image in tool result]")
            dropped.append(
                DroppedItem(
                    label="image",
                    description="Dropped image in tool result",
                    role="user",
                    timestamp=at,
                )
            )
    return "\n".join(parts), dropped


def _extract_mcp_result(item: dict[str, object]) -> tuple[str, bool]:
    error = item.get("error")
    if isinstance(error, dict):
        message = error.get("message")
        return (str(message) if message is not None else "Tool call failed"), True
    status = item.get("status")
    is_error = status == "failed"
    result = item.get("result")
    if isinstance(result, dict):
        return _extract_text_blocks(result.get("content")), is_error
    if isinstance(result, str):
        return result, is_error
    return "", is_error
