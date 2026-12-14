"""End-to-end tests of `warmpass handoff run --from claude --to codex` (S2)."""

import json
import logging
import os
import stat
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from subprocess import CompletedProcess
from typing import IO, Any

import pytest
from typer.testing import CliRunner

from tests.support.session_stores import (
    claude_assistant,
    claude_title,
    claude_user,
    seed_session,
    write_claude_session,
)
from warmpass import process
from warmpass.agents.codex.sessions import CodexSessionStore
from warmpass.cli.main import app
from warmpass.handoff.models import HandoffAgent

runner = CliRunner()

OLDER_ID = "11111111-1111-4111-8111-111111111111"
NEWER_ID = "22222222-2222-4222-8222-222222222222"
OTHER_DIR_ID = "33333333-3333-4333-8333-333333333333"

T1 = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 11, 18, 0, tzinfo=UTC)
T3 = datetime(2026, 12, 11, 18, 5, tzinfo=UTC)


@dataclass
class FakeVersionedAgents:
    """Fake subprocess boundary answering `--version` per agent executable."""

    versions: dict[str, str] = field(
        default_factory=lambda: {
            "claude": "2.1.332 (Claude Code)\n",
            "codex": "codex-cli 0.177.3\n",
        }
    )
    missing: set[str] = field(default_factory=set)
    calls: list[list[str]] = field(default_factory=list)
    named_threads: list[tuple[str, str]] = field(default_factory=list)

    def __call__(self, command: list[str], **options: object) -> CompletedProcess[str]:
        self.calls.append(list(command))
        executable = command[0]
        if executable in self.missing:
            raise FileNotFoundError(executable)
        stdout = self.versions.get(executable, "")
        completed = CompletedProcess(command, 0, stdout, "")
        if options.get("check"):
            completed.check_returncode()
        return completed


@pytest.fixture
def home() -> Path:
    return Path.home()


@pytest.fixture
def directories(tmp_path: Path) -> tuple[Path, Path]:
    alpha = tmp_path / "work" / "alpha"
    beta = tmp_path / "work" / "beta"
    alpha.mkdir(parents=True)
    beta.mkdir(parents=True)
    return alpha.resolve(), beta.resolve()


@pytest.fixture
def fake_agents(monkeypatch: pytest.MonkeyPatch) -> FakeVersionedAgents:
    fake = FakeVersionedAgents()
    monkeypatch.setattr(process.subprocess, "run", fake)

    def record_thread_name(
        *,
        codex_home: Path,
        cwd: Path,
        thread_id: str,
        name: str,
        command: list[str] | None = None,
        timeout_seconds: int = 15,
    ) -> None:
        fake.named_threads.append((thread_id, name))

    monkeypatch.setattr(
        "warmpass.agents.codex.writer.set_codex_thread_name", record_thread_name
    )
    return fake


def _row(uuid: str, parent: str | None, record: dict[str, object]) -> dict[str, object]:
    return {**record, "uuid": uuid, "parentUuid": parent}


def _codex_rollouts(home: Path) -> list[Path]:
    return sorted((home / ".codex" / "sessions").rglob("rollout-*.jsonl"))


# JSON dicts returned by json.loads have dynamic nested values in rollout assertions.
def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_run_without_session_uses_newest_in_current_dir_and_names_it(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC4 & AC12: newest session in current directory is chosen by default; no model call is issued."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=OLDER_ID,
        cwd=alpha,
        prompt="Older task",
        started=T1,
        last_activity=T1,
    )
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Newer task",
        started=T2,
        last_activity=T3,
    )

    result = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex"], input=""
    )

    assert result.exit_code == 0, result.output
    assert NEWER_ID in result.stdout
    assert "default" in result.stdout.lower()
    assert "codex resume " in result.stdout
    assert "desktop" in result.stdout.lower()
    assert fake_agents.calls == [["claude", "--version"], ["codex", "--version"]]


