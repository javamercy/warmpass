"""Read a full Claude Code session file into normalized completed turns.

The JSONL format is internal to Claude Code. Only fields handoff needs are
validated; unknown extra fields and internal telemetry records are tolerated.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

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

_LINKED_TYPES: Final = frozenset({"user", "assistant", "attachment", "system"})

_GENERATED_PROMPT_PREFIXES: Final = (
    "<command-",
    "<local-command-",
    "<system-reminder>",
    "[Request interrupted",
)

_BINARY_BLOCK_TYPES: Final = frozenset({"image", "document"})


# Claude Code adds fields frequently; extra="ignore" keeps new versions readable.
class _RawRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str


class _Envelope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    cwd: str
    timestamp: AwareDatetime
    uuid: str | None = None
    parent_uuid: str | None = Field(default=None, alias="parentUuid")
    is_sidechain: bool = Field(default=False, alias="isSidechain")
    is_meta: bool = Field(default=False, alias="isMeta")
    team_name: str | None = Field(default=None, alias="teamName")
    source_tool_assistant_uuid: str | None = Field(
        default=None, alias="sourceToolAssistantUUID"
    )


class _ContentBlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    text: str | None = None
    thinking: str | None = None
    id: str | None = None
    name: str | None = None
    input: dict[str, object] | None = None
    tool_use_id: str | None = None
    content: str | list[dict[str, object]] | None = None
    is_error: bool = False


class _UserMessage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    content: str | list[_ContentBlock]


class _UserRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    message: _UserMessage


class _AssistantMessage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    id: str | None = None
    content: list[_ContentBlock]
    stop_reason: str | None = None


class _AssistantRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    message: _AssistantMessage


class _SystemRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    subtype: str | None = None
    content: str | None = None
    has_output: bool = Field(default=False, alias="hasOutput")
    hook_errors: list[object] = Field(default_factory=list, alias="hookErrors")


class _FileAttachment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    display_path: str | None = Field(default=None, alias="displayPath")
    filename: str | None = None


class _AttachmentRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    attachment: _FileAttachment


class _CustomTitleRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    custom_title: str = Field(alias="customTitle")


class _AiTitleRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    ai_title: str = Field(alias="aiTitle")


@dataclass(frozen=True)
class _ParsedRow:
    index: int
    envelope: _Envelope
    raw: object


@dataclass
class _PendingTool:
    call_id: str
    name: str
    arguments: dict[str, object]
    timestamp: AwareDatetime


@dataclass
class _TurnBuilder:
    slots: list[ConversationItem | _PendingTool] = field(default_factory=list)
    pending_index: dict[str, int] = field(default_factory=dict)
    has_assistant_activity: bool = False
    last_stop_reason: str | None = None

    def add_tool_use(self, tool: _PendingTool) -> None:
        self.pending_index[tool.call_id] = len(self.slots)
        self.slots.append(tool)

    def resolve_tool(
        self, call_id: str, *, result: str, is_error: bool
    ) -> list[ConversationItem]:
        """Resolve a pending tool call in place; return any extra items if unmatched."""
        slot_idx = self.pending_index.pop(call_id, None)
        if slot_idx is None:
            return []
        pending = self.slots[slot_idx]
        if not isinstance(pending, _PendingTool):
            return []
        self.slots[slot_idx] = ToolCallItem(
            call_id=pending.call_id,
            name=pending.name,
            arguments=pending.arguments,
            result=result,
            is_error=is_error,
            timestamp=pending.timestamp,
        )
        return []

    def is_in_progress(self) -> bool:
        return (
            bool(self.pending_index)
            or self.last_stop_reason == "tool_use"
            or not self.has_assistant_activity
        )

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


class ClaudeConversationReader:
    """Read a Claude Code session file into normalized completed turns."""

    def __init__(self, config_directory: Path) -> None:
        self._projects = config_directory / "projects"

    def read(self, session_id: str, *, agent_version: str) -> SourceConversation:
        """Load the session by ID without modifying source files, or raise HandoffError."""
        path = self._find_session_file(session_id)
        if path is None:
            raise HandoffError(
                f"Claude Code session '{session_id}' not found.",
                code=HandoffErrorCode.NO_SESSION,
            )

        try:
            records = parse_json_lines(read_session_file(path), path=path)
            return _parse_conversation(
                session_id=session_id,
                records=records,
                agent_version=agent_version,
            )
        except (UnreadableSessionError, ValidationError) as exc:
            raise HandoffError(
                f"Could not read claude (version {agent_version}) session '{session_id}': "
                "unrecognized or malformed session format.",
                code=HandoffErrorCode.UNREADABLE_SESSION,
            ) from exc

    def _find_session_file(self, session_id: str) -> Path | None:
        for path in sorted(self._projects.glob(f"*/{session_id}.jsonl")):
            if path.is_file():
                return path
        return None


def _parse_conversation(
    *, session_id: str, records: list[object], agent_version: str
) -> SourceConversation:
    linked_rows: list[_ParsedRow] = []
    custom_title: str | None = None
    ai_title: str | None = None
    for index, raw in enumerate(records):
        record_type = _RawRecord.model_validate(raw).type
        if record_type == "custom-title":
            custom_title = first_line(
                _CustomTitleRecord.model_validate(raw).custom_title
            )
            continue
        if record_type == "ai-title":
            ai_title = first_line(_AiTitleRecord.model_validate(raw).ai_title)
            continue
        if record_type not in _LINKED_TYPES:
            continue
        envelope = _Envelope.model_validate(raw)
        linked_rows.append(_ParsedRow(index=index, envelope=envelope, raw=raw))

    if not linked_rows:
        raise HandoffError(
            f"Could not read claude (version {agent_version}) session '{session_id}': "
            "no conversation records found.",
            code=HandoffErrorCode.UNREADABLE_SESSION,
        )

    selected = _select_active_chain(linked_rows)
    directory = selected[-1].envelope.cwd
    turns, dropped_in_progress = _build_turns(selected)
    return SourceConversation(
        agent=HandoffAgent.CLAUDE,
        session_id=session_id,
        directory=Path(directory),
        turns=turns,
        dropped_in_progress_turn=dropped_in_progress,
        title=custom_title or ai_title,
    )


def _select_active_chain(rows: list[_ParsedRow]) -> list[_ParsedRow]:
    """Select the active branch ending at the latest visible user/assistant row."""
    by_uuid: dict[str, _ParsedRow] = {}
    for row in rows:
        if row.envelope.uuid is not None:
            by_uuid[row.envelope.uuid] = row

    if not by_uuid:
        return [row for row in rows if _is_main_row(row)]

    leaf: _ParsedRow | None = None
    for row in reversed(rows):
        if (
            row.envelope.type in {"user", "assistant"}
            and _is_main_row(row)
            and row.envelope.uuid is not None
        ):
            leaf = row
            break

    if leaf is None:
        return [row for row in rows if _is_main_row(row)]

    chain_uuids: set[str] = set()
    chain: list[_ParsedRow] = []
    cursor: _ParsedRow | None = leaf
    while cursor is not None:
        row_uuid = cursor.envelope.uuid
        if row_uuid is not None:
            if row_uuid in chain_uuids:
                break
            chain_uuids.add(row_uuid)
        chain.append(cursor)
        parent_id = cursor.envelope.parent_uuid
        cursor = by_uuid.get(parent_id) if parent_id is not None else None
    chain.reverse()

    # Recover parallel tool_use/tool_result siblings anchored to rows on the chain.
    extras: list[_ParsedRow] = []
    for row in rows:
        if not _is_main_row(row) or row.envelope.uuid in chain_uuids:
            continue
        if (
            row.envelope.source_tool_assistant_uuid in chain_uuids
            and row.envelope.type == "user"
        ):
            extras.append(row)

    if not extras:
        return chain
    combined = [*chain, *extras]
    combined.sort(key=lambda row: row.index)
    return combined


def _is_main_row(row: _ParsedRow) -> bool:
    env = row.envelope
    return not env.is_sidechain and not env.is_meta and env.team_name is None


def _build_turns(rows: list[_ParsedRow]) -> tuple[list[ConversationTurn], bool]:
    builders: list[_TurnBuilder] = []

    for row in rows:
        if not _is_main_row(row):
            continue
        match row.envelope.type:
            case "user":
                _consume_user_row(row, builders)
            case "assistant":
                _consume_assistant_row(row, builders)
            case "system":
                _consume_system_row(row, builders)
            case "attachment":
                _consume_attachment_row(row, builders)
            case _:
                continue

    dropped_in_progress = False
    if builders and builders[-1].is_in_progress():
        builders.pop()
        dropped_in_progress = True

    turns = [builder.finalize() for builder in builders if builder.slots]
    return turns, dropped_in_progress


def _current_or_new_turn(builders: list[_TurnBuilder]) -> _TurnBuilder:
    if not builders:
        builders.append(_TurnBuilder())
    return builders[-1]


def _consume_user_row(row: _ParsedRow, builders: list[_TurnBuilder]) -> None:
    record = _UserRecord.model_validate(row.raw)
    content = record.message.content
    timestamp = row.envelope.timestamp

    if isinstance(content, str):
        if not content.strip() or content.lstrip().startswith(
            _GENERATED_PROMPT_PREFIXES
        ):
            return
        turn = _TurnBuilder()
        turn.slots.append(UserTextItem(text=content, timestamp=timestamp))
        builders.append(turn)
        return

    has_tool_results = any(block.type == "tool_result" for block in content)
    non_tool_blocks = [block for block in content if block.type != "tool_result"]

    if has_tool_results:
        turn = _current_or_new_turn(builders)
        for block in content:
            if block.type != "tool_result" or block.tool_use_id is None:
                continue
            result_text, dropped_items = _extract_tool_result(
                block.content, timestamp=timestamp
            )
            turn.resolve_tool(
                block.tool_use_id,
                result=result_text,
                is_error=block.is_error,
            )
            turn.slots.extend(dropped_items)

    if not non_tool_blocks:
        return

    user_items: list[ConversationItem] = []
    for block in non_tool_blocks:
        if block.type == "text":
            text = block.text or ""
            if not text.strip() or text.lstrip().startswith(_GENERATED_PROMPT_PREFIXES):
                continue
            user_items.append(UserTextItem(text=text, timestamp=timestamp))
        elif block.type in _BINARY_BLOCK_TYPES:
            user_items.append(
                DroppedItem(
                    label=block.type,
                    description=f"Dropped {block.type} from claude session",
                    role="user",
                    timestamp=timestamp,
                )
            )
        else:
            user_items.append(
                LabeledTextItem(
                    label=block.type,
                    text=_describe_unknown_block(block),
                    role="user",
                    timestamp=timestamp,
                )
            )

    if not user_items:
        return
    turn = _TurnBuilder()
    turn.slots.extend(user_items)
    builders.append(turn)


def _consume_assistant_row(row: _ParsedRow, builders: list[_TurnBuilder]) -> None:
    record = _AssistantRecord.model_validate(row.raw)
    turn = _current_or_new_turn(builders)
    timestamp = row.envelope.timestamp
    turn.has_assistant_activity = True
    if record.message.stop_reason is not None:
        turn.last_stop_reason = record.message.stop_reason

    for block in record.message.content:
        if block.type == "text":
            if block.text:
                turn.slots.append(
                    AssistantTextItem(text=block.text, timestamp=timestamp)
                )
        elif block.type == "thinking":
            if block.thinking:
                turn.slots.append(
                    LabeledTextItem(
                        label="Thinking",
                        text=block.thinking,
                        role="assistant",
                        timestamp=timestamp,
                    )
                )
        elif block.type == "redacted_thinking":
            turn.slots.append(
                LabeledTextItem(
                    label="Redacted thinking",
                    text="Redacted thinking block",
                    role="assistant",
                    timestamp=timestamp,
                )
            )
        elif block.type == "tool_use":
            if block.id is None or block.name is None:
                continue
            turn.add_tool_use(
                _PendingTool(
                    call_id=block.id,
                    name=block.name,
                    arguments=block.input or {},
                    timestamp=timestamp,
                )
            )
        elif block.type in _BINARY_BLOCK_TYPES:
            turn.slots.append(
                DroppedItem(
                    label=block.type,
                    description=f"Dropped {block.type} from claude session",
                    role="assistant",
                    timestamp=timestamp,
                )
            )
        else:
            turn.slots.append(
                LabeledTextItem(
                    label=block.type,
                    text=_describe_unknown_block(block),
                    role="assistant",
                    timestamp=timestamp,
                )
            )


def _consume_system_row(row: _ParsedRow, builders: list[_TurnBuilder]) -> None:
    record = _SystemRecord.model_validate(row.raw)
    if (
        record.subtype == "stop_hook_summary"
        and not record.has_output
        and not record.hook_errors
    ):
        return
    text = record.content or record.subtype
    if not text:
        return
    turn = _current_or_new_turn(builders)
    label = f"Claude event: {record.subtype}" if record.subtype else "Claude event"
    turn.slots.append(
        LabeledTextItem(
            label=label,
            text=text,
            role="assistant",
            timestamp=row.envelope.timestamp,
        )
    )


def _consume_attachment_row(row: _ParsedRow, builders: list[_TurnBuilder]) -> None:
    record = _AttachmentRecord.model_validate(row.raw)
    if record.attachment.type != "file":
        return
    name = record.attachment.display_path or record.attachment.filename or "file"
    turn = _current_or_new_turn(builders)
    turn.slots.append(
        LabeledTextItem(
            label="File attachment",
            text=name,
            role="user",
            timestamp=row.envelope.timestamp,
        )
    )


def _extract_tool_result(
    content: str | list[dict[str, object]] | None, *, timestamp: AwareDatetime
) -> tuple[str, list[DroppedItem]]:
    if content is None:
        return "", []
    if isinstance(content, str):
        return content, []

    parts: list[str] = []
    dropped: list[DroppedItem] = []
    for item in content:
        block_type = str(item.get("type", ""))
        text = item.get("text")
        if block_type == "text" and isinstance(text, str):
            parts.append(text)
        elif block_type in _BINARY_BLOCK_TYPES:
            parts.append(f"[Dropped {block_type} in tool result]")
            dropped.append(
                DroppedItem(
                    label=block_type,
                    description=f"Dropped {block_type} in tool result",
                    role="user",
                    timestamp=timestamp,
                )
            )
    return "\n".join(parts), dropped


def _describe_unknown_block(block: _ContentBlock) -> str:
    if block.text:
        return block.text
    if block.input is not None:
        return json.dumps(block.input, sort_keys=True)
    return f"Unmapped {block.type} content"
