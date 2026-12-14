"""End-to-end tests of `warmpass handoff run --from codex --to claude` (S3)."""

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
    codex_agent_message,
    codex_meta,
    codex_user_message,
    seed_session,
    write_codex_session,
    write_codex_thread_names,
)
from warmpass import process
from warmpass.agents.claude.sessions import ClaudeSessionStore
from warmpass.cli.main import app
from warmpass.handoff.models import HandoffAgent

runner = CliRunner()

OLDER_ID = "019b0a52-2f0e-7a51-9d55-6f1c1b8a9e01"
NEWER_ID = "019b0a52-2f0e-7a51-9d55-6f1c1b8a9e02"
OTHER_DIR_ID = "019b0a52-2f0e-7a51-9d55-6f1c1b8a9e03"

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
    return fake


def _claude_sessions(home: Path) -> list[Path]:
    return sorted((home / ".claude" / "projects").glob("*/*.jsonl"))


# JSON dicts returned by json.loads have dynamic nested values in transcript assertions.
def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def test_run_without_session_uses_newest_in_current_dir_and_names_it(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC4 & AC12: newest Codex session in current directory is chosen by default; no model call is issued."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=OLDER_ID,
        cwd=alpha,
        prompt="Older task",
        started=T1,
        last_activity=T1,
    )
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Newer task",
        started=T2,
        last_activity=T3,
    )

    result = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude"], input=""
    )

    assert result.exit_code == 0, result.output
    assert NEWER_ID in result.stdout
    assert "default" in result.stdout.lower()
    assert "claude --resume " in result.stdout
    assert "claude desktop" in result.stdout.lower()
    assert fake_agents.calls == [["codex", "--version"], ["claude", "--version"]]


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
        HandoffAgent.CODEX,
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
            "codex",
            "--to",
            "claude",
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
            "codex",
            "--to",
            "claude",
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
    assert _claude_sessions(home) == []


def test_run_with_no_session_in_directory_prints_list_all_dirs_and_writes_nothing(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC5 & AC16: no Codex session in current directory exits 1 with no_session and list --all-dirs."""
    alpha, beta = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=OTHER_DIR_ID,
        cwd=beta,
        prompt="Elsewhere",
        started=T2,
        last_activity=T3,
    )

    text = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude"], input=""
    )
    as_json = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )

    assert text.exit_code == 1
    assert "warmpass handoff list --from codex --all-dirs" in text.stderr
    assert as_json.exit_code == 1
    payload = json.loads(as_json.stdout)
    assert payload["code"] == "no_session"
    assert payload["retry_command"] == "warmpass handoff list --from codex --all-dirs"
    assert _claude_sessions(home) == []


def test_same_agent_fails_before_reading_or_running_anything(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC6 & AC16: --from codex --to codex exits 1 with same_agent before probing or reading."""
    monkeypatch.chdir(directories[0])

    text = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "codex"], input=""
    )
    as_json = runner.invoke(
        app,
        ["handoff", "run", "--from", "codex", "--to", "codex", "--json"],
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
    source_path = write_codex_session(
        home,
        session_id=NEWER_ID,
        started=T1,
        records=[
            codex_meta(session_id=NEWER_ID, cwd=alpha, at=T1),
            {
                "timestamp": _iso(T1),
                "type": "event_msg",
                "payload": {"type": "task_started", "turn_id": "turn-1"},
            },
            {
                "timestamp": _iso(T1),
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "thread_id": NEWER_ID,
                    "turn_id": "turn-1",
                    "item": {
                        "type": "UserMessage",
                        "id": "item-1",
                        "content": [
                            {
                                "type": "text",
                                "text": "Fix the test",
                                "text_elements": [],
                            },
                            {"type": "local_image", "path": "/tmp/bug.png"},
                        ],
                    },
                },
            },
            {
                "timestamp": _iso(T2),
                "type": "event_msg",
                "payload": {
                    "type": "context_compacted",
                    "message": "Prior context compacted",
                },
            },
            {
                "timestamp": _iso(T2),
                "type": "response_item",
                "payload": {
                    "type": "reasoning",
                    "summary": [{"type": "summary_text", "text": "Check logs first."}],
                },
            },
            {
                "timestamp": _iso(T2),
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "arguments": json.dumps({"cmd": "pytest"}),
                    "call_id": "call_1",
                },
            },
            {
                "timestamp": _iso(T2),
                "type": "response_item",
                "payload": {
                    "type": "function_call_output",
                    "call_id": "call_1",
                    "output": "all good",
                },
            },
            codex_agent_message("Fixed!", at=T3),
            {
                "timestamp": _iso(T3),
                "type": "event_msg",
                "payload": {"type": "task_complete", "turn_id": "turn-1"},
            },
        ],
    )
    before_bytes = source_path.read_bytes()

    result = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )

    assert result.exit_code == 0, result.output
    assert source_path.read_bytes() == before_bytes

    payload = json.loads(result.stdout)
    assert payload["source_session_id"] == NEWER_ID
    assert payload["source_picked_by_default"] is True
    assert payload["rendered_as_text_count"] == 2
    assert payload["dropped_count"] == 1
    assert payload["in_progress_turn_left_out"] is False
    assert (
        payload["resume_command"] == f"claude --resume {payload['target_session_id']}"
    )

    (transcript_path,) = _claude_sessions(home)
    records = _read_jsonl(transcript_path)
    linked = [r for r in records if r["type"] in {"user", "assistant"}]
    assert NEWER_ID in linked[0]["message"]["content"]
    assert "codex" in linked[0]["message"]["content"]
    assert "2" in linked[0]["message"]["content"]
    assert "1" in linked[0]["message"]["content"]
    assert linked[1]["message"]["content"] == "Fix the test"
    assert "image" in linked[2]["message"]["content"].lower()
    assert "Prior context compacted" in linked[3]["message"]["content"][0]["text"]
    assert "Check logs first." in linked[4]["message"]["content"][0]["text"]
    assert linked[5]["message"]["content"][0]["type"] == "tool_use"
    assert linked[5]["message"]["content"][0]["name"] == "exec_command"
    assert linked[6]["message"]["content"][0]["type"] == "tool_result"
    assert linked[6]["message"]["content"][0]["content"] == "all good"
    assert linked[7]["message"]["content"][0]["text"] == "Fixed!"


