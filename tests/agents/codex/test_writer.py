"""Test writing native, idle Codex rollout files."""

import json
import os
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

import pytest

from warmpass.agents.codex.sessions import CodexSessionStore
from warmpass.agents.codex.writer import CodexSessionWriter, set_codex_thread_name
from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import (
    AssistantTextItem,
    ConversationTurn,
    DroppedItem,
    HandoffAgent,
    HandoffErrorCode,
    LabeledTextItem,
    SourceConversation,
    ToolCallItem,
    UserTextItem,
)

T1 = datetime(2026, 12, 14, 10, 0, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 14, 10, 0, 5, tzinfo=UTC)
PROVENANCE = (
    "[Handoff from claude session src-1 at 2026-12-14T10:00:05Z. "
    "Items rendered as text: 1. Items dropped: 1.]"
)


@pytest.fixture
def codex_home(tmp_path: Path) -> Path:
    return tmp_path / ".codex"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


def sample_conversation(project: Path) -> SourceConversation:
    return SourceConversation(
        agent=HandoffAgent.CLAUDE,
        session_id="src-1",
        directory=project,
        turns=[
            ConversationTurn(
                items=[
                    UserTextItem(text="Run tests", timestamp=T1),
                    DroppedItem(
                        label="image",
                        description="Dropped image from claude session",
                        role="user",
                        timestamp=T1,
                    ),
                    LabeledTextItem(
                        label="Thinking",
                        text="Checking pytest first.",
                        role="assistant",
                        timestamp=T1,
                    ),
                    ToolCallItem(
                        call_id="toolu_1",
                        name="Bash",
                        arguments={"command": "pytest"},
                        result="1 passed",
                        is_error=False,
                        timestamp=T1,
                    ),
                    AssistantTextItem(text="All green.", timestamp=T2),
                ]
            )
        ],
        dropped_in_progress_turn=False,
    )


# JSON dicts returned by json.loads have dynamic nested values in rollout assertions.
def _read_rollout(codex_home: Path) -> tuple[Path, list[dict[str, Any]]]:
    (path,) = sorted(codex_home.rglob("rollout-*.jsonl"))
    records: list[dict[str, Any]] = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
    ]
    return path, records


def _noop_name_setter(*, thread_id: str, name: str, cwd: Path) -> None:
    return None


def test_writes_native_rollout_with_provenance_first_and_items_in_order(
    codex_home: Path, project: Path
) -> None:
    """AC7 & AC11: provenance opens history, items stay in order, and Codex store reads it back."""
    applied: list[tuple[str, str]] = []

    def record_name(*, thread_id: str, name: str, cwd: Path) -> None:
        applied.append((thread_id, name))

    writer = CodexSessionWriter(codex_home, name_setter=record_name)

    target_id = writer.write(
        sample_conversation(project),
        title="Handoff from claude : src-1",
        provenance=PROVENANCE,
        model=None,
        handoff_time=T2,
        agent_version="0.177.3",
    )
    assert applied == [(target_id, "Handoff from claude : src-1")]

    path, records = _read_rollout(codex_home)
    assert target_id in path.name
    assert records[0]["type"] == "session_meta"
    assert records[0]["payload"]["id"] == target_id
    assert records[0]["payload"]["cwd"] == str(project)
    assert records[0]["payload"]["model_provider"] == "openai"
    assert records[0]["payload"]["runtime_workspace_roots"] == [str(project)]
    assert not any(r["type"] == "turn_context" for r in records)

    # Visible items in order: provenance first, then each converted item
    completed_items = [
        r["payload"]["item"]
        for r in records
        if r["type"] == "event_msg" and r["payload"]["type"] == "item_completed"
    ]
    assert [item["type"] for item in completed_items] == [
        "UserMessage",
        "UserMessage",
        "UserMessage",
        "AgentMessage",
        "McpToolCall",
        "AgentMessage",
    ]
    assert completed_items[0]["content"][0]["text"] == PROVENANCE
    assert completed_items[1]["content"][0]["text"] == "Run tests"
    assert "image" in completed_items[2]["content"][0]["text"].lower()
    assert (
        completed_items[3]["content"][0]["text"] == "[Thinking] Checking pytest first."
    )
    assert completed_items[4]["tool"] == "Bash"
    assert completed_items[4]["arguments"] == {"command": "pytest"}
    assert completed_items[5]["content"][0]["text"] == "All green."

    # Model-visible response items include function_call + function_call_output
    response_types = [
        r["payload"]["type"] for r in records if r["type"] == "response_item"
    ]
    assert response_types == [
        "message",
        "message",
        "message",
        "message",
        "function_call",
        "function_call_output",
        "message",
    ]

    # S1's CodexSessionStore discovers the written session natively
    scan = CodexSessionStore(codex_home).scan()
    assert [s.id for s in scan.sessions] == [target_id]
    assert scan.sessions[0].directory == project