def test_run_with_unknown_session_fails_with_candidates_and_writes_nothing(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC5 & AC16: unknown --session exits 1 with no_session, lists candidates, and writes nothing."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Available session",
        started=T2,
        last_activity=T3,
    )

    text = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "claude",
            "--to",
            "codex",
            "--session",
            "missing-id",
        ],
        input="",
    )
    as_json = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "claude",
            "--to",
            "codex",
            "--session",
            "missing-id",
            "--json",
        ],
        input="",
    )

    assert text.exit_code == 1
    assert text.stdout == ""
    assert NEWER_ID in text.stderr
    assert "warmpass handoff run" in text.stderr
    assert as_json.exit_code == 1
    payload = json.loads(as_json.stdout)
    assert payload["code"] == "no_session"
    assert [c["id"] for c in payload["candidates"]] == [NEWER_ID]
    assert "warmpass handoff run" in payload["retry_command"]
    assert _codex_rollouts(home) == []


def test_run_with_no_session_in_directory_prints_list_all_dirs_and_writes_nothing(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC5 & AC16: no session in current directory exits 1 with no_session and list --all-dirs."""
    alpha, beta = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=OTHER_DIR_ID,
        cwd=beta,
        prompt="Elsewhere",
        started=T2,
        last_activity=T3,
    )

    text = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex"], input=""
    )
    as_json = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )

    assert text.exit_code == 1
    assert "warmpass handoff list --from claude --all-dirs" in text.stderr
    assert as_json.exit_code == 1
    payload = json.loads(as_json.stdout)
    assert payload["code"] == "no_session"
    assert payload["retry_command"] == "warmpass handoff list --from claude --all-dirs"
    assert _codex_rollouts(home) == []


def test_same_agent_fails_before_reading_or_running_anything(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC6 & AC16: --from claude --to claude exits 1 with same_agent before probing or reading."""
    monkeypatch.chdir(directories[0])

    text = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "claude"], input=""
    )
    as_json = runner.invoke(
        app,
        ["handoff", "run", "--from", "claude", "--to", "claude", "--json"],
        input="",
    )

    assert text.exit_code == 1
    assert text.stdout == ""
    assert "same" in text.stderr.lower()
    assert as_json.exit_code == 1
    assert json.loads(as_json.stdout)["code"] == "same_agent"
    assert fake_agents.calls == []


def test_converts_rich_history_with_provenance_counts_and_source_unchanged(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC7, AC10, AC16: full conversion preserves order, counts, provenance, and leaves source untouched."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    source_path = write_claude_session(
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        records=[
            _row(
                "u1",
                None,
                claude_user(
                    [
                        {"type": "text", "text": "Fix the test"},
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": "AA==",
                            },
                        },
                    ],
                    cwd=alpha,
                    at=T1,
                    session_id=NEWER_ID,
                ),
            ),
            _row(
                "s1",
                "u1",
                {
                    "type": "system",
                    "subtype": "compact_boundary",
                    "content": "Prior context compacted",
                    "cwd": str(alpha),
                    "timestamp": "2026-12-10T09:00:10Z",
                    "isSidechain": False,
                    "sessionId": NEWER_ID,
                },
            ),
            _row(
                "a1",
                "s1",
                {
                    **claude_assistant("", cwd=alpha, at=T2, session_id=NEWER_ID),
                    "message": {
                        "model": "claude-test",
                        "id": "msg_1",
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "Check logs first."},
                            {
                                "type": "tool_use",
                                "id": "call_1",
                                "name": "Bash",
                                "input": {"command": "pytest"},
                            },
                        ],
                        "stop_reason": "tool_use",
                    },
                },
            ),
            _row(
                "u2",
                "a1",
                claude_user(
                    [
                        {
                            "type": "tool_result",
                            "tool_use_id": "call_1",
                            "content": "all good",
                            "is_error": False,
                        }
                    ],
                    cwd=alpha,
                    at=T2,
                    session_id=NEWER_ID,
                ),
            ),
            _row(
                "a2",
                "u2",
                claude_assistant("Fixed!", cwd=alpha, at=T3, session_id=NEWER_ID),
            ),
        ],
    )
    before_bytes = source_path.read_bytes()

    result = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )

    assert result.exit_code == 0, result.output
    assert source_path.read_bytes() == before_bytes

    payload = json.loads(result.stdout)
    assert payload["source_session_id"] == NEWER_ID
    assert payload["source_picked_by_default"] is True
    assert payload["rendered_as_text_count"] == 2
    assert payload["dropped_count"] == 1
    assert payload["in_progress_turn_left_out"] is False
    assert payload["resume_command"] == f"codex resume {payload['target_session_id']}"

    (rollout_path,) = _codex_rollouts(home)
    records = _read_jsonl(rollout_path)
    completed = [
        r["payload"]["item"]
        for r in records
        if r["type"] == "event_msg" and r["payload"]["type"] == "item_completed"
    ]
    assert NEWER_ID in completed[0]["content"][0]["text"]
    assert "claude" in completed[0]["content"][0]["text"]
    assert "2" in completed[0]["content"][0]["text"]
    assert "1" in completed[0]["content"][0]["text"]
    assert [i["type"] for i in completed[1:]] == [
        "UserMessage",
        "UserMessage",
        "AgentMessage",
        "AgentMessage",
        "McpToolCall",
        "AgentMessage",
    ]