def test_in_progress_last_turn_is_left_out_and_reported(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC8 & AC16: unresolved last turn is omitted and output notes it was left out."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    write_codex_session(
        home,
        session_id=NEWER_ID,
        started=T1,
        records=[
            codex_meta(session_id=NEWER_ID, cwd=alpha, at=T1),
            {
                "timestamp": _iso(T1),
                "type": "event_msg",
                "payload": {"type": "task_started", "turn_id": "turn-1"},
            },
            codex_user_message("Completed turn", at=T1),
            codex_agent_message("Done", at=T1),
            {
                "timestamp": _iso(T1),
                "type": "event_msg",
                "payload": {"type": "task_complete", "turn_id": "turn-1"},
            },
            {
                "timestamp": _iso(T2),
                "type": "event_msg",
                "payload": {"type": "task_started", "turn_id": "turn-2"},
            },
            codex_user_message("Running tool now", at=T2),
            {
                "timestamp": _iso(T3),
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "arguments": json.dumps({"cmd": "sleep 99"}),
                    "call_id": "call_pending",
                },
            },
        ],
    )

    text = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude"], input=""
    )
    as_json = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )

    assert text.exit_code == 0, text.output
    assert "in-progress" in text.stdout.lower()
    assert json.loads(as_json.stdout)["in_progress_turn_left_out"] is True
    for transcript in _claude_sessions(home):
        raw = transcript.read_text(encoding="utf-8")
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
    records: list[dict[str, object]] = [
        codex_meta(session_id=NEWER_ID, cwd=alpha, at=T1)
    ]
    for index in range(turn_count):
        at = T1 + timedelta(seconds=index * 2)
        records.append(codex_user_message(f"TURN-USER-{index} {chunk}", at=at))
        records.append(
            codex_agent_message(
                f"TURN-ASST-{index} {chunk}", at=at + timedelta(seconds=1)
            )
        )
    write_codex_session(home, session_id=NEWER_ID, started=T1, records=records)

    result = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )

    assert result.exit_code == 0, result.output
    (transcript,) = _claude_sessions(home)
    raw = transcript.read_text(encoding="utf-8")
    assert "TURN-USER-0 " in raw
    assert f"TURN-USER-{turn_count - 1} " in raw
    assert f"TURN-ASST-{turn_count - 1} " in raw


def test_two_runs_create_distinct_sessions_and_preserve_model_option(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC11 (R16, R20, R21, R22): two runs create distinct Claude sessions, one with --model."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Repeat me",
        started=T2,
        last_activity=T3,
    )

    first = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )
    second = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "codex",
            "--to",
            "claude",
            "--model",
            "claude-sonnet-4-6",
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
        == f"claude --resume {first_data['target_session_id']}"
    )
    assert (
        second_data["resume_command"]
        == f"claude --resume {second_data['target_session_id']} --model claude-sonnet-4-6"
    )
    assert first_data["model"] is None
    assert second_data["model"] == "claude-sonnet-4-6"

    transcripts = _claude_sessions(home)
    assert len(transcripts) == 2
    by_id = {path.stem: _read_jsonl(path) for path in transcripts}
    assert all(recs[0]["cwd"] == str(alpha) for recs in by_id.values())
    second_assistant_models = {
        r["message"]["model"]
        for r in by_id[second_data["target_session_id"]]
        if r["type"] == "assistant"
    }
    assert second_assistant_models == {"claude-sonnet-4-6"}

    listed_ids = {s.id for s in ClaudeSessionStore(home / ".claude").scan().sessions}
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
    fake_agents.versions["claude"] = "3.0.0 (Claude Code)\n"
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Hi",
        started=T2,
        last_activity=T3,
    )

    result = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["code"] == "unsupported_version"
    assert "claude" in payload["message"]
    assert "3.0.0" in payload["message"]
    assert _claude_sessions(home) == []


