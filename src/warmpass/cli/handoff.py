"""CLI commands for handing off coding agent conversations."""

from pathlib import Path
from typing import Annotated

import typer

from warmpass.handoff.base import HandoffError
from warmpass.handoff.models import (
    HandoffAgent,
    HandoffErrorCode,
    HandoffFailure,
    HandoffResult,
)
from warmpass.handoff.service import list_sessions, run_handoff
from warmpass.handoff.versions import check_agent_version
from warmpass.wiring import (
    create_conversation_reader,
    create_session_store,
    create_target_session_writer,
    handoff_agent_executable,
)

app = typer.Typer(help="Move a coding agent conversation into another agent.")


@app.command("list")
def list_command(
    from_agent: Annotated[
        HandoffAgent,
        typer.Option("--from", help="Source agent whose sessions to list."),
    ],
    all_dirs: Annotated[
        bool,
        typer.Option(
            "--all-dirs",
            help="List sessions from every directory instead of the current one.",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Print one JSON object on stdout instead of text.",
        ),
    ] = False,
) -> None:
    """List local sessions of a coding agent, newest first."""
    directory = None if all_dirs else Path.cwd()
    scan = list_sessions(create_session_store(from_agent), directory=directory)

    if scan.skipped:
        noun = "file" if scan.skipped == 1 else "files"
        typer.echo(
            f"Skipped {scan.skipped} session {noun} that could not be read.",
            err=True,
        )

    if json_output:
        typer.echo(scan.model_dump_json())
        return

    if not scan.sessions:
        if directory is not None:
            typer.echo(f"No {from_agent.value} sessions found for {directory}.")
        else:
            typer.echo(f"No {from_agent.value} sessions found.")
        return

    for session in scan.sessions:
        last_activity = session.last_activity.astimezone().strftime("%Y-%m-%d %H:%M")
        typer.echo(
            f"{session.id}  {last_activity}  {session.directory}  {session.title}"
        )


@app.command("run")
def run_command(
    from_agent: Annotated[
        HandoffAgent,
        typer.Option("--from", help="Source agent to read the session from."),
    ],
    to_agent: Annotated[
        HandoffAgent,
        typer.Option("--to", help="Target agent to create the new session in."),
    ],
    session_id: Annotated[
        str | None,
        typer.Option(
            "--session",
            help="Source session ID. Defaults to the newest session for the current directory.",
        ),
    ] = None,
    model: Annotated[
        str | None,
        typer.Option(
            "--model",
            help="Model for the target session, passed unchanged.",
        ),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Print one JSON object on stdout instead of text.",
        ),
    ] = False,
) -> None:
    """Convert a source session into a new, idle native session of the target agent."""
    try:
        if from_agent == to_agent:
            raise HandoffError(
                f"Source and target agent cannot both be '{from_agent.value}'.",
                code=HandoffErrorCode.SAME_AGENT,
            )

        source_version = check_agent_version(
            from_agent, executable=handoff_agent_executable(from_agent)
        )
        target_version = check_agent_version(
            to_agent, executable=handoff_agent_executable(to_agent)
        )
        result = run_handoff(
            source_agent=from_agent,
            target_agent=to_agent,
            source_version=source_version,
            target_version=target_version,
            source_store=create_session_store(from_agent),
            source_reader=create_conversation_reader(from_agent),
            target_writer=create_target_session_writer(to_agent),
            cwd=Path.cwd(),
            session_id=session_id,
            model=model,
        )
    except HandoffError as exc:
        _emit_failure(exc, json_output=json_output)
        raise typer.Exit(code=1) from exc

    if json_output:
        typer.echo(result.model_dump_json())
        return

    _emit_success_text(result)


def _emit_success_text(result: HandoffResult) -> None:
    default_note = " (picked by default)" if result.source_picked_by_default else ""
    typer.echo(
        f"Source session: {result.source_session_id} ({result.source_agent.value}){default_note}"
    )
    typer.echo(
        f"Target session: {result.target_session_id} ({result.target_agent.value})"
    )
    typer.echo(f"Resume command: {result.resume_command}")
    typer.echo(
        f"Items rendered as text: {result.rendered_as_text_count}, "
        f"items dropped: {result.dropped_count}"
    )
    if result.in_progress_turn_left_out:
        typer.echo("Note: An in-progress turn at the end of the source was left out.")
    typer.echo(result.desktop_refresh_note)


def _emit_failure(exc: HandoffError, *, json_output: bool) -> None:
    if json_output:
        failure = HandoffFailure(
            code=exc.code,
            message=str(exc),
            candidates=list(exc.candidates),
            retry_command=exc.retry_command,
            leftover_paths=list(exc.leftover_paths),
        )
        typer.echo(failure.model_dump_json())
        return

    typer.echo(f"Error ({exc.code.value}): {exc}", err=True)
    if exc.candidates:
        typer.echo("Candidate sessions:", err=True)
        for candidate in exc.candidates:
            last_activity = candidate.last_activity.astimezone().strftime(
                "%Y-%m-%d %H:%M"
            )
            typer.echo(
                f"  {candidate.id}  {last_activity}  {candidate.directory}  {candidate.title}",
                err=True,
            )
    if exc.leftover_paths:
        typer.echo("Leftover paths:", err=True)
        for path in exc.leftover_paths:
            typer.echo(f"  {path}", err=True)
    if exc.retry_command:
        typer.echo(f"Retry with: {exc.retry_command}", err=True)