def test_in_progress_last_turn_is_left_out_and_reported(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC8 & AC16: unresolved last turn is omitted and output notes it was left out."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    write_claude_session(
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        records=[
            _row(
                "u1",
                None,
                claude_user("Completed turn", cwd=alpha, at=T1, session_id=NEWER_ID),
            ),
            _row(
                "a1",
                "u1",
                claude_assistant("Done", cwd=alpha, at=T1, session_id=NEWER_ID),
            ),
            _row(
                "u2",
                "a1",
                claude_user("Running tool now", cwd=alpha, at=T2, session_id=NEWER_ID),
            ),
            _row(
                "a2",
                "u2",
                {
                    **claude_assistant("", cwd=alpha, at=T3, session_id=NEWER_ID),
                    "message": {
                        "model": "claude-test",
                        "id": "msg_2",
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "tool_use",
                                "id": "call_pending",
                                "name": "Bash",
                                "input": {"command": "sleep 99"},
                            }
                        ],
                        "stop_reason": "tool_use",
                    },
                },
            ),
        ],
    )

    text = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex"], input=""
    )
    as_json = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )

    assert text.exit_code == 0, text.output
    assert "in-progress" in text.stdout.lower()
    assert json.loads(as_json.stdout)["in_progress_turn_left_out"] is True
    for rollout in _codex_rollouts(home):
        raw = rollout.read_text(encoding="utf-8")
        assert "Completed turn" in raw
        assert "Running tool now" not in raw
        assert "sleep 99" not in raw


def test_transfers_large_history_without_truncation(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC9 (R14): a history exceeding typical context windows transfers every completed turn."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    turn_count = 120
    chunk = "x" * 10_000  # ~2.4 MB total across 120 turns
    records: list[dict[str, object]] = []
    parent: str | None = None
    for index in range(turn_count):
        at = T1 + timedelta(seconds=index * 2)
        u_id = f"u-{index}"
        a_id = f"a-{index}"
        records.append(
            _row(
                u_id,
                parent,
                claude_user(
                    f"TURN-USER-{index} {chunk}", cwd=alpha, at=at, session_id=NEWER_ID
                ),
            )
        )
        records.append(
            _row(
                a_id,
                u_id,
                claude_assistant(
                    f"TURN-ASST-{index} {chunk}",
                    cwd=alpha,
                    at=at + timedelta(seconds=1),
                    session_id=NEWER_ID,
                ),
            )
        )
        parent = a_id
    write_claude_session(home, session_id=NEWER_ID, cwd=alpha, records=records)

    result = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )

    assert result.exit_code == 0, result.output
    (rollout,) = _codex_rollouts(home)
    raw = rollout.read_text(encoding="utf-8")
    assert "TURN-USER-0 " in raw
    assert f"TURN-USER-{turn_count - 1} " in raw
    assert f"TURN-ASST-{turn_count - 1} " in raw