def test_missing_agent_fails_with_agent_not_installed(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC13 & AC16: missing target executable fails with agent_not_installed."""
    monkeypatch.chdir(directories[0])
    fake_agents.missing.add("claude")

    result = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["code"] == "agent_not_installed"
    assert "claude" in payload["message"]


def test_unreadable_source_fails_without_modifying_source_or_target(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AC10, AC13, AC16 (R24): unreadable Codex source exits 1 with unreadable_session naming agent & version."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    broken = (
        home
        / ".codex"
        / "sessions"
        / "2026"
        / "12"
        / "11"
        / f"rollout-2026-12-11T18-00-00-{NEWER_ID}.jsonl"
    )
    broken.parent.mkdir(parents=True)
    raw = '{"timestamp": "2026-12-11T18:00:00Z", "type": "session_meta", "payload": {"id": 42}}\n'
    broken.write_text(raw, encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "handoff",
            "run",
            "--from",
            "codex",
            "--to",
            "claude",
            "--session",
            NEWER_ID,
            "--json",
        ],
        input="",
    )

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["code"] == "unreadable_session"
    assert "codex" in payload["message"]
    assert "0.177.3" in payload["message"]
    assert broken.read_text(encoding="utf-8") == raw
    assert _claude_sessions(home) == []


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
        HandoffAgent.CODEX,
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
            "codex",
            "--to",
            "claude",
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
    assert _claude_sessions(home) == []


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
        HandoffAgent.CODEX,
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

    monkeypatch.setattr("warmpass.agents.claude.writer.os.fdopen", failing_fdopen)

    cleaned = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )
    assert cleaned.exit_code == 1
    cleaned_payload = json.loads(cleaned.stdout)
    assert cleaned_payload["code"] == "write_failed"
    assert cleaned_payload["leftover_paths"] == []
    assert _claude_sessions(home) == []

    def fail_unlink(self: Path, *, missing_ok: bool = False) -> None:
        raise OSError("Cannot remove")

    monkeypatch.setattr(Path, "unlink", fail_unlink)
    leftover = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude", "--json"], input=""
    )
    assert leftover.exit_code == 1
    leftover_payload = json.loads(leftover.stdout)
    assert leftover_payload["code"] == "write_failed"
    assert len(leftover_payload["leftover_paths"]) == 1


def test_no_session_content_in_logs_or_argv(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """AC15 (R26): session content never appears in logs, output, or subprocess arguments."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    secret = "SUPER-SECRET-CODEX-TOKEN-9191"
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt=f"Never log {secret}",
        started=T2,
        last_activity=T3,
    )

    with caplog.at_level(logging.DEBUG):
        result = runner.invoke(
            app, ["handoff", "run", "--from", "codex", "--to", "claude"], input=""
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
    """AC15 (R27): written Claude target session file has mode 0o600 on POSIX."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Private prompt",
        started=T2,
        last_activity=T3,
    )

    result = runner.invoke(
        app, ["handoff", "run", "--from", "codex", "--to", "claude"], input=""
    )

    assert result.exit_code == 0, result.output
    (transcript,) = _claude_sessions(home)
    assert stat.S_IMODE(transcript.stat().st_mode) == 0o600


def test_named_and_unnamed_codex_sessions_set_expected_claude_target_names(
    fake_agents: FakeVersionedAgents,
    home: Path,
    directories: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R32: target Claude session name is 'Handoff from codex : <title>' if named, else ': <session-id>'."""
    alpha, _ = directories
    monkeypatch.chdir(alpha)
    seed_session(
        HandoffAgent.CODEX,
        home,
        session_id=NEWER_ID,
        cwd=alpha,
        prompt="Refactor auth",
        started=T2,
        last_activity=T3,
    )
    write_codex_thread_names(home, [(NEWER_ID, "Auth Refactor")])
    seed_session(
        HandoffAgent.CODEX,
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
            "codex",
            "--to",
            "claude",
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
            "codex",
            "--to",
            "claude",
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

    by_id = {
        s.id: s.title for s in ClaudeSessionStore(home / ".claude").scan().sessions
    }
    assert by_id[named_tid] == "Handoff from codex : Auth Refactor"
    assert by_id[unnamed_tid] == f"Handoff from codex : {OLDER_ID}"