def test_session_meta_uses_model_provider_from_codex_config(
    codex_home: Path, project: Path
) -> None:
    """When config.toml configures a custom model_provider, session_meta records it."""
    codex_home.mkdir(parents=True, exist_ok=True)
    (codex_home / "config.toml").write_text(
        'model_provider = "my-provider"\n', encoding="utf-8"
    )

    CodexSessionWriter(codex_home, name_setter=_noop_name_setter).write(
        sample_conversation(project),
        title="Handoff from claude : src-1",
        provenance=PROVENANCE,
        model=None,
        handoff_time=T2,
        agent_version="0.177.3",
    )

    _, records = _read_rollout(codex_home)
    assert records[0]["payload"]["model_provider"] == "my-provider"


def test_model_option_is_written_into_turn_context(
    codex_home: Path, project: Path
) -> None:
    """AC11 (R20): passing --model records it unchanged in turn_context."""
    writer = CodexSessionWriter(codex_home, name_setter=_noop_name_setter)

    writer.write(
        sample_conversation(project),
        title="Handoff from claude : src-1",
        provenance=PROVENANCE,
        model="custom-codex-model",
        handoff_time=T2,
        agent_version="0.177.3",
    )

    _, records = _read_rollout(codex_home)
    turn_contexts = [r for r in records if r["type"] == "turn_context"]
    assert len(turn_contexts) == 1
    assert turn_contexts[0]["payload"]["model"] == "custom-codex-model"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits")
def test_written_rollout_is_user_only_0o600(codex_home: Path, project: Path) -> None:
    """AC15 (R27): any written file holding session content has mode 0o600 on macOS/Linux."""
    writer = CodexSessionWriter(codex_home, name_setter=_noop_name_setter)

    writer.write(
        sample_conversation(project),
        title="Handoff from claude : src-1",
        provenance=PROVENANCE,
        model=None,
        handoff_time=T2,
        agent_version="0.177.3",
    )

    path, _ = _read_rollout(codex_home)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


class _FailingWriter:
    def __init__(self, wrapped: IO[Any], *, fail_on_write: int) -> None:
        self._wrapped = wrapped
        self._fail_on_write = fail_on_write
        self._writes = 0

    def write(self, data: str) -> int:
        self._writes += 1
        if self._writes == self._fail_on_write:
            raise OSError("Disk error")
        return self._wrapped.write(data)

    def __enter__(self) -> _FailingWriter:
        return self

    def __exit__(self, *args: object) -> None:
        self._wrapped.close()


