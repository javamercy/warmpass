"""Test reading a full Codex rollout file into normalized turns."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.support.session_stores import (
    codex_agent_message,
    codex_injected_context,
    codex_meta,
    codex_user_message,
    write_codex_session,
    write_codex_thread_names,
)
from warmpass.agents.codex.reader import CodexConversationReader
from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import (
    AssistantTextItem,
    DroppedItem,
    HandoffAgent,
    HandoffErrorCode,
    LabeledTextItem,
    ToolCallItem,
    UserTextItem,
)

SESSION_ID = "019b0a52-2f0e-7a51-9d55-6f1c1b8a9e01"
T1 = datetime(2026, 12, 11, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 11, 9, 1, tzinfo=UTC)
T3 = datetime(2026, 12, 11, 9, 2, tzinfo=UTC)
T4 = datetime(2026, 12, 11, 9, 3, tzinfo=UTC)
T5 = datetime(2026, 12, 11, 9, 4, tzinfo=UTC)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


def reader(home: Path) -> CodexConversationReader:
    return CodexConversationReader(home / ".codex")


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def _event(payload: dict[str, object], *, at: datetime) -> dict[str, object]:
    return {"timestamp": _iso(at), "type": "event_msg", "payload": payload}


def _response(payload: dict[str, object], *, at: datetime) -> dict[str, object]:
    return {"timestamp": _iso(at), "type": "response_item", "payload": payload}


@pytest.mark.parametrize("compressed", [False, True], ids=["jsonl", "zstd"])
def test_reads_messages_tools_reasoning_events_and_images_in_order(
    home: Path, project: Path, compressed: bool
) -> None:
    """AC7: mapped items keep native structure, unmapped items become labeled text, images are dropped."""
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        compressed=compressed,
        records=[
            codex_meta(session_id=SESSION_ID, cwd=project, at=T1),
            codex_injected_context(
                "<environment_context><cwd>/tmp</cwd></environment_context>", at=T1
            ),
            _event({"type": "task_started", "turn_id": "turn-1"}, at=T1),
            _event(
                {
                    "type": "item_completed",
                    "thread_id": SESSION_ID,
                    "turn_id": "turn-1",
                    "item": {
                        "type": "UserMessage",
                        "id": "item-1",
                        "content": [
                            {
                                "type": "text",
                                "text": "Inspect screenshot and run tests",
                                "text_elements": [],
                            },
                            {
                                "type": "local_image",
                                "path": "/tmp/screen.png",
                            },
                        ],
                    },
                },
                at=T1,
            ),
            # Paired model-visible user message should not duplicate UserMessage text
            _response(
                {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": "Inspect screenshot and run tests",
                        }
                    ],
                },
                at=T1,
            ),
            _event(
                {"type": "context_compacted", "message": "Prior turns compacted"},
                at=T2,
            ),
            _response(
                {
                    "type": "reasoning",
                    "summary": [{"type": "summary_text", "text": "Run pytest first."}],
                    "encrypted_content": "opaque",
                },
                at=T2,
            ),
            _response(
                {
                    "type": "function_call",
                    "name": "exec_command",
                    "arguments": json.dumps({"cmd": "pytest -q"}),
                    "call_id": "call_1",
                },
                at=T3,
            ),
            _response(
                {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": "42 passed",
                },
                at=T3,
            ),
            # Paired assistant message in both event_msg and response_item must not duplicate
            _event(
                {
                    "type": "item_completed",
                    "thread_id": SESSION_ID,
                    "turn_id": "turn-1",
                    "item": {
                        "type": "AgentMessage",
                        "id": "item-2",
                        "content": [{"type": "Text", "text": "All 42 tests passed."}],
                    },
                },
                at=T4,
            ),
            codex_agent_message("All 42 tests passed.", at=T4),
            _event(
                {
                    "type": "task_complete",
                    "turn_id": "turn-1",
                    "last_agent_message": "All 42 tests passed.",
                },
                at=T4,
            ),
            # Unknown future record type is tolerated
            {
                "timestamp": _iso(T5),
                "type": "future_telemetry",
                "payload": {"extra": True},
            },
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="0.177.3")

    assert conversation.agent is HandoffAgent.CODEX
    assert conversation.session_id == SESSION_ID
    assert conversation.directory == project
    assert conversation.dropped_in_progress_turn is False
    assert conversation.rendered_as_text_count == 2
    assert conversation.dropped_count == 1

    (turn,) = conversation.turns
    assert [type(item) for item in turn.items] == [
        UserTextItem,
        DroppedItem,
        LabeledTextItem,
        LabeledTextItem,
        ToolCallItem,
        AssistantTextItem,
    ]
    assert isinstance(turn.items[0], UserTextItem)
    assert turn.items[0].text == "Inspect screenshot and run tests"
    assert isinstance(turn.items[1], DroppedItem)
    assert "image" in turn.items[1].label.lower()
    assert isinstance(turn.items[2], LabeledTextItem)
    assert "Prior turns compacted" in turn.items[2].text
    assert isinstance(turn.items[3], LabeledTextItem)
    assert turn.items[3].text == "Run pytest first."
    assert isinstance(turn.items[4], ToolCallItem)
    assert turn.items[4].call_id == "call_1"
    assert turn.items[4].name == "exec_command"
    assert turn.items[4].arguments == {"cmd": "pytest -q"}
    assert turn.items[4].result == "42 passed"
    assert turn.items[4].is_error is False
    assert isinstance(turn.items[5], AssistantTextItem)
    assert turn.items[5].text == "All 42 tests passed."


def test_in_progress_last_turn_with_unresolved_tool_call_is_left_out(
    home: Path, project: Path
) -> None:
    """AC8: a last turn with a tool call lacking an output is omitted and flagged."""
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        records=[
            codex_meta(session_id=SESSION_ID, cwd=project, at=T1),
            _event({"type": "task_started", "turn_id": "turn-1"}, at=T1),
            codex_user_message("First question", at=T1),
            codex_agent_message("First answer", at=T2),
            _event({"type": "task_complete", "turn_id": "turn-1"}, at=T2),
            _event({"type": "task_started", "turn_id": "turn-2"}, at=T3),
            codex_user_message("Run slow command", at=T3),
            _response(
                {
                    "type": "function_call",
                    "name": "exec_command",
                    "arguments": json.dumps({"cmd": "sleep 60"}),
                    "call_id": "call_pending",
                },
                at=T4,
            ),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="0.177.3")

    assert conversation.dropped_in_progress_turn is True
    (turn,) = conversation.turns
    assert [type(item) for item in turn.items] == [UserTextItem, AssistantTextItem]
    assert isinstance(turn.items[0], UserTextItem)
    assert turn.items[0].text == "First question"


def test_reads_custom_tool_call_and_binary_tool_output(
    home: Path, project: Path
) -> None:
    """Custom tool calls (such as apply_patch) and binary items in tool outputs are preserved."""
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        records=[
            codex_meta(session_id=SESSION_ID, cwd=project, at=T1),
            codex_user_message("Patch file", at=T1),
            _response(
                {
                    "type": "custom_tool_call",
                    "name": "apply_patch",
                    "input": "*** Begin Patch\n*** End Patch",
                    "call_id": "patch_1",
                },
                at=T2,
            ),
            _response(
                {
                    "type": "custom_tool_call_output",
                    "call_id": "patch_1",
                    "output": [
                        {"type": "input_text", "text": "Applied cleanly"},
                        {
                            "type": "input_image",
                            "image_url": "data:image/png;base64,AA==",
                        },
                    ],
                },
                at=T2,
            ),
            codex_agent_message("Patched.", at=T3),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="0.177.3")

    (turn,) = conversation.turns
    tool = next(item for item in turn.items if isinstance(item, ToolCallItem))
    assert tool.name == "apply_patch"
    assert tool.arguments == {"input": "*** Begin Patch\n*** End Patch"}
    assert "Applied cleanly" in tool.result
    assert conversation.dropped_count == 1


def test_unreadable_source_fails_naming_agent_and_version(home: Path) -> None:
    """AC13 (R24): malformed Codex source fails with unreadable_session naming codex and its version."""
    broken = (
        home
        / ".codex"
        / "sessions"
        / "2026"
        / "12"
        / "11"
        / f"rollout-2026-12-11T09-00-00-{SESSION_ID}.jsonl"
    )
    broken.parent.mkdir(parents=True)
    broken.write_text(
        '{"timestamp": "2026-12-11T09:00:00Z", "type": "session_meta", "payload": {"id": 99}}\n',
        encoding="utf-8",
    )

    with pytest.raises(HandoffError) as exc_info:
        reader(home).read(SESSION_ID, agent_version="0.177.3")

    assert exc_info.value.code is HandoffErrorCode.UNREADABLE_SESSION
    assert "codex" in str(exc_info.value)
    assert "0.177.3" in str(exc_info.value)


def test_reads_latest_thread_name_from_session_index(home: Path, project: Path) -> None:
    """R32: explicit thread_name in session_index.jsonl carries onto SourceConversation.title."""
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        records=[
            codex_meta(session_id=SESSION_ID, cwd=project, at=T1),
            codex_user_message("Fix auth", at=T1),
            codex_agent_message("Fixed.", at=T2),
        ],
    )
    write_codex_thread_names(
        home,
        [(SESSION_ID, "Old Name"), (SESSION_ID, "Auth Refactor\nextra line")],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="0.177.3")

    assert conversation.title == "Auth Refactor"


def test_unnamed_codex_session_has_no_title(home: Path, project: Path) -> None:
    """R32: a Codex session without an explicit thread name leaves SourceConversation.title as None."""
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        records=[
            codex_meta(session_id=SESSION_ID, cwd=project, at=T1),
            codex_user_message("Fix auth", at=T1),
            codex_agent_message("Fixed.", at=T2),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="0.177.3")

    assert conversation.title is None


def test_paired_response_item_and_event_user_messages_in_any_order_do_not_duplicate(
    home: Path, project: Path
) -> None:
    """When response_item, user_message, and UserMessage all appear for one prompt, only one turn is built."""
    write_codex_session(
        home,
        session_id=SESSION_ID,
        started=T1,
        records=[
            codex_meta(session_id=SESSION_ID, cwd=project, at=T1),
            _event({"type": "task_started", "turn_id": "turn-1"}, at=T1),
            _response(
                {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "Only once"}],
                },
                at=T1,
            ),
            _event({"type": "user_message", "message": "Only once"}, at=T1),
            codex_user_message("Only once", at=T1),
            codex_agent_message("Understood.", at=T2),
            _event({"type": "task_complete", "turn_id": "turn-1"}, at=T2),
        ],
    )

    conversation = reader(home).read(SESSION_ID, agent_version="0.177.3")

    (turn,) = conversation.turns
    assert [type(item) for item in turn.items] == [UserTextItem, AssistantTextItem]
    assert isinstance(turn.items[0], UserTextItem)
    assert turn.items[0].text == "Only once"
