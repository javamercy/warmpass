"""List source sessions and run a conversation handoff between agents."""

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, assert_never

from warmpass.handoff.base import (
    ConversationReader,
    HandoffError,
    SessionStore,
    TargetSessionWriter,
)
from warmpass.handoff.models import (
    HandoffAgent,
    HandoffErrorCode,
    HandoffResult,
    SessionScan,
    SessionSummary,
)

_MAX_CANDIDATES: Final = 10


def list_sessions(store: SessionStore, *, directory: Path | None) -> SessionScan:
    """Return the store's sessions, newest first, limited to `directory` unless it is None.

    Reads the agent's session files, and resolves directories through the file system.
    """
    scan = store.scan()
    sessions = scan.sessions
    if directory is not None:
        sessions = [s for s in sessions if is_same_directory(s.directory, directory)]
    return SessionScan(
        sessions=sorted(
            sessions, key=lambda session: session.last_activity, reverse=True
        ),
        skipped=scan.skipped,
    )


def is_same_directory(first: Path, second: Path) -> bool:
    """Tell whether two paths name the same directory once symlinks and case rules apply."""
    return os.path.normcase(first.resolve()) == os.path.normcase(second.resolve())


def build_resume_command(
    target_agent: HandoffAgent,
    session_id: str,
    *,
    model: str | None = None,
) -> str:
    """Return the exact CLI command that opens the new target session."""
    match target_agent:
        case HandoffAgent.CODEX:
            return f"codex resume {session_id}"
        case HandoffAgent.CLAUDE:
            if model is not None:
                return f"claude --resume {session_id} --model {model}"
            return f"claude --resume {session_id}"
        case _:
            assert_never(target_agent)


def desktop_refresh_note(target_agent: HandoffAgent) -> str:
    """Return the desktop refresh/restart note for the target agent."""
    match target_agent:
        case HandoffAgent.CODEX:
            return "If the Codex desktop app is open, refresh or restart it to see the new session."
        case HandoffAgent.CLAUDE:
            return (
                "If Claude Desktop is open, refresh or restart it and use "
                "'Import Claude Code CLI session' for this folder to open the new session."
            )
        case _:
            assert_never(target_agent)


def format_target_session_name(
    *,
    source_agent: HandoffAgent,
    source_session_id: str,
    source_title: str | None,
) -> str:
    """Build the target session name: `Handoff from <agent> : <title or session ID>`."""
    label = source_title if source_title else source_session_id
    return f"Handoff from {source_agent.value} : {label}"


def format_provenance_note(
    *,
    source_agent: HandoffAgent,
    source_session_id: str,
    handoff_time: datetime,
    rendered_as_text_count: int,
    dropped_count: int,
) -> str:
    """Build the opening provenance note placed at the start of the target history."""
    timestamp = handoff_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return (
        f"[Handoff from {source_agent.value} session {source_session_id} "
        f"at {timestamp}. "
        f"Items rendered as text: {rendered_as_text_count}. "
        f"Items dropped: {dropped_count}.]"
    )


def run_handoff(
    *,
    source_agent: HandoffAgent,
    target_agent: HandoffAgent,
    source_version: str,
    target_version: str,
    source_store: SessionStore,
    source_reader: ConversationReader,
    target_writer: TargetSessionWriter,
    cwd: Path,
    session_id: str | None = None,
    model: str | None = None,
    now: datetime | None = None,
) -> HandoffResult:
    """Convert one source session into a new, idle native target session.

    Writes one new file in the target agent's store and never modifies the source.
    Raises HandoffError with a contract error code on any expected failure.
    """
    if source_agent == target_agent:
        raise HandoffError(
            f"Source and target agent cannot both be '{source_agent.value}'.",
            code=HandoffErrorCode.SAME_AGENT,
        )

    picked_by_default = session_id is None
    if session_id is None:
        local_scan = list_sessions(source_store, directory=cwd)
        if not local_scan.sessions:
            raise HandoffError(
                f"No {source_agent.value} session found for {cwd}.",
                code=HandoffErrorCode.NO_SESSION,
                retry_command=(
                    f"warmpass handoff list --from {source_agent.value} --all-dirs"
                ),
            )
        chosen_id = local_scan.sessions[0].id
    else:
        chosen_id = session_id

    try:
        conversation = source_reader.read(chosen_id, agent_version=source_version)
    except HandoffError as exc:
        if exc.code is HandoffErrorCode.NO_SESSION and session_id is not None:
            candidates = _candidate_sessions(source_store, cwd=cwd)
            retry = (
                f"warmpass handoff run --from {source_agent.value} "
                f"--to {target_agent.value} --session <id>"
            )
            raise HandoffError(
                f"No {source_agent.value} session found with ID '{session_id}'.",
                code=HandoffErrorCode.NO_SESSION,
                candidates=candidates,
                retry_command=retry,
            ) from exc
        raise

    if not conversation.directory.is_dir():
        raise HandoffError(
            f"Source session directory no longer exists: {conversation.directory}",
            code=HandoffErrorCode.DIRECTORY_MISSING,
        )

    handoff_time = (now or datetime.now(UTC)).astimezone(UTC)
    rendered_count = conversation.rendered_as_text_count
    dropped_count = conversation.dropped_count
    provenance = format_provenance_note(
        source_agent=source_agent,
        source_session_id=conversation.session_id,
        handoff_time=handoff_time,
        rendered_as_text_count=rendered_count,
        dropped_count=dropped_count,
    )
    target_title = format_target_session_name(
        source_agent=source_agent,
        source_session_id=conversation.session_id,
        source_title=conversation.title,
    )

    target_session_id = target_writer.write(
        conversation,
        title=target_title,
        provenance=provenance,
        model=model,
        handoff_time=handoff_time,
        agent_version=target_version,
    )

    return HandoffResult(
        source_agent=source_agent,
        source_session_id=conversation.session_id,
        source_picked_by_default=picked_by_default,
        source_directory=conversation.directory,
        target_agent=target_agent,
        target_session_id=target_session_id,
        resume_command=build_resume_command(
            target_agent, target_session_id, model=model
        ),
        model=model,
        rendered_as_text_count=rendered_count,
        dropped_count=dropped_count,
        in_progress_turn_left_out=conversation.dropped_in_progress_turn,
        desktop_refresh_note=desktop_refresh_note(target_agent),
    )


def _candidate_sessions(store: SessionStore, *, cwd: Path) -> list[SessionSummary]:
    local = list_sessions(store, directory=cwd).sessions
    if local:
        return local[:_MAX_CANDIDATES]
    return list_sessions(store, directory=None).sessions[:_MAX_CANDIDATES]