def test_partial_write_failure_removes_partial_file(
    codex_home: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC14 (R25): a write failing partway deletes the partial file and reports write_failed."""
    real_fdopen = os.fdopen

    def failing_fdopen(
        fd: int,
        mode: str = "r",
        encoding: str | None = None,
        newline: str | None = None,
    ) -> _FailingWriter:
        return _FailingWriter(
            real_fdopen(fd, mode, encoding=encoding, newline=newline),
            fail_on_write=3,
        )

    monkeypatch.setattr("warmpass.agents.codex.writer.os.fdopen", failing_fdopen)

    with pytest.raises(HandoffError) as exc_info:
        CodexSessionWriter(codex_home, name_setter=_noop_name_setter).write(
            sample_conversation(project),
            title="Handoff from claude : src-1",
            provenance=PROVENANCE,
            model=None,
            handoff_time=T2,
            agent_version="0.177.3",
        )

    assert exc_info.value.code is HandoffErrorCode.WRITE_FAILED
    assert exc_info.value.leftover_paths == ()
    assert list(codex_home.rglob("rollout-*.jsonl")) == []


def test_partial_write_and_failed_cleanup_reports_leftover_path(
    codex_home: Path, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC14 (R25): when partial-file removal also fails, leftover paths are reported."""
    real_fdopen = os.fdopen

    def failing_fdopen(
        fd: int,
        mode: str = "r",
        encoding: str | None = None,
        newline: str | None = None,
    ) -> _FailingWriter:
        return _FailingWriter(
            real_fdopen(fd, mode, encoding=encoding, newline=newline),
            fail_on_write=1,
        )

    monkeypatch.setattr("warmpass.agents.codex.writer.os.fdopen", failing_fdopen)

    def fail_unlink(self: Path, *, missing_ok: bool = False) -> None:
        raise OSError("Permission denied")

    monkeypatch.setattr(Path, "unlink", fail_unlink)

    with pytest.raises(HandoffError) as exc_info:
        CodexSessionWriter(codex_home, name_setter=_noop_name_setter).write(
            sample_conversation(project),
            title="Handoff from claude : src-1",
            provenance=PROVENANCE,
            model=None,
            handoff_time=T2,
            agent_version="0.177.3",
        )

    assert exc_info.value.code is HandoffErrorCode.WRITE_FAILED
    assert len(exc_info.value.leftover_paths) == 1
    assert exc_info.value.leftover_paths[0].exists()


def test_failed_name_setter_cleans_up_rollout_and_raises_write_failed(
    codex_home: Path, project: Path
) -> None:
    """R25 & R32: if naming the new Codex session fails, the rollout file is removed."""

    def boom(*, thread_id: str, name: str, cwd: Path) -> None:
        raise OSError("app-server failed")

    writer = CodexSessionWriter(codex_home, name_setter=boom)

    with pytest.raises(HandoffError) as exc_info:
        writer.write(
            sample_conversation(project),
            title="Handoff from claude : Auth refactor",
            provenance=PROVENANCE,
            model=None,
            handoff_time=T2,
            agent_version="0.177.3",
        )

    assert exc_info.value.code is HandoffErrorCode.WRITE_FAILED
    assert list(codex_home.rglob("rollout-*.jsonl")) == []


def test_set_codex_thread_name_speaks_jsonrpc_without_name_in_argv(
    codex_home: Path, project: Path, tmp_path: Path
) -> None:
    """R26 & R32: set_codex_thread_name sends thread/name/set via stdio JSON-RPC, not argv."""
    codex_home.mkdir(parents=True, exist_ok=True)
    record_file = tmp_path / "rpc_seen.json"
    stand_in = tmp_path / "fake_codex.py"
    stand_in.write_text(
        "\n".join(
            [
                "import json, os, sys",
                f"out_path = {str(record_file)!r}",
                "seen = {'argv': sys.argv[1:], 'codex_home': os.environ.get('CODEX_HOME'), 'messages': []}",
                "for line in sys.stdin:",
                "    msg = json.loads(line)",
                "    seen['messages'].append(msg)",
                "    if msg.get('method') == 'initialize':",
                "        print(json.dumps({'id': msg['id'], 'result': {}}), flush=True)",
                "    elif msg.get('method') == 'thread/name/set':",
                "        print(json.dumps({'id': msg['id'], 'result': {}}), flush=True)",
                "with open(out_path, 'w', encoding='utf-8') as f:",
                "    json.dump(seen, f)",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    set_codex_thread_name(
        codex_home=codex_home,
        cwd=project,
        thread_id="tid-123",
        name="My Secret Title",
        command=[sys.executable, str(stand_in)],
    )

    recorded = json.loads(record_file.read_text(encoding="utf-8"))
    assert "My Secret Title" not in " ".join(recorded["argv"])
    assert recorded["codex_home"] == str(codex_home)
    assert [m["method"] for m in recorded["messages"]] == [
        "initialize",
        "initialized",
        "thread/name/set",
    ]
    assert recorded["messages"][2]["params"] == {
        "threadId": "tid-123",
        "name": "My Secret Title",
    }
