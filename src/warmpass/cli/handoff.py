"""CLI commands for handing off coding agent conversations."""

from pathlib import Path
from typing import Annotated

import typer

from warmpass.handoff.models import HandoffAgent
from warmpass.handoff.service import list_sessions
from warmpass.wiring import create_session_store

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