def test_two_runs_create_distinct_sessions_and_preserve_model_option(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC11 (R16, R20, R21, R22): two runs create distinct target sessions, one with --model."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Repeat me",
        started=T2,
        last_activity=T3,
    )

    first = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )
    second = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "claude",
            "--to",
            "codex",
            "--model",
            "my-target-model",
            "--json",
        ],
        input="",
    )

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    first_data = json.loads(first.stdout)
    second_data = json.loads(second.stdout)
    assert first_data["target_session_id"] != second_data["target_session_id"]
    assert (
        first_data["resume_command"]
        == f"codex resume {first_data['target_session_id']}"
    )
    assert (
        second_data["resume_command"]
        == f"codex resume {second_data['target_session_id']}"
    )
    assert first_data["model"] is None
    assert second_data["model"] == "my-target-model"

    rollouts = _codex_rollouts(home)
    assert len(rollouts) == 2
    by_id = {
        _read_jsonl(path)[0]["payload"]["id"]: _read_jsonl(path) for path in rollouts
    }
    assert all(recs[0]["payload"]["cwd"] == str(alpha) for recs in by_id.values())
    assert not any(
        r["type"] == "turn_context" for r in by_id[first_data["target_session_id"]]
    )
    model_contexts = [
        r
        for r in by_id[second_data["target_session_id"]]
        if r["type"] == "turn_context"
    ]
    assert len(model_contexts) == 1
    assert model_contexts[0]["payload"]["model"] == "my-target-model"

    listed_ids = {s.id for s in CodexSessionStore(home / ".codex").scan().sessions}
    assert listed_ids == {
        first_data["target_session_id"],
        second_data["target_session_id"],
    }


def test_unsupported_agent_version_fails_before_writing(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC13 & AC16 (R23): unsupported version exits 1 with unsupported_version and writes nothing."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    fake_agents.versions["codex"] = "codex-cli 2.0.0\n"
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Hi",
        started=T2,
        last_activity=T3,
    )

    result = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["code"] == "unsupported_version"
    assert "codex" in payload["message"]
    assert "2.0.0" in payload["message"]
    assert _codex_rollouts(home) == []


