"""Builders for fake Claude Code and Codex session stores under a test's home.

Record shapes follow what the agents write on disk (see docs/handoff/research):
only the fields Warmpass reads, plus a few unrelated ones so readers prove they
tolerate extra fields and record types.
"""

import json
import re
from compression import zstd
from datetime import datetime
from pathlib import Path

from warmpass.handoff.models import HandoffAgent

type Record = dict[str, object]


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def write_jsonl(path: Path, records: list[Record]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(record) + "\n" for record in records)
    path.write_text(text, encoding="utf-8", newline="")
    return path


# Claude Code


def claude_user(
    content: str | list[Record],
    *,
    cwd: Path | str,
    at: datetime,
    session_id: str,
    is_meta: bool = False,
    is_sidechain: bool = False,
) -> Record:
    record: Record = {
        "parentUuid": None,
        "isSidechain": is_sidechain,
        "userType": "external",
        "cwd": str(cwd),
        "sessionId": session_id,
        "version": "2.1.335",
        "gitBranch": "main",
        "type": "user",
        "message": {"role": "user", "content": content},
        "uuid": f"u-{at.timestamp()}",
        "timestamp": _iso(at),
        "promptId": "p-1",
    }
    if is_meta:
        record["isMeta"] = True
    return record


def claude_assistant(
    text: str, *, cwd: Path | str, at: datetime, session_id: str
) -> Record:
    return {
        "parentUuid": "u-1",
        "isSidechain": False,
        "userType": "external",
        "cwd": str(cwd),
        "sessionId": session_id,
        "version": "2.1.335",
        "type": "assistant",
        "message": {
            "model": "claude-test",
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
        },
        "requestId": "req_1",
        "uuid": f"a-{at.timestamp()}",
        "timestamp": _iso(at),
    }


def claude_title(title: str, *, session_id: str) -> Record:
    return {"type": "custom-title", "customTitle": title, "sessionId": session_id}


def claude_metadata(*, session_id: str) -> Record:
    """A record type Warmpass does not read; it carries no timestamp or cwd."""
    return {"type": "atis-latch", "atis": "opaque", "sessionId": session_id}


def write_claude_session(
    home: Path, *, session_id: str, cwd: Path | str, records: list[Record]
) -> Path:
    bucket = re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
    path = home / ".claude" / "projects" / bucket / f"{session_id}.jsonl"
    return write_jsonl(path, records)


# Codex


def codex_meta(
    *,
    session_id: str,
    cwd: Path | str,
    at: datetime,
    source: str | Record = "vscode",
) -> Record:
    return {
        "timestamp": _iso(at),
        "type": "session_meta",
        "ordinal": 0,
        "payload": {
            "id": session_id,
            "session_id": session_id,
            "timestamp": _iso(at),
            "cwd": str(cwd),
            "originator": "Codex Desktop",
            "cli_version": "0.174.0",
            "source": source,
            "thread_source": "user",
            "history_mode": "paginated",
        },
    }


def codex_user_message(text: str, *, at: datetime) -> Record:
    return {
        "timestamp": _iso(at),
        "type": "event_msg",
        "ordinal": 1,
        "payload": {
            "type": "item_completed",
            "thread_id": "t",
            "turn_id": "turn-1",
            "item": {
                "type": "UserMessage",
                "id": "item-1",
                "content": [{"type": "text", "text": text, "text_elements": []}],
            },
        },
    }


def codex_injected_context(text: str, *, at: datetime) -> Record:
    """A model-visible user-role item that the user never typed."""
    return {
        "timestamp": _iso(at),
        "type": "response_item",
        "ordinal": 1,
        "payload": {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": text}],
        },
    }


def codex_agent_message(text: str, *, at: datetime) -> Record:
    return {
        "timestamp": _iso(at),
        "type": "response_item",
        "ordinal": 2,
        "payload": {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": text}],
        },
    }


def write_codex_session(
    home: Path,
    *,
    session_id: str,
    started: datetime,
    records: list[Record],
    compressed: bool = False,
) -> Path:
    day = home / ".codex" / "sessions" / started.strftime("%Y/%m/%d")
    name = f"rollout-{started.strftime('%Y-%m-%dT%H-%M-%S')}-{session_id}.jsonl"
    path = write_jsonl(day / name, records)
    if not compressed:
        return path
    compressed_path = path.with_name(name + ".zst")
    compressed_path.write_bytes(zstd.compress(path.read_bytes()))
    path.unlink()
    return compressed_path


def write_codex_thread_names(home: Path, names: list[tuple[str, str]]) -> Path:
    return write_jsonl(
        home / ".codex" / "session_index.jsonl",
        [
            {
                "id": session_id,
                "thread_name": name,
                "updated_at": "2026-12-11T10:00:00Z",
            }
            for session_id, name in names
        ],
    )


# Either agent


def seed_session(
    agent: HandoffAgent,
    home: Path,
    *,
    session_id: str,
    cwd: Path,
    prompt: str,
    started: datetime,
    last_activity: datetime,
) -> None:
    """Write one completed exchange: a prompt at `started`, a reply at `last_activity`."""
    match agent:
        case HandoffAgent.CLAUDE:
            write_claude_session(
                home,
                session_id=session_id,
                cwd=cwd,
                records=[
                    claude_user(prompt, cwd=cwd, at=started, session_id=session_id),
                    claude_assistant(
                        "Done.", cwd=cwd, at=last_activity, session_id=session_id
                    ),
                ],
            )
        case HandoffAgent.CODEX:
            write_codex_session(
                home,
                session_id=session_id,
                started=started,
                records=[
                    codex_meta(session_id=session_id, cwd=cwd, at=started),
                    codex_user_message(prompt, at=started),
                    codex_agent_message("Done.", at=last_activity),
                ],
            )


def seed_malformed_session(
    agent: HandoffAgent, home: Path, *, session_id: str, payload: str
) -> Path:
    """Write a structurally invalid session file carrying `payload` in its fields."""
    match agent:
        case HandoffAgent.CLAUDE:
            return write_jsonl(
                home / ".claude" / "projects" / "-broken" / f"{session_id}.jsonl",
                [{"type": "user", "cwd": 7, "secret": payload}],
            )
        case HandoffAgent.CODEX:
            return write_jsonl(
                home
                / ".codex"
                / "sessions"
                / "2026"
                / "12"
                / "10"
                / f"rollout-2026-12-10T09-00-00-{session_id}.jsonl",
                [
                    {
                        "timestamp": "2026-12-11T09:00:00Z",
                        "type": "session_meta",
                        "payload": {"id": 7, "secret": payload},
                    }
                ],
            )