def test_missing_agent_fails_with_agent_not_installed(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC13 & AC16: missing target executable fails with agent_not_installed."""
    monkeypatch.chdir(directories[0])
    fake_agents.missing.add("codex")

    result = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["code"] == "agent_not_installed"
    assert "codex" in payload["message"]


def test_unreadable_source_fails_without_modifying_source_or_target(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC10, AC13, AC16 (R24): unreadable source exits 1 with unreadable_session naming agent & version."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    broken = home / ".claude" / "projects" / "-alpha" / f"{NEWER_ID}.jsonl"
    broken.parent.mkdir(parents=True)
    raw = '{"type": "user", "cwd": 42}\n'
    broken.write_text(raw, encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "claude",
            "--to",
            "codex",
            "--session",
            NEWER_ID,
            "--json",
        ],
        input="",
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["code"] == "unreadable_session"
    assert "claude" in payload["message"]
    assert "2.1.332" in payload["message"]
    assert broken.read_text(encoding="utf-8") == raw
    assert _codex_rollouts(home) == []


def test_missing_source_directory_fails_with_directory_missing(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC13 & AC16 (R30): deleted source directory fails with directory_missing before target write."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    gone = tmp_path / "deleted-project"
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=OTHER_DIR_ID,
        cwd=gone,
        prompt="Was here",
        started=T2,
        last_activity=T3,
    )

    result = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "claude",
            "--to",
            "codex",
            "--session",
            OTHER_DIR_ID,
            "--json",
        ],
        input="",
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["code"] == "directory_missing"
    assert str(gone) in payload["message"]
    assert _codex_rollouts(home) == []


def test_partial_write_failure_cleans_up_and_reports_leftovers_when_cleanup_fails(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC14 & AC16 (R25): failed write cleans up, or reports leftover paths if cleanup also fails."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Hi",
        started=T2,
        last_activity=T3,
    )
    real_fdopen = os.fdopen

    class BoomWriter:
        def __init__(self, wrapped: IO[Any]) -> None:
            self._wrapped = wrapped

        def write(self, data: str) -> int:
            raise OSError("Disk full")

        def __enter__(self) -> BoomWriter:
            return self

        def __exit__(self, *args: object) -> None:
            self._wrapped.close()

    def failing_fdopen(
        fd: int,
        mode: str = "r",
        encoding: str | None = None,
        newline: str | None = None,
    ) -> BoomWriter:
        return BoomWriter(real_fdopen(fd, mode, encoding=encoding, newline=newline))

    monkeypatch.setattr("warmpass.agents.codex.writer.os.fdopen", failing_fdopen)

    cleaned = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )
    assert cleaned.exit_code == 1
    cleaned_payload = json.loads(cleaned.stdout)
    assert cleaned_payload["code"] == "write_failed"
    assert cleaned_payload["leftover_paths"] == []
    assert _codex_rollouts(home) == []

    def fail_unlink(self: Path, *, missing_ok: bool = False) -> None:
        raise OSError("Cannot remove")

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    leftover = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex", "--json"], input=""
    )
    assert leftover.exit_code == 1
    leftover_payload = json.loads(leftover.stdout)
    assert leftover_payload["code"] == "write_failed"
    assert len(leftover_payload["leftover_paths"]) == 1


def test_no_session_content_in_logs_or_argv_and_target_file_is_0o600(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC15 (R26, R27): session content never appears in logs or argv, and file mode is 0o600."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    secret = "SUPER-SECRET-CONVERSATION-TOKEN-4242"
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt=f"Never log {secret}",
        started=T2,
        last_activity=T3,
    )

    with caplog.at_level(logging.DEBUG):
        result = runner.invoke(
            app, ["handoff", "run", "--from", "claude", "--to", "codex"], input=""
        )

    assert result.exit_code == 0, result.output
    assert secret not in caplog.text
    assert secret not in result.stderr
    assert secret not in result.stdout
    assert all(secret not in arg for call in fake_agents.calls for arg in call)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file mode bits")
def test_target_session_file_has_mode_0o600(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC15 (R27): written target session file holding content has mode 0o600 on POSIX."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Private prompt",
        started=T2,
        last_activity=T3,
    )

    result = runner.invoke(
        app, ["handoff", "run", "--from", "claude", "--to", "codex"], input=""
    )

    assert result.exit_code == 0, result.output
    (rollout,) = _codex_rollouts(home)
    assert stat.S_IMODE(rollout.stat().st_mode) == 0o600


def test_named_and_unnamed_claude_sessions_set_expected_codex_target_names(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R32: target name is 'Handoff from claude : <title>' if named, else ': <session-id>'."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    write_claude_session(
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        records=[
            _row(
                "u1",
                None,
                claude_user("Refactor auth", cwd=alpha, at=T2, session_id=NEWER_ID),
            ),
            claude_title("Auth Refactor", session_id=NEWER_ID),
            _row(
                "a1",
                "u1",
                claude_assistant("Done.", cwd=alpha, at=T3, session_id=NEWER_ID),
            ),
        ],
    )
    seed_session(
        HandoffAgent.CLAUDE,
        home,
        session_id=OLDER_ID,
        cwd=alpha,
        prompt="Unnamed session",
        started=T1,
        last_activity=T1,
    )

    named_res = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "claude",
            "--to",
            "codex",
            "--session",
            NEWER_ID,
            "--json",
        ],
        input="",
    )
    unnamed_res = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "claude",
            "--to",
            "codex",
            "--session",
            OLDER_ID,
            "--json",
        ],
        input="",
    )

    assert named_res.exit_code == 0, named_res.output
    assert unnamed_res.exit_code == 0, unnamed_res.output
    named_tid = json.loads(named_res.stdout)["target_session_id"]
    unnamed_tid = json.loads(unnamed_res.stdout)["target_session_id"]
    assert fake_agents.named_threads == [
        (named_tid, "Handoff from claude : Auth Refactor"),
        (unnamed_tid, f"Handoff from claude : {OLDER_ID}"),
    ]
